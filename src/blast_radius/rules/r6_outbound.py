"""R6, external reach: the agent can send data out of the org.

High when the logic that sends also reads data in system mode: that data isn't
limited by the agent user's permissions, and once it leaves the org nothing in
Salesforce limits it either.
"""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.graph.model import SYSTEM_MODES
from blast_radius.graph.reach import Candidate
from blast_radius.report_text import join_words, label_of
from blast_radius.rules import RuleInput, finding, sharing_short

ENDPOINT_KINDS = {
    "namedCredential": "named credential",
    "url": "URL",
    "externalService": "External Service",
    "mcp": "MCP server",
    "email": "email",
}


def endpoint_words(nodes: dict[str, Json], endpoint: str) -> str:
    """``Billing_API (a named credential)``, or what an unresolved endpoint is."""
    if nodes[endpoint]["type"] == "unbounded":
        return "an endpoint chosen at runtime"
    kind = endpoint.split(":")[1]
    return f"{label_of(nodes, endpoint)} (a {ENDPOINT_KINDS.get(kind, kind)})"


def evaluate(data: RuleInput) -> list[Json]:
    """One finding per endpoint the agent can send data to."""
    found = []
    for entry in data.reach:
        if entry["op"] != "send":
            continue
        endpoint = entry["target"]
        send_edges = {
            s.edge
            for steps in data.walk.steps.values()
            for s in steps
            if data.edges[s.edge]["type"] == "sendsTo" and data.edges[s.edge]["to"] == endpoint
        }
        senders = sorted({data.edges[e]["from"] for e in send_edges})
        reads: dict[str, set[str]] = {}
        for steps in data.walk.steps.values():
            for step in steps:
                edge = data.edges[step.edge]
                system = SYSTEM_MODES.intersection(step.modes)
                if edge["from"] in senders and edge["type"] == "reads" and system:
                    reads.setdefault(edge["id"], set()).update(system)
        sender_words = join_words([label_of(data.nodes, s) for s in senders])
        where = endpoint_words(data.nodes, endpoint)
        if reads:
            objects = sorted({label_of(data.nodes, data.edges[e]["to"]) for e in reads})
            modes = set().union(*reads.values())
            explanation = (
                f"{sender_words} reads {join_words(objects)} {sharing_short(modes)}, then sends "
                f"data to {where}. Any {join_words(objects)} record "
                f"{'in the org' if modes == {'systemWithoutSharing'} else 'the sharing model allows'} "
                "can be sent out, whatever the agent user may see: no permission limits what a "
                "callout sends, and once the data leaves the org nothing in Salesforce does."
            )
        else:
            explanation = (
                f"{sender_words} sends data to {where}. The data leaves the org, and no "
                "permission limits what a callout sends."
            )
        evidence: list[Candidate] = [c for c in data.candidates if c.edges[-1] in send_edges][
            :3
        ] + [
            c
            for c in data.candidates
            if c.edges[-1] in reads and c.contribution.mode in SYSTEM_MODES
        ][:3]
        found.append(
            finding(
                data,
                "R6",
                f"{endpoint}:send",
                subject=endpoint,
                severity="high" if reads else "medium",
                confidence=entry["confidence"],
                title=f"Data leaves the org: {sender_words} sends to {label_of(data.nodes, endpoint)}",
                explanation=explanation,
                fix=(
                    "Query in user mode, send only the fields the endpoint needs, and confirm the "
                    "endpoint is approved for this data."
                ),
                evidence=evidence,
            )
        )
    return found
