"""Build ``tests/fixtures/template-agent/``: a SYNTHETIC snapshot shaped like a real org's
template Service Agent (D-044).

    python -I scripts/build_template_fixture.py [--check]

The shape was recorded from the sample org's builder-made agent on 2026-12-06: most
actions call managed Flows of the platform's agent templates (a namespace, no source,
no installed package name, a run mode recorded for only some), a few call one standard
action, several actions share a target, and the agent user has a standard set and a
custom one. Nothing else comes from that org: the names, labels and record IDs here are
ours (made-up IDs: a key prefix, nine zeros and a number), and the namespace is
``synthtmpl``. One action calls the sample's own ``Get_Case_Status`` Flow, so the map
has a real object too.

``--check`` fails if the committed fixture differs from a fresh build.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from blast_radius import __version__
from blast_radius.common import canonical_json
from blast_radius.extract.snapshot import content_hash, file_counts, read_content

TARGET = REPOSITORY / "tests" / "fixtures" / "template-agent"
SAMPLE_FLOW = (
    REPOSITORY / "samples/vulnerable-org/snapshot/metadata/flows/Get_Case_Status.flow-meta.xml"
)
AGENT = "Template_Service_Agent"
PLANNER = f"{AGENT}_v1"
NAMESPACE = "synthtmpl"
USER = "005000000000201AAA"
NS = "http://soap.sforce.com/2006/04/metadata"

# Topic -> its actions: (action label, target type, target). 20 managed Flows, two used
# by more than one action; one standard action used by six; one own Flow.
TOPICS: dict[str, list[tuple[str, str, str]]] = {
    "Account Management": [
        ("Reset Password", "flow", "ResetPassword"),
        ("Update Contact Details", "flow", "UpdateContact"),
        ("Identify Customer", "flow", "IdentifyCustomer"),
        ("Answer Questions", "standardInvocableAction", "synthKnowledgeSearch"),
    ],
    "Case Management": [
        ("Create Case", "flow", "CreateCase"),
        ("Add Case Comment", "flow", "AddCaseComment"),
        ("Get Case By Number", "flow", "GetCaseByNumber"),
        ("Get Cases For Contact", "flow", "GetCasesForContact"),
        ("Get Case Status", "flow", "Get_Case_Status"),
        ("Answer Questions", "standardInvocableAction", "synthKnowledgeSearch"),
    ],
    "Delivery Issues": [
        ("Get Orders", "flow", "GetOrdersByContact"),
        ("Cancel Order", "flow", "CancelOrder"),
        ("Get Delivery Slots", "flow", "GetDeliverySlots"),
        ("Set Delivery Time", "flow", "SetDeliveryTime"),
        ("Identify Customer", "flow", "IdentifyCustomer"),
        ("Answer Questions", "standardInvocableAction", "synthKnowledgeSearch"),
    ],
    "Order Inquiries": [
        ("Get Order By Number", "flow", "GetOrderByNumber"),
        ("Get Orders", "flow", "GetOrdersByContact"),
        ("Cancel Order", "flow", "CancelOrder"),
        ("Track Shipment", "flow", "TrackShipment"),
        ("Answer Questions", "standardInvocableAction", "synthKnowledgeSearch"),
    ],
    "Reservation Management": [
        ("Get Reservation Slots", "flow", "GetReservationSlots"),
        ("Book Reservation", "flow", "BookReservation"),
        ("Change Reservation", "flow", "ChangeReservation"),
        ("Answer Questions", "standardInvocableAction", "synthKnowledgeSearch"),
    ],
    "Customer Verification": [
        ("Send Verification Code", "flow", "SendVerificationCode"),
        ("Verify Code", "flow", "VerifyCode"),
        ("Verify Customer Email", "flow", "VerifyEmail"),
    ],
    "Escalation": [
        ("Escalate Case", "flow", "EscalateCase"),
        ("Log Escalation", "flow", "LogEscalation"),
        ("Answer Questions", "standardInvocableAction", "synthKnowledgeSearch"),
    ],
}
# Recorded run modes: one Flow in system mode, one in user mode, the rest not recorded.
RUN_MODES = {"SendVerificationCode": "SystemModeWithoutSharing", "VerifyCode": "UserMode"}
OWN_FLOWS = {"Get_Case_Status"}
# Input or output schemas that name an object, as a template's do: (topic, action label)
# -> (side, parameter, object).
SCHEMAS = {
    ("Delivery Issues", "Get Orders"): ("input", "contactRecord", "Contact"),
    ("Case Management", "Create Case"): ("output", "caseRecord", "Case"),
}
CASE_FIELDS = 21


def fake(prefix: str, number: int) -> str:
    """A made-up 18-character record ID: a key prefix, nine zeros, a number, ``AAA``."""
    return f"{prefix}{number:012d}AAA"


def managed(target: str) -> str:
    return target if target in OWN_FLOWS else f"{NAMESPACE}__{target}"


def planner_bundle() -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<GenAiPlannerBundle xmlns="{NS}">',
        "    <description>SYNTHETIC (blast-radius test data, shaped like a template Service Agent).</description>",
    ]
    for t in range(1, len(TOPICS) + 1):
        lines.append(
            f"    <localTopicLinks><genAiPluginName>Topic{t}_16j00000000{t:04d}</genAiPluginName></localTopicLinks>"
        )
    for t, (topic, actions) in enumerate(TOPICS.items(), start=1):
        local = topic.replace(" ", "")
        plugin = f"Topic{t}_16j00000000{t:04d}"
        lines += [
            "    <localTopics>",
            f"        <fullName>{plugin}</fullName>",
            f"        <developerName>{plugin}</developerName>",
        ]
        names = [f"A{t}x{a}_17900000000{t:02d}{a:02d}" for a in range(1, len(actions) + 1)]
        lines += [
            f"        <localActionLinks><functionName>{n}</functionName></localActionLinks>"
            for n in names
        ]
        for name, (label, kind, target) in zip(names, actions, strict=True):
            invocation = managed(target) if kind == "flow" else target
            lines += [
                "        <localActions>",
                f"            <fullName>{name}</fullName>",
                f"            <developerName>{name}</developerName>",
                f"            <invocationTarget>{invocation}</invocationTarget>",
                f"            <invocationTargetType>{kind}</invocationTargetType>",
                f"            <localDeveloperName>{label.replace(' ', '')}</localDeveloperName>",
                f"            <masterLabel>{label}</masterLabel>",
                "        </localActions>",
            ]
        lines += [
            f"        <localDeveloperName>{local}</localDeveloperName>",
            f"        <masterLabel>{topic}</masterLabel>",
            "        <pluginType>Topic</pluginType>",
            "    </localTopics>",
        ]
    lines += [
        "    <masterLabel>Template Service Agent</masterLabel>",
        "    <plannerType>Atlas__ConcurrentMultiAgentOrchestration</plannerType>",
        "</GenAiPlannerBundle>",
        "",
    ]
    return "\n".join(lines)


def action_folder(t: int, a: int) -> tuple[str, str]:
    """A topic's and an action's developer names: where their schemas are retrieved."""
    return f"Topic{t}_16j00000000{t:04d}", f"A{t}x{a}_17900000000{t:02d}{a:02d}"


def schemas() -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for t, (topic, actions) in enumerate(TOPICS.items(), start=1):
        for a, (label, _, _) in enumerate(actions, start=1):
            found = SCHEMAS.get((topic, label))
            if found is None:
                continue
            side, parameter, sobject = found
            topic_folder, action_folder_name = action_folder(t, a)
            schema = {
                "required": [parameter],
                "unevaluatedProperties": False,
                "properties": {
                    parameter: {
                        "title": "Record",
                        "description": "SYNTHETIC test data.",
                        "lightning:type": "lightning__recordInfoType",
                        "lightning:sObjectInfo": {"apiName": sobject},
                        "lightning:isPII": False,
                    }
                },
            }
            path = (
                f"metadata/genAiPlannerBundles/{PLANNER}/localActions/{topic_folder}/"
                f"{action_folder_name}/{side}/schema.json"
            )
            files[path] = canonical_json(schema)
    return files


def metadata() -> dict[str, bytes]:
    bot = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<Bot xmlns="{NS}">\n'
        "    <agentType>EinsteinServiceAgent</agentType>\n"
        "    <botUser>template-agent-user@example.invalid</botUser>\n"
        "    <description>SYNTHETIC (blast-radius test data).</description>\n"
        "    <label>Template Service Agent</label>\n    <type>ExternalCopilot</type>\n</Bot>\n"
    )
    version = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<BotVersion xmlns="{NS}">\n'
        "    <fullName>v1</fullName>\n    <conversationDefinitionPlanners>\n"
        f"        <genAiPlannerName>{PLANNER}</genAiPlannerName>\n"
        "    </conversationDefinitionPlanners>\n</BotVersion>\n"
    )
    return {
        f"metadata/bots/{AGENT}/{AGENT}.bot-meta.xml": bot.encode(),
        f"metadata/bots/{AGENT}/v1.botVersion-meta.xml": version.encode(),
        f"metadata/genAiPlannerBundles/{PLANNER}/{PLANNER}.genAiPlannerBundle": planner_bundle().encode(),
        "metadata/flows/Get_Case_Status.flow-meta.xml": SAMPLE_FLOW.read_bytes(),
        **schemas(),
    }


def records() -> dict[str, list[dict[str, object]]]:
    flows = sorted(
        {t for actions in TOPICS.values() for _, k, t in actions if k == "flow"} - OWN_FLOWS
    )
    definitions: list[dict[str, object]] = [
        {
            "DurableId": managed(f),
            "ApiName": f,
            "NamespacePrefix": NAMESPACE,
            "ManageableState": "installed",
            "ActiveVersionId": f"{managed(f)}-1",
            "IsActive": True,
            "ProcessType": "AutoLaunchedFlow",
            "InstalledPackageName": None,
        }
        for f in flows
    ]
    versions: list[dict[str, object]] = [
        {
            "DurableId": f"{managed(f)}-1",
            "FlowDefinitionViewId": managed(f),
            "RunInMode": RUN_MODES.get(f),
            "ApiVersion": 68,
        }
        for f in flows
    ]
    standard, custom = fake("0PS", 201), fake("0PS", 202)

    def grant(parent: str, sobject: str, *granted: str) -> dict[str, object]:
        flags = ("Read", "Create", "Edit", "Delete", "ViewAllRecords", "ModifyAllRecords")
        return {"ParentId": parent, "SobjectType": sobject} | {
            f"Permissions{f}": f in granted for f in flags
        }

    return {
        "BotDefinition": [
            {
                "Id": fake("0Xx", 201),
                "DeveloperName": AGENT,
                "MasterLabel": "Template Service Agent",
                "AgentType": "EinsteinServiceAgent",
                "BotUserId": USER,
                "Type": "ExternalCopilot",
            }
        ],
        "BotVersion": [
            {
                "Id": fake("0X9", 201),
                "BotDefinitionId": fake("0Xx", 201),
                "DeveloperName": "v1",
                "Status": "Active",
                "VersionNumber": 1,
            }
        ],
        "User": [
            {
                "Id": USER,
                "Username": "template-agent-user@example.invalid",
                "ProfileId": fake("00e", 201),
                "IsActive": True,
            }
        ],
        "PermissionSetAssignment": [
            {"AssigneeId": USER, "PermissionSetId": s, "PermissionSetGroupId": None}
            for s in (standard, custom)
        ],
        "PermissionSet": [
            {
                "Id": s,
                "Name": name,
                "Label": name.replace("_", " "),
                "NamespacePrefix": namespace,
                "IsCustom": is_custom,
                "IsOwnedByProfile": False,
                "ProfileId": None,
                "PermissionSetGroupId": None,
                "PermissionsViewAllData": False,
                "PermissionsModifyAllData": False,
            }
            for s, name, namespace, is_custom in (
                (standard, "Synth_Agent_Base", "synthbase", False),
                (custom, "Template_Agent_Access", None, True),
            )
        ],
        "ObjectPermissions": [
            grant(standard, "Case", "Read"),
            grant(standard, "MessagingSession", "Read", "Edit"),
            grant(custom, "Case", "Read", "Create", "Edit"),
            grant(custom, "Contact", "Read"),
        ],
        "FieldPermissions": [
            {
                "ParentId": custom,
                "SobjectType": "Case",
                "Field": f"Case.Field{n:02d}__c",
                "PermissionsRead": True,
                "PermissionsEdit": False,
            }
            for n in range(1, CASE_FIELDS + 1)
        ],
        "Organization": [{"NamespacePrefix": None}],
        "FlowDefinitionView": definitions,
        "FlowVersionView": versions,
    }


def build(root: Path) -> None:
    files = dict(metadata())
    files |= {f"records/{name}.json": canonical_json(rows) for name, rows in records().items()}
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    content = read_content(root)
    manifest = {
        "snapshotFormat": 1,
        "toolVersion": __version__,
        "orgId": "template-fixture",
        "apiVersion": "68.0",
        "extractedAt": "built by scripts/build_template_fixture.py",
        "source": "local",
        "fileCounts": file_counts(content),
        "contentHash": content_hash(content),
        "synthetic": [f"agent:{AGENT}"],
    }
    (root / "manifest.json").write_bytes(canonical_json(manifest))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="fail if the committed fixture is stale"
    )
    arguments = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as folder:
        fresh = Path(folder) / "template-agent"
        build(fresh)
        if arguments.check:
            built = {
                p.relative_to(fresh).as_posix(): p.read_bytes()
                for p in fresh.rglob("*")
                if p.is_file()
            }
            committed = {
                p.relative_to(TARGET).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
                for p in TARGET.rglob("*")
                if p.is_file()
            }
            if built != committed:
                print(
                    "tests/fixtures/template-agent/ is stale: run scripts/build_template_fixture.py"
                )
                return 1
            print("tests/fixtures/template-agent/ is up to date")
            return 0
        if TARGET.exists():
            shutil.rmtree(TARGET)
        shutil.copytree(fresh, TARGET)
    print(f"wrote {TARGET.relative_to(REPOSITORY)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
