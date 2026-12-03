"""Stage 4: rules are plain functions, one module each. R3-R8 arrive in Milestone 6."""

from __future__ import annotations

from dataclasses import dataclass

from blast_radius.common import Json
from blast_radius.graph.build import AgentWalk
from blast_radius.graph.reach import Candidate, PathBook

ALL_RULES = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8")
EVALUATED_RULES = ("R1", "R2")


@dataclass
class RuleInput:
    """Everything a rule may read for one agent."""

    walk: AgentWalk
    principal: Json
    nodes: dict[str, Json]
    edges: dict[str, Json]
    reach: list[Json]
    candidates: list[Candidate]
    book: PathBook


def depends_on(candidates: list[Candidate]) -> list[str]:
    """A finding rests on the assumption only if all of its evidence does."""
    return ["AGENT_RUNTIME_CONTEXT"] if candidates and all(c.assumed for c in candidates) else []


def finding(
    data: RuleInput,
    rule: str,
    key: str,
    *,
    subject: str,
    severity: str,
    confidence: str,
    title: str,
    explanation: str,
    fix: str,
    evidence: list[Candidate],
    granted_by: list[str] | None = None,
) -> Json:
    """A finding with a stable ID, its witness paths and their evidence."""
    return {
        "id": f"{rule}:{data.walk.agent}:{key}",
        "rule": rule,
        "severity": severity,
        "confidence": confidence,
        "agent": data.walk.agent,
        "identity": data.walk.identity,
        "subject": subject,
        "title": title,
        "explanation": explanation,
        "dependsOn": depends_on(evidence),
        "paths": sorted({data.book.add(data.walk, c) for c in evidence}),
        "grantedBy": granted_by or [],
        "suppressed": None,
        "fix": {"summary": fix, "permissionDiff": None},
    }
