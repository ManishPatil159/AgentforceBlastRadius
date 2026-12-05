"""Round 3 accuracy: rules R1-R8, the least-privilege diff and mode evidence (A1-A9).

The sample is scanned with its own blast-radius.config.json, as the answer key assumes.
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from conftest import sample_scan

from blast_radius.common import ScanError, validate
from blast_radius.config import load_config
from blast_radius.rules.r8_shared_user import _explanation as r8_explanation

REPOSITORY = Path(__file__).resolve().parents[1]
SAMPLE = REPOSITORY / "samples" / "vulnerable-org"
SNAPSHOT = SAMPLE / "snapshot"
CONFIG = SAMPLE / "blast-radius.config.json"
AS_OF = "2026-12-01"
Json = dict[str, Any]


def scan_sample(config: Path | None = CONFIG) -> Json:
    """The session's shared scan of the sample, with its config unless ``config`` is None."""
    return sample_scan(with_config=config is not None).report()


def finding(report: Json, finding_id: str) -> Json:
    return next(f for f in report["findings"] if f["id"] == finding_id)


def usage(report: Json, username: str) -> dict[str, Json]:
    user = next(u for u in report["agentUsers"] if u["username"] == username)
    return {
        f"{row['object']}.{p['permission']}": p
        for row in user["objects"]
        for p in row["permissions"]
    }


class AnswerKeyTests(unittest.TestCase):
    """A9: the answer key is the whole list, and any difference fails."""

    report: Json
    key: Json

    @classmethod
    def setUpClass(cls) -> None:
        cls.report = scan_sample()
        cls.key = json.loads((SAMPLE / "expected-findings.json").read_text(encoding="utf-8"))

    def test_findings_match_the_answer_key_exactly(self) -> None:
        def row(item: Json) -> tuple[str, str, str, tuple[str, ...]]:
            return (
                item["id"],
                item["severity"],
                item["confidence"],
                tuple(item.get("dependsOn", [])),
            )

        expected = sorted(row(e) for e in self.key["mustReport"])
        self.assertEqual(sorted(row(f) for f in self.report["findings"]), expected)
        found = {f["id"] for f in self.report["findings"]}
        self.assertFalse(found & {e["id"] for e in self.key["mustNotReport"]})

    def test_agents_match_the_answer_key(self) -> None:
        self.assertEqual([a["id"] for a in self.report["agents"]], self.key["agents"])

    def test_least_privilege_diff_matches_the_answer_key(self) -> None:
        """A4, and A1's usage counts."""
        for expected in self.key["leastPrivilegeDiff"]["users"]:
            with self.subTest(expected["username"]):
                user = next(
                    u for u in self.report["agentUsers"] if u["username"] == expected["username"]
                )
                self.assertEqual(user["agents"], expected["agents"])
                self.assertEqual(user["permissionSets"], expected["permissionSets"])
                self.assertEqual(user["incomplete"], expected["incomplete"])
                rows = usage(self.report, expected["username"])
                by_action: dict[str | None, list[str]] = {}
                for name, item in rows.items():
                    by_action.setdefault(item["action"], []).append(name)
                self.assertEqual(sorted(by_action.get("keep", [])), expected["keep"])
                self.assertEqual(sorted(by_action.get("remove", [])), expected["remove"])
                self.assertEqual(sorted(by_action.get("review", [])), expected["review"])
                self.assertEqual(sorted(by_action.get(None, [])), expected["bypassedNotGranted"])
                for name, counts in expected["usage"].items():
                    got = {k: len(rows[name][k]) for k in counts}
                    self.assertEqual(got, counts, name)
                for name, edges in expected["userModeEdges"].items():
                    self.assertEqual(rows[name]["userMode"], edges, name)

    def test_every_rule_is_reported_with_its_status(self) -> None:
        rules = self.report["scope"]["rules"]
        self.assertEqual([r["rule"] for r in rules], [f"R{n}" for n in range(1, 9)])
        for rule in rules:
            count = sum(f["rule"] == rule["rule"] for f in self.report["findings"])
            self.assertEqual(rule["findings"], count)
            self.assertEqual(rule["status"], "found" if count else "nothingFound")


class RuleTests(unittest.TestCase):
    report: Json
    bare: Json

    @classmethod
    def setUpClass(cls) -> None:
        cls.report = scan_sample()
        cls.bare = scan_sample(None)

    def test_a1_permission_usage_counts_every_way_a_grant_is_used(self) -> None:
        rows = usage(self.report, "agent-user@example.invalid")
        case_read = rows["Case.read"]
        self.assertEqual((len(case_read["userMode"]), len(case_read["bypassed"])), (1, 4))
        self.assertEqual(case_read["userMode"], ["reads|flow:Get_Case_Status|object:Case|Get_Case"])
        contact = rows["Contact.read"]
        self.assertEqual(contact["userMode"], ["reads|apex:CaseHistory|object:Contact|L29"])
        self.assertEqual(contact["bypassed"], ["reads|apex:CustomerLookup|object:Contact|L28"])

    def test_a2_explanations_say_with_or_without_sharing(self) -> None:
        with_sharing = ("CaseHistory", "CaseTagger", "LeadFinder", "RecordSearch")
        without = ("flow:Close_Case", "apex:CustomerLookup", "apex:AuditLog")
        for name in with_sharing:
            text = finding(self.report, f"R1:agent:Sample_Service_Agent:apex:{name}")["explanation"]
            self.assertIn("with sharing", text, name)
            self.assertIn("record sharing still applies", text, name)
            self.assertNotIn("without sharing", text, name)
        for node in without:
            text = finding(self.report, f"R1:agent:Sample_Service_Agent:{node}")["explanation"]
            self.assertIn("without sharing", text, node)
            self.assertIn("nor record sharing", text, node)
        # "Permissions don't limit them" is only said without sharing.
        for item in self.report["findings"]:
            if "permissions nor record sharing limit" in item["explanation"]:
                self.assertIn("without sharing", item["explanation"], item["id"])

    def test_a3_unverified_findings_are_at_most_inferred(self) -> None:
        review = finding(self.report, "R1:agent:Sample_Service_Agent:flow:Review_Lead")
        self.assertEqual(review["dependsOn"], ["AGENT_RUNTIME_CONTEXT"])
        self.assertEqual(review["confidence"], "inferred")
        for item in self.report["findings"]:
            if item["dependsOn"]:
                self.assertIn(item["confidence"], ("inferred", "ai-resolved", "unbounded"))

    def test_a4_diff_notes_that_removing_grants_does_not_stop_system_mode_steps(self) -> None:
        case = finding(self.report, "R3:agents:Lab_Agent,Sample_Service_Agent:unused:object:Case")
        self.assertIn("doesn't stop those steps", case["explanation"])
        self.assertIn("Close_Case", case["explanation"])
        items = case["fix"]["permissionDiff"]["items"]
        self.assertEqual(
            [(i["permissionSet"], i["permissions"], i["action"]) for i in items],
            [("Support_Agent_Access", ["create", "edit", "delete"], "remove")],
        )

    def test_r3_is_keyed_per_agent_user_and_merges_view_all(self) -> None:
        r3 = [f for f in self.report["findings"] if f["rule"] == "R3"]
        self.assertEqual(len(r3), 3)
        for item in r3:
            self.assertEqual(item["agents"], ["agent:Lab_Agent", "agent:Sample_Service_Agent"])
            self.assertEqual(len(item["paths"]), 2)
            self.assertIn("Lab Agent and Sample Service Agent share", item["explanation"])
        audit = finding(
            self.report, "R3:agents:Lab_Agent,Sample_Service_Agent:unused:object:Agent_Audit__c"
        )
        self.assertTrue(audit["title"].endswith("Read and View All"))
        self.assertFalse([f for f in r3 if f["id"].endswith(":viewAll")])

    def test_a5_data_leaving_the_org_is_high(self) -> None:
        r6 = finding(
            self.report, "R6:agent:Sample_Service_Agent:endpoint:namedCredential:Billing_API:send"
        )
        self.assertEqual(r6["severity"], "high")
        self.assertIn(
            "CustomerLookup reads Contact in system mode without sharing", r6["explanation"]
        )
        send = next(
            r
            for r in self.report["reach"]
            if r["agent"] == "agent:Sample_Service_Agent" and r["op"] == "send"
        )
        self.assertEqual(send["target"], "endpoint:namedCredential:Billing_API")

    def test_a6_mode_reasons_are_a_fixed_enum_with_token_and_line(self) -> None:
        for edge in self.report["edges"]:
            reason = edge["modeReason"]
            if reason is None:
                continue
            with self.subTest(edge["id"]):
                self.assertGreaterEqual(reason["line"], 1)
                if reason["code"].startswith("explicit-"):
                    self.assertTrue(reason["token"])

    def test_a6_schema_rejects_mode_none_and_mode_rule_context(self) -> None:
        bad_edge = copy.deepcopy(self.report)
        bad_edge["edges"][0]["modeRule"] = "context"
        with self.assertRaises(ScanError):
            validate(bad_edge, "report.schema.json")
        bad_mode = copy.deepcopy(self.report)
        bad_mode["reach"][0]["mode"] = "none"
        with self.assertRaises(ScanError):
            validate(bad_mode, "report.schema.json")
        edge_mode = copy.deepcopy(self.report)
        edge_mode["edges"][0]["mode"] = "none"
        with self.assertRaises(ScanError):
            validate(edge_mode, "report.schema.json")

    def test_a6_logic_facts_hold_only_mode_reasons(self) -> None:
        """logic.json, the parse stage's output, has no raw mode and no modeRule."""
        text = sample_scan().logic_json.decode("utf-8")
        self.assertNotIn('"modeRule"', text)
        self.assertNotIn('"mode"', text)
        logic = json.loads(text)
        sites = [
            s for c in logic["apexClasses"].values() for s in c["sites"] if s["kind"] == "data"
        ]
        self.assertTrue(sites)
        self.assertTrue(all(s["modeReason"] for s in sites))
        bad_code = copy.deepcopy(self.report)
        edge = next(e for e in bad_code["edges"] if e["modeReason"])
        edge["modeReason"]["code"] = "context"
        with self.assertRaises(ScanError):
            validate(bad_code, "report.schema.json")

    def test_a6_system_mode_sites_at_api_68_have_an_explicit_signal_in_source(self) -> None:
        nodes = {n["id"]: n for n in self.report["nodes"]}
        checked = 0
        for edge in self.report["edges"]:
            node = nodes[edge["from"]]
            if node["type"] != "apexClass" or node["attrs"]["apiVersion"] != "68.0":
                continue
            if edge["type"] == "sendsTo" or not {"systemWithSharing", "systemWithoutSharing"} & set(
                edge["effectiveModes"]
            ):
                continue
            reason = edge["modeReason"]
            with self.subTest(edge["id"]):
                self.assertEqual(reason["code"], "explicit-system-keyword")
                source = (SNAPSHOT / edge["evidence"][0]["file"]).read_text(encoding="utf-8")
                line = source.splitlines()[reason["line"] - 1]
                self.assertRegex(
                    line, r"(?i)WITH\s+SYSTEM_MODE|\bas\s+system\b|AccessLevel\.SYSTEM_MODE"
                )
                self.assertIn(reason["token"].split()[-1], line)
                checked += 1
        self.assertGreaterEqual(checked, 7)

    def test_a7_unresolved_system_mode_read_is_high(self) -> None:
        for finding_id in (
            "R7:agent:Sample_Service_Agent:apex:RecordSearch",
            "R1:agent:Sample_Service_Agent:apex:RecordSearch",
        ):
            item = finding(self.report, finding_id)
            self.assertEqual((item["severity"], item["confidence"]), ("high", "unbounded"))

    def test_a8_r4_and_r5_need_config(self) -> None:
        statuses = {r["rule"]: r["status"] for r in self.bare["scope"]["rules"]}
        self.assertEqual(statuses["R4"], "needsConfig")
        self.assertEqual(statuses["R5"], "needsConfig")
        self.assertFalse([f for f in self.bare["findings"] if f["rule"] in ("R4", "R5")])
        self.assertFalse(self.bare["scope"]["config"])
        with_config = {r["rule"]: r["status"] for r in self.report["scope"]["rules"]}
        self.assertEqual(with_config["R4"], "found")

    def test_a8_r8_groups_agents_by_user(self) -> None:
        r8 = finding(self.report, "R8:agents:Lab_Agent,Sample_Service_Agent")
        self.assertEqual(r8["severity"], "medium")
        self.assertEqual(len(r8["paths"]), 2)
        self.assertIn("every grant the other needs", r8["explanation"])
        self.assertIn("removing a grant changes both.", r8["explanation"])

    def test_r8_wording_for_three_or_more_agents(self) -> None:
        text = r8_explanation(["A", "B", "C"], ["Set"])
        self.assertIn("every grant the others need", text)
        self.assertIn("removing a grant changes all of them.", text)

    def test_synthetic_components_are_listed(self) -> None:
        self.assertEqual(
            self.report["snapshot"]["synthetic"],
            ["agent:Lab_Agent", "agent:Order_Help_Agent", "flow:Get_Order_Status"],
        )


class ConfigTests(unittest.TestCase):
    def write(self, folder: str, content: Json) -> Path:
        path = Path(folder) / "blast-radius.config.json"
        path.write_text(json.dumps(content), encoding="utf-8")
        return path

    def test_sample_config_loads(self) -> None:
        config = load_config(CONFIG)
        assert config is not None
        self.assertIn("Contact.National_ID__c", config["sensitiveFields"]["add"])

    def test_suppressions_and_redaction_fail_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for extra in (
                {
                    "suppressions": [
                        {"findingId": "x", "owner": "o", "reason": "r", "expires": "2027-01-01"}
                    ]
                },
                {"redact": True},
            ):
                with self.subTest(extra), self.assertRaises(ScanError):
                    load_config(self.write(folder, {"configVersion": 1, **extra}))

    def test_invalid_config_fails(self) -> None:
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ScanError):
            load_config(self.write(folder, {"configVersion": 1, "sensitiveFields": {"add": ["x"]}}))

    def test_missing_config_fails(self) -> None:
        with self.assertRaises(ScanError):
            load_config(REPOSITORY / "no-such-config.json")


if __name__ == "__main__":
    unittest.main()
