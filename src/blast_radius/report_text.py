"""Small wording helpers shared by the rules and the report."""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.graph.model import action_type_label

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
    if node["type"] == "action":
        # "Track Order Shipment (External Service)": readable, and says what it calls.
        return f"{node['label']} ({action_type_label(node['attrs'].get('targetType'))})"
    return node_id.split(":", 1)[1]


def subject_words(nodes: dict[str, Json], node_id: str) -> str:
    """``Apex class CaseTagger``; an action's readable name already says what it is."""
    node = nodes[node_id]
    if node["type"] == "action":
        return label_of(nodes, node_id)
    return f"{KIND_WORDS.get(node['type'], node['type'])} {label_of(nodes, node_id)}"
