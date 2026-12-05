"""R7, unresolved reach: a reachable step whose target the tool couldn't resolve.

It is treated as the worst case (ARCHITECTURE §6.1). In system mode it may read or
change any object, whatever the agent user's permissions, so it is high (A7).
"""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.graph.model import SYSTEM_MODES
from blast_radius.report_text import KIND_WORDS, label_of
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
        kind = KIND_WORDS.get(data.nodes[owner]["type"], data.nodes[owner]["type"])
        reasons = sorted({str(data.edges[e]["reason"]) for e in edges})
        found.append(
            finding(
                data,
                "R7",
                owner,
                subject=owner,
                severity="high" if system else "medium",
                confidence="unbounded",
                title=f"Unresolved reach: {kind} {label_of(data.nodes, owner)}",
                explanation=" ".join(reasons),
                fix=(
                    "Make the target fixed, or restrict it to an allow-list, and enforce user mode "
                    "(for a query, pass AccessLevel.USER_MODE)."
                ),
                evidence=[c for c in data.candidates if c.edges[-1] in edges][:3],
            )
        )
    return found
