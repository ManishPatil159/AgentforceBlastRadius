"""Stage 4: rules are plain functions, one module each (ARCHITECTURE §2.5).

R1, R2 and R4-R7 run per agent; R3 and R8 run once per agent user. R4 and R5 need the project
config: without it they are reported as "needs config", never as "nothing found".
"""

from __future__ import annotations

from dataclasses import dataclass

from blast_radius.common import Json
from blast_radius.graph.build import AgentWalk
from blast_radius.graph.model import weakest
from blast_radius.graph.reach import Candidate, PathBook

ALL_RULES = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8")
NEEDS_CONFIG = ("R4", "R5")
RULE_NAMES = {
    "R1": "System-mode escalation",
    "R2": "Destructive reach",
    "R3": "Over-privileged agent user",
    "R4": "Untrusted input to outbound",
    "R5": "Sensitive field exposure",
    "R6": "External reach",
    "R7": "Unresolved reach",
    "R8": "Shared agent user",
}
# A finding that rests on an unverified assumption is never more certain than this.
UNVERIFIED_CAP = "inferred"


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
    user: Json
    """This agent's user, from :func:`blast_radius.rules.usage.agent_users`."""
    config: Json | None = None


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
    permission_diff: Json | None = None,
) -> Json:
    """A finding with a stable ID, its witness paths and their evidence.

    A finding that depends on an unverified assumption is at most ``inferred``.
    """
    assumptions = depends_on(evidence)
    if assumptions:
        confidence = weakest([confidence, UNVERIFIED_CAP])
    return {
        "id": f"{rule}:{data.walk.agent}" + (f":{key}" if key else ""),
        "rule": rule,
        "severity": severity,
        "confidence": confidence,
        "agent": data.walk.agent,
        "agents": [data.walk.agent],
        "identity": data.walk.identity,
        "subject": subject,
        "title": title,
        "explanation": explanation,
        "dependsOn": assumptions,
        "paths": sorted({data.book.add(data.walk, c) for c in evidence}),
        "grantedBy": granted_by or [],
        "suppressed": None,
        "fix": {"summary": fix, "permissionDiff": permission_diff},
    }


def sharing_short(modes: set[str]) -> str:
    """``in system mode with sharing`` and the like, for system modes only (A2)."""
    if modes == {"systemWithSharing"}:
        return "in system mode with sharing"
    if modes == {"systemWithoutSharing"}:
        return "in system mode without sharing"
    return "in system mode, with or without sharing depending on the caller"


def sharing_effect(modes: set[str]) -> str:
    """What the agent user's permissions and record sharing still limit, as one sentence (A2)."""
    if modes == {"systemWithSharing"}:
        return (
            "With sharing, the agent user's object and field permissions are bypassed, but record "
            "sharing still applies."
        )
    if modes == {"systemWithoutSharing"}:
        return "Without sharing, neither the agent user's permissions nor record sharing limit it."
    return (
        "The agent user's object and field permissions are bypassed either way; record sharing "
        "applies only when it runs with sharing."
    )
