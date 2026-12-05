"""Reach (exhaustive, from the walk) and witness paths (bounded search), per agent."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from blast_radius.common import Json, canonical_json, sha256_hex
from blast_radius.graph.build import AgentWalk, Step
from blast_radius.graph.model import (
    OPERATIONS,
    SYSTEM_MODES,
    USER,
    GraphStore,
    State,
    is_possible_send,
    most_privileged,
    strongest,
    weakest,
)

MAX_PATHS = 3
# Object permission needed for each operation, and the system permissions that also allow it.
_NEEDS = {"R": "read", "C": "create", "U": "edit", "D": "delete"}
_SYSTEM_ALLOWS = {"R": ("viewAllData", "modifyAllData")}


def granted_by(principal: Json, object_name: str, op: str) -> list[str]:
    """The permission sets that grant ``op`` on the object, including View All Data and Modify All Data."""
    objects = principal["objects"]
    # Object names are case-insensitive; the graph spells them as the grants do.
    key = next((k for k in objects if k.lower() == object_name.lower()), object_name)
    names = set(objects.get(key, {}).get(_NEEDS[op], []))
    for permission in _SYSTEM_ALLOWS.get(op, ("modifyAllData",)):
        names.update(principal["system"][permission])
    return sorted(names)


@dataclass(frozen=True)
class Contribution:
    """One way one operation edge can touch one target."""

    target: str
    op: str
    mode: str
    confidence: str


def contributions(store: GraphStore, principal: Json, step: Step) -> list[Contribution]:
    """What following an operation step can do.

    A data edge acts on its object. An edge into an unbounded node, in user mode,
    reaches everything the agent user can; in system mode it reaches objects that
    can't be listed, recorded against the unbounded node itself with op ``any``.
    """
    edge = store.edges[step.edge]
    if is_possible_send(edge):
        # A step that isn't analyzed may send data out, but nothing is known to be sent:
        # R7 reports it, not R6 or R4 (D-038).
        return []
    if edge["type"] == "sendsTo":
        # Outbound: no permission governs what a callout sends (rule R6).
        return [Contribution(edge["to"], "send", m, edge["confidence"]) for m in step.modes]
    unbounded = store.nodes[edge["to"]]["type"] == "unbounded"
    if edge["type"] in OPERATIONS and not unbounded:
        return [
            Contribution(edge["to"], OPERATIONS[edge["type"]], m, edge["confidence"])
            for m in step.modes
        ]
    # An unresolved data site keeps its operation; any other unbounded step may do anything.
    ops = [OPERATIONS[edge["type"]]] if edge["type"] in OPERATIONS else list(_NEEDS)
    found: list[Contribution] = []
    if USER in step.modes:
        for object_name in sorted(principal["objects"]):
            for op in ops:
                if granted_by(principal, object_name, op):
                    found.append(Contribution(f"object:{object_name}", op, USER, "unbounded"))
    for mode in step.modes:
        if mode in SYSTEM_MODES:
            found.append(Contribution(edge["to"], "any", mode, "unbounded"))
    return found


@dataclass(frozen=True)
class Candidate:
    """A path ending in one contribution."""

    edges: tuple[str, ...]
    contexts: tuple[str, ...]
    contribution: Contribution
    confidence: str
    assumed: bool
    """True if a context on the path rests on the agent runtime assumption."""

    @property
    def order(self) -> tuple[int, tuple[str, ...]]:
        """Shorter paths first, then by edge IDs, so the chosen witness is stable."""
        return len(self.edges), self.edges


def search(
    store: GraphStore, principal: Json, walk: AgentWalk, capped: set[State] | None = None
) -> list[Candidate]:
    """Breadth-first over (node, context) states, expanding each at most MAX_PATHS times.

    It never enumerates every path. Cycles are cut at the first repeated state. States
    reached again after their last expansion are added to ``capped``: paths through
    them weren't all listed.
    """
    found: list[Candidate] = []
    expansions: dict[State, int] = {}
    queue: deque[tuple[State, tuple[str, ...], tuple[str, ...], tuple[State, ...]]] = deque(
        [(walk.start, (), (), (walk.start,))]
    )
    while queue:
        state, edges, contexts, seen = queue.popleft()
        if expansions.get(state, 0) >= MAX_PATHS:
            if capped is not None:
                capped.add(state)
            continue
        expansions[state] = expansions.get(state, 0) + 1
        for step in walk.steps.get(state, []):
            path = (*edges, step.edge)
            if step.target is not None:
                if step.target in seen:
                    continue
                inner = contexts
                if step.target.node.startswith(("flow:", "apex:")):
                    inner = (*contexts, step.target.context)
                queue.append((step.target, path, inner, (*seen, step.target)))
            elif step.modes:
                confidences = [store.edges[e]["confidence"] for e in path]
                for item in contributions(store, principal, step):
                    found.append(
                        Candidate(
                            path,
                            contexts,
                            item,
                            weakest([*confidences, item.confidence]),
                            state.assumed,
                        )
                    )
    return sorted(found, key=lambda c: (c.order, c.contribution.mode, c.assumed))


class PathBook:
    """Paths referenced by reach entries or findings, by stable ID."""

    def __init__(self) -> None:
        self.paths: dict[str, Json] = {}

    def add(self, walk: AgentWalk, candidate: Candidate) -> str:
        """Store a witness path once, under an ID hashed from its content, and return the ID."""
        item = candidate.contribution
        key = canonical_json([walk.agent, list(candidate.edges), item.target, item.op, item.mode])
        path_id = "p:" + sha256_hex(key)[:24]
        self.paths[path_id] = {
            "id": path_id,
            "agent": walk.agent,
            "identity": walk.identity,
            "target": item.target,
            "op": item.op,
            "edges": list(candidate.edges),
            "contexts": list(candidate.contexts),
            "mode": item.mode,
            "confidence": candidate.confidence,
        }
        return path_id


def select(candidates: list[Candidate], mode: str, confidence: str) -> list[Candidate]:
    """The witness paths of one reach entry (ARCHITECTURE §5.3).

    First the shortest path whose operation runs in the entry's mode, preferring one
    with the entry's confidence; then the shortest path overall; then the rest, by
    length and edge IDs. One path per distinct edge sequence, at most MAX_PATHS.
    """
    ordered = sorted(candidates, key=lambda c: c.order)
    first = min(
        (c for c in ordered if c.contribution.mode == mode),
        key=lambda c: (c.confidence != confidence, c.order),
    )
    chosen = [first]
    for candidate in ordered:
        if len(chosen) >= MAX_PATHS:
            break
        if all(candidate.edges != c.edges for c in chosen):
            chosen.append(candidate)
    return chosen


def reach_for(
    store: GraphStore,
    principal: Json,
    walk: AgentWalk,
    candidates: list[Candidate],
    book: PathBook,
    capped: set[State] | None = None,
) -> list[Json]:
    """One entry per (target, operation). Modes come from the walk, never from the paths."""
    beyond = _reached_from(store, principal, walk, capped or set())
    modes: dict[tuple[str, str], dict[str, list[str]]] = {}
    for steps in walk.steps.values():
        for step in steps:
            if not step.modes:
                continue
            for item in contributions(store, principal, step):
                if item.op != "any":
                    slot = modes.setdefault((item.target, item.op), {})
                    slot.setdefault(item.mode, []).append(item.confidence)
    reach = []
    for (target, op), by_mode in sorted(modes.items()):
        mode = most_privileged(set(by_mode))
        if op == "send":
            # Nothing in the agent user's permissions limits what a callout sends.
            grants: list[str] = []
            basis = "escalation"
        else:
            store.node(target, "object", target.removeprefix("object:"))
            grants = granted_by(principal, target.removeprefix("object:"), op)
            basis = "escalation" if mode != USER else ("permission" if grants else "blocked")
        mine = [c for c in candidates if (c.contribution.target, c.contribution.op) == (target, op)]
        confidence = strongest(by_mode[mode])
        chosen = select(mine, mode, confidence)
        reach.append(
            {
                "agent": walk.agent,
                "identity": walk.identity,
                "target": target,
                "op": op,
                "mode": mode,
                "modes": sorted(by_mode),
                "basis": basis,
                "grantedBy": grants,
                "confidence": confidence,
                "paths": [book.add(walk, c) for c in chosen],
                "pathsTruncated": len({c.edges for c in mine}) > len(chosen)
                or (target, op) in beyond,
            }
        )
    return reach


def _reached_from(
    store: GraphStore, principal: Json, walk: AgentWalk, starts: set[State]
) -> set[tuple[str, str]]:
    """Every (target, operation) reachable from the given states."""
    found: set[tuple[str, str]] = set()
    seen = set(starts)
    queue = sorted(starts)
    while queue:
        for step in walk.steps.get(queue.pop(), []):
            if step.target is not None and step.target not in seen:
                seen.add(step.target)
                queue.append(step.target)
            elif step.target is None and step.modes:
                found.update((i.target, i.op) for i in contributions(store, principal, step))
    return found


def coverage_counts(sites: dict[str, Json | None]) -> Json:
    """Resolved and total sites; a site is resolved when it has no unresolved reason."""
    return {"resolved": sum(v is None for v in sites.values()), "total": len(sites)}
