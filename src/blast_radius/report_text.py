"""Small wording helpers shared by the rules and the report."""

from __future__ import annotations

from blast_radius.common import Json
from blast_radius.graph.model import action_type_label

KIND_WORDS = {
    "flow": "Flow",
    "apexClass": "Apex class",
    "action": "Action",
    "topic": "Subagent",
    "agent": "Agent",
    "object": "Object",
    "endpoint": "Endpoint",
}


def join_words(items: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


MANAGED_FLOW = "Managed Flow"
TEMPLATE_HINT = (
    "Installed without a package name, which suggests a Salesforce template "
    "(unverified, SOURCES C31)."
)


def target_kind(node: Json) -> str:
    """What an unresolved target is, as people say it: ``Managed Flow``, ``Standard action``."""
    attrs = node["attrs"]
    kind = attrs.get("kind")
    if kind == "managedFlow":
        return MANAGED_FLOW
    if kind == "missingFlow":
        return "Flow"
    if kind == "missingClass":
        return "Apex class"
    return action_type_label(attrs.get("targetType"), flow=bool(attrs.get("flowAction")))


def namespace_words(node: Json) -> str:
    """``SvcCopilotTmpl namespace``: what a managed Flow is known by, as a fact (D-045)."""
    namespace = node["attrs"].get("namespace")
    return f"{namespace} namespace" if namespace else "no namespace"


def origin_note(node: Json) -> str:
    """Where a managed Flow comes from, as far as its records say."""
    package = node["attrs"].get("package")
    return f"Installed from the package {package}." if package else TEMPLATE_HINT


def managed_fix(namespace: str, count: int = 1) -> str:
    """The fix for one managed Flow, or for ``count`` of them from one namespace."""
    if count == 1:
        return (
            f"Managed Flow from the {namespace} namespace, without readable source: confirm the "
            "agent needs it, or replace it with your own Flow in user mode."
        )
    return (
        f"Managed Flows from the {namespace} namespace, without readable source: confirm the "
        "agent needs them, or replace them with your own Flows in user mode."
    )


def target_fix(node: Json) -> str:
    """What to do about a target the tool can't follow. Never "restrict the runtime target"."""
    kind = node["attrs"].get("kind")
    name = str(node["label"])
    if kind == "managedFlow":
        return managed_fix(str(node["attrs"].get("namespace") or "no"))
    if kind == "missingFlow":
        return f"Flow {name} isn't in the org, so the step fails when it runs: remove it, or point it at a Flow that exists."
    if kind == "missingClass":
        return (
            f"The source of Apex class {name} can't be read (a managed class, or one the org "
            "doesn't have): confirm the agent needs it, or replace it with your own class in user mode."
        )
    return (
        "Review by hand what it reads, changes and sends, and where. Where you can, use a Flow or "
        "Apex action that runs in user mode instead."
    )


def label_of(nodes: dict[str, Json], node_id: str) -> str:
    """A node's name as people write it: the API name for logic and data, the label for agents."""
    node = nodes.get(node_id)
    if node is None:
        return node_id.split(":", 1)[-1]
    if node["type"] in ("agent", "endpoint", "unresolvedTarget"):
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
    if node["type"] == "unresolvedTarget":
        return f"{target_kind(node)} {label_of(nodes, node_id)}"
    return f"{KIND_WORDS.get(node['type'], node['type'])} {label_of(nodes, node_id)}"
