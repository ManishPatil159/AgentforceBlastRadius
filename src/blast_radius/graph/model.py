"""Graph building blocks and the run-context rules (ARCHITECTURE §3, §5.1)."""

from __future__ import annotations

from dataclasses import dataclass

from blast_radius.common import Json, ScanError

# The context the Agentforce runtime invokes Flow actions in. No official source
# states it (SOURCES C5), so reach takes the most privileged value.
AGENT_RUNTIME_CONTEXT = "systemWithoutSharing"

USER = "user"
MODE_ORDER = (USER, "systemWithSharing", "systemWithoutSharing")
SYSTEM_MODES = frozenset(MODE_ORDER[1:])
# An unbounded step may run in either extreme, so both worst cases apply.
WORST_CASE = (USER, "systemWithoutSharing")

CONFIDENCE_ORDER = ("unbounded", "ai-resolved", "inferred", "declared")
OPERATIONS = {"reads": "R", "creates": "C", "updates": "U", "deletes": "D"}


def weakest(confidences: list[str]) -> str:
    """The least certain of the given confidence labels."""
    return min(confidences, key=CONFIDENCE_ORDER.index)


def strongest(confidences: list[str]) -> str:
    """The most certain of the given confidence labels."""
    return max(confidences, key=CONFIDENCE_ORDER.index)


def most_privileged(modes: set[str]) -> str:
    """The most privileged of the given run modes."""
    return max(modes, key=MODE_ORDER.index)


@dataclass(frozen=True, order=True)
class State:
    """One logic node in one run context.

    ``assumed`` is True when that context comes, directly or by inheritance, from
    :data:`AGENT_RUNTIME_CONTEXT`.
    """

    node: str
    context: str = ""
    assumed: bool = False
    entry: str = ""
    """The Apex entry class's API version band: "" (no Apex yet), "new" (67.0 or
    later) or "old" (66.0 or earlier). It decides ``apiDefault`` sites (§5.1)."""


def resolve_apex_context(rule: str, caller: State | None) -> tuple[str, bool]:
    """The context an Apex class runs in (§5.1 table 1). ``caller`` is None at an entry point."""
    if rule in MODE_ORDER:
        return rule, False
    if rule in ("apexInherited", "apexUndeclaredLegacy"):
        if caller is None:
            entry = "systemWithSharing" if rule == "apexInherited" else "systemWithoutSharing"
            return entry, False
        inherited = "systemWithSharing" if caller.context == USER else caller.context
        return inherited, caller.assumed
    raise ScanError(f"unknown Apex context rule {rule!r}")


_VERB = {"R": "read", "C": "create", "U": "edit", "D": "delete"}


def unbounded_reason(cause: str, ops: str, modes: set[str] | tuple[str, ...]) -> str:
    """One sentence: the cause and where, then what the step is treated as able to do."""
    if ops == "send":
        return f"{cause}, so this step is treated as able to send data to any endpoint."
    verbs = " or ".join(_VERB[o] for o in ops) if ops else "read or change"
    system = bool(SYSTEM_MODES.intersection(modes))
    if USER in modes and system:
        what = f"any object the agent user can {verbs}, and any object at all in system mode"
    elif system:
        what = "any object, in system mode, which the agent user's permissions don't limit"
    else:
        what = f"any object the agent user can {verbs}"
    return f"{cause}, so this step is treated as able to {verbs} {what}."


def resolve_flow_context(rule: str, caller: State | None) -> tuple[str, bool]:
    """The context a Flow runs in, and whether it rests on the runtime assumption.

    ``caller`` is None when an agent action invokes the Flow.
    """
    if rule == "inherit":
        if caller is None:
            return AGENT_RUNTIME_CONTEXT, True
        return caller.context, caller.assumed
    if rule == "unknown":
        return "systemWithoutSharing", False
    if rule in MODE_ORDER:
        return rule, False
    raise ScanError(f"unknown context rule {rule!r}")


class GraphStore:
    """Nodes and edges by stable ID. Adding the same one twice must agree."""

    def __init__(self) -> None:
        self.nodes: dict[str, Json] = {}
        self.edges: dict[str, Json] = {}

    def node(
        self,
        node_id: str,
        kind: str,
        label: str,
        source: Json | None = None,
        attrs: Json | None = None,
    ) -> str:
        """Add a node once and return its ID; a second add keeps the first."""
        if node_id not in self.nodes:
            self.nodes[node_id] = {
                "id": node_id,
                "type": kind,
                "label": label,
                "source": source,
                "attrs": attrs or {},
            }
        return node_id

    def edge(
        self,
        kind: str,
        source: str,
        target: str,
        *,
        discriminator: str | None = None,
        evidence: Json | None = None,
        confidence: str = "declared",
        reason: str | None = None,
        mode_reason: Json | None = None,
    ) -> str:
        """Add an edge once and return its stable ID, built from its kind, ends and discriminator."""
        edge_id = "|".join(p for p in (kind, source, target, discriminator) if p is not None)
        if edge_id not in self.edges:
            self.edges[edge_id] = {
                "id": edge_id,
                "type": kind,
                "from": source,
                "to": target,
                "modeReason": mode_reason,
                "effectiveModes": [],
                "confidence": confidence,
                "evidence": [evidence] if evidence else [],
                "reason": reason,
                "attrs": {},
            }
        return edge_id

    def add_modes(self, edge_id: str, modes: set[str]) -> None:
        """Add run modes to an edge, kept in privilege order."""
        edge = self.edges[edge_id]
        edge["effectiveModes"] = sorted(set(edge["effectiveModes"]) | modes, key=MODE_ORDER.index)
