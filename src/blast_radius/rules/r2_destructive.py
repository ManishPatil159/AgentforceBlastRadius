"""R2, destructive reach: the agent can delete records, or its user has Modify All."""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.graph.reach import Candidate, Contribution
from blast_radius.rules import RuleInput, finding


def evaluate(data: RuleInput) -> list[Json]:
    """R2: one finding per object the agent can delete, and one per Modify All grant."""
    return [*_delete_reach(data), *_modify_all(data)]


def _delete_reach(data: RuleInput) -> list[Json]:
    findings = []
    for entry in data.reach:
        if entry["op"] != "D" or entry["basis"] == "blocked":
            continue
        name = entry["target"].split(":", 1)[1]
        # The evidence is the paths that achieve the reach mode with the best confidence,
        # so a declared delete isn't weakened by an unanalyzed one.
        evidence = [
            c
            for c in data.candidates
            if (c.contribution.target, c.contribution.op) == (entry["target"], "D")
            and c.contribution.mode == entry["mode"]
            and c.confidence == entry["confidence"]
        ][:3]
        certain = entry["confidence"] != "unbounded"
        if entry["basis"] == "escalation":
            how = "A step in system mode deletes them, so the agent user's permissions don't limit it."
        elif certain:
            how = "A step in user mode deletes them, with the agent user's own Delete permission."
        else:
            how = (
                "No analyzed step deletes them. But the agent user may delete them, and a step that "
                "couldn't be analyzed may use that permission."
            )
        findings.append(
            finding(
                data,
                "R2",
                f"{entry['target']}:D",
                subject=entry["target"],
                severity="high",
                confidence=entry["confidence"],
                title=f"Agent {'can' if certain else 'may be able to'} delete {name} records",
                explanation=f"The agent {'can' if certain else 'may be able to'} delete {name} records. {how}",
                fix=(
                    "Confirm that the agent needs to delete these records. If not, change or remove the "
                    "step. Removing the Delete permission alone doesn't stop a system-mode delete."
                ),
                evidence=evidence,
                granted_by=entry["grantedBy"],
            )
        )
    return findings


def _modify_all(data: RuleInput) -> list[Json]:
    runs_as = f"runsAs|{data.walk.agent}|{data.walk.identity}"
    grants = [
        (
            f"object:{name}:modifyAll",
            f"object:{name}",
            f"Modify All on {name}",
            permissions["modifyAll"],
        )
        for name, permissions in sorted(data.principal["objects"].items())
        if permissions.get("modifyAll")
    ]
    if data.principal["system"]["modifyAllData"]:
        grants.append(
            (
                "system:modifyAllData",
                data.walk.identity,
                "Modify All Data",
                data.principal["system"]["modifyAllData"],
            )
        )
    findings = []
    for key, subject, label, names in grants:
        evidence = Candidate(
            (runs_as,), (), Contribution(subject, "D", "user", "declared"), "declared", False
        )
        findings.append(
            finding(
                data,
                "R2",
                key,
                subject=subject,
                severity="high",
                confidence="declared",
                title=f"Agent user has {label}",
                explanation=f"The agent user has {label}, which includes deleting records. Granted by: {', '.join(names)}.",
                fix=f"Remove {label} unless the agent needs it.",
                evidence=[evidence],
                granted_by=names,
            )
        )
    return findings
