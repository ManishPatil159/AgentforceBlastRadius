"""R7, unresolved reach: a reachable step whose target the tool couldn't resolve.

It is treated as the worst case (ARCHITECTURE §6.1). In system mode it may read or
change any object, whatever the agent user's permissions, so it is high (A7). An
action or Flow action call of a type that isn't analyzed may also send data out of
the org; R7 says so, and R6 doesn't fire for it (D-038).
"""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.graph.model import MAY_SEND, SYSTEM_MODES, is_possible_send
from blast_radius.report_text import subject_words
from blast_radius.rules import RuleInput, finding


def evaluate(data: RuleInput) -> list[Json]:
    """One finding per node that owns unresolved steps."""
    owners: dict[str, dict[str, set[str]]] = {}
    for steps in data.walk.steps.values():
        for step in steps:
            edge = data.edges[step.edge]
            if data.nodes[edge["to"]]["type"] == "unbounded":
                owners.setdefault(edge["from"], {}).setdefault(edge["id"], set()).update(step.modes)
    found = []
    for owner, edges in sorted(owners.items()):
        system = any(SYSTEM_MODES.intersection(m) for m in edges.values())
        sends = [e for e in edges if is_possible_send(data.edges[e])]
        reasons = sorted({str(data.edges[e]["reason"]) for e in edges if e not in sends})
        if sends:
            reasons.append(MAY_SEND)
        found.append(
            finding(
                data,
                "R7",
                owner,
                subject=owner,
                severity="high" if system else "medium",
                confidence="unbounded",
                title=f"Unresolved reach: {subject_words(data.nodes, owner)}",
                explanation=" ".join(reasons),
                fix=_NOT_ANALYZED_FIX if sends else _RESOLVE_FIX,
                evidence=[c for c in data.candidates if c.edges[-1] in edges][:3],
            )
        )
    return found


_RESOLVE_FIX = (
    "Make the target fixed, or restrict it to an allow-list, and enforce user mode "
    "(for a query, pass AccessLevel.USER_MODE)."
)
_NOT_ANALYZED_FIX = (
    "Review by hand what it reads, changes and sends, and where. Where you can, use a Flow or "
    "Apex action that runs in user mode instead."
)
