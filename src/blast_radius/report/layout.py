"""Path diagram coordinates, computed in Python (D-010). The page only draws them.

Columns go left to right: the logic an action runs, logic it calls, the data it
touches, and the agent user's permission for that data. Topic and action are a
small label on the logic box, not columns of their own. A link that skips a column
gets a waypoint with its own slot in that column, so no link passes through a box.
Columns are ordered by the barycentre of their neighbours (fewest crossings wins),
then boxes move as close to their neighbours as the order allows. Same report,
same picture.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise

from blast_radius.report.view import (
    MODE_SHORT,
    OP_WORDS,
    AgentGraph,
    PermissionRow,
    permission_rows,
)

TITLE_SIZE = 14
TEXT_SIZE = 12
MARGIN = 16
HEADER = 32
LOGIC_W = 184
DATA_W = 168
PERMISSION_W = 264
PERMISSION_TEXT_X = 96
LINE_H = 16
LOGIC_GAP = 40
DATA_GAP = 32
MIN_LABEL_GAP = 120
BOX_H = 64
PORT_GAP = 8
LABEL_PORT_GAP = 24
LABEL_H = 20
ROW_H = 24
TAG_TEXT = "Unresolved"
_SEPARATION = {("box", "box"): 16, ("box", "dummy"): 12, ("dummy", "dummy"): 8}
_STYLE_ORDER = ("system", "assumed", "user", "possible", "structure")
_SHARING = {
    "with": "with sharing",
    "without": "without sharing",
    "inherited": "inherited sharing",
    "none": "no sharing keyword",
}


_NARROW = set("iljtfr.,:;'!|()[] ")
_WIDE = set("mwMW@%")


def text_width(text: str, size: int, bold: bool = False) -> float:
    """A conservative estimate for system UI fonts, per character. Used to fit text."""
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


_FIT_LIMIT = 200
MAX_SLOTS = 2500


def fit(text: str, width: float, size: int, bold: bool = False) -> str:
    """``text`` cut with an ellipsis so it fits ``width`` pixels at ``size``."""
    if text_width(text, size, bold) <= width:
        return text
    # No box is wide enough for this many characters; trimming starts here, so the
    # cost doesn't grow with a label an org controls.
    text = text[:_FIT_LIMIT]
    while text and text_width(text + "…", size, bold) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def tag_width() -> float:
    """The width of the Unresolved tag."""
    return text_width(TAG_TEXT, TEXT_SIZE) + 12


def label_width(words: str) -> float:
    """The width of an edge label."""
    return text_width(words, TEXT_SIZE, bold=True) + 12


@dataclass
class Box:
    """One box in the paths view: the graph nodes it stands for and its geometry."""

    index: int
    ids: list[str]
    kind: str
    """flow, apexClass, object, endpoint, unknown or permission."""
    context: str
    title: str
    full_title: str
    subtitle: str
    tag: bool
    dashed: bool
    full_context: str = ""
    layer: int = 0
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = BOX_H
    rows: list[PermissionRow] = field(default_factory=list)
    ports_out: dict[int, float] = field(default_factory=dict)
    ports_in: dict[int, float] = field(default_factory=dict)


@dataclass
class Link:
    """One drawn link between two boxes, with its route and label."""

    index: int
    source: int
    target: int
    style: str
    words: str
    edge_ids: list[str]
    points: list[tuple[float, float]] = field(default_factory=list)
    label: tuple[float, float, float, float] | None = None
    """x, y, width, height of the words, just before the target."""


@dataclass
class Diagram:
    """The laid-out paths view of one agent, with lookups for highlighting."""

    boxes: list[Box]
    links: list[Link]
    width: float
    height: float
    hidden_logic: int
    columns: list[tuple[float, float, str]]
    box_of: dict[str, int]
    link_of: dict[str, int]
    permission_of: dict[int, int]
    """Object box index -> its permission box index."""
    too_large: int = 0
    """When not 0, the number of slots the drawing would need; nothing is laid out."""

    def _closure(self, start: int, forward: bool) -> tuple[set[int], set[int]]:
        boxes, links = {start}, set()
        queue = [start]
        while queue:
            current = queue.pop()
            for link in self.links:
                near, far = (link.source, link.target) if forward else (link.target, link.source)
                if near == current:
                    links.add(link.index)
                    if far not in boxes:
                        boxes.add(far)
                        queue.append(far)
        return boxes, links

    def upstream(self, box: int) -> tuple[set[int], set[int]]:
        """Every box and link on a path into ``box``."""
        return self._closure(box, forward=False)

    def through(self, box: int) -> tuple[set[int], set[int]]:
        """Every box and link on a path through ``box``, with the permission boxes it reaches."""
        up_boxes, up_links = self._closure(box, forward=False)
        down_boxes, down_links = self._closure(box, forward=True)
        boxes = up_boxes | down_boxes
        boxes |= {self.permission_of[b] for b in boxes if b in self.permission_of}
        return boxes, up_links | down_links

    def for_edges(self, edge_ids: list[str]) -> tuple[set[int], set[int]]:
        """The links of these report edges, with everything upstream of them."""
        boxes: set[int] = set()
        links: set[int] = set()
        for edge_id in edge_ids:
            index = self.link_of.get(edge_id)
            if index is None:
                continue
            link = self.links[index]
            up_boxes, up_links = self.upstream(link.source)
            boxes |= up_boxes | {link.target}
            if link.target in self.permission_of:
                boxes.add(self.permission_of[link.target])
            links |= up_links | {index}
        return boxes, links

    def for_path(self, edge_ids: list[str]) -> tuple[set[int], set[int]]:
        """The boxes and links that draw the given report edges."""
        boxes: set[int] = set()
        links: set[int] = set()
        for edge_id in edge_ids:
            index = self.link_of.get(edge_id)
            if index is not None:
                link = self.links[index]
                links.add(index)
                boxes |= {link.source, link.target}
                if link.target in self.permission_of:
                    boxes.add(self.permission_of[link.target])
        return boxes, links


def _mode_text(graph: AgentGraph, node_id: str) -> str:
    node = graph.nodes[node_id]
    if node["type"] == "apexClass":
        return "Apex · " + _SHARING.get(str(node["attrs"].get("sharing")), "sharing unknown")
    contexts = node["attrs"].get("effectiveContexts", [])
    if contexts and node_id in graph.assumed and any(c != "user" for c in contexts):
        return "Flow · system, assumed"
    text = " / ".join(MODE_SHORT[c] for c in contexts) or "mode unknown"
    return f"Flow · {text}"


def _relevant(graph: AgentGraph) -> set[str]:
    """Logic that reaches data, an endpoint or an unresolved step, directly or by calls."""
    logic = {n for n in graph.node_ids if graph.nodes[n]["type"] in ("flow", "apexClass")}
    found: set[str] = set()
    for edge in graph.edges:
        target = graph.nodes[edge["to"]]["type"]
        if edge["from"] in logic and target in ("object", "endpoint", "unbounded"):
            found.add(edge["from"])
    changed = True
    while changed:
        changed = False
        for edge in graph.edges:
            if edge["from"] in logic and edge["to"] in found and edge["from"] not in found:
                found.add(edge["from"])
                changed = True
    return found


def _context_label(graph: AgentGraph, node_id: str) -> str:
    """Topic › action of the actions that run this logic, or who calls it."""
    callers = []
    called_by = []
    for edge in graph.edges:
        if edge["to"] != node_id:
            continue
        source = graph.nodes[edge["from"]]
        if source["type"] == "action":
            topic = next(
                (
                    graph.label(e["from"])
                    for e in graph.edges
                    if e["to"] == edge["from"] and e["type"] == "hasAction"
                ),
                "",
            )
            callers.append(" › ".join(p for p in (topic, str(source["label"])) if p))
        elif source["type"] in ("flow", "apexClass"):
            called_by.append(graph.label(edge["from"]))
    if callers:
        extra = f" (+{len(callers) - 1})" if len(callers) > 1 else ""
        return min(callers) + extra
    if called_by:
        return "called by " + ", ".join(sorted(set(called_by)))
    return ""


def _boxes(graph: AgentGraph) -> tuple[list[Box], dict[str, int], int]:
    nodes = graph.nodes
    boxes: list[Box] = []
    box_of: dict[str, int] = {}

    def add(
        ids: list[str], kind: str, context: str, title: str, subtitle: str, unresolved: bool
    ) -> None:
        box = Box(len(boxes), ids, kind, context, title, title, subtitle, unresolved, unresolved)
        box.full_context = context
        boxes.append(box)
        for node_id in ids:
            box_of[node_id] = box.index

    relevant = _relevant(graph)
    logic = [n for n in graph.node_ids if nodes[n]["type"] in ("flow", "apexClass")]
    for node_id in logic:
        if node_id not in relevant:
            continue
        kind = nodes[node_id]["type"]
        title = graph.label(node_id) if kind == "flow" else node_id.split(":", 1)[1]
        unresolved = any(
            e["from"] == node_id and nodes[e["to"]]["type"] == "unbounded" for e in graph.edges
        )
        context = _context_label(graph, node_id)
        add([node_id], kind, context, title, _mode_text(graph, node_id), unresolved)
    targets = {e["to"] for e in graph.edges if e["from"] in relevant}
    for kind, subtitle in (("object", "Object"), ("endpoint", "Callout endpoint")):
        found = [n for n in targets if nodes[n]["type"] == kind]
        for node_id in sorted(found, key=lambda n: (graph.label(n).lower(), n)):
            add([node_id], kind, "", graph.label(node_id), subtitle, False)
    unbounded = sorted(n for n in targets if nodes[n]["type"] == "unbounded")
    if unbounded:
        add(unbounded, "unknown", "", "Unknown objects", "", True)
    return boxes, box_of, len(logic) - len([n for n in logic if n in relevant])


def _links(graph: AgentGraph, box_of: dict[str, int]) -> tuple[list[Link], dict[str, int]]:
    grouped: dict[tuple[int, int, str], Link] = {}
    for edge in graph.edges:
        source, target = box_of.get(edge["from"]), box_of.get(edge["to"])
        if source is None or target is None or source == target:
            continue
        style = graph.style(edge)
        link = grouped.setdefault((source, target, style), Link(0, source, target, style, "", []))
        link.edge_ids.append(edge["id"])
        word = OP_WORDS.get(edge["type"])
        if word and word not in link.words.split(", "):
            link.words = ", ".join(w for w in (link.words, word) if w)
    order = list(OP_WORDS.values())
    links: list[Link] = []
    for key in sorted(grouped, key=lambda k: (k[0], k[1], _STYLE_ORDER.index(k[2]))):
        link = grouped[key]
        link.index = len(links)
        words = [w for w in link.words.split(", ") if w]
        link.words = ", ".join(sorted(words, key=order.index))
        links.append(link)
    link_of = {edge_id: link.index for link in links for edge_id in link.edge_ids}
    return links, link_of


def _layers(boxes: list[Box], links: list[Link]) -> int:
    logic = [b for b in boxes if b.kind in ("flow", "apexClass")]
    depth = {b.index: 0 for b in logic}
    for _ in range(len(logic)):
        for link in links:
            if link.source in depth and link.target in depth:
                deeper = min(depth[link.source] + 1, len(logic))
                depth[link.target] = max(depth[link.target], deeper)
    for box in logic:
        box.layer = depth[box.index]
    data = max([1] + [b.layer + 1 for b in logic])
    for box in boxes:
        if box.kind in ("object", "endpoint", "unknown"):
            box.layer = data
    return data


Slot = tuple[str, int, int]
"""("box", box index, 0) or ("dummy", link index, layer)."""


def _crossings(layers: list[list[Slot]], down: dict[Slot, list[Slot]]) -> int:
    total = 0
    for number, layer in enumerate(layers[:-1]):
        position = {s: i for i, s in enumerate(layer)}
        below = {s: i for i, s in enumerate(layers[number + 1])}
        segments = [(position[s], below[t]) for s in layer for t in down.get(s, []) if t in below]
        for i, (a1, b1) in enumerate(segments):
            for a2, b2 in segments[i + 1 :]:
                if (a1 - a2) * (b1 - b2) < 0:
                    total += 1
    return total


def _order(
    layers: list[list[Slot]], up: dict[Slot, list[Slot]], down: dict[Slot, list[Slot]]
) -> list[list[Slot]]:
    best = [list(layer) for layer in layers]
    best_score = _crossings(best, down)
    current = [list(layer) for layer in layers]
    for _ in range(12):
        for indices, neighbours in (
            (range(1, len(current)), up),
            (range(len(current) - 2, -1, -1), down),
        ):
            for index in indices:
                other = current[index - 1] if neighbours is up else current[index + 1]
                position = {s: i for i, s in enumerate(other)}
                keys = {}
                for own, slot in enumerate(current[index]):
                    near = [position[n] for n in neighbours.get(slot, []) if n in position]
                    keys[slot] = (sum(near) / len(near) if near else float(own), own)
                current[index].sort(key=keys.__getitem__)
            score = _crossings(current, down)
            if score < best_score:
                best_score = score
                best = [list(layer) for layer in current]
    return best


def _isotonic(targets: list[float], gaps: list[float]) -> list[float]:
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


def _initial(
    layers: list[list[Slot]], down: dict[Slot, list[Slot]], boxes: list[Box]
) -> list[list[Slot]]:
    """Depth-first from the first column, which is sorted by its topic › action labels."""
    seen: list[Slot] = []
    visited: set[Slot] = set()

    def visit(start: Slot) -> None:
        # Iterative preorder, the same order as recursion, without a depth limit.
        stack = [start]
        while stack:
            slot = stack.pop()
            if slot in visited:
                continue
            visited.add(slot)
            seen.append(slot)
            stack.extend(reversed(down.get(slot, [])))

    first = sorted(
        layers[0], key=lambda s: (boxes[s[1]].context.lower(), boxes[s[1]].title.lower())
    )
    for slot in first:
        visit(slot)
    for layer in layers:
        for slot in layer:
            visit(slot)
    rank = {s: i for i, s in enumerate(seen)}
    return [sorted(layer, key=lambda s: rank[s]) for layer in layers]


def diagram(graph: AgentGraph) -> Diagram:
    """Lay out the paths view: columns, deterministic order, heights, ports and routes."""
    boxes, box_of, hidden = _boxes(graph)
    links, link_of = _links(graph, box_of)
    data_layer = _layers(boxes, links)
    # A link that skips columns needs a waypoint in each, so a long call chain grows
    # the drawing quadratically. Past this size it can't be read anyway: don't draw it.
    slots = len(boxes) + sum(
        max(0, boxes[lk.target].layer - boxes[lk.source].layer - 1) for lk in links
    )
    if slots > MAX_SLOTS:
        return Diagram([], [], 0.0, 0.0, hidden, [], {}, {}, {}, too_large=slots)
    xs, widths = _columns(boxes, links, data_layer)
    layers, chains, up, down = _slots(boxes, links, len(widths))
    layers = _order(_initial(layers, down, boxes), up, down)
    permission_of = _permission_boxes(graph, boxes, data_layer)
    _size_boxes(boxes, links, permission_of)
    centre = _centres(layers, boxes, up, down)
    for box in boxes:
        if box.kind != "permission":
            box.y = round(centre[("box", box.index, 0)] - box.h / 2, 1)
    permission_x = xs[-1] + widths[-1] + DATA_GAP
    for object_index, permission_index in permission_of.items():
        permission = boxes[permission_index]
        permission.x, permission.w = permission_x, float(PERMISSION_W)
        permission.y = boxes[object_index].y

    _ports(boxes, links, chains, centre)
    _route(boxes, links, chains, centre, xs, widths)
    for box in boxes:
        _fit_text(box)

    names = ["Logic"] + ["Called logic"] * (data_layer - 1) + ["Data"]
    columns = [(xs[i], widths[i], names[i]) for i in range(len(widths))]
    width = xs[-1] + widths[-1] + MARGIN
    if permission_of:
        columns.append((permission_x, float(PERMISSION_W), "Agent user's permission"))
        width = permission_x + PERMISSION_W + MARGIN
    bottom = max([b.y + b.h for b in boxes] + [centre[s] for s in centre] + [float(HEADER)])
    return Diagram(
        boxes,
        links,
        round(width, 1),
        round(bottom + MARGIN, 1),
        hidden,
        columns,
        box_of,
        link_of,
        permission_of,
    )


def _columns(
    boxes: list[Box], links: list[Link], data_layer: int
) -> tuple[list[float], list[float]]:
    """Column x positions and widths; the gap before Data fits the widest edge label."""
    widest = max([0.0] + [label_width(lk.words) for lk in links if lk.words])
    label_gap = max(MIN_LABEL_GAP, widest + 24)
    widths = [float(LOGIC_W)] * data_layer + [float(DATA_W)]
    gaps = [float(LOGIC_GAP)] * (data_layer - 1) + [label_gap]
    xs = [float(MARGIN)]
    for width, gap_ in zip(widths[:-1], gaps, strict=True):
        xs.append(xs[-1] + width + gap_)
    for box in boxes:
        box.x, box.w = xs[box.layer], widths[box.layer]
    return xs, widths


_Neighbours = dict[Slot, list[Slot]]


def _slots(
    boxes: list[Box], links: list[Link], count: int
) -> tuple[list[list[Slot]], dict[int, list[Slot]], _Neighbours, _Neighbours]:
    """Slots per column, with a waypoint for each column a link skips, and their neighbours."""
    layers: list[list[Slot]] = [[] for _ in range(count)]
    for box in boxes:
        layers[box.layer].append(("box", box.index, 0))
    chains: dict[int, list[Slot]] = {}
    for link in links:
        source, target = boxes[link.source], boxes[link.target]
        chain: list[Slot] = [("box", source.index, 0)]
        for number in range(source.layer + 1, target.layer):
            slot: Slot = ("dummy", link.index, number)
            layers[number].append(slot)
            chain.append(slot)
        chain.append(("box", target.index, 0))
        chains[link.index] = chain
    up: _Neighbours = {}
    down: _Neighbours = {}
    for chain in chains.values():
        for a, b in pairwise(chain):
            if _layer_of(a, boxes) < _layer_of(b, boxes):
                down.setdefault(a, []).append(b)
                up.setdefault(b, []).append(a)
    return layers, chains, up, down


def _permission_boxes(graph: AgentGraph, boxes: list[Box], data_layer: int) -> dict[int, int]:
    """A permission box per object that has permission rows. Returns object → permission index."""
    permission_of: dict[int, int] = {}
    for box in list(boxes):
        rows = permission_rows(graph, box.ids[0]) if box.kind == "object" else []
        if not rows:
            continue
        permission = Box(len(boxes), [], "permission", "", "", "", "", False, False)
        permission.rows = rows
        permission.h = 16 + sum(ROW_H + LINE_H * (len(r.lines) - 1) for r in rows)
        permission.layer = data_layer + 1
        boxes.append(permission)
        permission_of[box.index] = permission.index
    return permission_of


def _size_boxes(boxes: list[Box], links: list[Link], permission_of: dict[int, int]) -> None:
    """Heights that fit each box's ports; an object and its permission box share a height."""
    for box in boxes:
        if box.kind == "permission":
            continue
        outs = [lk for lk in links if lk.source == box.index]
        ins = [lk for lk in links if lk.target == box.index]
        in_gap = LABEL_PORT_GAP if any(lk.words for lk in ins) else PORT_GAP
        floor = TAG_ROW_H if box.tag and box.context else BOX_H
        box.h = max(floor, PORT_GAP * (len(outs) - 1) + 32, in_gap * (len(ins) - 1) + 32)
        if box.index in permission_of:
            pair = boxes[permission_of[box.index]]
            box.h = pair.h = max(box.h, pair.h)


def _centres(
    layers: list[list[Slot]], boxes: list[Box], up: _Neighbours, down: _Neighbours
) -> dict[Slot, float]:
    """Vertical centres: stack each column, then pull towards neighbours without overlaps."""

    def height(slot: Slot) -> float:
        return boxes[slot[1]].h if slot[0] == "box" else 0.0

    def gap(a: Slot, b: Slot) -> float:
        kinds = tuple(sorted((a[0], b[0])))
        return height(a) / 2 + height(b) / 2 + _SEPARATION[(kinds[0], kinds[1])]

    centre: dict[Slot, float] = {}
    for layer in layers:
        y = 0.0
        for i, slot in enumerate(layer):
            if i:
                y += gap(layer[i - 1], slot)
            centre[slot] = y
    sweeps = ((range(1, len(layers)), up), (range(len(layers) - 2, -1, -1), down))
    for _ in range(10):
        for indices, neighbours in sweeps:
            for layer in (layers[i] for i in indices):
                if layer:
                    _pull(layer, neighbours, centre, gap)

    top = min(centre[s] - height(s) / 2 for s in centre)
    return {s: round(y - top + HEADER + MARGIN, 1) for s, y in centre.items()}


def _pull(
    layer: list[Slot],
    neighbours: _Neighbours,
    centre: dict[Slot, float],
    gap: Callable[[Slot, Slot], float],
) -> None:
    """Move one column's slots to their neighbours' mean, keeping order and spacing."""
    targets = []
    for slot in layer:
        near = [centre[n] for n in neighbours.get(slot, [])]
        targets.append(sum(near) / len(near) if near else centre[slot])
    spacing = [gap(a, b) for a, b in pairwise(layer)]
    for slot, y in zip(layer, _isotonic(targets, spacing), strict=True):
        centre[slot] = y


def _route(
    boxes: list[Box],
    links: list[Link],
    chains: dict[int, list[Slot]],
    centre: dict[Slot, float],
    xs: list[float],
    widths: list[float],
) -> None:
    """Each link's polyline through its waypoints, and its label just before the target."""
    for link in links:
        source, target = boxes[link.source], boxes[link.target]
        points = [(source.x + source.w, source.ports_out[link.index])]
        for slot in chains[link.index][1:-1]:
            number = slot[2]
            points += [(xs[number], centre[slot]), (xs[number] + widths[number], centre[slot])]
        points.append((target.x, target.ports_in[link.index]))
        link.points = [(round(x, 1), round(y, 1)) for x, y in points]
        if link.words:
            width = label_width(link.words)
            x, y = link.points[-1]
            link.label = (
                round(x - 8 - width, 1),
                round(y - LABEL_H / 2, 1),
                round(width, 1),
                float(LABEL_H),
            )


def _layer_of(slot: Slot, boxes: list[Box]) -> int:
    return boxes[slot[1]].layer if slot[0] == "box" else slot[2]


def _ports(
    boxes: list[Box], links: list[Link], chains: dict[int, list[Slot]], centre: dict[Slot, float]
) -> None:
    """Spread each box's link ends over its height, ordered by where the link goes."""
    for box in boxes:
        outs = [lk for lk in links if lk.source == box.index]
        ins = [lk for lk in links if lk.target == box.index]
        in_gap = LABEL_PORT_GAP if any(lk.words for lk in ins) else PORT_GAP
        mid = box.y + box.h / 2
        outs.sort(key=lambda lk: (centre[chains[lk.index][1]], lk.index))
        ins.sort(key=lambda lk: (centre[chains[lk.index][-2]], lk.index))
        for i, link in enumerate(outs):
            box.ports_out[link.index] = round(mid + (i - (len(outs) - 1) / 2) * PORT_GAP, 1)
        for i, link in enumerate(ins):
            box.ports_in[link.index] = round(mid + (i - (len(ins) - 1) / 2) * in_gap, 1)


TAG_ROW_H = 84


def _fit_text(box: Box) -> None:
    room = box.w - 24
    box.context = fit(box.full_context, room, TEXT_SIZE)
    box.subtitle = fit(box.subtitle, room, TEXT_SIZE)
    box.title = fit(box.full_title, room, TITLE_SIZE, bold=True)
