"""R5, sensitive field exposure: a step reads the object of a sensitive field in system mode.

Sensitive fields come from the project config. Field-level reach isn't analyzed
yet, so a system-mode read of the object counts as a read of the field: an upper
bound, as everywhere in reach.
"""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.config import sensitive_fields
from blast_radius.graph.model import SYSTEM_MODES
from blast_radius.report_text import join_words, label_of
from blast_radius.rules import RuleInput, finding, sharing_short


def evaluate(data: RuleInput) -> list[Json]:
    """One finding per sensitive field whose object the agent reads in system mode."""
    if data.config is None:
        return []
    found = []
    for field in sensitive_fields(data.config):
        object_id = f"object:{field.split('.')[0]}"
        evidence = [
            c
            for c in data.candidates
            if (c.contribution.target, c.contribution.op) == (object_id, "R")
            and c.contribution.mode in SYSTEM_MODES
        ]
        if not evidence:
            continue
        readers = sorted({data.edges[c.edges[-1]]["from"] for c in evidence})
        modes = {c.contribution.mode for c in evidence}
        found.append(
            finding(
                data,
                "R5",
                f"field:{field}",
                subject=object_id,
                severity="high",
                confidence=min(
                    (c.confidence for c in evidence),
                    key=("unbounded", "ai-resolved", "inferred", "declared").index,
                ),
                title=f"Sensitive field {field} can be read in system mode",
                explanation=(
                    f"The config marks {field} sensitive. "
                    f"{join_words([label_of(data.nodes, r) for r in readers])} "
                    f"{'reads' if len(readers) == 1 else 'read'} {object_id.split(':')[1]} "
                    f"{sharing_short(modes)}, so field-level security doesn't protect the field. "
                    "Field-level reach isn't analyzed yet, so any such read counts."
                ),
                fix="Read the object in user mode, and select the sensitive field only where it's needed.",
                evidence=evidence[:3],
            )
        )
    return found
