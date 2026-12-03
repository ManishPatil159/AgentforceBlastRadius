"""What the page shows, computed from the report JSON alone, in plain language.

Nothing here decides reach or findings: it only reads them. The access matrix,
the headline and the breadcrumbs are derived from ``reach``, ``paths``, ``edges``,
``findings`` and the identity node's grants.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from blast_radius.common import Json
from blast_radius.graph.model import SYSTEM_MODES, USER
from blast_radius.graph.reach import granted_by

DATA_EDGES = {"reads": "R", "creates": "C", "updates": "U", "deletes": "D"}
OP_WORDS = {
    "reads": "reads",
    "creates": "creates",
    "updates": "updates",
    "deletes": "deletes",
    "sendsTo": "sends data",
}
OP_LABELS = {"R": "Read", "C": "Create", "U": "Edit", "D": "Delete", "V": "View All"}
VERBS = {"R": "read", "C": "create", "U": "edit", "D": "delete"}
VERBS_3RD = {"reads": "reads", "creates": "creates", "updates": "updates", "deletes": "deletes"}
MODE_TEXT = {
    "user": "User mode, enforces the agent user's permissions",
    "systemWithSharing": "System mode, respects sharing",
    "systemWithoutSharing": "System mode, ignores sharing",
}
MODE_SHORT = {
    "user": "user mode",
    "systemWithSharing": "system, with sharing",
    "systemWithoutSharing": "system, no sharing",
}
RUN_IN_MODE_TEXT = {
    "DefaultMode": "Default (inherits the caller's context)",
    "SystemModeWithSharing": "System context with sharing",
    "SystemModeWithoutSharing": "System context without sharing",
    "UserMode": "User context, enforces user permissions",
}
CONFIDENCE_TEXT = {
    "declared": "Read directly from metadata",
    "inferred": "Derived by a fixed rule",
    "ai-resolved": "Proposed by AI and verified",
    "unbounded": "Not analyzed",
}
IDENTITY_TEXT = {
    "fixedUser": "One fixed agent user",
    "invokingUser": "The user talking to the agent",
}
KIND_TEXT = {
    "agent": "Agent",
    "topic": "Topic",
    "action": "Action",
    "flow": "Flow",
    "apexClass": "Apex class",
    "object": "Object",
    "endpoint": "Callout endpoint",
    "unbounded": "Unresolved step",
}
RULE_NAMES = {
    "R1": "System-mode step",
    "R2": "Destructive reach",
    "R3": "Over-privileged agent user",
    "R4": "Untrusted input to sensitive data to outbound",
    "R5": "Sensitive field exposure",
    "R6": "External reach",
    "R7": "Unresolved reach",
    "R8": "Shared agent user",
}
SEVERITY_ORDER = ("high", "medium", "low", "info")
ASSUMPTION_TEXT = (
    "Assumes that a Flow an agent starts directly, with the default run context, runs in "
    "system mode. Salesforce doesn't document this (not verified)."
)


@dataclass(frozen=True)
class State:
    """How one matrix state is shown: icon, word and colour intent."""

    word: str
    detail: str
    intent: str


STATES = {
    "system": State("System mode", "bypasses the agent user's permissions", "danger"),
    "assumed": State(
        "Unverified",
        "system mode, if an unverified assumption about the agent runtime holds",
        "warning",
    ),
    "permission": State("Permission", "allowed by the agent user's permissions", "primary"),
    "possible": State("Possible", "only through a step that couldn't be resolved", "possible"),
    "unused": State("Unused grant", "granted, but no analyzed step uses it", "neutral"),
    "none": State("", "no access found", "none"),
}
COLUMNS = (
    ("R", "Read"),
    ("C", "Create"),
    ("U", "Edit"),
    ("D", "Delete"),
    ("V", "View All"),
)
OTHER_OBJECTS = "other:objects"


def plural(count: int, one: str, many: str | None = None) -> str:
    """``count`` with the singular or plural noun."""
    return f"{count} {one if count == 1 else (many or one + 's')}"


def join_words(items: list[str]) -> str:
    """Items joined as an English list: a, b and c."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def discriminator(edge_id: str) -> str | None:
    """The discriminator part of an edge ID, or None."""
    parts = edge_id.split("|")
    return parts[3] if len(parts) > 3 else None


def evidence_text(item: Json) -> str:
    """``file:line`` for one evidence item."""
    return f"{item['file']}:{item['line']}"


class AgentGraph:
    """The nodes and edges one agent reaches, with lookups. Everything sorted."""

    def __init__(self, report: Json, agent: str, index: int = 0) -> None:
        self.report = report
        self.agent = agent
        self.index = index
        self._rows: list[Row] | None = None
        self.nodes: dict[str, Json] = {n["id"]: n for n in report["nodes"]}
        entry = next(a for a in report["agents"] if a["id"] == agent)
        # The graph merges every agent's modes on shared edges; show this agent's own.
        own = entry.get("edgeModes", {})
        report_edges = [
            {**e, "effectiveModes": own[e["id"]]} if e["id"] in own else e for e in report["edges"]
        ]
        self.all_edges: dict[str, Json] = {e["id"]: e for e in report_edges}
        outgoing: dict[str, list[Json]] = {}
        for edge in report_edges:
            outgoing.setdefault(edge["from"], []).append(edge)
        seen = {agent}
        queue = [agent]
        edges: dict[str, Json] = {}
        while queue:
            for edge in outgoing.get(queue.pop(), []):
                edges[edge["id"]] = edge
                if edge["to"] not in seen:
                    seen.add(edge["to"])
                    queue.append(edge["to"])
        self.node_ids = sorted(seen)
        self.edges = [edges[k] for k in sorted(edges)]
        self.findings = [f for f in report["findings"] if f["agent"] == agent]
        self.assumed = {f["subject"] for f in self.findings if f["rule"] == "R1" and f["dependsOn"]}
        self.entry = entry
        self.identity = self.nodes[entry["identities"][0]]
        attrs = self.identity["attrs"]
        self.principal: Json = {
            "objects": attrs.get("objectAccess", {}),
            "system": attrs.get("systemPermissions", {"viewAllData": [], "modifyAllData": []}),
        }
        self.reach = {(r["target"], r["op"]): r for r in report["reach"] if r["agent"] == agent}
        self.paths: dict[str, Json] = {p["id"]: p for p in report["paths"]}

    def label(self, node_id: str) -> str:
        """A node's display label, falling back to its API name."""
        node = self.nodes.get(node_id)
        if node is None:
            return node_id.split(":", 1)[1] if ":" in node_id else node_id
        return str(node["label"])

    def is_unbounded_edge(self, edge: Json) -> bool:
        """True when the edge leads to an unbounded node."""
        return bool(self.nodes[edge["to"]]["type"] == "unbounded")

    def style(self, edge: Json) -> str:
        """The drawing style of one edge: its mode only."""
        if self.is_unbounded_edge(edge):
            return "possible"
        if edge["type"] in DATA_EDGES or edge["type"] == "sendsTo":
            if SYSTEM_MODES.intersection(edge["effectiveModes"]):
                return "assumed" if edge["from"] in self.assumed else "system"
            return "user"
        return "structure"

    def unresolved(self) -> list[Json]:
        """The coverage entries of this agent's unresolved steps."""
        return [
            u
            for u in self.report["coverage"]["unresolved"]
            if u["site"].split("#")[0] in self.node_ids
        ]

    @property
    def rows(self) -> list[Row]:
        """The agent's access matrix rows."""
        if self._rows is None:
            self._rows = matrix(self, self.index)
        return self._rows

    @property
    def name(self) -> str:
        """The agent's display name."""
        return self.agent.split(":", 1)[1]


@dataclass
class Crumb:
    """One step of a path as shown in breadcrumbs."""

    text: str
    kind: str
    """``label`` (a display name), ``api`` (an API name) or ``op`` (what happens)."""
    evidence: str | None = None


def crumbs(graph: AgentGraph, path: Json) -> list[Crumb]:
    """A path as breadcrumbs: topic, action, logic, element, and what happens."""
    items: list[Crumb] = []
    contexts = iter(path["contexts"])
    for edge_id in path["edges"]:
        edge = graph.all_edges[edge_id]
        kind = edge["type"]
        if kind == "runsAs":
            continue
        target = graph.nodes[edge["to"]]
        where = evidence_text(edge["evidence"][0]) if edge["evidence"] else None
        element = discriminator(edge_id)
        if kind in ("hasTopic", "hasAction"):
            items.append(Crumb(str(target["label"]), "label", where))
            continue
        if element:
            line = re.fullmatch(r"L(\d+)", element)
            items.append(Crumb(f"line {line.group(1)}" if line else element, "api", where))
            where = None
        if target["type"] == "unbounded":
            verb = VERBS.get(path["op"])
            what = f"may {verb} {graph.label(path['target'])}" if verb else "may act on any object"
            items.append(Crumb(f"{what} (unresolved)", "op", where))
        elif kind in DATA_EDGES:
            items.append(Crumb(f"{VERBS_3RD[kind]} {target['label']}", "op"))
        elif target["type"] in ("flow", "apexClass"):
            context = next(contexts, None)
            mode = MODE_SHORT.get(str(context), "mode unknown")
            if edge["to"] in graph.assumed and context in SYSTEM_MODES:
                mode += ", assumed"
            name = edge["to"].split(":", 1)[1]
            items.append(Crumb(f"{name} ({mode})", "api", where))
        else:
            items.append(Crumb(str(target["label"]), "label", where))
    return items


@dataclass
class Cell:
    """One matrix cell: an object, an operation and how the agent reaches it."""

    key: str
    object_id: str
    op: str
    state: str
    entry: Json | None
    grants: list[str]
    edges: list[Json] = field(default_factory=list)
    """The report edges that put the cell in its state."""
    paths: list[Json] = field(default_factory=list)


@dataclass
class Row:
    """One matrix row: an object and its cells."""

    object_id: str
    label: str
    cells: list[Cell]


def _cell(graph: AgentGraph, index: int, object_id: str, op: str, read: Cell | None) -> Cell:
    """One matrix cell: the most privileged way the agent does ``op`` on the object."""
    key = f"cell-{index}-{object_id}-{op}"
    name = object_id.removeprefix("object:")
    if object_id == OTHER_OBJECTS:
        edges = [
            e
            for e in graph.edges
            if graph.is_unbounded_edge(e)
            and SYSTEM_MODES.intersection(e["effectiveModes"])
            and e["type"] != "sendsTo"
            and DATA_EDGES.get(e["type"], op) == op
        ]
        state = "possible" if edges and op != "V" else "none"
        return Cell(key, object_id, op, state, None, [], edges if state != "none" else [])

    if op == "V":
        access = graph.principal["objects"].get(name, {})
        system = graph.principal["system"]
        grants = sorted(
            {
                *access.get("viewAll", []),
                *access.get("modifyAll", []),
                *system.get("viewAllData", []),
                *system.get("modifyAllData", []),
            }
        )
        if not grants:
            return Cell(key, object_id, op, "none", None, [])
        user_reads = [e for e in _data_edges(graph, object_id, "R") if USER in e["effectiveModes"]]
        if user_reads:
            return Cell(key, object_id, op, "permission", None, grants, user_reads)
        if read is not None and read.entry is not None and USER in read.entry["modes"]:
            edges = [e for e in graph.edges if graph.is_unbounded_edge(e)]
            edges = [e for e in edges if USER in e["effectiveModes"]]
            return Cell(key, object_id, op, "possible", None, grants, edges, read.paths)
        return Cell(key, object_id, op, "unused", None, grants)

    entry = graph.reach.get((object_id, op))
    grants = entry["grantedBy"] if entry else granted_by(graph.principal, name, op)
    if entry is None:
        return Cell(key, object_id, op, "unused" if grants else "none", None, grants)
    data = _data_edges(graph, object_id, op)
    paths = [graph.paths[p] for p in entry["paths"]]
    if entry["basis"] == "escalation":
        edges = [e for e in data if SYSTEM_MODES.intersection(e["effectiveModes"])]
        state = "assumed" if edges and all(e["from"] in graph.assumed for e in edges) else "system"
        mine = [p for p in paths if p["mode"] in SYSTEM_MODES and p["confidence"] != "unbounded"]
        return Cell(key, object_id, op, state, entry, grants, edges, mine or paths)
    if entry["basis"] == "permission" and entry["confidence"] != "unbounded":
        edges = [e for e in data if USER in e["effectiveModes"]]
        mine = [p for p in paths if p["mode"] == USER and p["confidence"] != "unbounded"]
        return Cell(key, object_id, op, "permission", entry, grants, edges, mine or paths)
    if entry["basis"] == "permission":
        edges = [e for e in graph.edges if graph.is_unbounded_edge(e)]
        edges = [e for e in edges if USER in e["effectiveModes"]]
        return Cell(key, object_id, op, "possible", entry, grants, edges, paths)
    # Blocked: a user-mode step tries it without the permission, so it can't happen.
    return Cell(key, object_id, op, "none", entry, grants, [], paths)


def _data_edges(graph: AgentGraph, object_id: str, op: str) -> list[Json]:
    return [e for e in graph.edges if e["to"] == object_id and DATA_EDGES.get(e["type"]) == op]


def matrix(graph: AgentGraph, index: int) -> list[Row]:
    """Rows are objects, columns are Read, Create, Edit, Delete and View All."""
    objects = {target for target, _ in graph.reach}
    objects |= {f"object:{name}" for name in graph.principal["objects"]}
    rows = []
    for object_id in sorted(objects, key=lambda o: (graph.label(o).lower(), o)):
        cells: list[Cell] = []
        for op, _ in COLUMNS:
            read = cells[0] if cells else None
            cells.append(_cell(graph, index, object_id, op, read))
        rows.append(Row(object_id, graph.label(object_id), cells))
    if graph.entry["summary"]["lowerBound"]:
        cells = [_cell(graph, index, OTHER_OBJECTS, op, None) for op, _ in COLUMNS]
        rows.append(Row(OTHER_OBJECTS, "Other objects (can't be listed)", cells))
    return rows


@dataclass
class Counts:
    """How many objects the agent reaches for certain, and how many only possibly."""

    confirmed: int
    possible: int


def counts(rows: list[Row], ops: tuple[str, ...]) -> Counts:
    """Confirmed and possible objects for the given operations, without the Other objects row."""
    confirmed = possible = 0
    for row in rows:
        if row.object_id == OTHER_OBJECTS:
            continue
        states = {c.state for c in row.cells if c.op in ops}
        if states & {"system", "assumed", "permission"}:
            confirmed += 1
        elif "possible" in states:
            possible += 1
    return Counts(confirmed, possible)


def confirmed(finding: Json) -> bool:
    """True unless the finding rests on a step that couldn't be resolved."""
    return bool(finding["confidence"] != "unbounded")


def finding_order(finding: Json) -> tuple[object, ...]:
    """Sort key: severity, then R2 before other rules, then findings without an assumption, then ID."""
    return (
        SEVERITY_ORDER.index(finding["severity"]),
        finding["rule"] != "R2",
        bool(finding["dependsOn"]),
        finding["id"],
    )


def _via(graph: AgentGraph, path: Json) -> str:
    """Topic › action of a path."""
    labels = []
    for edge_id in path["edges"]:
        edge = graph.all_edges[edge_id]
        if edge["type"] in ("hasTopic", "hasAction"):
            labels.append(graph.label(edge["to"]))
    return " › ".join(labels)


def owner_operations(graph: AgentGraph, owner: str) -> list[str]:
    """What a node does in system mode, as verbs: ``updates and deletes Case``."""
    by_object: dict[str, list[str]] = {}
    for edge in graph.edges:
        system = SYSTEM_MODES.intersection(edge["effectiveModes"])
        if (
            edge["from"] == owner
            and edge["type"] in DATA_EDGES
            and system
            and not graph.is_unbounded_edge(edge)
        ):
            verbs = by_object.setdefault(graph.label(edge["to"]), [])
            if VERBS_3RD[edge["type"]] not in verbs:
                verbs.append(VERBS_3RD[edge["type"]])
    order = list(VERBS_3RD.values())
    return [
        f"{join_words(sorted(verbs, key=order.index))} {name}"
        for name, verbs in sorted(by_object.items())
    ]


def headline(graph: AgentGraph) -> tuple[list[str], str, bool, str]:
    """Up to three sentences from confirmed findings, a line on unanalyzed steps, whether
    everything was analyzed, and the callout intent."""
    sentences: list[str] = []
    found = sorted((f for f in graph.findings if confirmed(f)), key=finding_order)
    deletes = [f for f in found if f["rule"] == "R2" and f["id"].endswith(":D")]
    if deletes:
        names = [graph.label(f["subject"]) for f in deletes]
        entries = [graph.reach[(f["subject"], "D")] for f in deletes]
        system = all(e["basis"] == "escalation" for e in entries)
        via = sorted({_via(graph, graph.paths[f["paths"][0]]) for f in deletes})
        how = (
            "in system mode, which bypasses the agent user's permissions"
            if system
            else "with the agent user's own Delete permission"
        )
        sentences.append(
            f"This agent can delete {join_words(names)} records, {how}, through {join_words(via)}."
        )
    else:
        sentences.append("No analyzed step deletes records.")

    steps = [
        f
        for f in found
        if f["rule"] == "R1" and graph.nodes[f["subject"]]["type"] in ("flow", "apexClass")
    ]
    certain = [f for f in steps if not f["dependsOn"]]
    unverified = [f for f in steps if f["dependsOn"]]
    if certain:
        writers = sorted(certain, key=lambda f: (f["severity"] != "high", finding_order(f)))
        names = [graph.label(f["subject"]) for f in writers[:3]]
        more = len(certain) - len(names)
        listed = join_words(names + ([plural(more, "other")] if more else []))
        noun = ("Flow or Apex class", "Flows and Apex classes")
        verb = "runs" if len(certain) == 1 else "run"
        sentences.append(
            f"{plural(len(certain), *noun)} {verb} steps in system mode, which the agent user's "
            f"permissions don't limit: {listed}."
        )
    if unverified:
        who = join_words([graph.label(f["subject"]) for f in unverified])
        verb = "does" if len(unverified) == 1 else "do"
        sentences.append(f"{who} {verb} too, if an unverified assumption about the runtime holds.")
    if not found:
        evaluated = join_words(list(graph.report["scope"]["rulesEvaluated"]))
        sentences = [
            f"No confirmed findings from rules {evaluated}. That doesn't mean the agent is safe."
        ]

    unresolved = graph.unresolved()
    counts_ = graph.entry["summary"]["coverage"]
    if unresolved:
        first = unresolved[0]
        where = f"{first['file'].rsplit('/', 1)[-1]}, line {first['line']}"
        others = f", and {plural(len(unresolved) - 1, 'more')}" if len(unresolved) > 1 else ""
        unanalyzed = (
            f"{plural(len(unresolved), 'step')} couldn't be resolved ({where}{others}). "
            f"{counts_['resolved']} of {counts_['total']} steps were analyzed."
        )
    else:
        unanalyzed = f"All {counts_['total']} reachable steps were analyzed."
    system = any(
        f["rule"] in ("R1", "R2") and not f["dependsOn"] and f["severity"] == "high" for f in found
    )
    intent = "danger" if system else ("warning" if found or unresolved else "primary")
    return sentences[:3], unanalyzed, not unresolved, intent


def site_text(graph_nodes: dict[str, Json], site: str) -> str:
    """A site in words: the node's label and kind, plus the element if there is one."""
    base, _, element = site.partition("#")
    node = graph_nodes.get(base)
    if node is None:
        return site
    text = f"{node['label']} ({KIND_TEXT.get(node['type'], node['type'])})"
    return f"{text}, element {element}" if element else text


@dataclass(frozen=True)
class PermissionRow:
    """One operation in a permission box, with its status."""

    op: str
    label: str
    status: str
    """used, unused, bypassed, assumed (bypassed, unverified), blocked or maybe."""

    @property
    def lines(self) -> tuple[str, ...]:
        """The status in words, on at most two lines."""
        return PERMISSION_LINES[self.status]


# The status as shown in the diagram: the same words, on at most two lines.
PERMISSION_LINES = {
    "bypassed": ("Bypassed: system mode", "ignores this permission"),
    "assumed": ("Likely bypassed:", "unverified system mode"),
    "used": ("Granted and used",),
    "maybe": ("Granted; an unresolved", "step may use it"),
    "unused": ("Granted, not used",),
    "blocked": ("Not granted: blocked",),
}


PERMISSION_STATES = {
    "bypassed": State(
        "Bypassed: system mode ignores this permission",
        "a system-mode step does this whether or not the permission is granted",
        "danger",
    ),
    "assumed": State(
        "Likely bypassed: unverified system mode",
        "bypassed if Flows started by an agent run in system mode, which isn't verified",
        "warning",
    ),
    "used": State("Granted and used", "a user-mode step relies on this permission", "primary"),
    "maybe": State(
        "Granted; only an unresolved step may use it",
        "no resolved step uses it, but an unresolved step might",
        "possible",
    ),
    "unused": State("Granted, not used", "no step the agent reaches uses it", "neutral"),
    "blocked": State(
        "Not granted: blocked", "a user-mode step needs it, so that step fails", "neutral"
    ),
}
PERMISSION_ICON = {
    "bypassed": "system",
    "assumed": "assumed",
    "used": "permission",
    "maybe": "possible",
    "unused": "unused",
    "blocked": "blocked",
}


def permission_rows(graph: AgentGraph, object_id: str) -> list[PermissionRow]:
    """What each permission on one object does for this agent, for the Permission column."""
    row = next((r for r in graph.rows if r.object_id == object_id), None)
    if row is None:
        return []
    found = []
    for cell in row.cells:
        status = {
            "system": "bypassed",
            "assumed": "assumed",
            "permission": "used",
            "possible": "maybe",
            "unused": "unused",
        }.get(cell.state)
        if status is None and cell.entry is not None and cell.entry["basis"] == "blocked":
            status = "blocked"
        if status is not None:
            found.append(PermissionRow(cell.op, OP_LABELS[cell.op], status))
    return found


@dataclass
class AgentLine:
    """One row of the All agents table."""

    index: int
    graph: AgentGraph
    delete: Counts
    write: Counts
    read: Counts
    system_steps: int
    unverified_steps: int
    user_id: str
    username: str

    @property
    def danger(self) -> tuple[int, ...]:
        """Sorts the worst agent first."""
        return (
            -self.delete.confirmed,
            -self.system_steps,
            -self.write.confirmed,
            -self.read.confirmed,
            -(self.delete.possible + self.write.possible + self.read.possible),
        )


def agent_line(graph: AgentGraph) -> AgentLine:
    """The summary line for one agent on the All agents tab."""
    attrs = graph.identity["attrs"]
    confirmed_r1 = [f for f in graph.findings if f["rule"] == "R1" and confirmed(f)]
    steps = len([f for f in confirmed_r1 if not f["dependsOn"]])
    unverified = len(confirmed_r1) - steps
    return AgentLine(
        graph.index,
        graph,
        counts(graph.rows, ("D",)),
        counts(graph.rows, ("C", "U")),
        counts(graph.rows, ("R",)),
        steps,
        unverified,
        str(attrs.get("userId", "")),
        str(attrs.get("username") or "unknown user"),
    )


_OP_RANK = {"D": 4, "U": 3, "C": 2, "R": 1, "V": 0}
_STATE_RANK = {"system": 3, "assumed": 2, "permission": 1, "possible": 0}


def worst_cell(row: Row) -> Cell | None:
    """The most dangerous operation in a matrix row: confirmed before possible, then by operation."""
    cells = [c for c in row.cells if c.state in _STATE_RANK]
    if not cells:
        return None
    return max(
        cells,
        key=lambda c: (
            c.state != "possible",
            _OP_RANK[c.op],
            _STATE_RANK[c.state],
        ),
    )


def shared_users(lines: list[AgentLine]) -> dict[str, list[AgentLine]]:
    """Agent users that more than one agent runs as, with those agents."""
    groups: dict[str, list[AgentLine]] = {}
    for line in lines:
        groups.setdefault(line.user_id, []).append(line)
    return {user: group for user, group in sorted(groups.items()) if len(group) > 1}
