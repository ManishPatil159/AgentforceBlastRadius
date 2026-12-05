"""Salesforce-provided permission sets: classification, R3 advice, summaries and the diff (D-043).

SYNTHETIC fixture: the committed sample as an org (sf_fake.FakeSf.from_sample), whose agent
user also gets a standard set, a managed group, a custom group made only of
Salesforce-provided sets, and a custom group with a custom member. Some of their grants
overlap Support_Agent_Access's.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from conftest import SAMPLE_AS_OF
from sf_fake import FakeSf

from blast_radius.common import Json
from blast_radius.extract.sf import Sf
from blast_radius.extract.snapshot import Snapshot
from blast_radius.org_snapshot import build, write
from blast_radius.parse.identity import parse_identity
from blast_radius.pipeline import scan
from blast_radius.rules import r3_overprivileged as r3

USER = "005000000000001AAA"
FLAGS = (
    "PermissionsRead",
    "PermissionsCreate",
    "PermissionsEdit",
    "PermissionsDelete",
    "PermissionsViewAllRecords",
    "PermissionsModifyAllRecords",
)


def _set(set_id: str, name: str, **fields: object) -> Json:
    row: Json = {
        "Id": set_id,
        "Name": name,
        "Label": name.replace("_", " "),
        "NamespacePrefix": None,
        "IsCustom": True,
        "IsOwnedByProfile": False,
        "ProfileId": None,
        "PermissionSetGroupId": None,
        "PermissionsViewAllData": False,
        "PermissionsModifyAllData": False,
    }
    row.update(fields)
    return row


def _grant(parent: str, sobject: str, *granted: str) -> Json:
    return {"ParentId": parent, "SobjectType": sobject} | {f: f in granted for f in FLAGS}


def platform_org() -> FakeSf:
    """The sample org with Salesforce-provided sets and groups on its shared agent user."""
    fake = FakeSf.from_sample()
    sets = fake.tables["PermissionSet"]
    sets += [
        # A standard set: IsCustom false, no namespace.
        _set("0PS000000000011AAA", "AgentforceServiceAgentSecureBase", IsCustom=False),
        # A managed group's own set.
        _set(
            "0PS000000000012AAA",
            "AgentforceServiceAgentUserPsg",
            NamespacePrefix="force",
            PermissionSetGroupId="0PG000000000001AAA",
        ),
        # A custom group made only of a standard and a managed set.
        _set(
            "0PS000000000013AAA", "Agent_Platform_Bundle", PermissionSetGroupId="0PG000000000002AAA"
        ),
        _set("0PS000000000014AAA", "Std_Member", IsCustom=False),
        _set("0PS000000000015AAA", "Vendor_Member", NamespacePrefix="vend"),
        # The set of the agent user's standard profile.
        _set(
            "0PS000000000018AAA",
            "X00e000000000001AAA",
            IsCustom=False,
            IsOwnedByProfile=True,
            ProfileId="00e000000000001AAA",
        ),
        # A custom group with a custom member.
        _set("0PS000000000016AAA", "Agent_Custom_Group", PermissionSetGroupId="0PG000000000003AAA"),
        _set("0PS000000000017AAA", "Custom_Member"),
    ]
    fake.tables["PermissionSetAssignment"] += [
        {"AssigneeId": USER, "PermissionSetId": "0PS000000000011AAA", "PermissionSetGroupId": None},
        {"AssigneeId": USER, "PermissionSetId": "0PS000000000018AAA", "PermissionSetGroupId": None},
        {
            "AssigneeId": USER,
            "PermissionSetId": "0PS000000000012AAA",
            "PermissionSetGroupId": "0PG000000000001AAA",
        },
        {
            "AssigneeId": USER,
            "PermissionSetId": "0PS000000000013AAA",
            "PermissionSetGroupId": "0PG000000000002AAA",
        },
        {
            "AssigneeId": USER,
            "PermissionSetId": "0PS000000000016AAA",
            "PermissionSetGroupId": "0PG000000000003AAA",
        },
    ]
    fake.tables["PermissionSetGroup"] = [
        {
            "Id": f"0PG00000000000{n}AAA",
            "DeveloperName": name,
            "MasterLabel": name,
            "NamespacePrefix": namespace,
            "Status": "Updated",
        }
        for n, name, namespace in (
            (1, "AgentforceServiceAgentUserPsg", "force"),
            (2, "Agent_Platform_Bundle", None),
            (3, "Agent_Custom_Group", None),
        )
    ]
    fake.tables["PermissionSetGroupComponent"] = [
        {"PermissionSetGroupId": "0PG000000000002AAA", "PermissionSetId": "0PS000000000014AAA"},
        {"PermissionSetGroupId": "0PG000000000002AAA", "PermissionSetId": "0PS000000000015AAA"},
        {"PermissionSetGroupId": "0PG000000000003AAA", "PermissionSetId": "0PS000000000017AAA"},
    ]
    fake.tables["ObjectPermissions"] += [
        # Overlaps Support_Agent_Access: Case Read (used in user mode) and Create (unused).
        _grant("0PS000000000011AAA", "Case", "PermissionsRead", "PermissionsCreate"),
        _grant("0PS000000000011AAA", "MessagingSession", "PermissionsRead", "PermissionsEdit"),
        # Only the managed group: Read and View All, never used.
        _grant("0PS000000000012AAA", "DataSpace", "PermissionsRead", "PermissionsViewAllRecords"),
        _grant("0PS000000000013AAA", "Knowledge__kav", "PermissionsRead"),
        # Only the standard profile: an unused Read, shown in full.
        _grant("0PS000000000018AAA", "Opportunity", "PermissionsRead"),
        # Only the editable group: an unused Edit to remove.
        _grant("0PS000000000016AAA", "Lead", "PermissionsRead", "PermissionsEdit"),
    ]
    return fake


class PlatformSetTests(unittest.TestCase):
    report: ClassVar[Json]
    user: ClassVar[Json]

    @classmethod
    def setUpClass(cls) -> None:
        snapshot = build(Sf("br-test", platform_org()), ["Sample_Service_Agent"])
        with tempfile.TemporaryDirectory() as folder:
            write(snapshot, Path(folder, "s"))
            cls.report = scan(Path(folder, "s"), Path(folder, "out"), SAMPLE_AS_OF)
        (cls.user,) = cls.report["agentUsers"]

    def finding(self, key: str) -> Json:
        wanted = f"R3:agents:Sample_Service_Agent:{key}"
        return next(f for f in self.report["findings"] if f["id"] == wanted)

    def row(self, obj: str, permission: str) -> Json:
        row = next(r for r in self.user["objects"] if r["object"] == obj)
        return next(p for p in row["permissions"] if p["permission"] == permission)

    def test_every_set_is_classified(self) -> None:
        self.assertEqual(
            self.user["setKinds"],
            {
                "AgentforceServiceAgentSecureBase": "standard",
                "AgentforceServiceAgentUserPsg": "platform",
                "Agent_Custom_Group": "group",
                "Agent_Platform_Bundle": "platformGroup",
                "Support_Agent_Access": "custom",
                "X00e000000000001AAA": "standardProfile",
            },
        )

    def test_a_grant_a_platform_set_also_gives_names_that_set(self) -> None:
        create = self.row("Case", "create")
        self.assertEqual(create["action"], "remove")
        self.assertEqual(create["via"], "permissionSet")
        self.assertEqual(create["platformGrantedBy"], ["AgentforceServiceAgentSecureBase"])
        finding = self.finding("unused:object:Case")
        self.assertIn(
            "Removing Create on Case from Support_Agent_Access won't remove access: "
            "AgentforceServiceAgentSecureBase, which Salesforce provides and the org can't "
            "edit, also grants it.",
            finding["explanation"],
        )
        items = finding["fix"]["permissionDiff"]["items"]
        self.assertEqual({i["permissionSet"] for i in items}, {"Support_Agent_Access"})
        create_item = next(i for i in items if "create" in i["permissions"])
        self.assertEqual(create_item["stillGrantedBy"], ["AgentforceServiceAgentSecureBase"])

    def test_grants_only_platform_sets_give_get_no_removal_advice(self) -> None:
        for obj, permission in (
            ("DataSpace", "read"),
            ("DataSpace", "viewAll"),
            ("MessagingSession", "edit"),
            ("Knowledge__kav", "read"),
        ):
            with self.subTest(obj=obj, permission=permission):
                row = self.row(obj, permission)
                self.assertIsNone(row["action"])
                self.assertEqual(row["via"], "platform")
        ids = {f["id"] for f in self.report["findings"]}
        for obj in ("DataSpace", "MessagingSession", "Knowledge__kav"):
            self.assertNotIn(f"R3:agents:Sample_Service_Agent:unused:object:{obj}", ids)
        self.assertNotIn("R3:agents:Sample_Service_Agent:object:DataSpace:viewAll", ids)

    def test_an_editable_group_is_a_removal_source(self) -> None:
        edit = self.row("Lead", "edit")
        self.assertEqual((edit["action"], edit["via"]), ("remove", "group"))
        items = self.finding("unused:object:Lead")["fix"]["permissionDiff"]["items"]
        self.assertIn(
            {
                "permissionSet": "Agent_Custom_Group",
                "via": "group",
                "object": "Lead",
                "permissions": ["edit"],
                "action": "remove",
                "stillGrantedBy": [],
            },
            items,
        )

    def test_one_low_summary_per_platform_set(self) -> None:
        summaries = sorted(f["id"] for f in self.report["findings"] if ":platform:" in f["id"])
        self.assertEqual(
            summaries,
            [
                "R3:agents:Sample_Service_Agent:platform:Agent_Platform_Bundle",
                "R3:agents:Sample_Service_Agent:platform:AgentforceServiceAgentSecureBase",
                "R3:agents:Sample_Service_Agent:platform:AgentforceServiceAgentUserPsg",
            ],
        )
        base = self.finding("platform:AgentforceServiceAgentSecureBase")
        self.assertEqual(base["severity"], "low")
        self.assertEqual(
            base["title"], "Salesforce-provided permissions: AgentforceServiceAgentSecureBase"
        )
        self.assertIn(
            "is a standard set: Salesforce-provided, so the org can't edit it.", base["explanation"]
        )
        self.assertIn(
            "Read on 2 objects, Create on 1 object and Edit on 1 object.", base["explanation"]
        )
        # Get_Case_Status reads Case in user mode, through every set that grants Read.
        self.assertIn(
            "User-mode steps of Sample Service Agent reach Case through it", base["explanation"]
        )
        psg = self.finding("platform:AgentforceServiceAgentUserPsg")
        self.assertIn("Read on 1 object and View All on 1 object", psg["explanation"])
        self.assertIn(
            "No user-mode step of Sample Service Agent uses its grants.", psg["explanation"]
        )
        bundle = self.finding("platform:Agent_Platform_Bundle")
        self.assertIn("a group made only of Salesforce-provided sets", bundle["explanation"])

    def test_the_figure_counts_editable_grants_and_adds_platform_ones(self) -> None:
        figures = {f["label"]: f["value"] for f in self.report["map"]["figures"]}
        label = next(k for k in figures if k.startswith("editable grants never used"))
        # DataSpace Read and View All, MessagingSession Read and Edit, Knowledge__kav Read.
        self.assertEqual(label, "editable grants never used · 5 more from Salesforce")
        # Editable grants only: Support_Agent_Access's 9 rows, the group's Lead Edit and the
        # standard profile's Opportunity Read; the 5 rows only Salesforce-provided sets give
        # aren't in it.
        self.assertEqual(figures[label], "8 of 11")

    def test_a_standard_profile_is_shown_in_full_with_its_own_advice(self) -> None:
        read = self.row("Opportunity", "read")
        self.assertEqual((read["action"], read["via"]), ("remove", "profile"))
        finding = self.finding("unused:object:Opportunity")
        self.assertEqual(
            finding["fix"]["summary"],
            "Read on Opportunity comes from X00e000000000001AAA, the set of the agent user's "
            f"standard profile. {r3.STANDARD_PROFILE_ADVICE}",
        )
        self.assertEqual(
            r3.STANDARD_PROFILE_ADVICE,
            "Standard profiles can't be edited: give the agent user a custom profile without "
            "this grant, or accept it.",
        )
        self.assertNotIn(
            "R3:agents:Sample_Service_Agent:platform:X00e000000000001AAA",
            {f["id"] for f in self.report["findings"]},
        )

    def test_a_custom_profile_gets_remove(self) -> None:
        self.assertEqual(
            r3._advice(["Prof"], {"Prof": "profile"}, "Remove Read on X from {sets}.", "Read"),
            "Remove Read on X from Prof.",
        )

    def test_only_a_custom_group_of_salesforce_sets_gets_the_muting_advice(self) -> None:
        muting = "To narrow it, add a muting permission set to this group."
        bundle = self.finding("platform:Agent_Platform_Bundle")["fix"]["summary"]
        self.assertTrue(bundle.endswith(muting))
        for name in ("AgentforceServiceAgentUserPsg", "AgentforceServiceAgentSecureBase"):
            self.assertNotIn(muting, self.finding(f"platform:{name}")["fix"]["summary"])


class ClassificationTests(unittest.TestCase):
    def kinds(
        self, rows: list[Json], namespace: str | None = None, components: list[Json] | None = None
    ) -> Json:
        files = {
            "records/PermissionSet.json": rows,
            "records/PermissionSetAssignment.json": [
                {"AssigneeId": USER, "PermissionSetId": r["Id"], "PermissionSetGroupId": None}
                for r in rows
                if not r.get("_member")
            ],
            "records/ObjectPermissions.json": [],
            "records/User.json": [{"Id": USER, "Username": "u@example.invalid"}],
            "records/Organization.json": [{"NamespacePrefix": namespace}],
        }
        if components is not None:
            files["records/PermissionSetGroupComponent.json"] = components
        snapshot = Snapshot({}, {k: json.dumps(v).encode() for k, v in files.items()})
        result: Json = parse_identity(snapshot, [USER])["principals"][USER]["setKinds"]
        return result

    def test_profile_sets_are_never_salesforce_provided(self) -> None:
        kinds = self.kinds(
            [
                # A standard profile's set (IsCustom false), and one with a namespace.
                _set(
                    "0PS000000000001AAA",
                    "X00e000000000001AAA",
                    IsOwnedByProfile=True,
                    IsCustom=False,
                ),
                _set(
                    "0PS000000000002AAA",
                    "X00e000000000002AAA",
                    IsOwnedByProfile=True,
                    NamespacePrefix="vend",
                ),
                _set("0PS000000000003AAA", "Std", IsCustom=False),
            ]
        )
        self.assertEqual(
            kinds,
            {
                "X00e000000000001AAA": "standardProfile",
                "X00e000000000002AAA": "profile",
                "Std": "standard",
            },
        )

    def test_the_orgs_own_namespace_is_editable(self) -> None:
        kinds = self.kinds([_set("0PS000000000001AAA", "Mine", NamespacePrefix="myns")], "myns")
        self.assertEqual(kinds, {"Mine": "custom"})

    def test_a_group_without_component_records_is_editable(self) -> None:
        rows = [_set("0PS000000000001AAA", "Grp", PermissionSetGroupId="0PG000000000001AAA")]
        self.assertEqual(self.kinds(rows), {"Grp": "group"})
        self.assertEqual(self.kinds(rows, components=[]), {"Grp": "group"})
