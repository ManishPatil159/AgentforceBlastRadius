"""What the page says: every box's text, the details drawer, the headline, the key
figures and the fixes to make first. Computed from the report at report time and
stored in ``report["map"]`` with the layout (D-010), so the page only draws it.

All wording is generated from the scan: nothing here names a sample component.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from dataclasses import dataclass

from blast_radius.common import PLATFORM_KINDS, Json
from blast_radius.graph.model import (
    MAY_SEND,
    NOT_ANALYZED_OBJECT,
    SYSTEM_MODES,
    UNKNOWN_DESTINATION,
    action_type_label,
    not_analyzed_summary,
)
from blast_radius.report import map as layout
from blast_radius.report_text import (
    MANAGED_FLOW,
    join_words,
    label_of,
    managed_fix,
    namespace_words,
    origin_note,
    target_fix,
    target_kind,
)

NUMBER_WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
OP_VERB = {"R": "reads", "C": "creates", "U": "edits", "D": "deletes", "send": "sends data to"}
OP_PLAIN = {"R": "read", "C": "create", "U": "edit", "D": "delete"}
PERMISSION_WORDS = {
    "read": "Read",
    "create": "Create",
    "edit": "Edit",
    "delete": "Delete",
    "viewAll": "View All",
    "modifyAll": "Modify All",
}
PERMISSION_FOR_OP = {"R": "read", "C": "create", "U": "edit", "D": "delete"}
MODE_WORDS = {
    "sys": "Bypasses permissions",
    "unv": "Unverified",
    "usr": "Permission applies",
    "pos": "Can’t be resolved",
}
SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2, "info": 3}
FILTERS = (
    ("sys", "Bypasses permissions", "system mode"),
    ("write", "Writes and deletes", "writes and deletes"),
    ("out", "Leaves the org", "data leaving the org"),
)
MAX_FIXES = 5
ANY_GRANT = "Any grant may apply in user mode; none limits it in system mode."


def number(count: int, capital: bool = False) -> str:
    """A count as a word up to ten, as digits above."""
    word = NUMBER_WORDS[count] if count < len(NUMBER_WORDS) else str(count)
    return word.capitalize() if capital else word


def plural(count: int, one: str, many: str | None = None) -> str:
    """``1 action``, ``2 actions``."""
    return f"{count} {one if count == 1 else (many or one + 's')}"


def short_file(evidence: Json) -> str:
    """``File.cls:28``."""
    return f"{str(evidence['file']).rsplit('/', 1)[-1]}:{evidence['line']}"


def lines_of(evidence: list[Json]) -> str:
    """``File.cls:28, 53`` for evidence in one file, else each in full."""
    if not evidence:
        return ""
    files = sorted({str(e["file"]).rsplit("/", 1)[-1] for e in evidence})
    if len(files) == 1:
        lines = sorted({int(e["line"]) for e in evidence})
        return f"{files[0]}:{', '.join(str(n) for n in lines)}"
    return " · ".join(sorted({short_file(e) for e in evidence}))


class View:
    """The report, indexed for wording."""

    def __init__(self, report: Json) -> None:
        self.report = report
        self.nodes: dict[str, Json] = layout.map_nodes(report)
        self.edges: dict[str, Json] = {e["id"]: e for e in report["edges"]}
        self.content = layout.collect(report)
        self.synthetic = set(report["snapshot"]["synthetic"])
        self.users = report["agentUsers"]
        self.user_of = {a: u for u in self.users for a in u["agents"]}
        self.set_kinds: dict[str, str] = {
            name: kind for u in self.users for name, kind in u["setKinds"].items()
        }
        self.links = self.content.links
        self.findings = report["findings"]
        # Agents behind each logic and data box, through the logic that calls it.
        self.agents_of: dict[str, set[str]] = {}
        for agent, entries in self.content.agent_logic.items():
            seen: set[str] = set()
            queue = list(entries)
            while queue:
                node = queue.pop()
                if node in seen:
                    continue
                seen.add(node)
                queue += [c for c, p in self.content.parent.items() if p == node]
                queue += [
                    e["to"]
                    for e in report["edges"]
                    if e["type"] == "calls" and e["from"] == node and e["to"] in self.content.logic
                ]
            for node in seen:
                self.agents_of.setdefault(node, set()).add(agent)
        for link in self.links:
            self.agents_of.setdefault(link.target, set()).update(
                self.agents_of.get(link.source, set())
            )
        self.order = {a: i for i, a in enumerate(self.content.agents)}
        self.groups = self._groups()
        self.group_of = {m: g.id for g in self.groups for m in g.members}
        for group in self.groups:
            self.agents_of[group.id] = {group.agent}
        self._fixes: list[Json] | None = None
        # Agent actions and Flow action calls of a type that isn't analyzed, by owner and line.
        self.not_analyzed = report["coverage"]["notAnalyzed"]
        self.not_analyzed_at = {(i["owner"], i["line"]): i for i in self.not_analyzed}
        # Logic that sends data out of the org.
        self.senders = {k.source for k in self.links if self.sends(k)}

    # ----- names ---------------------------------------------------------------

    def name(self, node_id: str) -> str:
        """How a node is named on the page."""
        node = self.nodes[node_id]
        if node["type"] == "agent":
            return str(node["label"])
        if node["type"] == "endpoint":
            return str(node["label"])
        if node_id == UNKNOWN_DESTINATION:
            return "Unknown destination"
        if node["type"] == "unbounded":
            return "Any object"
        if node["type"] in ("action", "unresolvedTarget"):
            return label_of(self.nodes, node_id)
        if node["type"] == "targetGroup":
            return str(node["label"])
        return node_id.split(":", 1)[1]

    @staticmethod
    def maybe(link: layout.Link) -> bool:
        """A line to the unknown destination: a step that isn't analyzed may send data out."""
        return link.target == UNKNOWN_DESTINATION

    def sends(self, link: layout.Link) -> bool:
        """A line that sends data out of the org to a known endpoint, or one chosen at runtime."""
        return "send" in link.ops and not self.maybe(link)

    def type_label(self, node_id: str) -> str:
        """An action box's target type, as people say it."""
        attrs = self.nodes[node_id]["attrs"]
        return action_type_label(attrs.get("targetType"))

    def is_not_analyzed(self, node_id: str) -> bool:
        """An action of a type the tool doesn't analyze."""
        return any(i["owner"] == node_id and i["kind"] == "agentAction" for i in self.not_analyzed)

    def agents_text(self, agents: set[str] | list[str]) -> str:
        """Agents by name, the worst first."""
        return join_words([self.name(a) for a in sorted(agents, key=lambda a: self.order[a])])

    def is_synthetic(self, node_id: str) -> bool:
        """Made-up demo data, or reached only by made-up agents."""
        if node_id in self.synthetic:
            return True
        agents = self.agents_of.get(node_id, set())
        return bool(agents) and all(a in self.synthetic for a in agents)

    def username(self, agent: str) -> str:
        """The agent user, without its domain."""
        return str(self.user_of[agent]["username"] or "agent user").split("@")[0]

    def findings_about(self, subject: str) -> list[Json]:
        """The findings whose subject is this node."""
        return [f for f in self.findings if f["subject"] == subject]

    def actions(self, agent: str) -> list[tuple[str, str, str]]:
        """(topic › action, logic, logic mode text) for each of the agent's actions."""
        found = []
        for logic in self.content.logic:
            for owner, topic, action in self.content.actions.get(logic, []):
                if owner == agent:
                    found.append((self.crumb(topic, action), logic))
        return [(c, n, self.mode_text(n, full=True)) for c, n in found]

    @staticmethod
    def crumb(topic: str, action: str) -> str:
        """``Topic › Action``."""
        return f"{topic} › {action}" if topic else action

    # ----- modes ---------------------------------------------------------------

    def node_mode(self, node_id: str) -> str:
        """The worst line mode of a logic box, or ``usr`` when it touches nothing itself."""
        modes = [k.mode for k in self.links if k.source == node_id]
        return min(modes, key=layout.MODE_RANK.__getitem__) if modes else "usr"

    def sharing_word(self, node_id: str) -> str:
        """``no sharing``, ``with sharing`` or ``inherited`` for a system-mode box."""
        node = self.nodes[node_id]
        system: set[str] = set()
        for link in self.links:
            if link.source == node_id:
                system |= SYSTEM_MODES & set(link.modes)
        if node["type"] == "apexClass" and node["attrs"]["contextRule"] == "apexInherited":
            return "inherited"
        if system == {"systemWithSharing"}:
            return "with sharing"
        if system == {"systemWithoutSharing"}:
            return "no sharing"
        if not system:
            contexts = set(node["attrs"].get("effectiveContexts", []))
            if contexts == {"systemWithSharing"}:
                return "with sharing"
            if contexts == {"systemWithoutSharing"}:
                return "no sharing"
        return "with or without sharing"

    def mode_text(self, node_id: str, full: bool = False) -> str:
        """The box's third line: kind, mode and sharing (A2)."""
        node = self.nodes[node_id]
        if node["type"] == "action":
            what = "not analyzed" if self.is_not_analyzed(node_id) else "can’t be resolved"
            return f"{self.type_label(node_id)} · {what}"
        if node["type"] == "unresolvedTarget":
            words = self.target_words(node_id)
            text = " · ".join(words)
            # On the box, keep what it is; the drawer has the rest.
            while (
                not full
                and len(words) > 2
                and layout.text_width(text, 11) > _box_text_width(node_id in self.content.parent)
            ):
                words = words[:-1]
                text = " · ".join(words)
            return text
        kind = "Flow" if node["type"] == "flow" else "Apex"
        modes = {k.mode for k in self.links if k.source == node_id}
        attrs = node["attrs"]
        if modes == {"pos"}:
            unresolved = [k for k in self.links if k.source == node_id and k.mode == "pos"]
            reason = str(self.edges[unresolved[0].edges[0]]["reason"] or "")
            what = "query built at runtime" if "query" in reason.lower() else "can’t be resolved"
            words = [kind, what]
        elif modes <= {"usr"}:
            words = [kind, "user mode"]
        elif "usr" in modes and modes & {"sys", "unv"}:
            words = [kind, self.sharing_word(node_id), "mixed"]
        elif modes <= {"unv", "usr", "pos"} and "unv" in modes:
            words = [kind, "default", "unverified"]
        elif kind == "Apex" and attrs.get("contextRule") == "apexUndeclaredLegacy":
            api = str(attrs["apiVersion"]).removesuffix(".0")
            words = [kind, f"API {api}", "system", self.sharing_word(node_id)]
        else:
            words = [kind, "system", self.sharing_word(node_id)]
        text = " · ".join(words)
        if not full and layout.text_width(text, 11) > _box_text_width(
            node_id in self.content.parent
        ):
            text = " · ".join(words[1:])
        return text

    def target_words(self, node_id: str) -> list[str]:
        """What an unresolved target is, in the box's words (D-044)."""
        node = self.nodes[node_id]
        kind = node["attrs"].get("kind")
        if kind == "managedFlow":
            return [MANAGED_FLOW, namespace_words(node), "source not readable"]
        if kind == "missingFlow":
            return ["Flow", "not in the org"]
        if kind == "missingClass":
            return ["Apex class", "source not readable"]
        return [target_kind(node), "not analyzed"]

    def run_mode_words(self, node_id: str) -> str:
        """A managed Flow's recorded run mode, from FlowVersionView, in words."""
        attrs = self.nodes[node_id]["attrs"]
        words = {
            "SystemModeWithoutSharing": "system mode without sharing",
            "SystemModeWithSharing": "system mode with sharing",
            "UserMode": "user mode (User Context–Enforces User Permissions)",
            "DefaultMode": "its default context, decided by how it is launched",
        }
        value = attrs.get("runInMode")
        if not value:
            return "not recorded (FlowVersionView.RunInMode is empty), so the worst case is assumed"
        return words.get(str(value), str(value)) + f" (FlowVersionView.RunInMode {value})"

    def runs_text(self, node_id: str) -> str:
        """``runs in system mode, no sharing`` and the like, for evidence lines."""
        if self.nodes[node_id]["type"] == "unresolvedTarget":
            return (
                "can’t be read"
                if "source not readable" in self.target_words(node_id)
                else "isn’t analyzed"
            )
        words = self.mode_text(node_id, full=True).split(" · ")[1:]
        if words == ["user mode"]:
            return "runs in user mode"
        if words and words[0] == "query built at runtime":
            return "builds its query at runtime"
        if words and words[0] == "can’t be resolved":
            return "has a step that can’t be resolved"
        if words == ["not analyzed"]:
            return "isn’t analyzed"
        if words == ["default", "unverified"]:
            return "runs in its default context: system mode assumed, unverified"
        if words and words[-1] == "mixed":
            return f"runs in user and system mode, {words[0]}"
        rest = [w for w in words if w != "system"]
        return "runs in system mode" + (", " + ", ".join(rest) if rest else "")

    # ----- boxes ---------------------------------------------------------------

    def agent_box(self, agent: str) -> Json:
        """An agent box and its toolbar button."""
        user = self.user_of[agent]
        # Every agent on a shared agent user is marked shared, not only the first.
        shared = len(user["agents"]) > 1
        actions = len(self.actions(agent))
        sub = self.username(agent) + (" · shared" if shared else "")
        button = plural(actions, "action") + (" · shared user" if shared else " · own user")
        mine = [f for f in self.findings if agent in f["agents"]]
        if self.order[agent] == 0 and any(f["severity"] == "high" for f in mine):
            tone = "dark"
        elif not mine:
            tone = "blue"
        else:
            tone = "grey"
        initials = "".join(w[0] for w in self.name(agent).split()[:2]).upper()
        return {
            "id": agent,
            "title": self.name(agent),
            "sub": sub,
            "button": {"sub": button, "badge": initials, "tone": tone},
            "aria": f"{self.name(agent)}, runs as {sub}",
        }

    def logic_box(self, node_id: str) -> Json:
        """A logic box: topic › action, name, and mode with sharing."""
        called = node_id in self.content.parent
        crumbs = [self.crumb(t, a) for _, t, a in self.content.actions.get(node_id, [])]
        crumbs = list(dict.fromkeys(crumbs))
        if len(crumbs) > 1:
            # One box per target, whatever actions use it: name their topics (D-044).
            crumbs = [self.topics_line(node_id)]
        if called:
            top = (
                f"Called · also {self.content.actions[node_id][0][2]}"
                if crumbs
                else f"Called by {self.name(self.content.parent[node_id])}"
            )
        else:
            top = crumbs[0] if crumbs else "Called"
        mode = self.node_mode(node_id)
        text = self.mode_text(node_id)
        title = self.name(node_id)
        if self.nodes[node_id]["type"] == "action":
            # The topic › action line names the action; the title names what it calls.
            title = str(self.nodes[node_id]["attrs"].get("target") or title)
        return {
            "id": node_id,
            "top": top,
            "title": title,
            "modeText": text,
            "mode": mode,
            "aria": f"{title}, {top}, {self.mode_text(node_id, full=True)}",
        }

    def topics_line(self, node_id: str) -> str:
        """``Case Management, Delivery Issues +2``: the topics of the actions that use it."""
        uses = self.content.actions.get(node_id, [])
        topics = list(dict.fromkeys(t or a for _, t, a in uses))
        shown = ", ".join(topics[:2])
        return shown + (f" +{len(topics) - 2}" if len(topics) > 2 else "")

    def data_box(self, node_id: str) -> Json:
        """A data box: an object, an unresolved target or an endpoint outside the org."""
        node = self.nodes[node_id]
        if node_id == UNKNOWN_DESTINATION:
            count = len({k.source for k in self.links if k.target == node_id})
            sub = f"May send · from {plural(count, 'target')}"
            return {
                "id": node_id,
                "title": "Unknown destination",
                "sub": sub,
                "leaves": False,
                "maybe": True,
                "aria": f"Unknown destination, {sub}, may leave the org",
            }
        if node_id == NOT_ANALYZED_OBJECT:
            count = len({k.source for k in self.links if k.target == node_id})
            sub = f"From {plural(count, 'target')}"
            return {
                "id": node_id,
                "title": "Any object",
                "sub": sub,
                "tag": "NOT ANALYZED",
                "leaves": False,
                "maybe": False,
                # Its lines carry no operation icons: the box shows them once (D-045).
                "ops": list(layout.ANY_OPS),
                "aria": f"Any object, not analyzed, {_lower_first(sub)}: may be read, created, edited or deleted",
            }
        if node["type"] == "unbounded":
            owner_links = [k for k in self.links if k.target == node_id]
            text = str(self.edges[owner_links[0].edges[0]]["reason"] or "")
            sub = "Query built at runtime" if "query" in text.lower() else "Can’t be resolved"
            return {
                "id": node_id,
                "title": "Any object",
                "sub": sub,
                "leaves": False,
                "maybe": False,
                "aria": f"Any object, {sub}",
            }
        if node["type"] == "endpoint":
            kind = node_id.split(":")[1]
            sub = {"namedCredential": "Named credential", "url": "URL"}.get(kind, kind)
            return {
                "id": node_id,
                "title": self.name(node_id),
                "sub": sub,
                "leaves": True,
                "maybe": False,
                "aria": f"{self.name(node_id)}, {sub}, leaves the org",
            }
        fields = self.sensitive_fields(self.name(node_id))
        # The count only: the fields are listed in the drawer.
        sub = "Object" + (f" · {plural(len(fields), 'field')}" if fields else "")
        return {
            "id": node_id,
            "title": self.name(node_id),
            "sub": sub,
            "leaves": False,
            "maybe": False,
            "aria": f"{self.name(node_id)}, {sub}",
        }

    def sensitive_fields(self, object_name: str) -> list[str]:
        """Fields shown on an object: those with explicit field permissions for an agent user."""
        found: set[str] = set()
        for node in self.report["nodes"]:
            if node["type"] == "identity":
                for field_name in node["attrs"].get("fieldAccess", {}):
                    obj, _, name = field_name.partition(".")
                    if obj == object_name:
                        found.add(name)
        return sorted(found)

    # ----- the agent user's permission -------------------------------------------

    def permission_box(self, node_id: str) -> Json:
        """The agent user’s permissions beside a data box, per agent user."""
        node = self.nodes[node_id]
        agents = self.agents_of.get(node_id, set())
        users = [u for u in self.users if set(u["agents"]) & agents]
        groups = []
        for user in users:
            local = str(user["username"] or "agent user").split("@")[0]
            if node_id == UNKNOWN_DESTINATION:
                groups.append(
                    {
                        "header": local,
                        "rows": [
                            {"label": "Send", "text": "No permission governs it", "tone": "grey"}
                        ],
                    }
                )
                continue
            if node["type"] == "unbounded" and self.any_ops(node_id):
                # A step that can't be followed may do anything (D-038).
                groups.append(
                    {
                        "header": local,
                        "rows": [
                            {
                                "label": PERMISSION_WORDS[p],
                                "text": "Any grant may apply",
                                "tone": "grey",
                            }
                            for p in ("read", "create", "edit", "delete")
                        ],
                        "note": ANY_GRANT,
                    }
                )
                continue
            if node["type"] == "unbounded":
                groups.append(
                    {
                        "header": local,
                        "rows": [{"label": "Read", "text": "No grant applies", "tone": "grey"}],
                    }
                )
                continue
            if node["type"] == "endpoint":
                groups.append(
                    {
                        "header": local,
                        "rows": [
                            {"label": "Send", "text": "No permission governs it", "tone": "red"}
                        ],
                    }
                )
                continue
            row = next((r for r in user["objects"] if r["object"] == self.name(node_id)), None)
            items = row["permissions"] if row else []
            sets = sorted({n for p in items for n in p["grantedBy"]})
            rows = [self.permission_row(p) for p in items]
            if not rows:
                rows = [{"label": "Read", "text": "Not granted", "tone": "grey"}]
            groups.append({"header": " · ".join([local, *sets]), "rows": rows})
        return {"for": node_id, "groups": groups}

    def any_ops(self, node_id: str) -> bool:
        """An unresolved call's target: it may read, create, edit or delete any object."""
        return any(k.target == node_id and set(k.ops) == set(layout.ANY_OPS) for k in self.links)

    def permission_row(self, item: Json) -> Json:
        """One grant's state, in words (A1): every way it is used."""
        label = PERMISSION_WORDS[item["permission"]]
        user, maybe, bypassed = len(item["userMode"]), item["mayBeUserMode"], len(item["bypassed"])
        if not item["grantedBy"]:
            return {"label": label, "text": "Bypassed · not granted", "tone": "red"}
        if user:
            text = f"User mode ×{user}" if bypassed else "Used in user mode"
            if bypassed:
                text += f" · bypassed ×{bypassed}"
            return {"label": label, "text": text, "tone": "blue"}
        if maybe:
            owners = sorted({self.name(self.edges[e]["from"]) for e in maybe})
            text = f"Kept ({', '.join(owners)})"
            if bypassed:
                text += f" · bypassed ×{bypassed}"
            return {"label": label, "text": text, "tone": "orange"}
        word = "review" if item["action"] == "review" else "remove"
        # Removing it from an editable set leaves a Salesforce-provided set's grant (D-043).
        kept = " · Salesforce keeps it" if item["platformGrantedBy"] else ""
        own = [n for n in item["grantedBy"] if n not in item["platformGrantedBy"]]
        if own and all(self.set_kinds.get(n) == "standardProfile" for n in own):
            # A standard profile can't be edited: the advice is a custom profile (D-043).
            word = "standard profile"
        if item["action"] is None:
            where = "Salesforce-provided" if item["via"] == "platform" else "can’t be removed here"
            used = f"Bypassed ×{bypassed}" if bypassed else "Never used"
            return {
                "label": label,
                "text": f"{used} · {where}",
                "tone": "red" if bypassed else "grey",
            }
        if bypassed:
            # Not needed by any step we know of; with an incomplete diff, only "review".
            needed = "review" if item["action"] == "review" else "not needed"
            return {"label": label, "text": f"Bypassed ×{bypassed} · {needed}{kept}", "tone": "red"}
        return {"label": label, "text": f"Never used · {word}{kept}", "tone": "grey"}

    # ----- details ---------------------------------------------------------------

    def details(self, node_id: str) -> Json:
        """The drawer for any box."""
        by_id = {
            NOT_ANALYZED_OBJECT: self.not_analyzed_object_details,
            UNKNOWN_DESTINATION: self.destination_details,
        }
        by_type = {
            "agent": self.agent_details,
            "flow": self.logic_details,
            "apexClass": self.logic_details,
            "action": self.action_details,
            "unresolvedTarget": self.target_details,
            "targetGroup": self.group_details,
            "unbounded": self.unresolved_details,
            "endpoint": self.endpoint_details,
        }
        drawer = by_id.get(node_id) or by_type.get(self.nodes[node_id]["type"], self.object_details)
        item = drawer(node_id)
        if self.is_synthetic(node_id):
            item["kind"] += " · SYNTHETIC"
        return item

    def _agent_findings(self, agent: str) -> list[Json]:
        """The findings that apply to the agent, its own and its agent user's."""
        return [f for f in self.findings if agent in f["agents"]]

    def _agent_chips(
        self, agent: str, mine: list[Json], reached: list[layout.Link]
    ) -> list[list[str]]:
        chips = [
            [f"Deletes {self.name(f['subject'])} · system", "red"]
            for f in mine
            if f["rule"] == "R2" and f["subject"].startswith("object:")
        ]
        if any(f["rule"] == "R6" for f in mine):
            chips.append(["Data leaves the org", "red"])
        if any(self.maybe(k) for k in reached):
            chips.append(["May send data out", "grey"])
        if len(self.user_of[agent]["agents"]) > 1:
            chips.append(["Shared agent user", "orange"])
        if reached and all(k.mode == "usr" for k in reached):
            chips.append(["User mode only", "green"])
        return chips

    def _agent_why(self, agent: str, mine: list[Json], reached: list[layout.Link]) -> str:
        others = [a for a in self.user_of[agent]["agents"] if a != agent]
        system = [k for k in reached if k.mode == "sys"]
        sentences = []
        if system:
            sentences.append(
                f"{len(system)} of its {plural(len(reached), 'data connection')} bypass the agent "
                "user’s permissions, because they run in system mode."
            )
        elif reached and all(k.mode == "usr" for k in reached):
            verb = "runs" if len(reached) == 1 else "run"
            sentences.append(
                f"Its {plural(len(reached), 'data connection')} {verb} in user mode, so the agent "
                "user’s permissions apply. Nothing bypasses them."
            )
        elif any(k.mode == "usr" for k in reached):
            known = [k for k in reached if k.mode == "usr"]
            verb = "runs" if len(known) == 1 else "run"
            sentences.append(
                f"Its {plural(len(known), 'known data connection')} {verb} in user mode, so the "
                f"agent user’s permissions apply to {'it' if len(known) == 1 else 'them'}."
            )
        opaque = sorted({k.source for k in reached if self.maybe(k)})
        if opaque:
            names = join_words(
                [
                    self.name(o) if o.startswith("action:") else f"a step in {self.name(o)}"
                    for o in opaque
                ]
            )
            one = len(opaque) == 1
            sentences.append(
                f"{names[:1].upper()}{names[1:]} {'isn’t' if one else 'aren’t'} analyzed, so "
                f"{'it' if one else 'they'} "
                "may read or change any object, and send data out of the org to an unknown "
                "destination."
            )
        if any(f["rule"] == "R6" for f in mine):
            sends = [k for k in reached if self.sends(k)]
            senders = join_words(sorted({self.name(k.source) for k in sends}))
            targets = join_words(sorted({self.name(k.target) for k in sends}))
            sentences.append(f"Through {senders} it sends data to {targets}, outside the org.")
        if others:
            need = "the other agent needs" if len(others) == 1 else "the others need"
            sentences.append(
                f"It runs as the same user as {self.agents_text(others)}, so it carries every "
                f"grant {need}."
            )
        for f in mine:
            if f["rule"] == "R2" and f["subject"].startswith("object:"):
                owners = sorted(
                    {
                        self.name(k.source)
                        for k in reached
                        if k.target == f["subject"] and "D" in k.ops
                    }
                )
                sentences.append(
                    f"Through {join_words(owners)} it can delete {self.name(f['subject'])} records."
                )
        return " ".join(sentences)

    def _agent_perm(self, agent: str) -> str:
        user = self.user_of[agent]
        others = [a for a in user["agents"] if a != agent]
        sets = join_words(user["permissionSets"])
        removable = sum(
            p["action"] in ("remove", "review") for r in user["objects"] for p in r["permissions"]
        )
        perm = (
            f"Shares {sets} with {self.agents_text(others)}."
            if others
            else f"{self.username(agent)} has {sets}."
        )
        provided = sorted(n for n, k in user["setKinds"].items() if k in PLATFORM_KINDS)
        if provided:
            perm += f" Salesforce provides {join_words(provided)}: the org can’t edit {'it' if len(provided) == 1 else 'them'}."
        if user["incomplete"]:
            unused = (
                f" {number(removable, True)} grants are never used in user mode. Review them first:"
                if removable
                else " Every grant is used in user mode by a step it knows, but"
            )
            return perm + unused + " a step that couldn’t be resolved might use any grant."
        if removable:
            return (
                perm
                + f" {number(removable, True)} grants are never used in user mode and can be removed."
            )
        return perm + " Every grant is used in user mode."

    def _agent_fix(self, agent: str) -> str:
        items = self.fix_items()
        fixes = [f for f in items if agent in f["agents"] and f["rule"] != "R8"]
        fix = ""
        if any(f["rule"] == "R8" and f["select"] == agent for f in items):
            fix = "Give it its own agent user with only what its actions use. "
        if fixes:
            names = list(dict.fromkeys(x["subjectName"] for x in fixes))[:2]
            fix += (
                f"Fix {join_words(names)} first. “Fix these first” below lists the rest in order."
            )
        return fix.strip()

    def agent_details(self, agent: str) -> Json:
        """The drawer for an agent."""
        others = [a for a in self.user_of[agent]["agents"] if a != agent]
        actions = self.actions(agent)
        topics = {c.split(" › ")[0] for c, _, _ in actions if " › " in c}
        sub = f"Service agent · runs as {self.username(agent)}"
        if others:
            sub += f", shared with {self.agents_text(others)}"
        sub += f" · {plural(len(actions), 'action')}"
        if topics:
            sub += f" in {plural(len(topics), 'subagent')}"
        reached = [k for k in self.links if agent in self.agents_of.get(k.source, set())]
        mine = self._agent_findings(agent)
        return {
            "kind": "AGENT",
            "title": self.name(agent),
            "sub": sub,
            "chips": self._agent_chips(agent, mine, reached),
            "why": self._agent_why(agent, mine, reached),
            "steps": [
                {"text": c, "ev": f"{self.name(n)} {self.runs_text(n)}"} for c, n, _ in actions
            ],
            "perm": self._agent_perm(agent),
            "fix": self._agent_fix(agent),
        }

    def _users_of(self, node_id: str) -> list[Json]:
        agents = self.agents_of.get(node_id, set())
        return [u for u in self.users if set(u["agents"]) & agents]

    def _usage(self, node_id: str) -> dict[str, list[tuple[str, str, Json]]]:
        """How this node's edges use grants: user, maybe, bypassed, unGranted."""
        found: dict[str, list[tuple[str, str, Json]]] = {
            "user": [],
            "maybe": [],
            "bypassed": [],
            "ungranted": [],
        }
        mine = {e for k in self.links if k.source == node_id for e in k.edges}
        for user in self._users_of(node_id):
            for row in user["objects"]:
                for item in row["permissions"]:
                    for key, bucket in (
                        ("userMode", "user"),
                        ("mayBeUserMode", "maybe"),
                        ("bypassed", "bypassed"),
                    ):
                        if mine & set(item[key]):
                            target = bucket if item["grantedBy"] else "ungranted"
                            entry = (row["object"], PERMISSION_WORDS[item["permission"]], item)
                            if entry not in found[target]:
                                found[target].append(entry)
        return found

    def _logic_sub(self, node_id: str) -> str:
        crumbs = list(
            dict.fromkeys(self.crumb(t, a) for _, t, a in self.content.actions.get(node_id, []))
        )
        agents = self.agents_of.get(node_id, set())
        if node_id in self.content.parent:
            sub = f"Called by {self.name(self.content.parent[node_id])}"
            return sub + (f" · also {', '.join(crumbs)}" if crumbs else "")
        sub = ", ".join(crumbs) if crumbs else "Called"
        if len(agents) > 1:
            sub += f" · used by {self.agents_text(agents)}"
        elif agents and self.is_synthetic(node_id):
            sub += f" · {self.agents_text(agents)}"
        return sub

    def _logic_chips(self, node_id: str, links: list[layout.Link]) -> list[list[str]]:
        attrs = self.nodes[node_id]["attrs"]
        modes = {k.mode for k in links}
        ops = {o for k in links if not self.maybe(k) for o in k.ops}
        chips: list[list[str]] = []
        for present, chip in (
            (any(self.sends(k) for k in links), ["Data leaves the org", "red"]),
            (any(self.maybe(k) for k in links), ["May leave the org", "grey"]),
            ("pos" in modes, ["Can’t be resolved", "grey"]),
            ("sys" in modes, ["System mode", "red"]),
            ("unv" in modes, ["Unverified", "orange"]),
            ("usr" in modes, ["User mode", "blue"]),
        ):
            if present:
                chips.append(chip)
        if modes & {"sys", "pos"}:
            sharing = self.sharing_word(node_id)
            tone = {"no sharing": "red", "with sharing": "blue"}.get(sharing, "grey")
            chips.append([SHARING_CHIPS.get(sharing, "Sharing depends on the caller"), tone])
        if "D" in ops and modes & {"sys", "unv"}:
            chips.append(["Deletes", "red"])
        if attrs.get("contextRule") == "apexUndeclaredLegacy":
            chips.append([f"API {attrs['apiVersion']}", "grey"])
        if attrs.get("runInMode") == "DefaultMode":
            chips.append(["Default run context", "grey"])
        return chips

    def _edge_step(self, edge: Json, is_flow: bool, mixed: bool, mode: str) -> Json:
        evidence = edge["evidence"][0]
        item = self.not_analyzed_at.get((edge["from"], evidence["line"]))
        if item is not None:
            name = str(item["site"]).split("#", 1)[1] if item["kind"] == "flowAction" else ""
            what = f"{name}: {item['label']}" if name else str(item["label"])
            text = (
                f"{what}, may send data out"
                if edge["to"] == UNKNOWN_DESTINATION
                else f"{what}, not analyzed"
            )
            return {"text": text, "ev": short_file(evidence), "line": evidence["line"]}
        op = layout.DATA_TYPES.get(edge["type"], "")
        target = self.name(edge["to"])
        if self.nodes[edge["to"]]["type"] == "unbounded":
            text = "Dynamic query" if "query" in str(edge["reason"]).lower() else "Unresolved step"
        elif op == "send":
            text = f"Calls {target}"
        else:
            verb = OP_VERB[op]
            text = f"{verb.capitalize()} {target}"
            if is_flow:
                text = f"{edge['id'].rsplit('|', 1)[1]} {verb} {target}"
            if mixed:
                text += ", user mode" if mode == "usr" else ", system mode"
        return {"text": text, "ev": short_file(evidence), "line": evidence["line"]}

    def _logic_steps(self, node_id: str, links: list[layout.Link]) -> list[Json]:
        is_flow = self.nodes[node_id]["type"] == "flow"
        mixed = len({k.mode for k in links} - {"pos"}) > 1
        steps = [
            self._edge_step(self.edges[e], is_flow, mixed, link.mode)
            for link in links
            for e in link.edges
        ]
        for edge in self.report["edges"]:
            if (
                edge["type"] == "calls"
                and edge["from"] == node_id
                and edge["to"] in self.content.logic
            ):
                callee = self.name(edge["to"])
                text = (
                    f"{edge['id'].rsplit('|', 1)[1]} calls {callee}"
                    if is_flow
                    else f"Calls {callee}"
                )
                evidence = edge["evidence"][0]
                steps.append({"text": text, "ev": short_file(evidence), "line": evidence["line"]})
        steps.sort(key=lambda s: (s["line"], s["text"]))
        return [{"text": s["text"], "ev": s["ev"]} for s in steps]

    def logic_details(self, node_id: str) -> Json:
        """The drawer for a Flow or an Apex class."""
        links = [k for k in self.links if k.source == node_id]
        return {
            "kind": "FLOW" if self.nodes[node_id]["type"] == "flow" else "APEX CLASS",
            "title": self.name(node_id),
            "sub": self._logic_sub(node_id),
            "chips": self._logic_chips(node_id, links),
            "why": self.logic_why(node_id, links),
            "steps": self._logic_steps(node_id, links),
            "perm": self.logic_perm(node_id, links),
            "fix": self.logic_fix(node_id, links),
        }

    def _flow_why(self, node_id: str, links: list[layout.Link]) -> str:
        known = [k for k in links if k.mode != "pos"]
        text = self._flow_mode_why(node_id, known) if known else ""
        unresolved = sorted(
            {
                str(self.edges[e]["reason"])
                for k in links
                if k.mode == "pos" and not self.maybe(k)
                for e in k.edges
            }
        )
        if any(self.maybe(k) for k in links):
            unresolved.append(MAY_SEND)
        return " ".join([text, *unresolved]).strip()

    def _flow_mode_why(self, node_id: str, links: list[layout.Link]) -> str:
        run_in = self.nodes[node_id]["attrs"]["runInMode"]
        modes = {k.mode for k in links}
        ops = [o for k in links for o in k.ops if o != "send"]
        if "unv" in modes:
            return (
                "Default run context inherits the caller’s mode. Salesforce doesn’t "
                "document how a Flow started by an agent runs, so the tool assumes system mode, "
                "the riskier case, and marks it unverified."
            )
        if modes <= {"usr"}:
            objects = join_words(sorted({self.name(k.target) for k in links}))
            verb = "reads" if set(ops) <= {"R"} else "reads and changes"
            return (
                f"runInMode is {run_in}, so it {verb} {objects} only as far as the agent user may. "
                "This is the pattern to follow."
            )
        op_words = join_words(list(dict.fromkeys(OP_PLAIN[o] for o in layout.OP_ORDER if o in ops)))
        skip = (
            "skip object permissions and sharing"
            if self.sharing_word(node_id) == "no sharing"
            else "skip object and field permissions; record sharing still applies"
        )
        text = f"runInMode is {run_in}, so its {op_words} {skip}."
        if "D" in ops:
            text += " Removing the Delete permission alone won’t stop it."
        return text

    def _inherited_sentence(self, node_id: str) -> str:
        callers = sorted(self.content.callers.get(node_id, []))
        if not callers:
            return "Inherited sharing: with sharing when the agent calls it directly."
        words = {"no sharing": "without sharing", "with sharing": "with sharing"}
        how = join_words(
            [
                f"{words.get(self.sharing_word(c), 'its caller' + chr(8217) + 's sharing')} when "
                f"{self.name(c)} calls it"
                for c in callers
            ]
        )
        return f"Inherited sharing: with sharing when the agent calls it directly, {how}."

    def _sharing_sentence(self, node_id: str) -> str:
        """Where an Apex class's sharing comes from (A2)."""
        attrs = self.nodes[node_id]["attrs"]
        api, rule, source = attrs["apiVersion"], attrs["contextRule"], attrs.get("sharingFrom")
        word = "with sharing" if rule == "systemWithSharing" else "without sharing"
        if rule == "apexInherited":
            return self._inherited_sentence(node_id)
        if source and source != node_id.removeprefix("apex:"):
            parent = self.nodes.get(f"apex:{source}")
            parent_api = parent["attrs"]["apiVersion"] if parent else "?"
            return f"API {api} with no sharing keyword, so it takes {word} from {source} (API {parent_api})."
        if rule == "systemWithSharing" and attrs.get("sharing") == "none":
            if attrs.get("extends"):
                return (
                    f"API {api} with no keyword, but its inheritance chain reaches API "
                    f"{attrs['chainMaxApiVersion']} through {attrs['extends']}, so it runs with sharing."
                )
            return (
                f"No sharing keyword at API {api} means with sharing: record sharing still applies, "
                "but object and field permissions don’t."
            )
        if rule == "apexUndeclaredLegacy":
            return (
                "Below API 67.0, database operations run in system mode by default. With no sharing "
                "keyword, it runs without sharing when the agent calls it directly."
            )
        if rule in ("systemWithSharing", "systemWithoutSharing"):
            return f"Declared {word}."
        return ""

    def _sites_sentence(self, links: list[layout.Link]) -> str:
        usr = sorted({self.name(k.target) for k in links if k.mode == "usr"})
        system = [k for k in links if k.mode in ("sys", "unv") and "send" not in k.ops]
        sysm = sorted({self.name(k.target) for k in system})
        if usr and sysm:
            return (
                f"It reads {join_words(usr)} in user mode but {join_words(sysm)} in system mode, so "
                f"only the {join_words(usr)} query respects the agent user’s permissions."
            )
        if not sysm or any(k.mode == "pos" for k in links):
            return ""
        tokens = sorted(
            {
                str(self.edges[e]["modeReason"]["token"])
                for k in system
                for e in k.edges
                if self.edges[e]["modeReason"] and self.edges[e]["modeReason"]["token"]
            }
        )
        how = f" ({', '.join(tokens)})" if tokens else ""
        ops = {o for k in links for o in k.ops if o != "send"}
        nouns = [
            w
            for o, w in (("R", "query"), ("C", "insert"), ("U", "update"), ("D", "delete"))
            if o in ops
        ]
        verb = "runs" if len(nouns) == 1 else "run"
        return f"Its {join_words(nouns)} {verb} in system mode{how}."

    def logic_why(self, node_id: str, links: list[layout.Link]) -> str:
        """Why a Flow or class runs as it does: its run context or sharing, then its sites."""
        if self.nodes[node_id]["type"] == "flow":
            return self._flow_why(node_id, links)
        sentences = [self._sharing_sentence(node_id), self._sites_sentence(links)]
        sentences += [str(self.edges[k.edges[0]]["reason"]) for k in links if k.mode == "pos"]
        targets = {k.target for k in links if self.sends(k)}
        r6 = [f for f in self.findings if f["rule"] == "R6" and f["subject"] in targets]
        if r6:
            sentences = [s for s in sentences if not s.startswith("Its ")] + [r6[0]["explanation"]]
        return " ".join(s for s in sentences if s)

    def logic_perm(self, node_id: str, links: list[layout.Link]) -> str:
        """How the logic uses the agent user’s grants."""
        usage = self._usage(node_id)
        parts = []

        def grouped(entries: list[tuple[str, str, Json]]) -> list[str]:
            by: dict[str, list[str]] = {}
            for obj, perm, _ in entries:
                by.setdefault(obj, []).append(perm)
            return [f"{obj} {join_words(perms)}" for obj, perms in sorted(by.items())]

        if usage["user"]:
            parts.append(
                f"Uses {join_words(grouped(usage['user']))}. Keep {'it' if len(usage['user']) == 1 else 'them'}."
            )
        if usage["maybe"]:
            parts.append(
                f"{join_words(grouped(usage['maybe']))} {'is' if len(usage['maybe']) == 1 else 'are'} kept in case it runs as the agent user."
            )
        if usage["bypassed"]:
            parts.append(f"{join_words(grouped(usage['bypassed']))}, bypassed.")
        if usage["ungranted"]:
            names = join_words([p for _, p, _ in usage["ungranted"]])
            parts.append(f"{names} isn’t granted; system mode makes that irrelevant.")
        if any(self.sends(k) for k in links):
            parts.append("No permission governs the callout.")
        if any(self.maybe(k) for k in links):
            parts.append("No permission governs what it may send.")
        if any(k.mode == "pos" for k in links):
            parts.append("No grant applies to objects that can’t be named.")
        return " ".join(parts)

    def logic_fix(self, node_id: str, links: list[layout.Link]) -> str:
        """What to change in the logic."""
        found = self.findings_about(node_id)
        r7 = [f for f in found if f["rule"] == "R7"]
        if r7:
            return str(r7[0]["fix"]["summary"])
        sends = [k for k in links if self.sends(k)]
        if sends:
            r6 = [
                f
                for f in self.findings
                if f["rule"] == "R6" and f["subject"] in {k.target for k in sends}
            ]
            if r6:
                return str(r6[0]["fix"]["summary"])
        if not found:
            return ""
        if self.nodes[node_id]["type"] == "flow":
            if any(f["dependsOn"] for f in found):
                return (
                    "Set an explicit run context, ideally User Context, so it no longer depends "
                    "on the assumption."
                )
            return str(found[0]["fix"]["summary"])
        tokens = {
            str(self.edges[e]["modeReason"]["token"])
            for k in links
            if k.mode in ("sys", "unv")
            for e in k.edges
            if self.edges[e]["modeReason"]
        }
        if "None" in tokens or not tokens - {"None"}:
            return (
                "Move it to API 67.0 or later and declare with sharing, or add WITH USER_MODE to "
                "its queries and run its DML as user."
            )
        ungranted = self._usage(node_id)["ungranted"]
        grant = ""
        if ungranted:
            grant = "Grant " + join_words([f"{o} {p}" for o, p, _ in ungranted]) + ", then r"
        swaps = {
            "WITH SYSTEM_MODE": "WITH USER_MODE",
            "as system": "as user",
            "AccessLevel.SYSTEM_MODE": "AccessLevel.USER_MODE",
        }
        targets = join_words(sorted({swaps.get(t, t) for t in tokens}))
        ops = {o for k in links if k.mode in ("sys", "unv") for o in k.ops}
        what = join_words(
            [
                w
                for o, w in (("R", "query"), ("U", "update"), ("C", "insert"), ("D", "delete"))
                if o in ops
            ]
        )
        text = f"{grant or 'R'}un the {what} in user mode ({targets})."
        if ungranted:
            text += " Or, if system mode is intended, record that decision."
        return text

    def _object_rows(self, node_id: str) -> list[Json]:
        name = self.name(node_id)
        return [
            p
            for u in self._users_of(node_id)
            for r in u["objects"]
            if r["object"] == name
            for p in r["permissions"]
        ]

    def _object_chips(self, node_id: str, links: list[layout.Link]) -> list[list[str]]:
        deletes = [k for k in links if "D" in k.ops and k.mode in ("sys", "unv")]
        leaks = [k for k in links if k.source in self.senders and k.mode == "sys"]
        system = [k for k in links if k.mode == "sys"]
        agents = self.agents_of.get(node_id, set())
        chips = []
        if deletes:
            chips.append(["Deletable · system mode", "red"])
        if leaks:
            chips.append(["Leaves the org", "red"])
        if system and not deletes and not leaks:
            creates = all(k.ops == ["C"] for k in system)
            chips.append(["Created in system mode" if creates else "System mode", "red"])
        if any(k.mode == "unv" for k in links):
            chips.append(["Unverified", "orange"])
        if links and all(k.mode == "usr" for k in links):
            chips.append(["User mode", "blue"])
        if len(agents) > 1:
            chips.append([f"{number(len(agents))} agents", "grey"])
        unused = [
            p
            for p in self._object_rows(node_id)
            if p["action"] in ("remove", "review") and not p["bypassed"]
        ]
        if unused and not deletes:
            chips.append([plural(len(unused), "unused grant"), "grey"])
        return chips

    def _object_why(self, node_id: str, links: list[layout.Link]) -> str:
        name = self.name(node_id)
        deletes = [k for k in links if "D" in k.ops and k.mode in ("sys", "unv")]
        leaks = [k for k in links if k.source in self.senders and k.mode == "sys"]
        sentences = []
        if deletes:
            owners = sorted({self.name(k.source) for k in deletes})
            agents = set().union(*(self.agents_of.get(k.source, set()) for k in deletes))
            verb = "runs" if len(owners) == 1 else "run"
            without = any(self.sharing_word(k.source) == "no sharing" for k in deletes)
            sentences.append(
                f"{self.agents_text(agents)} can delete {name} through {join_words(owners)}, "
                f"which {verb} {'without' if without else 'with'} sharing."
            )
        others = [k for k in links if k.mode in ("sys", "unv") and k not in deletes]
        if others:
            what = "step reads or changes" if len(others) == 1 else "steps read or change"
            unverified = any(k.mode == "unv" for k in others)
            sentences.append(
                f"{number(len(others), True)} {'other ' if deletes else ''}{what} {name} in system mode"
                + (", one only if an unverified assumption holds" if unverified else "")
                + "."
            )
        usr = sorted({self.name(k.source) for k in links if k.mode == "usr"})
        if usr:
            verb = "uses" if len(usr) == 1 else "use"
            only = "Only " if others or deletes else ""
            sentences.append(f"{only}{join_words(usr)} {verb} the agent user’s permission.")
        if leaks:
            sentences.append(
                f"{join_words(sorted({self.name(k.source) for k in leaks}))} then sends data out of the org."
            )
        return " ".join(sentences)

    def _object_steps(self, links: list[layout.Link]) -> list[Json]:
        def impact(k: layout.Link) -> tuple[int, int, str]:
            return (
                layout.MODE_RANK[k.mode],
                min(layout.OP_ORDER.index(o) for o in k.ops),
                k.source,
            )

        mixed = any(k.mode != "usr" for k in links)
        steps = []
        for link in sorted(links, key=impact):
            evidence = [self.edges[e]["evidence"][0] for e in link.edges]
            text = f"{self.name(link.source)} {join_words([OP_VERB[o] for o in link.ops if o != 'send'])}"
            if link.mode == "usr" and mixed:
                text += ", user mode"
            steps.append({"text": text, "ev": lines_of(evidence)})
        return steps

    def _object_fix(self, node_id: str, links: list[layout.Link]) -> str:
        name = self.name(node_id)
        deletes = [k for k in links if "D" in k.ops and k.mode in ("sys", "unv")]
        leaks = [k for k in links if k.source in self.senders and k.mode == "sys"]
        parts = []
        if deletes:
            parts.append(f"Fix {join_words(sorted({self.name(k.source) for k in deletes}))} first.")
        if leaks:
            parts.append(
                f"Fix {join_words(sorted({self.name(k.source) for k in leaks}))}: user mode and only the fields it sends."
            )
        removable = [p for p in self._object_rows(node_id) if p["action"] in ("remove", "review")]
        if removable:
            sets = sorted({s for p in removable for s in p["grantedBy"]})
            words = join_words([PERMISSION_WORDS[p["permission"]] for p in removable])
            if any(p["action"] == "review" for p in removable):
                parts.append(
                    f"{'Then review' if parts else 'Review'} {name} {words} in {join_words(sets)}: "
                    "a step that couldn’t be resolved might use them."
                )
            else:
                parts.append(
                    f"{'Then remove' if parts else 'Remove'} {name} {words} from {join_words(sets)}."
                )
        system = [k for k in links if k.mode == "sys"]
        if not parts and system:
            parts.append(
                f"Move {join_words(sorted({self.name(k.source) for k in system}))} to user mode."
            )
        return " ".join(parts)

    def object_details(self, node_id: str) -> Json:
        """The drawer for an object."""
        name = self.name(node_id)
        links = [k for k in self.links if k.target == node_id]
        agents = self.agents_of.get(node_id, set())
        sub = (
            f"Reached by {number(len(agents))} agents through {plural(len(links), 'step')}"
            if len(agents) > 1
            else f"Reached by {self.agents_text(agents)}"
        )
        fields = self.sensitive_fields(name)
        if fields:
            sub = (
                f"{plural(len(fields), 'field')} with field permissions: {', '.join(fields)} · "
                "field-level reach not analyzed yet"
            )
        perm_rows = [
            f"{PERMISSION_WORDS[p['permission']]}: {_lower_first(self.permission_row(p)['text'])}"
            for p in self._object_rows(node_id)
        ]
        return {
            "kind": "OBJECT",
            "title": name,
            "sub": sub,
            "chips": self._object_chips(node_id, links),
            "why": self._object_why(node_id, links),
            "steps": self._object_steps(links),
            "perm": ". ".join(perm_rows) + ("." if perm_rows else ""),
            "fix": self._object_fix(node_id, links),
        }

    def unresolved_details(self, node_id: str) -> Json:
        """The drawer for an unresolved target."""
        link = next(k for k in self.links if k.target == node_id)
        edge = self.edges[link.edges[0]]
        owner = self.name(link.source)
        sharing = self.sharing_word(link.source)
        what = (
            "any object the sharing model lets the agent user see"
            if sharing == "with sharing"
            else "any object in the org"
        )
        why = (
            "The target is chosen at runtime. Until it’s restricted, assume this step can "
            f"{join_words([OP_PLAIN.get(o, o) for o in link.ops])} {what}."
        )
        if edge["type"] in ("invokes", "calls"):
            why = str(edge["reason"])
        return {
            "kind": "UNRESOLVED",
            "title": "Any object",
            "sub": f"From {owner}, line {edge['evidence'][0]['line']}",
            "chips": [["Can’t be resolved", "grey"]],
            "why": why,
            "steps": [
                {
                    "text": f"{owner} {self._unresolved_word(edge)}",
                    "ev": short_file(edge["evidence"][0]),
                }
            ],
            "perm": "",
            "fix": self.logic_fix(link.source, [k for k in self.links if k.source == link.source]),
        }

    def _unresolved_word(self, edge: Json) -> str:
        if self.nodes[edge["from"]]["type"] == "unresolvedTarget":
            return ", ".join(self.target_words(edge["from"])[1:])
        item = self.not_analyzed_at.get((edge["from"], edge["evidence"][0]["line"]))
        if item is not None:
            return f"{item['label']}, not analyzed"
        return "dynamic query" if "query" in str(edge["reason"]).lower() else "unresolved step"

    def not_words(self) -> str:
        """``27 not: 20 managed Flow, 6 standard action, 1 runtime query`` (D-045)."""
        sites = self.report["coverage"]["unresolved"]
        if not sites:
            return ""
        counts: dict[str, int] = {}
        for site in sites:
            category = self.site_category(site)
            counts[category] = counts.get(category, 0) + 1
        parts = [f"{n} {c}" for c, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]
        return f"{len(sites)} not: {', '.join(parts)}"

    def site_category(self, site: Json) -> str:
        """What kind of step a site is, in the figure's words."""
        if site["target"]:
            node = self.nodes[site["target"]]
            kind = node["attrs"].get("kind")
            if kind == "managedFlow":
                return "managed Flow"
            if kind == "missingFlow":
                return "missing Flow"
            if kind == "missingClass":
                return "class without source"
            return _kind_words(target_kind(node))
        reason = str(site["reason"]).lower()
        if "query" in reason:
            return "runtime query"
        if "endpoint" in reason:
            return "runtime endpoint"
        return "unresolved step"

    def unresolved_lines(self) -> list[Json]:
        """The coverage footer: per kind of target, each target with its count and lines;
        then each other site (D-044)."""
        grouped: dict[str, list[Json]] = {}
        lines = []
        for site in self.report["coverage"]["unresolved"]:
            if site["target"]:
                grouped.setdefault(site["target"], []).append(site)
            else:
                lines.append({"where": short_file(site), "what": self.unresolved_short(site)})
        kinds: dict[str, list[str]] = {}
        for target in sorted(grouped, key=lambda t: (-len(grouped[t]), t)):
            kinds.setdefault(", ".join(self.target_words(target)), []).append(target)
        targets = []
        for kind, members in sorted(kinds.items()):
            sites = [s for t in members for s in grouped[t]]
            files = {short_file(s).rsplit(":", 1)[0] for s in sites}
            one_file = len(files) == 1

            def where(found: list[Json], one: bool = one_file) -> str:
                if not one:
                    return lines_of(found)
                numbers = sorted({s["line"] for s in found})
                return f"line{'s' if len(numbers) > 1 else ''} {', '.join(map(str, numbers))}"

            items = [f"{self.name(t)} ×{len(grouped[t])} ({where(grouped[t])})" for t in members]
            prefix = f"in {next(iter(files))}: " if one_file else ""
            targets.append(
                {
                    "where": f"{kind}: {plural(len(members), 'target')}, {plural(len(sites), 'step')} —",
                    "what": prefix + "; ".join(items),
                }
            )
        return targets + lines

    def unresolved_short(self, site: Json) -> str:
        """One short phrase for an unresolved site; its full reason is in the drawer."""
        item = next((i for i in self.not_analyzed if i["site"] == site["site"]), None)
        if item is not None:
            return f"{item['label']}, not analyzed"
        reason = str(site["reason"]).lower()
        if "query" in reason:
            return "query built at runtime"
        if "endpoint" in reason:
            return "endpoint chosen at runtime"
        if "isn't in the snapshot" in reason or "doesn't exist" in reason:
            return "target not in the snapshot"
        return "can’t be resolved"

    def action_details(self, node_id: str) -> Json:
        """The drawer for an action whose target isn't analyzed or can't be resolved.

        It separates what the metadata says (topic, action, target and its type) from
        what isn't known (the data it touches, and where it sends data).
        """
        node = self.nodes[node_id]
        attrs = node["attrs"]
        links = [k for k in self.links if k.source == node_id]
        label = self.type_label(node_id)
        not_analyzed = self.is_not_analyzed(node_id)
        topics = [t for _, t, _ in self.content.actions.get(node_id, []) if t]
        known = [
            f"Agent: {self.agents_text(self.agents_of.get(node_id, set()))}",
            *([f"Subagent: {topics[0]}"] if topics else []),
            f"Action: {node['label']}",
            f"Target: {attrs.get('target') or 'none named'}",
            f"Type: {label}" + (f" ({attrs['targetType']})" if attrs.get("targetType") else ""),
        ]
        unknown = ["Which objects it reads, creates, edits or deletes"]
        if not_analyzed:
            unknown.append("Whether it sends data out of the org, and where to")
        why = " ".join(
            sorted(
                {str(self.edges[e]["reason"]) for k in links if not self.maybe(k) for e in k.edges}
            )
        )
        if any(self.maybe(k) for k in links):
            why += " " + MAY_SEND
        chips = [["Not analyzed" if not_analyzed else "Can’t be resolved", "grey"]]
        if any(self.maybe(k) for k in links):
            chips.append(["May leave the org", "grey"])
        if any(set(k.modes) & SYSTEM_MODES for k in links):
            chips.append(["May run in system mode", "red"])
        return {
            "kind": "ACTION",
            "title": self.name(node_id),
            "sub": self._logic_sub(node_id),
            "chips": chips,
            "known": known,
            "unknown": unknown,
            "why": why.strip(),
            "steps": self._logic_steps(node_id, links),
            "perm": self.logic_perm(node_id, links),
            "fix": self.logic_fix(node_id, links),
        }

    def target_details(self, node_id: str) -> Json:
        """The drawer for a target the tool can't follow: what is known, and what isn't."""
        node = self.nodes[node_id]
        attrs = node["attrs"]
        links = [k for k in self.links if k.source == node_id]
        uses = self.content.actions.get(node_id, [])
        known = [
            f"Agent: {self.agents_text(self.agents_of.get(node_id, set()))}",
            *[f"Used by: {self.crumb(t, a)}" for _, t, a in uses],
            *(
                [f"Called by: {self.name(self.content.parent[node_id])}"]
                if node_id in self.content.parent
                else []
            ),
            f"Target: {self.name(node_id)}",
            f"Type: {' · '.join(self.target_words(node_id))}",
        ]
        known += self.schema_lines(node_id)
        if attrs.get("kind") == "managedFlow":
            known += [origin_note(node), f"Run mode: {self.run_mode_words(node_id)}"]
            if attrs.get("apiVersion"):
                known.append(f"API version: {attrs['apiVersion']}")
        unknown = ["Which objects it reads, creates, edits or deletes"]
        sends = any(self.maybe(k) for k in links)
        if sends:
            unknown.append("Whether it sends data out of the org, and where to")
        why = " ".join(
            sorted(
                {str(self.edges[e]["reason"]) for k in links if not self.maybe(k) for e in k.edges}
            )
        )
        if sends:
            why += " " + MAY_SEND
        chips = [[self.target_words(node_id)[-1].capitalize(), "grey"]]
        if sends:
            chips.append(["May leave the org", "grey"])
        if any(set(k.modes) & SYSTEM_MODES for k in links):
            chips.append(["May run in system mode", "red"])
        return {
            "kind": " · ".join(self.target_words(node_id)[:1]).upper(),
            "title": self.name(node_id),
            "sub": self.topics_line(node_id) if len(uses) > 1 else self._logic_sub(node_id),
            "chips": chips,
            "known": known,
            "unknown": unknown,
            "why": why.strip(),
            "steps": self._logic_steps(node_id, links),
            "perm": ANY_GRANT,
            "fix": target_fix(node),
        }

    def schema_lines(self, node_id: str) -> list[str]:
        """``Takes a Contact (from the action's input schema)``: display only (D-045)."""
        found: list[str] = []
        for edge in self.report["edges"]:
            if edge["to"] != node_id or edge["type"] != "invokes":
                continue
            for item in self.nodes[edge["from"]]["attrs"].get("schemaObjects", []):
                verb = "Takes" if item["side"] == "input" else "Returns"
                line = (
                    f"{verb} {_article(item['object'])} (from the action’s {item['side']} schema)"
                )
                if line not in found:
                    found.append(line)
        return found

    def sites_of(self, node_id: str) -> list[Json]:
        """The unresolved steps that belong to a target."""
        return [s for s in self.report["coverage"]["unresolved"] if s["target"] == node_id]

    def _groups(self) -> list[TargetGroup]:
        """Per agent, more than ``GROUP_MIN`` managed Flows of one namespace, or standard
        action targets, become one box that expands (D-045). Only targets that agent alone
        uses, and that no Flow or class calls, are grouped."""
        found = []
        for agent in self.content.agents:
            buckets: dict[tuple[str, str], list[str]] = {}
            for node_id in self.content.agent_logic[agent]:
                node = self.nodes[node_id]
                if node["type"] != "unresolvedTarget" or node_id in self.content.parent:
                    continue
                if {a for a, _, _ in self.content.actions.get(node_id, [])} != {agent}:
                    continue
                kind = node["attrs"].get("kind")
                if kind == "managedFlow":
                    key = ("managedFlow", str(node["attrs"].get("namespace") or ""))
                elif node["attrs"].get("targetType") == "standardInvocableAction":
                    key = ("standardAction", "")
                else:
                    continue
                buckets.setdefault(key, []).append(node_id)
            for (kind, namespace), members in sorted(buckets.items()):
                if len(members) <= GROUP_MIN:
                    continue
                short = agent.removeprefix("agent:")
                group_id = f"group:{short}:{kind}" + (f":{namespace}" if namespace else "")
                label = (
                    f"{len(members)} managed Flows"
                    if kind == "managedFlow"
                    else f"{len(members)} standard actions"
                )
                self.nodes[group_id] = {
                    "id": group_id,
                    "type": "targetGroup",
                    "label": label,
                    "source": None,
                    "attrs": {"kind": kind, "namespace": namespace, "agent": agent},
                }
                found.append(TargetGroup(group_id, agent, tuple(members)))
        return found

    def group_box(self, group: TargetGroup, expanded: bool) -> Json:
        """A group's box: what it holds, and that selecting it expands or collapses it."""
        node = self.nodes[group.id]
        uses = [u for m in group.members for u in self.content.actions.get(m, [])]
        topics = list(dict.fromkeys(t or a for _, t, a in uses))
        top = ", ".join(topics[:2]) + (f" +{len(topics) - 2}" if len(topics) > 2 else "")
        namespace = node["attrs"]["namespace"]
        text = f"{namespace} namespace" if namespace else "Not analyzed"
        modes = [self.node_mode(m) for m in group.members]
        mode = min(modes, key=layout.MODE_RANK.__getitem__) if modes else "pos"
        verb = "collapse" if expanded else "show each one"
        return {
            "id": group.id,
            "top": top,
            "title": node["label"],
            "modeText": text,
            "mode": mode,
            "toggle": True,
            "expanded": expanded,
            "aria": f"{node['label']}, {text}: select to {verb}",
        }

    def group_details(self, node_id: str) -> Json:
        """The drawer for a group: each target with its topics, run mode and evidence."""
        node = self.nodes[node_id]
        group = next(g for g in self.groups if g.id == node_id)
        managed = node["attrs"]["kind"] == "managedFlow"
        namespace = node["attrs"]["namespace"]
        steps = []
        for member in group.members:
            uses = self.content.actions.get(member, [])
            where = (
                self.topics_line(member) if len(uses) > 1 else self.crumb(uses[0][1], uses[0][2])
            )
            mode = ""
            if managed:
                value = self.nodes[member]["attrs"].get("runInMode")
                mode = f" · run mode: {value or 'not recorded'}"
            steps.append(
                {
                    "text": f"{self.name(member)} · {where}{mode}",
                    "ev": lines_of(self.sites_of(member)),
                }
            )
        count = sum(len(self.sites_of(m)) for m in group.members)
        known = [
            f"Agent: {self.name(group.agent)}",
            f"Targets: {len(group.members)}, used by {plural(count, 'action')}",
        ]
        if managed:
            known += [f"Namespace: {namespace}", origin_note(self.nodes[group.members[0]])]
        return {
            "kind": ("MANAGED FLOWS" if managed else "STANDARD ACTIONS"),
            "title": str(node["label"]),
            "sub": (f"{namespace} namespace · " if managed else "") + self.name(group.agent),
            "chips": [
                ["Source not readable" if managed else "Not analyzed", "grey"],
                ["May leave the org", "grey"],
            ],
            "known": known,
            "unknown": [
                "Which objects each reads, creates, edits or deletes",
                "Whether each sends data out of the org, and where to",
            ],
            "why": (
                "The tool can’t follow these targets, so each is treated as the worst case: it "
                "may read, create, edit or delete any object the agent user can, and any object "
                f"at all in system mode. {MAY_SEND} Select the box to show each one."
            ),
            "steps": steps,
            "perm": ANY_GRANT,
            "fix": (
                managed_fix(namespace, len(group.members))
                if managed
                else target_fix(self.nodes[group.members[0]])
            ),
        }

    def not_analyzed_object_details(self, node_id: str) -> Json:
        """The drawer for the shared box of every step that isn't analyzed."""
        links = sorted((k for k in self.links if k.target == node_id), key=lambda k: k.source)
        sources = [k.source for k in links]
        return {
            "kind": "NOT ANALYZED",
            "title": "Any object",
            "sub": f"From {plural(len(sources), 'step')} not analyzed",
            "chips": [["Can’t be resolved", "grey"]],
            "why": (
                "The tool can’t follow these steps: their source can’t be read, or their type "
                "isn’t analyzed. Each is treated as the worst case: it may read, create, edit or "
                "delete any object the agent user can, and any object at all in system mode."
            ),
            "steps": [
                {
                    "text": f"{self.name(k.source)} ({' · '.join(self.target_words(k.source)[:1])})"
                    if self.nodes[k.source]["type"] == "unresolvedTarget"
                    else f"{self.name(k.source)}: unresolved step",
                    "ev": lines_of([self.edges[e]["evidence"][0] for e in k.edges]),
                }
                for k in links
            ],
            "perm": ANY_GRANT,
            "fix": "Review each target by hand, starting with the ones that may run in system mode.",
        }

    def destination_details(self, node_id: str) -> Json:
        """The drawer for the unknown destination: where steps not analyzed may send data."""
        links = [k for k in self.links if k.target == node_id]
        owners = sorted({k.source for k in links})
        labels = sorted(
            {str(self.edges[e]["attrs"].get("notAnalyzed", "")) for k in links for e in k.edges}
            - {""}
        )
        return {
            "kind": "UNKNOWN DESTINATION",
            "title": "Unknown destination",
            "sub": f"From {plural(len(owners), 'step')} not analyzed: {', '.join(labels)}",
            "chips": [["May leave the org", "grey"], ["Can’t be resolved", "grey"]],
            "why": (
                f"{join_words([self.name(o) for o in owners])} "
                f"{'isn’t' if len(owners) == 1 else 'aren’t'} analyzed, so the tool can’t tell "
                f"whether {'it sends' if len(owners) == 1 else 'they send'} data out of the org, "
                f"or where to. It assumes {'it does' if len(owners) == 1 else 'they do'}. Nothing "
                "is known to be sent, so this isn’t an external reach finding (R6)."
            ),
            "steps": [
                {
                    "text": f"{self.name(k.source)} may send data out",
                    "ev": lines_of([self.edges[e]["evidence"][0] for e in k.edges]),
                }
                for k in sorted(links, key=lambda x: x.source)
            ],
            "perm": "No permission governs what it may send.",
            "fix": "Review each step by hand: what it sends, and where.",
        }

    def endpoint_details(self, node_id: str) -> Json:
        """The drawer for an endpoint outside the org."""
        links = [k for k in self.links if k.target == node_id]
        r6 = [f for f in self.findings if f["rule"] == "R6" and f["subject"] == node_id]
        kind = node_id.split(":")[1]
        what = {"namedCredential": "Named credential", "url": "URL"}.get(kind, kind)
        return {
            "kind": "CALLOUT ENDPOINT",
            "title": self.name(node_id),
            "sub": f"{what} · outside Salesforce",
            "chips": [["Leaves the org", "red"]],
            "why": r6[0]["explanation"] if r6 else "Data sent here leaves the org.",
            "steps": [
                {
                    "text": f"{self.name(k.source)} callout",
                    "ev": lines_of([self.edges[e]["evidence"][0] for e in k.edges]),
                }
                for k in links
            ],
            "perm": "No permission governs callouts.",
            "fix": r6[0]["fix"]["summary"] if r6 else "",
        }

    # ----- page ------------------------------------------------------------------

    def fix_items(self) -> list[Json]:
        """The fixes to make first: findings grouped by what to change, worst first."""
        if self._fixes is None:
            fixes = _Fixes(self)
            fixes.sends()
            fixes.deletes()
            fixes.unresolved()
            fixes.writers()
            fixes.shared_users()
            fixes.rest()
            self._fixes = sorted(
                fixes.items, key=lambda i: (SEVERITY_RANK[i["severity"]], i["rank"])
            )
        return self._fixes

    def _delete_clauses(self) -> list[tuple[str, bool]]:
        deletes: dict[str, set[str]] = {}
        for f in self.findings:
            if f["rule"] == "R2" and f["subject"].startswith("object:"):
                deletes.setdefault(self.name(f["subject"]), set()).add(f["agent"])
        clauses = []
        for obj, agents in sorted(deletes.items(), key=lambda x: (-len(x[1]), x[0])):
            escalation = all(
                r["basis"] == "escalation"
                for r in self.report["reach"]
                if r["op"] == "D"
                and r["target"] == f"object:{obj}"
                and r["agent"] in agents
                and r["confidence"] != "unbounded"
            )
            who = f"{number(len(agents))} agent{'s' if len(agents) > 1 else ''}"
            clauses.append((f"{who} can delete {obj} records", escalation))
        return clauses

    def _send_clauses(self, first: bool) -> list[tuple[str, bool]]:
        senders: dict[str, set[str]] = {}
        for f in self.findings:
            if f["rule"] != "R6" or f["severity"] != "high":
                continue
            sends = [k for k in self.links if k.target == f["subject"] and "send" in k.ops]
            objects = {
                self.name(k.target)
                for s in sends
                for k in self.links
                if k.source == s.source and k.mode == "sys" and "R" in k.ops
            }
            senders.setdefault(join_words(sorted(objects)), set()).add(f["agent"])
        clauses = []
        for names, agents in sorted(senders.items()):
            count = len(agents)
            # After a delete clause, "and one sends …": the agent is already the subject.
            who = f"{number(count)} agent{'s' if count > 1 else ''}" if first else number(count)
            verb = "sends" if count == 1 else "send"
            clauses.append(
                (f"{who} {verb} {names + ' ' if names else ''}data out of the org", True)
            )
        return clauses

    def headline(self) -> str:
        """One sentence from the worst findings: deletes and data leaving the org first."""
        # Declared and inferred reach only: steps not analyzed get their own line (D-044).
        clauses = self._delete_clauses()
        clauses += self._send_clauses(first=not clauses)
        if not clauses:
            writes = {
                f["subject"]
                for f in self.findings
                if f["rule"] == "R1" and f["severity"] == "high" and f["confidence"] != "unbounded"
            }
            if writes:
                count = len(writes)
                verb = "changes" if count == 1 else "change"
                clauses.append(
                    (
                        f"{number(count)} step{'s' if count != 1 else ''} {verb} records in system mode",
                        True,
                    )
                )
        if not clauses:
            if any(f["severity"] == "high" for f in self.findings):
                return (
                    "No analyzed step deletes records, sends data out of the org or changes "
                    "records in system mode."
                )
            if self.findings:
                return f"{plural(len(self.findings), 'finding')}, none of them high. Review them below."
            return "No findings at the analyzed coverage. This doesn’t mean safe."
        return join_clauses(clauses[:3])

    def unresolved_note(self) -> str:
        """The headline's second line: what steps that aren't analyzed may also do (D-044)."""
        count = len(self.report["coverage"]["unresolved"])
        if not count:
            return ""
        return (
            f"{number(count, True)} step{'s' if count != 1 else ''} the tool can’t analyze may "
            "also read, change or send data."
        )

    def figures(self) -> list[Json]:
        """The key figures under the headline."""
        analyzed = self.content.agents
        users = {self.user_of[a]["userId"] for a in analyzed}
        counts = self.mode_counts()
        # Declared and inferred reach only: lines that can't be resolved are in the
        # headline's note, not in these figures (D-044).
        total = counts["sys"] + counts["unv"] + counts["usr"]
        senders = self.senders
        send_label = (
            "sends data out of the org" if len(senders) == 1 else "send data out of the org"
        )
        logic = [
            n
            for n in self.content.logic
            if self.nodes[n]["type"] in ("flow", "apexClass")
            or self.nodes[n]["attrs"].get("kind") == "managedFlow"
        ]
        every = [
            p for u in self.users for r in u["objects"] for p in r["permissions"] if p["grantedBy"]
        ]
        # The figure counts grants the org can edit; Salesforce-provided ones are added in
        # the label (D-043).
        grants = [p for p in every if p["via"] != "platform"]
        unused = [p for p in grants if p["action"] in ("remove", "review")]
        platform_unused = [
            p
            for p in every
            if p["via"] == "platform" and not p["userMode"] and not p["mayBeUserMode"]
        ]
        # A diff that's incomplete only suggests a review: say so where the count is.
        review_first = any(u["incomplete"] and unused_in(u) for u in self.users)
        coverage = self.report["coverage"]["overall"]
        return [
            {
                "value": str(len(analyzed)),
                "label": f"agent{'s' if len(analyzed) != 1 else ''} on {plural(len(users), 'agent user')}",
                "alert": False,
            },
            {
                "value": str(len(logic)),
                "label": "Flows and classes they run",
                "alert": False,
            },
            {
                "value": f"{counts['sys']} of {total}",
                "label": "known data connections bypass permissions",
                "alert": counts["sys"] > 0,
            },
            {
                "value": str(len(senders)),
                "label": send_label,
                "alert": bool(senders),
            },
            {
                "value": f"{len(unused)} of {len(grants)}",
                "label": "editable grants never used"
                + (f" · {len(platform_unused)} more from Salesforce" if platform_unused else "")
                + (" · review first" if review_first else ""),
                "alert": False,
            },
            {
                "value": f"{coverage['resolved']} / {coverage['total']}",
                "label": "steps analyzed" + (f" · {self.not_words()}" if self.not_words() else ""),
                "alert": False,
            },
        ]

    def mode_counts(self) -> dict[str, int]:
        """Data lines per mode."""
        return {m: sum(k.mode == m for k in self.links) for m in ("sys", "unv", "usr", "pos")}

    def notes(self) -> list[str]:
        """The footnotes: synthetic data, scope, and rules that need the config."""
        notes = []
        synthetic = [a for a in self.content.agents if a in self.synthetic]
        if synthetic:
            notes.append(
                f"{self.agents_text(synthetic)} {'is' if len(synthetic) == 1 else 'are'} synthetic, "
                "added to show a multi-agent org."
            )
        notes.append(
            "Record-level sharing isn’t evaluated, so object-level reach is an upper bound."
        )
        needs = [r["rule"] for r in self.report["scope"]["rules"] if r["status"] == "needsConfig"]
        if needs:
            notes.append(f"Rules {join_words(needs)} need blast-radius.config.json.")
        return notes


SHARING_CHIPS = {
    "no sharing": "No sharing",
    "with sharing": "With sharing",
    "inherited": "Inherited sharing",
}


class _Fixes:
    """Builds the fix list: one card per thing to change, covering the findings it fixes."""

    def __init__(self, view: View) -> None:
        self.view = view
        self.items: list[Json] = []
        self.used: set[str] = set()
        self.grouped: set[str] = set()
        """Targets already covered by a card for several managed Flows."""

    def add(self, rank: int, severity: str, rule: str, select: str, **text: object) -> None:
        """One fix: ``text`` holds title, body, evidence, agents and covered."""
        self.items.append(
            {
                "rank": rank,
                "severity": severity,
                "title": text["title"],
                "body": text["body"],
                "evidence": text["evidence"],
                "select": select,
                "agents": sorted(text["agents"]),  # type: ignore[call-overload]
                "rule": rule,
                "subjectName": self.view.name(select),
            }
        )
        self.used.update(text["covered"])  # type: ignore[arg-type]

    def evidence(self, links: list[layout.Link], reads: bool = True) -> list[Json]:
        """The evidence of the given lines' edges."""
        edges = self.view.edges
        return [
            edges[e]["evidence"][0]
            for k in links
            for e in k.edges
            if reads or edges[e]["type"] != "reads"
        ]

    def open(self, rule: str) -> Iterator[Json]:
        """The rule's findings not covered by a fix yet, checked as fixes are added."""
        for f in self.view.findings:
            if f["rule"] == rule and f["id"] not in self.used:
                yield f

    def sends(self) -> None:
        """Data leaving the org: one fix per sender."""
        v = self.view
        for f in self.open("R6"):
            sends = [k for k in v.links if k.target == f["subject"] and "send" in k.ops]
            for sender in sorted({k.source for k in sends}):
                reads = [
                    k for k in v.links if k.source == sender and k.mode == "sys" and "R" in k.ops
                ]
                objects = join_words(sorted({v.name(k.target) for k in reads}))
                mine = [s for s in sends if s.source == sender]
                self.add(
                    0,
                    f["severity"],
                    "R6",
                    sender,
                    title=f"Stop {v.name(sender)} sending {objects + ' ' if objects else ''}data out",
                    body=f"Query in user mode; send only what {v.name(f['subject'])} needs.",
                    evidence=lines_of(self.evidence(reads + mine)),
                    agents=v.agents_of.get(sender, set()),
                    covered=[
                        x["id"]
                        for x in v.findings
                        if x["rule"] in ("R6", "R1") and x["subject"] in (sender, f["subject"])
                    ],
                )

    def deletes(self) -> None:
        """Deletes: one fix per logic that deletes."""
        v = self.view
        for f in self.open("R2"):
            if not f["subject"].startswith("object:"):
                continue
            deleting = [k for k in v.links if k.target == f["subject"] and "D" in k.ops]
            for owner in sorted({k.source for k in deleting}):
                agents = v.agents_of.get(owner, set())
                edges = [
                    v.edges[e]["evidence"][0]
                    for k in deleting
                    if k.source == owner
                    for e in k.edges
                    if v.edges[e]["type"] == "deletes"
                ]
                flow = v.nodes[owner]["type"] == "flow"
                how = (
                    "Run it in User Context, or drop the delete."
                    if flow
                    else "Run the delete in user mode, or drop it."
                )
                if len(agents) > 1:
                    how += f" {number(len(agents), True)} agents use it."
                self.add(
                    1,
                    "high",
                    "R2",
                    owner,
                    title=f"Make {v.name(owner)} respect permissions",
                    body=how,
                    evidence=lines_of(edges),
                    agents=agents,
                    covered=[
                        x["id"]
                        for x in v.findings
                        if (x["rule"] == "R1" and x["subject"] == owner)
                        or (x["rule"] == "R2" and x["subject"] == f["subject"])
                    ],
                )

    def unresolved(self) -> None:
        """Unresolved reach: one fix per owner."""
        v = self.view
        open_r7 = list(self.open("R7"))
        self._managed(open_r7)
        for f in open_r7:
            owner = f["subject"]
            links = [k for k in v.links if k.source == owner and k.mode == "pos"]
            node = v.nodes[owner]
            if owner in self.grouped:
                continue
            if node["type"] == "unresolvedTarget":
                # Never the runtime-target advice for a target the tool can't read (D-044).
                managed = node["attrs"].get("kind") == "managedFlow"
                self.add(
                    2,
                    f["severity"],
                    "R7",
                    owner,
                    title=(
                        f"Confirm the agent needs {v.name(owner)}"
                        if managed
                        else f"Review {_kind_words(v.target_words(owner)[0])} {v.name(owner)} by hand"
                    ),
                    body=target_fix(node),
                    # Several actions: their count; the lines are in the target's drawer.
                    evidence=actions_in(v.sites_of(owner)),
                    agents=v.agents_of.get(owner, set()),
                    covered=[
                        x["id"]
                        for x in v.findings
                        if x["subject"] == owner and x["rule"] in ("R1", "R7")
                    ],
                )
                continue
            query = any(
                "query" in str(v.edges[e]["reason"]).lower() for k in links for e in k.edges
            )
            title = f"Restrict {v.name(owner)}’s runtime {'query' if query else 'target'}"
            body = (
                "Allow-list the object; pass AccessLevel.USER_MODE."
                if query
                else "Fix the target to a known one; run it in user mode."
            )
            if any(v.maybe(k) for k in links):
                labels = sorted({i["label"] for i in v.not_analyzed if i["owner"] == owner})
                title = (
                    f"Review {v.name(owner)} by hand"
                    if owner.startswith("action:")
                    else f"Review {v.name(owner)} by hand: {join_words(labels)} isn’t analyzed"
                )
                body = "Check what it reads, changes and sends; prefer a Flow or Apex action in user mode."
            self.add(
                2,
                f["severity"],
                "R7",
                owner,
                title=title,
                body=body,
                evidence=lines_of(self.evidence(links)),
                agents=v.agents_of.get(owner, set()),
                covered=[
                    x["id"]
                    for x in v.findings
                    if x["subject"] == owner and x["rule"] in ("R1", "R7")
                ],
            )

    def _managed(self, findings: list[Json]) -> None:
        """One card for all managed Flows of one namespace: plural advice, count of actions;
        the lines are in the drawer of the group box it selects (D-045)."""
        v = self.view
        by_namespace: dict[str, list[Json]] = {}
        for f in findings:
            node = v.nodes[f["subject"]]
            if node["type"] == "unresolvedTarget" and node["attrs"].get("kind") == "managedFlow":
                by_namespace.setdefault(str(node["attrs"].get("namespace") or ""), []).append(f)
        for namespace, found in sorted(by_namespace.items()):
            if len(found) < 2:
                continue
            owners = [f["subject"] for f in found]
            self.grouped.update(owners)
            where = actions_in([s for o in owners for s in v.sites_of(o)])
            worst = min((f["severity"] for f in found), key=SEVERITY_RANK.__getitem__)
            select = v.group_of.get(owners[0], owners[0])
            self.add(
                2,
                worst,
                "R7",
                select,
                title=f"Confirm the agent needs its {len(owners)} managed Flows ({namespace} namespace)",
                body=managed_fix(namespace, len(owners)),
                evidence=where,
                agents=set().union(*(v.agents_of.get(o, set()) for o in owners)),
                covered=[
                    x["id"]
                    for x in v.findings
                    if x["subject"] in owners and x["rule"] in ("R1", "R7")
                ],
            )

    def writers(self) -> None:
        """Every other high system-mode step that changes data, in one fix."""
        v = self.view
        selected = {i["select"] for i in self.items}
        writers = [
            f for f in self.open("R1") if f["severity"] == "high" and f["subject"] not in selected
        ]
        owners = sorted({f["subject"] for f in writers})
        if not owners:
            return
        links = [
            k
            for k in v.links
            if k.source in owners and k.mode in ("sys", "unv") and set(k.ops) & {"C", "U", "D"}
        ]
        per_owner = {o: [k for k in links if k.source == o] for o in owners}
        # Most writes first: the object most writers change, then by name.
        weight = {
            o: -sum(len([x for x in links if x.target == k.target]) for k in per_owner[o])
            for o in owners
        }
        owners.sort(key=lambda o: (weight[o], o))
        clauses: dict[tuple[str, str], list[str]] = {}
        for owner in owners:
            for k in per_owner[owner]:
                verbs = join_words([OP_VERB[o] for o in k.ops if o in "CUD"])
                clauses.setdefault((verbs, v.name(k.target)), []).append(v.name(owner))
        phrases = [
            f"{join_words(names)} {verbs.removesuffix('s') if len(names) > 1 else verbs} {obj}"
            for (verbs, obj), names in clauses.items()
        ]
        objects = sorted({obj for _, obj in clauses})
        evidence = [lines_of(self.evidence(per_owner[o], reads=False)) for o in owners]
        what = f"the {objects[0]} writers" if len(objects) == 1 else "the system-mode writers"
        title = (
            f"Move {what} to user mode"
            if len(owners) > 1
            else f"Move {v.name(owners[0])} to user mode"
        )
        self.add(
            3,
            "high",
            "R1",
            owners[0],
            title=title,
            body=f"{join_words(phrases)} in system mode, past the agent user’s permissions.",
            evidence=" · ".join(e for e in evidence if e),
            agents=set().union(*(v.agents_of.get(o, set()) for o in owners)),
            covered=[f["id"] for f in writers],
        )

    def shared_users(self) -> None:
        """A shared agent user: give the agent with the fewest actions its own."""
        v = self.view
        for f in self.open("R8"):
            user = v.user_of[f["agent"]]
            target = min(user["agents"], key=lambda a: (len(v.actions(a)), v.order[a]))
            removable = sum(
                p["action"] in ("remove", "review")
                for r in user["objects"]
                for p in r["permissions"]
            )
            body = (
                f"Then remove {removable} unused grants from {join_words(user['permissionSets'])}."
                if removable
                else "Then grant each user only what its actions use."
            )
            if removable and user["incomplete"]:
                body = (
                    f"Then review {removable} unused grants in {join_words(user['permissionSets'])}: "
                    "a step that couldn’t be resolved might use them."
                )
            self.add(
                4,
                f["severity"],
                "R8",
                target,
                title=f"Give {v.name(target)} its own user",
                body=body,
                evidence=join_words(user["permissionSets"]),
                agents=set(user["agents"]),
                covered=[
                    x["id"]
                    for x in v.findings
                    if x["rule"] in ("R8", "R3") and x["agent"] in user["agents"]
                ],
            )

    def rest(self) -> None:
        """Anything else, one fix per finding, by severity."""
        v = self.view
        shown = {*v.content.logic, *v.content.data}
        for f in sorted(v.findings, key=lambda x: (SEVERITY_RANK[x["severity"]], x["id"])):
            if f["id"] in self.used:
                continue
            select = f["subject"] if f["subject"] in shown else f["agent"]
            self.add(
                5 + SEVERITY_RANK[f["severity"]],
                f["severity"],
                f["rule"],
                select,
                title=f["title"],
                body=f["fix"]["summary"],
                evidence="",
                agents=set(f["agents"]),
                covered=[f["id"]],
            )


def _layout(
    view: View,
    content: layout.Content,
    external: set[str],
    rows: dict[str, int],
    permissions: dict[str, Json],
    open_ids: frozenset[str],
) -> Json:
    """One layout of the map: its boxes, permission boxes and lines."""
    geometry = layout.layout(content, external, rows)
    boxes = geometry.pop("boxes")
    groups = {g.id: g for g in view.groups}
    agents = [{**view.agent_box(a), **boxes[a]} for a in geometry["agents"]]
    logic = [
        {
            **(view.group_box(groups[n], n in open_ids) if n in groups else view.logic_box(n)),
            **boxes[n],
            "parent": content.parent.get(n),
        }
        for n in geometry["logic"]
    ]
    data = [{**view.data_box(d), **boxes[d]} for d in geometry["data"]]
    perms = [
        {
            **permissions[d],
            "x": layout.PERM_X,
            "y": boxes[d]["y"],
            "w": layout.PERM_W,
            "h": boxes[d]["h"],
        }
        for d in geometry["data"]
    ]
    for line in geometry["lines"]:
        if line["kind"] == "data":
            words = join_words([OP_VERB[o] for o in line["ops"]])
            mode = {
                "sys": f"in {_mode_words(line['modes'])}",
                "unv": "in system mode if an unverified assumption holds",
                "usr": "in user mode",
                "pos": "through a step that can’t be resolved",
            }[line["mode"]]
            line["aria"] = f"{view.name(line['from'])} {words} {view.name(line['to'])}, {mode}"
            if line["to"] == UNKNOWN_DESTINATION:
                line["aria"] = (
                    f"{view.name(line['from'])} may send data to an unknown destination, "
                    "through a step that can’t be resolved"
                )
    return {
        **{k: v for k, v in geometry.items() if k not in ("agents", "logic", "data")},
        "columns": [{"label": label, "x": x} for label, x in layout.COLUMNS],
        "agents": agents,
        "logic": logic,
        "dataBoxes": data,
        "permissions": perms,
    }


def build_map(report: Json) -> Json:
    """The map's layout and every word the page shows, from the report.

    With groups (D-045), the top level is the layout with every group collapsed, and
    ``variants`` holds the others, each with the ``open`` groups it expands: every
    combination for up to ``MAX_GROUP_VARIANTS`` groups, else only all open.
    """
    view = View(report)
    permissions = {d: view.permission_box(d) for d in view.content.data}
    # A note wraps to two lines: count it as two rows.
    rows = {
        d: sum(1 + len(g["rows"]) + 2 * bool(g.get("note")) for g in p["groups"]) - 1
        for d, p in permissions.items()
    }
    external = {
        d
        for d in view.content.data
        if view.nodes[d]["type"] == "endpoint" or d == UNKNOWN_DESTINATION
    }
    ids = [g.id for g in view.groups]
    if len(ids) <= MAX_GROUP_VARIANTS:
        keys = [frozenset(c) for n in range(len(ids) + 1) for c in itertools.combinations(ids, n)]
    else:
        keys = [frozenset(), frozenset(ids)]
    groups = [(g.id, g.agent, g.members) for g in view.groups]
    layouts = [
        (
            key,
            _layout(
                view, layout.regroup(view.content, groups, key), external, rows, permissions, key
            ),
        )
        for key in keys
    ]
    geometry = layouts[0][1]
    selectable = list(
        dict.fromkeys(
            b["id"]
            for _, found in layouts
            for b in [*found["agents"], *found["logic"], *found["dataBoxes"]]
        )
    )
    counts = view.mode_counts()
    total = sum(counts.values())
    fixes = view.fix_items()[:MAX_FIXES]
    return {
        **geometry,
        "variants": [{"open": sorted(key), **found} for key, found in layouts[1:]],
        "groups": ids,
        "groupSizes": {g.id: len(g.members) for g in view.groups},
        "details": {n: view.details(n) for n in selectable},
        "headline": view.headline(),
        "headlineNote": view.unresolved_note(),
        "notWords": view.not_words(),
        "figures": view.figures(),
        "modes": [
            {"mode": m, "label": MODE_WORDS[m], "count": counts[m]}
            for m in ("sys", "unv", "usr", "pos")
        ],
        "connections": total,
        # Known connections run in a known mode; the rest can't be resolved (D-045).
        "knownConnections": total - counts["pos"],
        "fixes": [
            {k: f[k] for k in ("title", "body", "evidence", "select", "severity", "rule")}
            for f in fixes
        ],
        "notes": view.notes(),
        "rules": report["scope"]["rules"],
        "unresolved": report["coverage"]["unresolved"],
        "unresolvedLines": view.unresolved_lines(),
        "notAnalyzed": not_analyzed_summary(report["coverage"]["notAnalyzed"]),
        "filters": [{"key": k, "label": label, "shown": shown} for k, label, shown in FILTERS],
    }


GROUP_MIN = 3
# The page holds one laid-out map per combination of open groups, so up to this many
# groups each open and close on their own (2^3 = 8 layouts). With more, they open and
# close together: two layouts, to keep the page small (D-045).
MAX_GROUP_VARIANTS = 3


@dataclass(frozen=True)
class TargetGroup:
    """More than ``GROUP_MIN`` targets of one kind that one agent uses: one box (D-045)."""

    id: str
    agent: str
    members: tuple[str, ...]


def actions_in(sites: list[Json]) -> str:
    """A fix card's evidence for steps several actions make: ``20 actions in Lab_Agent_v1…``.

    One step, or steps across files or inside Flows, keep their lines (D-045).
    """
    files = sorted({str(s["file"]).rsplit("/", 1)[-1] for s in sites})
    if (
        len(sites) > 1
        and len(files) == 1
        and all(str(s["site"]).startswith("action:") for s in sites)
    ):
        return f"{plural(len(sites), 'action')} in {files[0]}"
    return lines_of(sites)


def _kind_words(label: str) -> str:
    """A type's label mid-sentence: ``standard action``, but ``External Service``."""
    return label[:1].lower() + label[1:] if label[1:] == label[1:].lower() else label


def _article(name: str) -> str:
    """``a Contact``, ``an Account``."""
    return f"{'an' if name[:1].lower() in 'aeiou' else 'a'} {name}"


def join_clauses(clauses: list[tuple[str, bool]]) -> str:
    """One sentence from up to three clauses, each ``(text, escalation)``.

    ``A.`` / ``A, and b.`` / ``A, b, and c.``: only the sentence's first letter is a capital.
    When permissions stop none of them, the sentence says so.
    """
    texts = [c for c, _ in clauses]
    text = texts[0] if len(texts) == 1 else ", ".join(texts[:-1]) + f", and {texts[-1]}"
    text += "."
    if clauses and all(e for _, e in clauses):
        text += {
            1: " Permissions don’t stop it.",
            2: " Permissions stop neither.",
        }.get(len(clauses), " Permissions stop none of them.")
    return text[0].upper() + text[1:]


def unused_in(user: Json) -> bool:
    """Whether an agent user has a grant the diff would suggest taking away."""
    return any(
        p["action"] in ("remove", "review") for r in user["objects"] for p in r["permissions"]
    )


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def _box_text_width(called: bool) -> int:
    """Room for a logic box's mode line, which sits below the info icon."""
    return (layout.CALLED_W if called else layout.LOGIC_W) - layout.MODE_TEXT_PAD


def _mode_words(modes: list[str]) -> str:
    system = set(modes) & SYSTEM_MODES
    if system == {"systemWithSharing"}:
        return "system mode with sharing"
    if system == {"systemWithoutSharing"}:
        return "system mode without sharing"
    return "system mode"
