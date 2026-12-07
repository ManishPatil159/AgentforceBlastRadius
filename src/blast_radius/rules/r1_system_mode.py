"""R1, system-mode escalation: a reachable step runs, or may run, in system mode.

One finding per Flow, Apex class or other node that owns such a step.
"""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.graph.model import OPERATIONS, SYSTEM_MODES, weakest
from blast_radius.graph.reach import Candidate
from blast_radius.report_text import join_words, subject_words, target_fix
from blast_radius.rules import RuleInput, finding, sharing_effect, sharing_short

_VERBS = {"R": "reads", "C": "creates", "U": "edits", "D": "deletes"}
_OP_ORDER = "DUCR"
_USER_MODE_FLOW = (
    "If this Flow doesn't need elevated access, set its run context to User Context–Enforces User "
    "Permissions (runInMode UserMode, API 68.0 or later)."
)


_REVIEW_FIX = (
    "Review this step by hand. Make sure its database operations enforce user mode unless "
    "elevated access is really needed."
)


def evaluate(data: RuleInput) -> list[Json]:
    """One finding per node that owns a reachable step running, or maybe running, in system mode."""
    owners: dict[str, set[str]] = {}
    modes: dict[str, set[str]] = {}
    for steps in data.walk.steps.values():
        for step in steps:
            edge = data.edges[step.edge]
            # Outbound steps are R6's; R1 is about data reach. A step the tool doesn't
            # analyze is R7's alone (D-038).
            system = SYSTEM_MODES.intersection(step.modes)
            if _unknown_managed(data.nodes[edge["from"]]):
                continue
            if system and edge["type"] != "sendsTo" and not edge["attrs"].get("notAnalyzed"):
                owners.setdefault(edge["from"], set()).add(step.edge)
                modes.setdefault(edge["from"], set()).update(system)
    return [
        _finding(data, owner, edge_ids, modes[owner]) for owner, edge_ids in sorted(owners.items())
    ]


def _unknown_managed(node: Json) -> bool:
    """A managed Flow whose recorded run mode isn't system: R7's alone (D-044).

    Its steps are still the worst case for reach; R1 reports a managed Flow only when
    FlowVersionView says it runs in system mode.
    """
    attrs = node["attrs"]
    return attrs.get("kind") == "managedFlow" and not attrs.get("knownSystem")


def _finding(data: RuleInput, owner: str, edge_ids: set[str], modes: set[str]) -> Json:
    node = data.nodes[owner]
    who = subject_words(data.nodes, owner)

    def unresolved(edge_id: str) -> bool:
        return bool(data.nodes[data.edges[edge_id]["to"]]["type"] == "unbounded")

    ops_by_object: dict[str, set[str]] = {}
    for e in edge_ids:
        if data.edges[e]["type"] in OPERATIONS and not unresolved(e):
            target = data.edges[e]["to"].split(":", 1)[1]
            ops_by_object.setdefault(target, set()).add(OPERATIONS[data.edges[e]["type"]])
    known = [
        f"{join_words([_VERBS[o] for o in _OP_ORDER if o in ops])} {target}"
        for target, ops in sorted(ops_by_object.items())
    ]
    unknown = sorted({str(data.edges[e]["reason"]) for e in edge_ids if unresolved(e)})
    sentences = []
    if known:
        sentences.append(
            f"{who} runs steps {sharing_short(modes)}: it {join_words(known)}. "
            f"{sharing_effect(modes)}"
        )
    if unknown:
        if not known:
            sentences.append(f"{who} runs {sharing_short(modes)}. {sharing_effect(modes)}")
        sentences.append(" ".join(unknown))
    writes = any(data.edges[e]["type"] != "reads" for e in edge_ids)
    # An unresolved system-mode step may read or change any object (A7).
    evidence = _evidence(data, edge_ids)
    if evidence and all(c.assumed for c in evidence):
        sentences.append(
            "This rests on an unverified assumption: no Salesforce source says whether a Flow "
            "the agent starts in its default run context gets system or user mode, so the tool "
            "takes system mode, the riskier case (SOURCES C5)."
        )
    return finding(
        data,
        "R1",
        owner,
        subject=owner,
        severity="high" if writes or unknown else "medium",
        confidence=_confidence(evidence, unknown),
        title=f"{'System-mode' if known else 'Unresolved system-mode'} step: {who}",
        explanation=" ".join(sentences),
        fix=(
            _USER_MODE_FLOW
            if node["type"] == "flow" and known
            else target_fix(node)
            if node["type"] == "unresolvedTarget"
            else _REVIEW_FIX
        ),
        evidence=evidence,
    )


def _confidence(evidence: list[Candidate], unknown: list[str]) -> str:
    """Unbounded if a step is unresolved, else the weakest confidence on its paths."""
    if unknown or not evidence:
        return "unbounded"
    return weakest([c.confidence for c in evidence])


def _evidence(data: RuleInput, edge_ids: set[str]) -> list[Candidate]:
    """Per step, its system-mode path: declared paths before assumed ones, then the first found."""
    evidence = []
    for edge_id in sorted(edge_ids):
        matches = [
            c
            for c in data.candidates
            if c.edges[-1] == edge_id and c.contribution.mode in SYSTEM_MODES
        ]
        if matches:
            evidence.append(min(matches, key=lambda c: (c.assumed, c.order)))
    return evidence
