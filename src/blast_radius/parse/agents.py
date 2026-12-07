"""Agents, their active version, and that version's topics, actions and targets.

The planner bundle is the only agent source read so far (D-023). Anything in it
that isn't understood is reported as unsupported, so the graph can treat it as
unbounded instead of dropping it.
"""

from __future__ import annotations

import json
import re

from blast_radius.common import Json, ScanError
from blast_radius.extract.snapshot import Snapshot
from blast_radius.parse import xml

# Observed in a real org (SOURCES C4). Other values aren't known yet.
SERVICE_AGENT_TYPE = "EinsteinServiceAgent"

# API names, and the namespace__Name form of managed components.
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")

_PLANNER_KNOWN = {
    "description",
    "localTopicLinks",
    "localTopics",
    "localActionLinks",
    "localActions",
    "masterLabel",
    "plannerType",
}
_TOPIC_KNOWN = {
    "aiPluginUtterances",
    "canEscalate",
    "description",
    "developerName",
    "fullName",
    "genAiPluginInstructions",
    "language",
    "localActionLinks",
    "localActions",
    "localDeveloperName",
    "masterLabel",
    "pluginType",
    "scope",
}


def _schema_folder(topic: str | None, topic_folder: str | None, element: xml.Element) -> str | None:
    """``<topic developer name>/<action developer name>``: where its schemas are retrieved."""
    action = xml.child_text(element, "developerName")
    if topic is None or not topic_folder or not action:
        return None
    if not NAME.fullmatch(topic_folder) or not NAME.fullmatch(action):
        return None
    return f"{topic_folder}/{action}"


def require_name(value: str | None, what: str, path: str) -> str:
    """``value`` if it is a valid API name; otherwise fail, naming the field and file."""
    if value is None or not NAME.fullmatch(value):
        raise ScanError(f"{path}: {what} is missing or isn't a valid name")
    return value


def parse_agents(snapshot: Snapshot) -> Json:
    """The agents in the snapshot, with the active version's topics and actions."""
    definitions = snapshot.records("BotDefinition")
    versions = snapshot.records("BotVersion")
    described = {
        require_name(d.get("DeveloperName"), "DeveloperName", "records/BotDefinition.json")
        for d in definitions
    }
    for path in snapshot.find("bots", ".bot-meta.xml"):
        name = path.split("/")[2]
        if name not in described:
            raise ScanError(
                f"{path}: no BotDefinition record for this agent, so the records are incomplete"
            )
    return {
        "agents": [
            _agent(snapshot, d, versions)
            for d in sorted(definitions, key=lambda d: str(d["DeveloperName"]))
        ]
    }


def _agent(snapshot: Snapshot, definition: Json, versions: list[Json]) -> Json:
    name = str(definition["DeveloperName"])
    mine = sorted(
        (v for v in versions if v.get("BotDefinitionId") == definition.get("Id")),
        key=lambda v: str(v.get("DeveloperName")),
    )
    active = [str(v["DeveloperName"]) for v in mine if v.get("Status") == "Active"]
    agent: Json = {
        "name": name,
        "label": str(definition.get("MasterLabel") or name),
        "agentType": definition.get("AgentType"),
        "botUserId": definition.get("BotUserId"),
        "analyzed": False,
        "notAnalyzedReason": None,
        "activeVersion": None,
        "inactiveVersions": [str(v["DeveloperName"]) for v in mine if v.get("Status") != "Active"],
        "source": None,
        "topics": [],
        "actions": [],
        "unsupported": [],
    }
    if definition.get("AgentType") != SERVICE_AGENT_TYPE:
        agent["notAnalyzedReason"] = (
            f"agent type {definition.get('AgentType')!r} isn't a Service Agent, or isn't recognised: "
            "not analyzed in v0.1"
        )
        return agent
    if not active:
        agent["notAnalyzedReason"] = "no active version"
        return agent
    if len(active) > 1:
        raise ScanError(f"agent {name}: more than one active version")
    if not definition.get("BotUserId"):
        raise ScanError(f"agent {name}: the Service Agent's running user can't be resolved")

    version = require_name(active[0], "version name", "records/BotVersion.json")
    version_path = f"metadata/bots/{name}/{version}.botVersion-meta.xml"
    version_root = xml.parse(snapshot.text(version_path), version_path, "BotVersion")
    planners = [
        xml.child_text(link, "genAiPlannerName")
        for link in xml.children(version_root, "conversationDefinitionPlanners")
    ]
    if len(planners) != 1:
        raise ScanError(f"{version_path}: expected exactly one planner")
    planner = require_name(planners[0], "genAiPlannerName", version_path)
    path = f"metadata/genAiPlannerBundles/{planner}/{planner}.genAiPlannerBundle"
    if path not in snapshot.files:
        raise ScanError(
            f"agent {name}: the planner bundle {planner} isn't in the snapshot. "
            "Reading Agent Script instead isn't supported yet."
        )
    agent.update(analyzed=True, activeVersion=version, source={"file": path, "line": 1})
    _read_planner(snapshot, path, agent)
    return agent


def _unsupported(
    agent: Json, owner: str | None, element: xml.Element, path: str, reason: str
) -> None:
    """``owner`` is a topic's local name, or None for the agent itself."""
    agent["unsupported"].append(
        {"topic": owner, "file": path, "line": xml.line(element), "reason": reason}
    )


def _read_planner(snapshot: Snapshot, path: str, agent: Json) -> None:
    """Fill ``agent`` with the planner bundle's topics, actions and unsupported parts."""
    reader = _PlannerReader(path, agent)
    for element in xml.children(xml.parse(snapshot.text(path), path, "GenAiPlannerBundle")):
        reader.planner_element(element)
    reader.check_links()
    folder = path.rsplit("/", 1)[0]
    for action in agent["actions"]:
        where = action.pop("schemaFolder")
        action["schemaObjects"] = (
            _schema_objects(snapshot, f"{folder}/localActions/{where}") if where else []
        )
    agent["topics"].sort(key=lambda t: t["name"])
    agent["actions"].sort(key=lambda a: (a["topic"] or "", a["name"]))
    agent["unsupported"].sort(key=lambda u: (u["file"], u["line"], u["reason"]))


# A schema parameter that holds one record of a named object (SOURCES C32).
_RECORD_TYPE = "lightning__recordInfoType"


def _schema_objects(snapshot: Snapshot, folder: str) -> list[Json]:
    """The objects an action's input and output schemas name, as retrieved (D-045).

    Display only: a schema describes what the action takes and returns, not what its
    target reads or writes. A file that isn't there, isn't JSON or names no valid
    object adds nothing.
    """
    found = []
    for side in ("input", "output"):
        path = f"{folder}/{side}/schema.json"
        if path not in snapshot.files:
            continue
        try:
            data = json.loads(snapshot.text(path))
        except ValueError:
            continue
        properties = data.get("properties") if isinstance(data, dict) else None
        if not isinstance(properties, dict):
            continue
        for parameter, prop in sorted(properties.items()):
            if not isinstance(prop, dict) or prop.get("lightning:type") != _RECORD_TYPE:
                continue
            info = prop.get("lightning:sObjectInfo")
            name = info.get("apiName") if isinstance(info, dict) else None
            if isinstance(name, str) and NAME.fullmatch(name) and NAME.fullmatch(str(parameter)):
                found.append({"side": side, "object": name, "parameter": str(parameter)})
    return found


class _PlannerReader:
    """Reads one planner bundle; IDs must be unique and links must point inside it."""

    def __init__(self, path: str, agent: Json) -> None:
        self.path = path
        self.agent = agent
        self.topic_ids: set[str] = set()
        self.defined_topics: set[str] = set()
        self.defined_actions: set[str] = set()
        self.action_keys: set[tuple[str | None, str]] = set()
        self.links: list[tuple[xml.Element, str | None, str | None, set[str]]] = []
        # The topic's folder under localActions/, as retrieved: its developer name.
        self.topic_folder: str | None = None

    def planner_element(self, element: xml.Element) -> None:
        tag = xml.local_name(element)
        if tag == "localTopics":
            self.topic(element)
        elif tag == "localActions":
            self.action(element, None)
        elif tag == "localTopicLinks":
            target = xml.child_text(element, "genAiPluginName")
            self.links.append((element, None, target, self.defined_topics))
        elif tag == "localActionLinks":
            target = xml.child_text(element, "functionName")
            self.links.append((element, None, target, self.defined_actions))
        elif tag not in _PLANNER_KNOWN:
            # Includes shared genAiPlugins and genAiFunctions, which aren't read yet.
            _unsupported(self.agent, None, element, self.path, f"unsupported planner element {tag}")

    def topic(self, element: xml.Element) -> None:
        path = self.path
        local = require_name(
            xml.child_text(element, "localDeveloperName"), "localDeveloperName", path
        )
        if local in self.topic_ids:
            raise ScanError(f"{path}: two topics would get the same ID ({local})")
        self.topic_ids.add(local)
        self.defined_topics.add(xml.child_text(element, "fullName") or "")
        self.topic_folder = xml.child_text(element, "developerName")
        self.agent["topics"].append(
            {
                "name": local,
                "label": xml.child_text(element, "masterLabel") or local,
                "file": path,
                "line": xml.line(element),
            }
        )
        for child in xml.children(element):
            child_tag = xml.local_name(child)
            if child_tag == "localActions":
                self.action(child, local)
            elif child_tag == "localActionLinks":
                target = xml.child_text(child, "functionName")
                self.links.append((child, local, target, self.defined_actions))
            elif child_tag not in _TOPIC_KNOWN:
                _unsupported(
                    self.agent, local, child, path, f"unrecognised topic element {child_tag}"
                )

    def action(self, element: xml.Element, topic: str | None) -> None:
        path = self.path
        local = require_name(
            xml.child_text(element, "localDeveloperName"), "localDeveloperName", path
        )
        if (topic, local) in self.action_keys:
            raise ScanError(f"{path}: two actions would get the same ID ({topic}.{local})")
        self.action_keys.add((topic, local))
        self.defined_actions.add(xml.child_text(element, "fullName") or "")
        self.agent["actions"].append(
            {
                "topic": topic,
                "name": local,
                "label": xml.child_text(element, "masterLabel") or local,
                "targetType": xml.child_text(element, "invocationTargetType"),
                "target": xml.child_text(element, "invocationTarget"),
                "file": path,
                "line": xml.line(element),
                "schemaFolder": _schema_folder(topic, self.topic_folder, element),
            }
        )

    def check_links(self) -> None:
        for element, owner, target, defined in self.links:
            if target not in defined:
                _unsupported(
                    self.agent,
                    owner,
                    element,
                    self.path,
                    "a link to a topic or action that isn't in this bundle",
                )
