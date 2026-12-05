"""Small wording helpers shared by the rules and the report."""

from __future__ import annotations

from blast_radius.common import Json

KIND_WORDS = {
    "flow": "Flow",
    "apexClass": "Apex class",
    "action": "Action",
    "topic": "Topic",
    "agent": "Agent",
    "object": "Object",
    "endpoint": "Endpoint",
}


def join_words(items: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def label_of(nodes: dict[str, Json], node_id: str) -> str:
    """A node's name as people write it: the API name for logic and data, the label for agents."""
    node = nodes.get(node_id)
    if node is None:
        return node_id.split(":", 1)[-1]
    if node["type"] in ("agent", "endpoint"):
        return str(node["label"])
    return node_id.split(":", 1)[1]
