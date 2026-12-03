"""The made-up record ID helper, and the records in the committed fixtures."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import build_fixtures
import build_synth_fixture

from blast_radius.extract.snapshot import Snapshot
from blast_radius.parse.agents import parse_agents
from blast_radius.scrub import FAKE_ID

REPOSITORY = Path(__file__).resolve().parents[1]

# Exactly the fields the recorded queries asked Salesforce for.
FIELDS = {
    "BotDefinition": {"AgentType", "BotUserId", "DeveloperName", "Id", "MasterLabel", "Type"},
    "BotVersion": {"BotDefinitionId", "DeveloperName", "Id", "Status", "VersionNumber"},
    "FlowDefinitionView": {
        "ActiveVersionId",
        "ApiName",
        "DurableId",
        "InstalledPackageName",
        "IsActive",
        "ManageableState",
        "NamespacePrefix",
        "ProcessType",
    },
    "FlowVersionView": {
        "ApiVersion",
        "DurableId",
        "FlowDefinitionViewId",
        "RunInMode",
        "Status",
        "VersionNumber",
    },
}
KEY_PREFIXES = {
    ("BotDefinition", "Id"): "0Xx",
    ("BotDefinition", "BotUserId"): "005",
    ("BotVersion", "Id"): "0X9",
    ("BotVersion", "BotDefinitionId"): "0Xx",
}


FIXTURES = {
    "real": REPOSITORY / "fx" / "real",
    "synth": REPOSITORY / "tests" / "fixtures" / "synth",
}


def rows(fixture: str, name: str) -> list[dict[str, object]]:
    path = FIXTURES[fixture] / "records" / f"{name}.json"
    loaded: list[dict[str, object]] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


class RecordIdTests(unittest.TestCase):
    def test_checksum_marks_the_position_of_each_capital(self) -> None:
        # Each group of five gives one character; bit i is set by a capital at i.
        # Built from parts, so no literal here looks like a record ID to the identifier check.
        cases = {
            "0" * 15: "AAA",
            "abcdefghij12345": "AAA",
            "A" + "0" * 14: "BAA",
            "0A" + "0" * 13: "CAA",
            "0" * 4 + "A" + "0" * 10: "QAA",
            "0" * 5 + "A" + "0" * 9: "ABA",
            "0" * 10 + "AA" + "0" * 3: "AAD",
            "A" * 15: "555",
        }
        for id15, expected in cases.items():
            with self.subTest(id15):
                self.assertEqual(build_fixtures.id_checksum(id15), expected)

    def test_synthetic_id_has_prefix_zero_padded_body_and_checksum(self) -> None:
        self.assertEqual(build_fixtures.synthetic_id("005", 2), "005000000000002AAA")
        self.assertEqual(build_fixtures.synthetic_id("0Xx", 1), "0Xx000000000001CAA")

    def test_synthetic_id_rejects_bad_input(self) -> None:
        for id15 in ("short", "0" * 18, "0000000-0000000"):
            with self.assertRaises(ValueError):
                build_fixtures.id_checksum(id15)
        for prefix, number in (("05", 1), ("005", 0), ("005", 1000)):
            with self.assertRaises(ValueError):
                build_fixtures.synthetic_id(prefix, number)


REAL = FIXTURES["real"]
SKIP_REAL = "fx/real is local-only (gitignored): build it with scripts/build_fixtures.py"


class SyntheticFixtureTests(unittest.TestCase):
    """tests/fixtures/synth: fully SYNTHETIC, committed, rebuilt by scripts/build_synth_fixture.py."""

    def test_is_up_to_date(self) -> None:
        self.assertEqual(build_synth_fixture.main(["--check"]), 0)

    def test_rows_hold_exactly_the_queried_fields(self) -> None:
        for name, fields in FIELDS.items():
            with self.subTest(name=name):
                found = rows("synth", name)
                self.assertTrue(found)
                for row in found:
                    self.assertEqual(set(row), fields)

    def test_record_ids_follow_the_documented_fake_pattern(self) -> None:
        for (name, field), prefix in KEY_PREFIXES.items():
            for row in rows("synth", name):
                value = str(row[field])
                with self.subTest(name=name, field=field):
                    self.assertTrue(value.startswith(prefix))
                    self.assertRegex(value, FAKE_ID.pattern)
                    self.assertEqual(value[15:], build_fixtures.id_checksum(value[:15]))

    def test_the_parser_reads_its_agent_and_actions(self) -> None:
        root = FIXTURES["synth"]
        files = {}
        for path in root.rglob("*"):
            if path.is_file() and path.name != "README.md":
                relative = path.relative_to(root).as_posix()
                key = relative if relative.startswith("records/") else f"metadata/{relative}"
                files[key] = path.read_bytes()
        (agent,) = parse_agents(Snapshot({}, files))["agents"]
        self.assertTrue(agent["analyzed"])
        self.assertEqual([t["name"] for t in agent["topics"]], ["Orders"])
        self.assertEqual(
            {(a["name"], a["target"]) for a in agent["actions"]},
            {("CancelOrder", "No_Such_Flow"), ("LookUpOrder", "synthns__Look_Up_Order")},
        )

    def test_flow_versions_join_to_flow_definitions(self) -> None:
        definitions = {r["DurableId"]: r for r in rows("synth", "FlowDefinitionView")}
        for version in rows("synth", "FlowVersionView"):
            definition = definitions[version["FlowDefinitionViewId"]]
            self.assertEqual(definition["ActiveVersionId"], version["DurableId"])


@unittest.skipUnless(REAL.is_dir(), SKIP_REAL)
class RealFormatFixtureTests(unittest.TestCase):
    """fx/real: the scrubbed real-format fixture, when it exists locally."""

    def test_rows_hold_exactly_the_queried_fields(self) -> None:
        for name, fields in FIELDS.items():
            with self.subTest(name=name):
                found = rows("real", name)
                self.assertTrue(found)
                for row in found:
                    self.assertEqual(set(row), fields)

    def test_record_ids_are_made_up_and_well_formed(self) -> None:
        for (name, field), prefix in KEY_PREFIXES.items():
            for row in rows("real", name):
                value = str(row[field])
                with self.subTest(name=name, field=field):
                    self.assertRegex(value, rf"^{re.escape(prefix)}0{{9}}\d{{3}}[A-Z0-5]{{3}}$")
                    self.assertEqual(value[15:], build_fixtures.id_checksum(value[:15]))

    def test_flow_versions_join_to_flow_definitions_as_the_readme_says(self) -> None:
        definitions = {r["DurableId"]: r for r in rows("real", "FlowDefinitionView")}
        versions = rows("real", "FlowVersionView")
        self.assertEqual(
            sorted(definitions), sorted(str(v["FlowDefinitionViewId"]) for v in versions)
        )
        for version in versions:
            definition = definitions[version["FlowDefinitionViewId"]]
            self.assertEqual(definition["ActiveVersionId"], version["DurableId"])


if __name__ == "__main__":
    unittest.main()
