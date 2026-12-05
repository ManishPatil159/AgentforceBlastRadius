"""R8, shared agent user: two or more agents run as the same user.

Each then carries every grant the others need, and a fix to the user's permissions
changes all of them. Agents are grouped by user ID (ARCHITECTURE §4).
"""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.graph.build import AgentWalk
from blast_radius.graph.reach import Candidate, Contribution, PathBook
from blast_radius.report_text import join_words, label_of


def evaluate(
    walks: list[AgentWalk], users: list[Json], nodes: dict[str, Json], book: PathBook
) -> list[Json]:
    """One finding per agent user that more than one analyzed agent runs as."""
    by_agent = {w.agent: w for w in walks}
    found = []
    for user in users:
        if len(user["agents"]) < 2:
            continue
        mine = [by_agent[a] for a in user["agents"]]
        first = mine[0]
        names = [label_of(nodes, w.agent) for w in mine]
        paths = sorted(
            book.add(
                w,
                Candidate(
                    (f"runsAs|{w.agent}|{w.identity}",),
                    (),
                    Contribution(w.identity, "R", "user", "declared"),
                    "declared",
                    False,
                ),
            )
            for w in mine
        )
        found.append(
            {
                "id": "R8:agents:" + ",".join(w.agent.removeprefix("agent:") for w in mine),
                "rule": "R8",
                "severity": "medium",
                "confidence": "declared",
                "agent": first.agent,
                "agents": [w.agent for w in mine],
                "identity": first.identity,
                "subject": first.identity,
                "title": f"{join_words(names)} share one agent user",
                "explanation": _explanation(names, user["permissionSets"]),
                "dependsOn": [],
                "paths": paths,
                "grantedBy": user["permissionSets"],
                "suppressed": None,
                "fix": {
                    "summary": (
                        "Give each agent its own agent user, with a permission set granting only "
                        "what its actions use."
                    ),
                    "permissionDiff": None,
                },
            }
        )
    return found


def _explanation(names: list[str], permission_sets: list[str]) -> str:
    """Two agents: "the other" and "both"; three or more: "the others" and "all of them"."""
    two = len(names) == 2
    need = "the other needs" if two else "the others need"
    changes = "both" if two else "all of them"
    return (
        f"{join_words(names)} run as the same agent user, so each can use every grant {need}, "
        f"and removing a grant changes {changes}. Its permission sets: {', '.join(permission_sets)}."
    )
