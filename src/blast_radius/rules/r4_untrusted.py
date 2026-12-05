"""R4, untrusted input to outbound: one agent takes untrusted input, can read sensitive
data and can send data out of the org.

The chat is always untrusted input for a Service Agent; the config can name more
(for example Web-to-Lead data in Lead). Sensitive data comes from the config.
"""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.config import sensitive_fields, untrusted_inputs
from blast_radius.graph.reach import Candidate
from blast_radius.report_text import join_words, label_of
from blast_radius.rules import RuleInput, finding
from blast_radius.rules.r6_outbound import endpoint_words


def evaluate(data: RuleInput) -> list[Json]:
    """At most one finding per agent."""
    if data.config is None:
        return []
    readable = {r["target"] for r in data.reach if r["op"] == "R" and r["basis"] != "blocked"}
    sends = [r for r in data.reach if r["op"] == "send"]
    sensitive = [
        f for f in sensitive_fields(data.config) if f"object:{f.split('.')[0]}" in readable
    ]
    if not sends or not sensitive:
        return []
    inputs = ["the chat"] + [
        f"{i['source']} data in {i['object']}"
        for i in untrusted_inputs(data.config)
        if f"object:{i['object']}" in readable
    ]
    sensitive_objects = {f"object:{f.split('.')[0]}" for f in sensitive}
    evidence: list[Candidate] = [c for c in data.candidates if c.contribution.op == "send"][:2] + [
        c
        for c in data.candidates
        if c.contribution.op == "R" and c.contribution.target in sensitive_objects
    ][:2]
    endpoints = join_words([endpoint_words(data.nodes, r["target"]) for r in sends])
    return [
        finding(
            data,
            "R4",
            "",
            subject=data.walk.agent,
            severity="high",
            confidence="declared"
            if all(r["confidence"] != "unbounded" for r in sends)
            else "unbounded",
            title=f"Untrusted input can reach {join_words([label_of(data.nodes, r['target']) for r in sends])}",
            explanation=(
                f"This agent takes untrusted input ({join_words(inputs)}), can read sensitive data "
                f"({join_words(sensitive)}) and can send data to {endpoints}. Instructions hidden "
                "in that input could make it send the sensitive data out of the org."
            ),
            fix=(
                "Separate the actions that read sensitive data from the ones that send data out, "
                "or send only fixed, non-sensitive fields."
            ),
            evidence=evidence,
        )
    ]
