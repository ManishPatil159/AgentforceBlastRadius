"""The org map: every agent, the logic it runs, the data it touches, and the agent
user's permission, laid out at report time (D-010, round 3 C4).

Columns, left to right: agents; logic (a called class or Flow sits indented under
its first caller); data (objects, unresolved targets, then endpoints outside the
org at the bottom of their group); the agent user's permission beside each data
box. Rows are ordered by a layered barycenter heuristic with a few sweeps, keeping
the order with the fewest crossings; lines are routed orthogonally between ports on
box edges. Everything is deterministic: ties break on stable IDs.

The page only draws what this module computes.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from blast_radius.common import Json
from blast_radius.graph.model import LOGIC_TYPES, NOT_ANALYZED_OBJECT, SYSTEM_MODES

# Columns, left to right. Boxes are wide enough that their labels fit: the top two lines
# beside the info icon (BOX_TEXT_PAD), the mode line below it (MODE_TEXT_PAD).
AGENT_X, AGENT_W = 16, 200
TRUNK_MIN, TRUNK_MAX = 228, 260
LOGIC_X, LOGIC_W = 276, 264
CALLED_X, CALLED_W = LOGIC_X + 24, LOGIC_W - 24
DATA_X, DATA_W = 780, 188
PERM_X, PERM_W = DATA_X + DATA_W + 16, 276
WIDTH = PERM_X + PERM_W + 16
BOX_TEXT_PAD = 42
MODE_TEXT_PAD = 20
TOP = 48
BOX_H = 56
ROW_STEP = 66
LOGIC_PORT_GAP = 18
DATA_PORT_GAP = 17.2
BOX_GAP = 12
ICON = 18
ICON_STEP = 20
# Vertical channels stay left of the widest icon group (four operations).
CHANNEL_MIN, CHANNEL_MAX = LOGIC_X + LOGIC_W + 12, DATA_X - 4 - ICON_STEP * 4 - 12
CALL_X = LOGIC_X + 12
SWEEPS = 6
SCALES = (1.0, 2.0, 6.0)
# The adjacent-swap searches grow fast with the number of data lines (D-039). Up to
# TRIAL_SEARCH_MAX lines, each row-swap trial also searches the channel order; up to
# LOCAL_SEARCH_MAX, trials keep the first channel order and the search runs once at
# the end; above that, a map keeps its barycenter order.
TRIAL_SEARCH_MAX = 24
LOCAL_SEARCH_MAX = 80
LOCAL_PASSES = 8
COLUMNS = (
    ("AGENT", AGENT_X),
    ("LOGIC IT RUNS", LOGIC_X),
    ("DATA IT TOUCHES", DATA_X),
    ("AGENT USER'S PERMISSION", PERM_X),
)

DATA_TYPES = {"reads": "R", "creates": "C", "updates": "U", "deletes": "D", "sendsTo": "send"}
# A call or invocation that can't be resolved may do anything to any object.
ANY_OPS = ("D", "U", "C", "R")
# Icons at the data end, in the mockup's order: the worst first.
OP_ORDER = ("D", "U", "C", "R", "send")
MODE_RANK = {"sys": 0, "unv": 1, "pos": 2, "usr": 3}

_NARROW = set("iljtfr.,:;'!|()[] ")
_WIDE = set("mwMW@%")


def text_width(text: str, size: float, bold: bool = False) -> float:
    """A conservative width estimate for system UI fonts."""
    em = 0.0
    for char in text:
        if char in _NARROW:
            em += 0.32
        elif char in _WIDE:
            em += 0.86
        elif char.isupper():
            em += 0.68
        elif char.isdigit():
            em += 0.58
        else:
            em += 0.55
    return em * size * (1.08 if bold else 1.0) * 1.04


def isotonic(targets: list[float], gaps: list[float]) -> list[float]:
    """Positions closest to ``targets`` (least squares) that keep order and minimum gaps."""
    offsets = [0.0]
    for gap in gaps:
        offsets.append(offsets[-1] + gap)
    values = [t - o for t, o in zip(targets, offsets, strict=True)]
    blocks: list[list[float]] = []
    for value in values:
        blocks.append([value, 1.0])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            mean, count = blocks.pop()
            previous = blocks[-1]
            previous[0] = (previous[0] * previous[1] + mean * count) / (previous[1] + count)
            previous[1] += count
    fitted: list[float] = []
    for mean, count in blocks:
        fitted += [mean] * int(count)
    return [f + o for f, o in zip(fitted, offsets, strict=True)]


# ----- what the map shows ---------------------------------------------------------


@dataclass
class Link:
    """One line from a logic box to a data box: every operation between the two."""

    source: str
    target: str
    edges: list[str]
    ops: list[str]
    mode: str
    modes: list[str]


@dataclass
class Content:
    """Everything the map shows, before it is laid out."""

    agents: list[str]
    agent_logic: dict[str, list[str]]
    """Agent -> the logic its actions invoke, in action order."""
    actions: dict[str, list[tuple[str, str, str]]]
    """Logic -> (agent, topic label, action label) of each action that invokes it."""
    logic: list[str]
    parent: dict[str, str]
    callers: dict[str, list[str]]
    data: list[str]
    links: list[Link]
    component: dict[str, int] = field(default_factory=dict)


def _r1_unverified(report: Json) -> dict[str, bool]:
    """Logic -> True when every R1 finding about it rests on an unverified assumption."""
    found: dict[str, list[bool]] = {}
    for item in report["findings"]:
        if item["rule"] == "R1":
            found.setdefault(item["subject"], []).append(bool(item["dependsOn"]))
    return {k: all(v) for k, v in found.items()}


def link_mode(nodes: dict[str, Json], target: str, modes: set[str], unverified: bool) -> str:
    """sys: bypasses permissions; unv: only if an unverified assumption holds; usr: the
    permission applies; pos: can't be resolved."""
    if nodes[target]["type"] == "unbounded":
        return "pos"
    if SYSTEM_MODES & modes:
        return "unv" if unverified else "sys"
    return "usr"


def agent_order(report: Json) -> list[str]:
    """Analyzed agents, the worst first: most high findings, then most findings, then ID."""
    analyzed = [a["id"] for a in report["agents"] if a["analyzed"]]

    def key(agent: str) -> tuple[int, int, str]:
        mine = [f for f in report["findings"] if agent in f["agents"]]
        return (-sum(f["severity"] == "high" for f in mine), -len(mine), agent)

    return sorted(analyzed, key=key)


def map_nodes(report: Json) -> dict[str, Json]:
    """The report's nodes, and the map's one shared box for steps that aren't analyzed."""
    nodes = {n["id"]: n for n in report["nodes"]}
    nodes[NOT_ANALYZED_OBJECT] = {
        "id": NOT_ANALYZED_OBJECT,
        "type": "unbounded",
        "label": "Any object",
        "source": None,
        "attrs": {},
    }
    return nodes


def unresolved_call(nodes: dict[str, Json], edge: Json) -> bool:
    """An invocation or call into an unbounded node: it may do anything to any object."""
    return edge["type"] in ("invokes", "calls") and nodes[edge["to"]]["type"] == "unbounded"


def data_ops(nodes: dict[str, Json], edge: Json) -> tuple[str, ...]:
    """The operations a map line shows for an edge; none for a structural edge."""
    if edge["type"] in DATA_TYPES:
        return (DATA_TYPES[edge["type"]],)
    return ANY_OPS if unresolved_call(nodes, edge) else ()


@dataclass
class _Graph:
    """The report's logic graph, as the map needs it."""

    nodes: dict[str, Json]
    invokes: dict[str, list[str]]
    calls: dict[str, list[str]]
    touches: set[str]
    relevant: dict[str, bool] = field(default_factory=dict)

    @classmethod
    def of(cls, report: Json) -> _Graph:
        nodes = map_nodes(report)
        invokes: dict[str, list[str]] = {}
        calls: dict[str, list[str]] = {}
        for edge in report["edges"]:
            if edge["type"] == "invokes" and unresolved_call(nodes, edge):
                # An action whose target can't be followed is its own box on the map.
                invokes.setdefault(edge["from"], []).append(edge["from"])
            # A target the tool can't follow (managed Flow, standard action, …) is one box,
            # whichever actions use it (D-044).
            if nodes[edge["to"]]["type"] not in LOGIC_TYPES:
                continue
            if edge["type"] == "invokes":
                invokes.setdefault(edge["from"], []).append(edge["to"])
            elif edge["type"] == "calls" and edge["to"] not in calls.get(edge["from"], []):
                calls.setdefault(edge["from"], []).append(edge["to"])
        touches = {e["from"] for e in report["edges"] if data_ops(nodes, e)}
        return cls(nodes, invokes, calls, touches)

    def leads(self, node: str, seen: frozenset[str] = frozenset()) -> bool:
        """Whether the logic touches data, directly or through what it calls."""
        if node in self.relevant:
            return self.relevant[node]
        if node in seen:
            return False
        inner = seen | {node}
        result = node in self.touches or any(self.leads(c, inner) for c in self.calls.get(node, []))
        if not seen:
            self.relevant[node] = result
        return result


def _agent_actions(
    report: Json, graph: _Graph, agents: list[str]
) -> tuple[dict[str, list[str]], dict[str, list[tuple[str, str, str]]]]:
    """Each agent's logic in action order, and each logic's (agent, topic, action) labels."""
    agent_logic: dict[str, list[str]] = {}
    actions: dict[str, list[tuple[str, str, str]]] = {}
    has_action = [e for e in report["edges"] if e["type"] == "hasAction"]
    for agent in agents:
        prefix = f"action:{agent.removeprefix('agent:')}."
        mine = sorted(
            (e for e in has_action if e["to"].startswith(prefix)),
            key=lambda e: (e["evidence"][0]["line"] if e["evidence"] else 0, e["to"]),
        )
        order: list[str] = []
        for edge in mine:
            owner = graph.nodes[edge["from"]]
            topic = str(owner["label"]) if owner["type"] == "topic" else ""
            for target in graph.invokes.get(edge["to"], []):
                if not graph.leads(target):
                    continue
                if target not in order:
                    order.append(target)
                label = str(graph.nodes[edge["to"]]["label"])
                actions.setdefault(target, []).append((agent, topic, label))
        agent_logic[agent] = order
    return agent_logic, actions


def _place_logic(
    graph: _Graph, entries: list[str], callers: dict[str, list[str]]
) -> tuple[list[str], dict[str, str]]:
    """Logic rows: each top-level entry, then what it calls nested under it."""
    logic: list[str] = []
    parent: dict[str, str] = {}

    def place(node: str) -> None:
        if node in logic:
            return
        logic.append(node)
        for child in sorted(graph.calls.get(node, [])):
            if graph.leads(child) and child not in logic:
                parent[child] = node
                place(child)

    for node in entries:
        if not any(c in entries or c in logic for c in callers.get(node, [])):
            place(node)
    for node in entries:
        place(node)  # anything left, for example a call cycle
    return logic, parent


def _links(report: Json, graph: _Graph, shown: set[str]) -> list[Link]:
    """One line per (logic, data) pair, with every operation and mode between them."""
    links: dict[tuple[str, str], Link] = {}
    for edge in sorted(report["edges"], key=lambda e: e["id"]):
        ops = data_ops(graph.nodes, edge)
        if not ops or edge["from"] not in shown:
            continue
        # Every step that isn't analyzed goes to one shared box; a query built at runtime
        # keeps its own (D-044).
        target = NOT_ANALYZED_OBJECT if unresolved_call(graph.nodes, edge) else edge["to"]
        key = (edge["from"], target)
        link = links.setdefault(key, Link(edge["from"], target, [], [], "usr", []))
        link.edges.append(edge["id"])
        for op in ops:
            if op not in link.ops:
                link.ops.append(op)
        link.modes = sorted({*link.modes, *edge["effectiveModes"]})
    unverified = _r1_unverified(report)
    for link in links.values():
        link.ops.sort(key=OP_ORDER.index)
        link.mode = link_mode(
            graph.nodes, link.target, set(link.modes), unverified.get(link.source, False)
        )
    return sorted(links.values(), key=lambda k: (k.source, k.target))


def shown_ops(link: Link) -> list[str]:
    """The operation icons a line shows: none into the shared Not analyzed box, which shows
    them once itself (D-045)."""
    return [] if link.target == NOT_ANALYZED_OBJECT else link.ops


def regroup(
    content: Content, groups: list[tuple[str, str, tuple[str, ...]]], open_ids: frozenset[str]
) -> Content:
    """The map's content with each group collapsed to one box, or, when open, a box with
    its members nested under it (D-045). ``groups``: (group, agent, members)."""
    agent_logic = {a: list(v) for a, v in content.agent_logic.items()}
    actions = {k: list(v) for k, v in content.actions.items()}
    logic = list(content.logic)
    parent = dict(content.parent)
    callers = {k: list(v) for k, v in content.callers.items()}
    links = list(content.links)
    for group, agent, members in groups:
        first = min(logic.index(m) for m in members)
        mine = agent_logic[agent]
        at = min(mine.index(m) for m in members)
        agent_logic[agent] = [n for n in mine if n not in members]
        agent_logic[agent].insert(at, group)
        actions[group] = [u for m in members for u in actions.get(m, [])]
        if group in open_ids:
            logic.insert(first, group)
            for member in members:
                parent[member] = group
                callers[member] = [group]
            continue
        logic = [n for n in logic if n not in members]
        logic.insert(first, group)
        merged: dict[str, Link] = {}
        for link in [k for k in links if k.source in members]:
            slot = merged.setdefault(link.target, Link(group, link.target, [], [], link.mode, []))
            slot.edges = sorted({*slot.edges, *link.edges})
            slot.ops = sorted({*slot.ops, *link.ops}, key=OP_ORDER.index)
            slot.modes = sorted({*slot.modes, *link.modes})
            slot.mode = min(slot.mode, link.mode, key=MODE_RANK.__getitem__)
        links = [k for k in links if k.source not in members] + list(merged.values())
    data = sorted({k.target for k in links})
    result = Content(
        content.agents,
        agent_logic,
        actions,
        logic,
        parent,
        callers,
        data,
        sorted(links, key=lambda k: (k.source, k.target)),
    )
    _components(result)
    return result


def collect(report: Json) -> Content:
    """What the map shows: agents, the logic that leads to data, the data, and the lines."""
    graph = _Graph.of(report)
    agents = agent_order(report)
    agent_logic, actions = _agent_actions(report, graph, agents)
    callers: dict[str, list[str]] = {}
    for caller, called in graph.calls.items():
        for callee in called:
            callers.setdefault(callee, []).append(caller)
    entries = [n for a in agents for n in agent_logic[a]]
    logic, parent = _place_logic(graph, entries, callers)
    links = _links(report, graph, set(logic))
    data = sorted({link.target for link in links})
    content = Content(agents, agent_logic, actions, logic, parent, callers, data, links)
    _components(content)
    return content


def _neighbours(content: Content) -> dict[str, set[str]]:
    neighbours: dict[str, set[str]] = {a: set() for a in content.agents}
    pairs = [(a, n) for a, logic in content.agent_logic.items() for n in logic]
    pairs += list(content.parent.items())
    pairs += [(k.source, k.target) for k in content.links]
    for a, b in pairs:
        neighbours.setdefault(a, set()).add(b)
        neighbours.setdefault(b, set()).add(a)
    return neighbours


def _components(content: Content) -> None:
    """Connected groups of agents, logic and data, numbered from the worst agent's."""
    neighbours = _neighbours(content)
    number = 0
    for agent in content.agents:
        if agent in content.component:
            continue
        queue = [agent]
        while queue:
            node = queue.pop()
            if node not in content.component:
                content.component[node] = number
                queue.extend(sorted(neighbours.get(node, set())))
        number += 1
    for node in [*content.logic, *content.data]:
        content.component.setdefault(node, number)


# ----- ordering -------------------------------------------------------------------


def _blocks(content: Content, logic: list[str] | None = None) -> list[list[str]]:
    """Top-level logic with its nested callees, which move together."""
    blocks: list[list[str]] = []
    for node in content.logic if logic is None else logic:
        if node in content.parent:
            blocks[-1].append(node)
        else:
            blocks.append([node])
    return blocks


def _flat(blocks: list[list[str]]) -> list[str]:
    return [n for block in blocks for n in block]


def _mean(values: list[float], default: float) -> float:
    return sum(values) / len(values) if values else default


def _index(items: list[str]) -> dict[str, int]:
    return {n: i for i, n in enumerate(items)}


def _order_crossings(content: Content, agents: list[str], logic: list[str], data: list[str]) -> int:
    """Crossings between straight agent-logic and logic-data lines, for row orders only."""
    a_index, l_index, d_index = _index(agents), _index(logic), _index(data)
    groups = [
        [(a_index[a], l_index[n]) for a in agents for n in content.agent_logic[a]],
        [(l_index[k.source], d_index[k.target]) for k in content.links if k.source in l_index],
    ]
    return sum(_inversions(group) for group in groups)


def _inversions(pairs: list[tuple[int, int]]) -> int:
    """Pairs with (a1 - a2) * (b1 - b2) < 0: straight lines between two columns that cross.

    O(n log n): rows sorted by a; a Fenwick tree counts the earlier, strictly smaller
    a's whose b is strictly greater. Ties in a or b never cross.
    """
    ranks = {b: i + 1 for i, b in enumerate(sorted({b for _, b in pairs}))}
    tree = [0] * (len(ranks) + 1)

    def add(i: int) -> None:
        while i < len(tree):
            tree[i] += 1
            i += i & -i

    def upto(i: int) -> int:
        total = 0
        while i:
            total += tree[i]
            i -= i & -i
        return total

    total, seen, ordered = 0, 0, sorted(pairs)
    start = 0
    while start < len(ordered):
        end = start
        while end < len(ordered) and ordered[end][0] == ordered[start][0]:
            end += 1
        for _, b in ordered[start:end]:
            total += seen - upto(ranks[b])
        for _, b in ordered[start:end]:
            add(ranks[b])
        seen += end - start
        start = end
    return total


def _sort_data(
    content: Content, logic: list[str], data: list[str], external: set[str]
) -> list[str]:
    """Data by the logic that touches it; endpoints outside the org last in their group."""
    l_index = _index(logic)
    sources: dict[str, list[float]] = {}
    for link in content.links:
        sources.setdefault(link.target, []).append(l_index[link.source])
    comp = content.component
    return sorted(data, key=lambda d: (comp[d], d in external, _mean(sources.get(d, []), 1e9), d))


def _sort_blocks(
    content: Content, blocks: list[list[str]], agents: list[str], data: list[str], scale: float
) -> list[list[str]]:
    """Logic blocks by the data they touch and the agents that run them.

    ``scale`` weighs an agent's row against data rows.
    """
    d_index, a_index = _index(data), _index(agents)

    def key(block: list[str]) -> tuple[int, float, str]:
        values = [float(d_index[k.target]) for k in content.links if k.source in block]
        values += [a_index[a] * scale for a in agents for n in content.agent_logic[a] if n in block]
        return (content.component[block[0]], _mean(values, 1e9), block[0])

    return sorted(blocks, key=key)


def _sort_agents(content: Content, agents: list[str], logic: list[str]) -> list[str]:
    l_index = _index(logic)
    return sorted(
        agents,
        key=lambda a: (
            content.component[a],
            _mean([float(l_index[n]) for n in content.agent_logic[a]], 1e9),
            a,
        ),
    )


def order_rows(
    content: Content, external: set[str], scale: float
) -> tuple[list[str], list[str], list[str]]:
    """Agents, logic rows and data rows, by barycenter sweeps with the fewest crossings.

    ``scale`` weighs an agent's row against data rows. Groups share no lines, so each
    group keeps the rows of its own best sweep: a change in one group never reorders
    another.
    """
    comp = content.component
    agents, blocks, data = list(content.agents), _blocks(content), list(content.data)
    best: dict[int, tuple[int, list[str], list[list[str]], list[str]]] = {}

    def keep(agents: list[str], blocks: list[list[str]], data: list[str]) -> None:
        for c in sorted({comp[n] for n in [*agents, *_flat(blocks), *data]}):
            mine = (
                [a for a in agents if comp[a] == c],
                [list(b) for b in blocks if comp[b[0]] == c],
                [d for d in data if comp[d] == c],
            )
            score = _order_crossings(content, mine[0], _flat(mine[1]), mine[2])
            if c not in best or score < best[c][0]:
                best[c] = (score, *mine)

    keep(agents, blocks, data)
    for _ in range(SWEEPS):
        data = _sort_data(content, _flat(blocks), data, external)
        blocks = _sort_blocks(content, blocks, agents, data, scale)
        agents = _sort_agents(content, agents, _flat(blocks))
        keep(agents, blocks, data)
    groups = [best[c] for c in sorted(best)]
    return (
        [a for g in groups for a in g[1]],
        [n for g in groups for n in _flat(g[2])],
        [d for g in groups for d in g[3]],
    )


# ----- geometry -------------------------------------------------------------------


Point = tuple[float, float]


def _r(value: float) -> float:
    """Coordinates are kept to one decimal, so the JSON stays stable and small."""
    return round(value, 1)


def _segments(points: list[Point]) -> list[tuple[Point, Point]]:
    return [(points[i], points[i + 1]) for i in range(len(points) - 1)]


def _cross(s1: tuple[Point, Point], s2: tuple[Point, Point]) -> bool:
    """A horizontal and a vertical segment crossing strictly inside both."""
    for h, v in ((s1, s2), (s2, s1)):
        (hx1, hy1), (hx2, hy2) = h
        (vx1, vy1), (vx2, vy2) = v
        if hy1 != hy2 or vx1 != vx2:
            continue
        if min(hx1, hx2) < vx1 < max(hx1, hx2) and min(vy1, vy2) < hy1 < max(vy1, vy2):
            return True
    return False


def count_crossings(lines: list[tuple[str, list[Point]]]) -> int:
    """Crossings between lines of different groups (one group: one agent's trunk and branches).

    Only a horizontal and a vertical segment can cross (:func:`_cross`), so vertical
    segments are indexed by x and each horizontal one checks only those strictly
    inside its own x range.
    """
    flat: list[tuple[float, float, float, str]] = []  # vertical: x, low y, high y, group
    level: list[tuple[float, float, float, str]] = []  # horizontal: y, low x, high x, group
    for group, points in lines:
        for (x1, y1), (x2, y2) in _segments(points):
            if x1 == x2 and y1 != y2:
                flat.append((x1, min(y1, y2), max(y1, y2), group))
            elif y1 == y2 and x1 != x2:
                level.append((y1, min(x1, x2), max(x1, x2), group))
    flat.sort()
    xs = [v[0] for v in flat]
    total = 0
    for y, low, high, group in level:
        for _, vlow, vhigh, other in flat[bisect_right(xs, low) : bisect_left(xs, high)]:
            if other != group and vlow < y < vhigh:
                total += 1
    return total


def _channels(count: int) -> list[float]:
    if count == 1:
        return [(CHANNEL_MIN + CHANNEL_MAX) / 2]
    step = (CHANNEL_MAX - CHANNEL_MIN) / (count - 1)
    return [CHANNEL_MIN + i * step for i in range(count)]


def _channel_crossings(candidate: list[tuple[str, float, float, float]]) -> int:
    lines = [
        (item[0], [(LOGIC_X + LOGIC_W, item[1]), (x, item[1]), (x, item[2]), (item[3], item[2])])
        for item, x in zip(candidate, _channels(len(candidate)), strict=True)
    ]
    return count_crossings(lines)


def _route(link_ports: list[tuple[str, float, float, float]], search: bool) -> dict[str, float]:
    """A vertical channel x for each data line that changes height, with few crossings.

    ``link_ports`` holds (id, source y, target y, end x). Channels are spread evenly
    over the gutter; their order starts by span and improves by adjacent swaps.
    """
    bends = [p for p in link_ports if p[1] != p[2]]
    if not bends:
        return {}
    order = sorted(bends, key=lambda p: (p[2] - p[1] < 0, abs(p[2] - p[1]), p[0]))
    current = _channel_crossings(order) if search and len(order) <= LOCAL_SEARCH_MAX else 0
    improved = True
    passes = 0
    # At most LOCAL_PASSES passes, like the row swaps: each pass may remove only one
    # crossing, and this runs inside every row-swap trial.
    while improved and current and passes < LOCAL_PASSES:
        improved = False
        passes += 1
        for i in range(len(order) - 1):
            trial = [*order[:i], order[i + 1], order[i], *order[i + 2 :]]
            value = _channel_crossings(trial)
            if value < current:
                order, current, improved = trial, value, True
    return {item[0]: x for item, x in zip(order, _channels(len(order)), strict=True)}


def _swap_pass(
    items: list[Any],
    allowed: Callable[[Any, Any], bool],
    score: Callable[[list[Any]], Json],
    best: Json,
) -> tuple[list[Any], Json, bool]:
    """One pass of adjacent swaps that lower the crossings."""
    improved = False
    for i in range(len(items) - 1):
        if not allowed(items[i], items[i + 1]):
            continue
        trial = [*items[:i], items[i + 1], items[i], *items[i + 2 :]]
        found = score(trial)
        if found["crossings"] < best["crossings"]:
            items, best, improved = trial, found, True
    return items, best, improved


def layout(content: Content, external: set[str], permission_rows: dict[str, int]) -> Json:
    """Coordinates for every box and line. ``permission_rows``: data box -> its rows.

    The barycenter sweeps reach a local optimum that depends on how much an agent's
    row weighs against data rows, so they run once per weight in ``SCALES``. Each
    order is improved by adjacent swaps (logic blocks, then data boxes, each within
    its group) while the routed lines' crossings go down; the layout with the fewest
    crossings is kept, the first on a tie, and the search stops at one with none.
    A map with more than ``LOCAL_SEARCH_MAX`` data lines skips the swaps (D-039).
    """
    best = _improve(content, external, permission_rows, SCALES[0])
    for scale in SCALES[1:]:
        if best["crossings"] == 0:
            break
        found = _improve(content, external, permission_rows, scale)
        if found["crossings"] < best["crossings"]:
            best = found
    return best


def _improve(
    content: Content, external: set[str], permission_rows: dict[str, int], scale: float
) -> Json:
    agents, logic, data = order_rows(content, external, scale)
    blocks = _blocks(content, logic)
    comp = content.component

    def same_group(a: list[str], b: list[str]) -> bool:
        return comp[a[0]] == comp[b[0]]

    def same_data_group(a: str, b: str) -> bool:
        return comp[a] == comp[b] and (a in external) == (b in external)

    # On a bigger map, row swaps are scored with channels in their first order, and the
    # channel search runs once, on the final rows.
    trial = len(content.links) <= TRIAL_SEARCH_MAX

    def by_blocks(order: list[list[str]], rows: list[str]) -> Callable[[list[Any]], Json]:
        return lambda b: _geometry(content, agents, _flat(b), rows, permission_rows, trial)

    def by_data(order: list[list[str]]) -> Callable[[list[Any]], Json]:
        return lambda d: _geometry(content, agents, _flat(order), d, permission_rows, trial)

    best = _geometry(content, agents, _flat(blocks), data, permission_rows, trial)
    passes = LOCAL_PASSES if len(content.links) <= LOCAL_SEARCH_MAX else 0
    for _ in range(passes):
        blocks, best, moved = _swap_pass(blocks, same_group, by_blocks(blocks, data), best)
        data, best, shifted = _swap_pass(data, same_data_group, by_data(blocks), best)
        if not (moved or shifted):
            break
    return best if trial else _geometry(content, agents, _flat(blocks), data, permission_rows)


def _logic_boxes(content: Content, logic: list[str]) -> dict[str, Json]:
    box = {}
    for row, node in enumerate(logic):
        called = node in content.parent
        box[node] = {
            "x": CALLED_X if called else LOGIC_X,
            "y": TOP + row * ROW_STEP,
            "w": CALLED_W if called else LOGIC_W,
            "h": BOX_H,
        }
    return box


def _centre(box: dict[str, Json], node: str) -> float:
    return float(box[node]["y"] + box[node]["h"] / 2)


def _source_ports(
    content: Content, box: dict[str, Json], logic: list[str], data: list[str]
) -> dict[tuple[str, str], float]:
    """Ports on each logic box's right edge, ordered by the data they lead to."""
    d_rank = _index(data)
    ports = {}
    for node in logic:
        mine = sorted(
            (k for k in content.links if k.source == node), key=lambda k: d_rank[k.target]
        )
        for j, link in enumerate(mine):
            offset = (j - (len(mine) - 1) / 2) * LOGIC_PORT_GAP
            ports[(link.source, link.target)] = _centre(box, node) + offset
    return ports


def _data_boxes(
    content: Content,
    data: list[str],
    sources: dict[tuple[str, str], float],
    permission_rows: dict[str, int],
) -> dict[str, Json]:
    """As tall as their ports and permission rows need, centred on their sources, apart."""
    heights = []
    targets = []
    for node in data:
        ports = sum(k.target == node for k in content.links)
        height = max(
            BOX_H, round(ports * DATA_PORT_GAP + 18), 26 + 22 * permission_rows.get(node, 1)
        )
        heights.append(height)
        ys = [sources[(k.source, k.target)] for k in content.links if k.target == node]
        targets.append(_mean(ys, TOP + height / 2) - height / 2)
    tops = isotonic(targets, [h + BOX_GAP for h in heights[:-1]]) if data else []
    shift = max(0.0, TOP - min(tops)) if tops else 0.0
    return {
        node: {"x": DATA_X, "y": _r(top + shift), "w": DATA_W, "h": height}
        for node, top, height in zip(data, tops, heights, strict=True)
    }


def _target_ports(
    content: Content, box: dict[str, Json], data: list[str], sources: dict[tuple[str, str], float]
) -> dict[tuple[str, str], float]:
    """Ports spread down each data box's left edge, in the order of their sources."""
    ports = {}
    for node in data:
        mine = sorted(
            (k for k in content.links if k.target == node),
            key=lambda k: (sources[(k.source, k.target)], k.source),
        )
        for j, link in enumerate(mine):
            ports[(link.source, link.target)] = box[node]["y"] + box[node]["h"] * (j + 1) / (
                len(mine) + 1
            )
    return ports


def _agent_boxes(content: Content, box: dict[str, Json], agents: list[str]) -> dict[str, Json]:
    """Agents: centred on the logic they run, in order, apart."""
    targets = [
        _mean([_centre(box, n) for n in content.agent_logic[a]], TOP + BOX_H / 2) - BOX_H / 2
        for a in agents
    ]
    tops = isotonic(targets, [BOX_H + BOX_GAP] * (len(agents) - 1)) if agents else []
    shift = max(0.0, TOP - min(tops)) if tops else 0.0
    return {
        a: {"x": AGENT_X, "y": _r(top + shift), "w": AGENT_W, "h": BOX_H}
        for a, top in zip(agents, tops, strict=True)
    }


def _line(line_id: str, kind: str, source: str, target: str | None, points: list[Point]) -> Json:
    return {
        "id": line_id,
        "kind": kind,
        "from": source,
        "to": target,
        "points": [[_r(p[0]), _r(p[1])] for p in points],
    }


def _agent_lines(content: Content, box: dict[str, Json], agents: list[str]) -> list[Json]:
    """Each agent's trunk, spine and branches; one gutter x per agent, short spans first."""
    spans = {}
    for agent in agents:
        ys = [_centre(box, n) for n in content.agent_logic[agent]] + [_centre(box, agent)]
        spans[agent] = max(ys) - min(ys)
    order = sorted(agents, key=lambda a: (spans[a] == 0, spans[a], a))
    step = (TRUNK_MAX - TRUNK_MIN) / max(len(order) - 1, 1)
    trunk_x = {a: _r(TRUNK_MIN + i * step) for i, a in enumerate(order)}
    lines = []
    for agent in agents:
        logic_ys = [_centre(box, n) for n in content.agent_logic[agent]]
        if not logic_ys:
            continue
        x, ay = trunk_x[agent], _centre(box, agent)
        low, high = min([*logic_ys, ay]), max([*logic_ys, ay])
        lines.append(
            _line(f"trunk|{agent}", "trunk", agent, None, [(AGENT_X + AGENT_W, ay), (x, ay)])
        )
        if high > low:
            lines.append(_line(f"spine|{agent}", "trunk", agent, None, [(x, low), (x, high)]))
        for node in content.agent_logic[agent]:
            y = _centre(box, node)
            lines.append(
                _line(f"branch|{agent}|{node}", "agent", agent, node, [(x, y), (box[node]["x"], y)])
            )
    return lines


def _add_hops(lines: list[Json]) -> int:
    """Mark where one agent's horizontal line passes another agent's trunk.

    The page draws a small hop there, so the crossing doesn't read as a junction. A
    trunk's end counts: a line passing the corner where another agent's trunk turns
    into its branch would look joined to it. Returns how many hops there are.
    """
    spines = [
        (line["from"], line["points"][0][0], line["points"][0][1], line["points"][1][1])
        for line in lines
        if line["id"].startswith("spine|")
    ]
    total = 0
    for line in lines:
        if line["kind"] not in ("trunk", "agent") or line["id"].startswith("spine|"):
            continue
        (x1, y), (x2, _) = line["points"]
        hops = sorted(
            {
                x
                for owner, x, low, high in spines
                if owner != line["from"] and min(x1, x2) < x < max(x1, x2) and low <= y <= high
            }
        )
        if hops:
            line["hops"] = hops
            total += len(hops)
    return total


def _call_lines(content: Content, box: dict[str, Json], logic: list[str]) -> list[Json]:
    """Dashed connectors from a caller's bottom edge to the callee nested under it."""
    lines = []
    for child, parent in sorted(content.parent.items()):
        top = box[parent]["y"] + box[parent]["h"]
        between = [n for n in logic if box[parent]["y"] < box[n]["y"] < box[child]["y"]]
        x = CALL_X if all(n in content.parent for n in between) else LOGIC_X - 6
        y = _centre(box, child)
        points: list[Point] = [(x, top), (x, y), (box[child]["x"], y)]
        lines.append(_line(f"call|{parent}|{child}", "call", parent, child, points))
    return lines


def _data_lines(
    content: Content,
    sources: dict[tuple[str, str], float],
    targets: dict[tuple[str, str], float],
    search: bool,
) -> list[Json]:
    """Routed data lines, with an operation icon each at the data end."""
    ends = {(k.source, k.target): DATA_X - 4 - ICON_STEP * len(shown_ops(k)) for k in content.links}
    # Each group sits in its own band of rows, so each spreads its lines over the whole
    # gutter: a line added in one group never moves another group's lines.
    channel: dict[str, float] = {}
    for group in sorted({content.component[k.source] for k in content.links}):
        channel.update(
            _route(
                [
                    (f"{k.source}|{k.target}", sources[key], targets[key], ends[key])
                    for k in content.links
                    if content.component[k.source] == group
                    for key in [(k.source, k.target)]
                ],
                search,
            )
        )
    lines = []
    for link in content.links:
        key = (link.source, link.target)
        y1, y2, end = sources[key], targets[key], ends[key]
        if y1 == y2:
            points: list[Point] = [(LOGIC_X + LOGIC_W, y1), (end, y2)]
        else:
            x = channel[f"{link.source}|{link.target}"]
            points = [(LOGIC_X + LOGIC_W, y1), (x, y1), (x, y2), (end, y2)]
        line = _line(f"data|{link.source}|{link.target}", "data", link.source, link.target, points)
        line.update(
            mode=link.mode,
            modes=link.modes,
            ops=link.ops,
            edges=link.edges,
            icons=[
                {"op": op, "x": _r(end + 2 + ICON_STEP * i), "y": _r(y2 - ICON / 2)}
                for i, op in enumerate(shown_ops(link))
            ],
        )
        lines.append(line)
    return lines


def _geometry(
    content: Content,
    agents: list[str],
    logic: list[str],
    data: list[str],
    permission_rows: dict[str, int],
    search: bool = True,
) -> Json:
    """Boxes, ports and routed lines for one row order; ``search`` improves the channels."""
    box = _logic_boxes(content, logic)
    sources = _source_ports(content, box, logic, data)
    box.update(_data_boxes(content, data, sources, permission_rows))
    targets = _target_ports(content, box, data, sources)
    box.update(_agent_boxes(content, box, agents))
    agent_lines = _agent_lines(content, box, agents)
    hops = _add_hops(agent_lines)
    lines = [
        *agent_lines,
        *_call_lines(content, box, logic),
        *_data_lines(content, sources, targets, search),
    ]
    groups = [
        (
            line["from"] if line["kind"] in ("trunk", "agent") else line["id"],
            [(p[0], p[1]) for p in line["points"]],
        )
        for line in lines
    ]
    bottom = max((b["y"] + b["h"] for b in box.values()), default=TOP)
    return {
        "width": WIDTH,
        "height": _r(bottom + 40),
        "agents": agents,
        "logic": logic,
        "data": data,
        "boxes": {k: {kk: _r(vv) for kk, vv in v.items()} for k, v in sorted(box.items())},
        "lines": lines,
        "crossings": count_crossings(groups),
        "hops": hops,
    }
