"""Build ``tests/fixtures/synth/``: a fully SYNTHETIC parser fixture in the deep retrieved layout.

    python -I scripts/build_synth_fixture.py [--check]

Nothing here comes from an org or from a Salesforce template: the agent, topic,
actions and text are ours, and every record ID is made up (a real key prefix, nine
zeros, a number and a valid checksum). The layout follows a retrieve (D-026): bot,
bot version, planner bundle with per-action schema folders, a base64 agent graph,
and the records an extraction queries. One action targets a Flow that doesn't exist
(ARCHITECTURE §6.1, "target missing"); the other a managed Flow without source.

``--check`` fails if the committed fixture differs from a fresh build.
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import sys
import tempfile
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from blast_radius.scrub import PLACEHOLDER_USERNAME, id_checksum

TARGET = REPOSITORY / "tests" / "fixtures" / "synth"
AGENT = "Synth_Agent"
PLANNER = f"{AGENT}_v1"
NUMBER = 101
MISSING_FLOW = "No_Such_Flow"
MANAGED_FLOW = "synthns__Look_Up_Order"


def fake(prefix: str, number: int = NUMBER) -> str:
    """A made-up 15-character ID suffix for API names."""
    return f"{prefix}{number:012d}"


def fake18(prefix: str, number: int = NUMBER) -> str:
    """A made-up 18-character record ID with a valid checksum."""
    id15 = fake(prefix, number)
    return id15 + id_checksum(id15)


TOPIC = f"Orders_{fake('16j')}"
ACTIONS = {
    "LookUpOrder": ("Look Up Order", MANAGED_FLOW),
    "CancelOrder": ("Cancel Order", MISSING_FLOW),
}

README = f"""# SYNTHETIC fixture

**SYNTHETIC. Not retrieved from any org, and no Salesforce template text.**

Built by `scripts/build_synth_fixture.py`; don't edit these files by hand. The agent
`{AGENT}`, its topic and actions, and all text are made up for this project. Record IDs
follow the documented fake pattern: a real key prefix, nine zeros, a number and a valid
checksum.

- The layout is a retrieve's (D-026): metadata type folders plus `records/`.
- Action `LookUpOrder` targets `{MANAGED_FLOW}`, a managed Flow without source
  (`FlowDefinitionView` and `FlowVersionView` rows only).
- Action `CancelOrder` targets `{MISSING_FLOW}`, which has no record at all
  (ARCHITECTURE section 6.1, "target missing").
- `agentGraph/{PLANNER}_graph.json` is base64-encoded JSON, as Salesforce stores it.
"""

XML_HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n'
NS = 'xmlns="http://soap.sforce.com/2006/04/metadata"'


def bot() -> str:
    return (
        f"{XML_HEAD}<Bot {NS}>\n"
        "    <agentType>EinsteinServiceAgent</agentType>\n"
        f"    <botUser>{PLACEHOLDER_USERNAME}</botUser>\n"
        "    <description>SYNTHETIC fixture agent for blast-radius tests.</description>\n"
        "    <label>Synth Agent</label>\n"
        "    <type>ExternalCopilot</type>\n"
        "</Bot>\n"
    )


def bot_version() -> str:
    return (
        f"{XML_HEAD}<BotVersion {NS}>\n"
        "    <fullName>v1</fullName>\n"
        "    <conversationDefinitionPlanners>\n"
        f"        <genAiPlannerName>{PLANNER}</genAiPlannerName>\n"
        "    </conversationDefinitionPlanners>\n"
        "    <entryDialog>Welcome</entryDialog>\n"
        "</BotVersion>\n"
    )


def planner() -> str:
    actions = ""
    links = ""
    for name, (label, target) in ACTIONS.items():
        full = f"{name}_{fake('179')}"
        links += f"        <localActionLinks>\n            <functionName>{full}</functionName>\n        </localActionLinks>\n"
        actions += (
            "        <localActions>\n"
            f"            <fullName>{full}</fullName>\n"
            f"            <description>SYNTHETIC action: {label.lower()}.</description>\n"
            f"            <developerName>{full}</developerName>\n"
            "            <invocationTargetType>flow</invocationTargetType>\n"
            f"            <invocationTarget>{target}</invocationTarget>\n"
            "            <isConfirmationRequired>false</isConfirmationRequired>\n"
            f"            <localDeveloperName>{name}</localDeveloperName>\n"
            f"            <masterLabel>{label}</masterLabel>\n"
            "        </localActions>\n"
        )
    return (
        f"{XML_HEAD}<GenAiPlannerBundle {NS}>\n"
        "    <description>SYNTHETIC planner for blast-radius parser tests.</description>\n"
        f"    <localTopicLinks>\n        <genAiPluginName>{TOPIC}</genAiPluginName>\n    </localTopicLinks>\n"
        "    <localTopics>\n"
        f"        <fullName>{TOPIC}</fullName>\n"
        "        <canEscalate>false</canEscalate>\n"
        "        <description>SYNTHETIC topic: looks up and cancels orders.</description>\n"
        f"        <developerName>{TOPIC}</developerName>\n"
        "        <language>en_US</language>\n"
        f"{links}{actions}"
        "        <localDeveloperName>Orders</localDeveloperName>\n"
        "        <masterLabel>Orders</masterLabel>\n"
        "        <pluginType>Topic</pluginType>\n"
        "    </localTopics>\n"
        f"    <masterLabel>{PLANNER}</masterLabel>\n"
        "    <plannerType>Atlas__ConcurrentMultiAgentOrchestration</plannerType>\n"
        "</GenAiPlannerBundle>\n"
    )


def schema(direction: str, action: str) -> str:
    field = "orderNumber" if direction == "input" else "status"
    body = {
        "properties": {
            field: {
                "description": f"SYNTHETIC {direction} of {action}.",
                "title": field,
                "type": "string",
            }
        },
        "required": [field],
        "type": "object",
    }
    return json.dumps(body, indent=2, sort_keys=True) + "\n"


def agent_graph() -> str:
    graph = {
        "initialNode": "Orders",
        "nodes": {"Orders": {"actions": sorted(ACTIONS), "description": "SYNTHETIC topic."}},
    }
    data = json.dumps(graph, sort_keys=True).encode("utf-8")
    return base64.b64encode(data).decode("ascii")


def records() -> dict[str, list[dict[str, object]]]:
    definition, version = fake18("0Xx"), fake18("0X9")
    flow_version = fake18("301")
    return {
        "BotDefinition": [
            {
                "AgentType": "EinsteinServiceAgent",
                "BotUserId": fake18("005"),
                "DeveloperName": AGENT,
                "Id": definition,
                "MasterLabel": "Synth Agent",
                "Type": "ExternalCopilot",
            }
        ],
        "BotVersion": [
            {
                "BotDefinitionId": definition,
                "DeveloperName": "v1",
                "Id": version,
                "Status": "Active",
                "VersionNumber": 1,
            }
        ],
        "FlowDefinitionView": [
            {
                "ActiveVersionId": flow_version,
                "ApiName": MANAGED_FLOW.split("__", 1)[1],
                "DurableId": MANAGED_FLOW,
                "InstalledPackageName": "Synthetic Package",
                "IsActive": True,
                "ManageableState": "installed",
                "NamespacePrefix": MANAGED_FLOW.split("__", 1)[0],
                "ProcessType": "AutoLaunchedFlow",
            }
        ],
        "FlowVersionView": [
            {
                "ApiVersion": 66.0,
                "DurableId": flow_version,
                "FlowDefinitionViewId": MANAGED_FLOW,
                "RunInMode": "SystemModeWithoutSharing",
                "Status": "Active",
                "VersionNumber": 1,
            }
        ],
    }


def files() -> dict[str, str]:
    """Relative path -> text, for the whole fixture."""
    out = {
        "README.md": README,
        f"bots/{AGENT}/{AGENT}.bot-meta.xml": bot(),
        f"bots/{AGENT}/v1.botVersion-meta.xml": bot_version(),
        f"genAiPlannerBundles/{PLANNER}/{PLANNER}.genAiPlannerBundle": planner(),
        f"genAiPlannerBundles/{PLANNER}/agentGraph/{PLANNER}_graph.json": agent_graph(),
    }
    for action in ACTIONS:
        folder = f"genAiPlannerBundles/{PLANNER}/localActions/{TOPIC}/{action}_{fake('179')}"
        for direction in ("input", "output"):
            out[f"{folder}/{direction}/schema.json"] = schema(direction, action)
    for name, rows in records().items():
        out[f"records/{name}.json"] = json.dumps(rows, indent=2, sort_keys=True) + "\n"
    return out


def write(root: Path) -> None:
    for name, text in sorted(files().items()):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the SYNTHETIC fixture tests/fixtures/synth/."
    )
    parser.add_argument("--check", action="store_true", help="fail if the fixture is stale")
    arguments = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as folder:
        fresh = Path(folder) / "synth"
        write(fresh)
        if arguments.check:
            if not TARGET.is_dir() or tree(fresh) != tree(TARGET):
                print(
                    "tests/fixtures/synth is stale: run scripts/build_synth_fixture.py",
                    file=sys.stderr,
                )
                return 1
            print("tests/fixtures/synth is up to date")
            return 0
        if TARGET.exists():
            shutil.rmtree(TARGET)
        shutil.copytree(fresh, TARGET)
    print(f"wrote tests/fixtures/synth ({len(tree(TARGET))} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
