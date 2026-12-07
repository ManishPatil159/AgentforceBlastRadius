"""R7, unresolved reach: a reachable step whose target the tool couldn't resolve.

It is treated as the worst case (ARCHITECTURE §6.1). In system mode it may read or
change any object, whatever the agent user's permissions, so it is high (A7). An
action or Flow action call of a type that isn't analyzed may also send data out of
the org; R7 says so, and R6 doesn't fire for it (D-038).

One finding per distinct unresolved target (D-044): a managed or missing Flow, a missing
class, or an action target that isn't analyzed is one node, however many actions use it,
and the finding lists those actions and their topics. A step inside code, such as a
query built at runtime, is its own finding, for the Flow or class that owns it.
"""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.graph.model import MAY_SEND, SYSTEM_MODES, is_possible_send
from blast_radius.report_text import join_words, label_of, subject_words, target_fix
from blast_radius.rules import RuleInput, finding


def evaluate(data: RuleInput) -> list[Json]:
    """One finding per node that owns unresolved steps: a target, or the code it's in."""
    owners: dict[str, dict[str, set[str]]] = {}
    for steps in data.walk.steps.values():
        for step in steps:
            edge = data.edges[step.edge]
            if data.nodes[edge["to"]]["type"] == "unbounded":
                owners.setdefault(edge["from"], {}).setdefault(edge["id"], set()).update(step.modes)
    found = []
    for owner, edges in sorted(owners.items()):
        node = data.nodes[owner]
        system = any(SYSTEM_MODES.intersection(m) for m in edges.values())
        sends = [e for e in edges if is_possible_send(data.edges[e])]
        reasons = sorted({str(data.edges[e]["reason"]) for e in edges if e not in sends})
        if sends:
            reasons.append(MAY_SEND)
        target = node["type"] == "unresolvedTarget"
        if target:
            reasons.insert(0, _used_by(data, owner))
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
                fix=target_fix(node) if target else (_NOT_ANALYZED_FIX if sends else _RESOLVE_FIX),
                evidence=[c for c in data.candidates if c.edges[-1] in edges][:3],
            )
        )
    return found


def _used_by(data: RuleInput, target: str) -> str:
    """``Used by 3 actions in Case Management and Order Inquiries: …``."""
    topic_of = {
        e["to"]: data.nodes[e["from"]]["label"]
        for e in data.edges.values()
        if e["type"] == "hasAction" and data.nodes[e["from"]]["type"] == "topic"
    }
    # This agent's own steps only: another agent's actions are in its own finding.
    mine = {step.edge for steps in data.walk.steps.values() for step in steps}
    callers = sorted(
        {
            data.edges[e]["from"]
            for e in mine
            if data.edges[e]["to"] == target and data.edges[e]["type"] in ("invokes", "calls")
        }
    )
    actions = [c for c in callers if data.nodes[c]["type"] == "action"]
    logic = [c for c in callers if c not in actions]
    parts = []
    if actions:
        names = [
            f"{topic_of[a]} › {data.nodes[a]['label']}"
            if a in topic_of
            else str(data.nodes[a]["label"])
            for a in actions
        ]
        topics = sorted({str(topic_of[a]) for a in actions if a in topic_of})
        where = f" in {join_words(topics)}" if topics else ""
        count = len(actions)
        parts.append(
            f"Used by {count} action{'s' if count != 1 else ''}{where}: {', '.join(names)}."
        )
    if logic:
        parts.append(f"Called by {join_words([label_of(data.nodes, c) for c in logic])}.")
    return " ".join(parts)


_RESOLVE_FIX = (
    "Make the target fixed, or restrict it to an allow-list, and enforce user mode "
    "(for a query, pass AccessLevel.USER_MODE)."
)
_NOT_ANALYZED_FIX = (
    "Review by hand what it reads, changes and sends, and where. Where you can, use a Flow or "
    "Apex action that runs in user mode instead."
)
