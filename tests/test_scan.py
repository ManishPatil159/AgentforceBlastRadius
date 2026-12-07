"""The walking skeleton: scan the sample snapshot and check the report.

Run with ``uv run pytest``.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import shutil
import socket
import tempfile
import unittest
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

import build_sample_snapshot
from conftest import sample_scan, skip_unless_ci
from page_html import parse

from blast_radius.common import ScanError, canonical_json
from blast_radius.extract.snapshot import content_hash, file_counts, read_content
from blast_radius.extract.snapshot import load as load_snapshot
from blast_radius.graph.model import (
    MAY_SEND,
    UNKNOWN_DESTINATION,
    action_type_label,
    not_analyzed_summary,
)
from blast_radius.parse import xml
from blast_radius.parse.logic import parse_logic
from blast_radius.pipeline import REPORT_HTML, REPORT_JSON, scan
from blast_radius.report.html import embed_json

REPOSITORY = Path(__file__).resolve().parents[1]
SAMPLE = REPOSITORY / "samples" / "vulnerable-org"
SNAPSHOT = SAMPLE / "snapshot"
AS_OF = "2026-12-01"
AGENT = "agent:Sample_Service_Agent"
PLANNER = "metadata/genAiPlannerBundles/Sample_Service_Agent_v2/Sample_Service_Agent_v2.genAiPlannerBundle"
Json = dict[str, Any]


@contextmanager
def snapshot_copy(source: Path = SNAPSHOT) -> Iterator[Path]:
    """A writable copy of a snapshot, in a temporary folder."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "snapshot"
        shutil.copytree(source, root)
        yield root


def reseal(root: Path) -> None:
    """Rewrite the manifest after editing a snapshot's files on purpose."""
    path = root / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    files = read_content(root)
    manifest.update(
        {
            "apiVersion": "68.0",
            "contentHash": content_hash(files),
            "extractedAt": "test",
            "fileCounts": file_counts(files),
            "orgId": "test",
            "snapshotFormat": 1,
            "source": "local",
            "toolVersion": manifest.get("toolVersion", "test"),
        }
    )
    path.write_bytes(canonical_json(manifest))


def edit(root: Path, relative: str, change: Callable[[str], str]) -> None:
    path = root / relative
    before = path.read_text(encoding="utf-8")
    after = change(before)
    assert after != before, relative
    path.write_text(after, encoding="utf-8", newline="")
    reseal(root)


def run(snapshot: Path) -> tuple[Json, str]:
    with tempfile.TemporaryDirectory() as out:
        report = scan(snapshot, Path(out), AS_OF)
        page = (Path(out) / REPORT_HTML).read_text(encoding="utf-8")
        stored = json.loads((Path(out) / REPORT_JSON).read_text(encoding="utf-8"))
    assert stored == report
    return report, page


class SampleScanTests(unittest.TestCase):
    report: Json
    page: str

    @classmethod
    def setUpClass(cls) -> None:
        shared = sample_scan()
        cls.report, cls.page = shared.report(), shared.page()

    def test_without_config_r4_and_r5_need_config_and_the_rest_match_the_key(self) -> None:
        key = json.loads((SAMPLE / "expected-findings.json").read_text(encoding="utf-8"))
        needs = key["rulesWithoutConfig"]["needsConfig"]
        self.assertEqual(self.report["scope"]["rulesNotEvaluated"], needs)
        expected = {e["id"] for e in key["mustReport"] if e["id"].split(":")[0] not in needs}
        self.assertEqual({f["id"] for f in self.report["findings"]}, expected)

    def test_assumption_tags_match_the_answer_key(self) -> None:
        key = json.loads((SAMPLE / "expected-findings.json").read_text(encoding="utf-8"))
        tagged = {e["id"] for e in key["mustReport"] if e.get("dependsOn")}
        for finding in self.report["findings"]:
            with self.subTest(finding["id"]):
                self.assertEqual(bool(finding["dependsOn"]), finding["id"] in tagged)

    def test_safe_control_stays_in_user_mode(self) -> None:
        flow = next(n for n in self.report["nodes"] if n["id"] == "flow:Get_Case_Status")
        self.assertEqual(flow["attrs"]["effectiveContexts"], ["user"])
        reads = [
            e
            for e in self.report["edges"]
            if e["from"] == "flow:Get_Case_Status" and e["type"] == "reads"
        ]
        self.assertEqual([e["effectiveModes"] for e in reads], [["user"]])

    def test_delete_reach_is_an_escalation_with_a_declared_path(self) -> None:
        entry = next(
            r for r in self.report["reach"] if r["target"] == "object:Case" and r["op"] == "D"
        )
        self.assertEqual(
            (entry["mode"], entry["basis"], entry["confidence"]),
            ("systemWithoutSharing", "escalation", "declared"),
        )
        first = next(p for p in self.report["paths"] if p["id"] == entry["paths"][0])
        self.assertEqual(
            first["edges"][-1], "deletes|flow:Close_Case|object:Case|Delete_Duplicate_Case"
        )

    def test_every_unbounded_edge_is_an_unresolved_site(self) -> None:
        coverage = self.report["coverage"]
        unresolved = {u["site"] for u in coverage["unresolved"]}
        owners = {e["from"] for e in self.report["edges"] if e["confidence"] == "unbounded"}
        # A step into a target the tool can't follow belongs to that target (D-044).
        self.assertEqual(
            {u["target"] or u["site"].split("#")[0] for u in coverage["unresolved"]}, owners
        )
        self.assertIn("target:externalService:Shipping_Tracker", owners)
        self.assertEqual(
            coverage["overall"]["total"] - coverage["overall"]["resolved"], len(unresolved)
        )
        # Apex is parsed: only RecordSearch's dynamic query stays unresolved, and Order
        # Help Agent's External Service action isn't analyzed.
        self.assertEqual(coverage["overall"], {"resolved": 36, "total": 38})
        self.assertEqual(
            [(i["owner"], i["actionType"], i["label"]) for i in coverage["notAnalyzed"]],
            [
                (
                    "action:Order_Help_Agent.Orders.TrackOrderShipment",
                    "externalService",
                    "External Service",
                )
            ],
        )
        agent = next(a for a in self.report["agents"] if a["id"] == AGENT)
        self.assertTrue(agent["summary"]["lowerBound"])

    def test_every_finding_has_paths_with_evidence(self) -> None:
        paths = {p["id"]: p for p in self.report["paths"]}
        edges = {e["id"]: e for e in self.report["edges"]}
        for finding in self.report["findings"]:
            with self.subTest(finding["id"]):
                self.assertTrue(finding["paths"])
                for path_id in finding["paths"]:
                    for edge_id in paths[path_id]["edges"]:
                        if edges[edge_id]["type"] not in ("runsAs",):
                            self.assertTrue(edges[edge_id]["evidence"], edge_id)

    def test_output_is_byte_identical_between_runs(self) -> None:
        # A scan of its own against the session's shared one.
        shared = sample_scan()
        with tempfile.TemporaryDirectory() as out:
            scan(SNAPSHOT, Path(out), AS_OF)
            self.assertEqual((Path(out) / REPORT_JSON).read_bytes(), shared.report_json)
            self.assertEqual((Path(out) / REPORT_HTML).read_bytes(), shared.report_html)

    def test_no_absolute_paths_or_identifiers_in_the_report(self) -> None:
        text = canonical_json(self.report).decode("utf-8")
        self.assertNotRegex(text, r"[A-Za-z]:[\\/]|/(?:home|Users|tmp)/")
        self.assertNotRegex(text, r"00[Dd][A-Za-z0-9]{12}")
        for address in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text):
            self.assertTrue(address.endswith(".invalid"), address)

    def test_unretrieved_flows_lists_only_flows_without_source(self) -> None:
        self.assertEqual(parse_logic(load_snapshot(SNAPSHOT))["unretrievedFlows"], {})
        with snapshot_copy() as root:
            (root / "metadata" / "flows" / "Review_Lead.flow-meta.xml").unlink()
            reseal(root)
            logic = parse_logic(load_snapshot(root))
        self.assertEqual(sorted(logic["unretrievedFlows"]), ["Review_Lead"])
        self.assertNotIn("Review_Lead", logic["flows"])

    def test_edge_modes_follow_the_architecture(self) -> None:
        """Edges carry no ``mode``: ``effectiveModes`` is the mode, ``modeReason`` why (§3.3)."""
        nodes = {n["id"]: n for n in self.report["nodes"]}
        for edge in self.report["edges"]:
            with self.subTest(edge["id"]):
                self.assertNotIn("mode", edge)
                self.assertNotIn("modeRule", edge)
                if nodes[edge["to"]]["type"] == "unbounded":
                    self.assertTrue(edge["effectiveModes"])
                elif edge["type"] in ("reads", "creates", "updates", "deletes", "sendsTo"):
                    self.assertIsNotNone(edge["modeReason"])
                    self.assertTrue(edge["effectiveModes"])
                else:
                    self.assertIsNone(edge["modeReason"])
                    self.assertEqual(edge["effectiveModes"], [])

    def test_identity_carries_the_grants_the_map_shows(self) -> None:
        identity = next(
            n for n in self.report["nodes"] if n["id"] == "identity:agent-user:Sample_Service_Agent"
        )
        self.assertEqual(identity["attrs"]["permissionSets"], ["Support_Agent_Access"])
        self.assertEqual(
            identity["attrs"]["objectAccess"]["Agent_Audit__c"]["viewAll"], ["Support_Agent_Access"]
        )

    def test_committed_snapshot_is_up_to_date(self) -> None:
        self.assertEqual(build_sample_snapshot.main(["--check"]), 0)


class PageSecurityTests(unittest.TestCase):
    page: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.page = sample_scan().page()

    def test_policy_allows_only_this_pages_script_and_style(self) -> None:
        doc = parse(self.page)
        policy = doc.find("meta", http_equiv="Content-Security-Policy").attrs["content"]
        rules = dict(part.strip().split(" ", 1) for part in policy.split(";"))
        self.assertEqual(rules["default-src"], "'none'")
        self.assertEqual(rules["connect-src"], "'none'")
        # The page's own script and style: the elements without attributes.
        scripts = [e.text() for e in doc.find_all("script") if not e.attrs]
        styles = [e.text() for e in doc.find_all("style") if not e.attrs]
        self.assertEqual(len(scripts), 1)
        self.assertEqual(len(styles), 1)

        def digest(text: str) -> str:
            return (
                "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"
            )

        self.assertEqual(rules["script-src"], digest(scripts[0]))
        self.assertEqual(rules["style-src"], digest(styles[0]))

    def test_page_loads_nothing_from_outside(self) -> None:
        self.assertNotRegex(self.page, r"(?i)\b(?:src|href|action)\s*=")
        self.assertNotRegex(self.page, r"(?i)\son[a-z]+\s*=")
        self.assertNotRegex(self.page, r"(?i)\b(?:fetch|XMLHttpRequest|WebSocket|innerHTML|eval)\b")
        urls = set(re.findall(r"https?://[^\s\"'<>]+", self.page))
        self.assertEqual(urls, {"http://www.w3.org/2000/svg"} & urls)

    def test_embedded_json_cannot_close_its_script(self) -> None:
        hostile = {"label": "</script><script>alert(1)</script><!--", "x": "&lt;\u2028"}
        embedded = embed_json(hostile)
        self.assertNotIn("<", embedded)
        self.assertNotIn(">", embedded)
        self.assertNotIn("&", embedded)
        self.assertEqual(json.loads(embedded), hostile)

    def test_hostile_metadata_text_is_escaped_everywhere(self) -> None:
        hostile = '<img src=x onerror=alert(1)>"‮</script>'
        bundle = "metadata/genAiPlannerBundles/Sample_Service_Agent_v2/Sample_Service_Agent_v2.genAiPlannerBundle"
        with snapshot_copy() as root:
            edit(
                root,
                "metadata/flows/Close_Case.flow-meta.xml",
                lambda t: t.replace(
                    "<label>Close Case</label>", f"<label>{xml_escape(hostile)}</label>"
                ),
            )
            edit(
                root,
                bundle,
                lambda t: t.replace(
                    "<masterLabel>Close Case</masterLabel>",
                    f"<masterLabel>{xml_escape(hostile)}</masterLabel>",
                ),
            )
            report, page = run(root)
        labels = {n["id"]: n["label"] for n in report["nodes"]}
        self.assertEqual(labels["flow:Close_Case"], hostile)
        self.assertEqual(labels["action:Sample_Service_Agent.Cases.CloseCase"], hostile)
        self.assertNotIn("<img", page)
        self.assertNotIn("‮", page)
        self.assertEqual(page.count("</script>"), 3)
        # Shown on the map box, in the drawer template and in aria labels, always escaped.
        self.assertGreaterEqual(page.count("&lt;img src=x onerror=alert(1)&gt;"), 2)


def figures(report: Json) -> list[tuple[str, str]]:
    return [(f["value"], f["label"]) for f in report["map"]["figures"]]


def xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


class UnsupportedPartsTests(unittest.TestCase):
    def test_unsupported_flow_element_becomes_an_unresolved_site(self) -> None:
        email = (
            "<actionCalls><name>Send_Note</name><label>Send Note</label><locationX>0</locationX>"
            "<locationY>0</locationY><actionName>emailSimple</actionName><actionType>emailSimple</actionType>"
            "</actionCalls>"
        )
        with snapshot_copy() as root:
            edit(
                root,
                "metadata/flows/Review_Lead.flow-meta.xml",
                lambda t: t.replace("<apiVersion>", email + "<apiVersion>", 1),
            )
            report, _ = run(root)
        site = next(
            u for u in report["coverage"]["unresolved"] if u["site"] == "flow:Review_Lead#Send_Note"
        )
        self.assertIn("Send_Note on line", site["reason"])
        self.assertIn("(Send email) isn't analyzed yet", site["reason"])
        self.assertIn("may also send data out of the org", site["reason"])
        self.assertEqual(report["coverage"]["overall"], {"resolved": 36, "total": 39})

    def test_unknown_target_type_and_missing_flow_are_unbounded(self) -> None:
        planner = "metadata/genAiPlannerBundles/Sample_Service_Agent_v2/Sample_Service_Agent_v2.genAiPlannerBundle"

        def retarget(text: str) -> str:
            text = text.replace(
                "<invocationTarget>CaseTagger</invocationTarget>\n            <invocationTargetType>apex</invocationTargetType>",
                "<invocationTarget>Tag_It</invocationTarget>\n            <invocationTargetType>mcpTool</invocationTargetType>",
            )
            return text.replace(
                "<invocationTarget>Get_Case_Status</invocationTarget>",
                "<invocationTarget>No_Such_Flow</invocationTarget>",
            )

        with snapshot_copy() as root:
            edit(root, planner, retarget)
            report, _ = run(root)
        reasons = {u["site"]: u["reason"] for u in report["coverage"]["unresolved"]}
        self.assertIn("Tag_It (MCP tool)", reasons["action:Sample_Service_Agent.Cases.TagCase"])
        missing = reasons["action:Sample_Service_Agent.Cases.GetCaseStatus"]
        self.assertTrue(missing.startswith("Flow No_Such_Flow, called on line"), missing)
        self.assertIn("so this step is treated as able to", missing)
        self.assertIn("flow-target-missing", {w["code"] for w in report["warnings"]})

    def test_actions_not_analyzed_are_labelled_by_type_and_may_send(self) -> None:
        def retarget(text: str) -> str:
            for target, kind in (
                ("CaseHistory", "externalService"),
                ("LegacyCaseCount", "generatePromptResponse"),
                ("CaseNoteWriter", "mcpTool"),
            ):
                text = text.replace(
                    f"<invocationTarget>{target}</invocationTarget>\n"
                    "            <invocationTargetType>apex</invocationTargetType>",
                    f"<invocationTarget>{target}</invocationTarget>\n"
                    f"            <invocationTargetType>{kind}</invocationTargetType>",
                )
            return text

        with snapshot_copy() as root:
            edit(root, PLANNER, retarget)
            report, page = run(root)
        coverage = report["coverage"]
        mine = {
            i["owner"]: (i["kind"], i["actionType"], i["label"], i["target"])
            for i in coverage["notAnalyzed"]
            if i["owner"].startswith("action:Sample_Service_Agent")
        }
        self.assertEqual(
            mine,
            {
                "action:Sample_Service_Agent.Cases.CaseHistory": (
                    "agentAction",
                    "externalService",
                    "External Service",
                    "CaseHistory",
                ),
                "action:Sample_Service_Agent.Cases.CountCases": (
                    "agentAction",
                    "generatePromptResponse",
                    "Prompt template",
                    "LegacyCaseCount",
                ),
                "action:Sample_Service_Agent.Cases.AddCaseNote": (
                    "agentAction",
                    "mcpTool",
                    "MCP tool",
                    "CaseNoteWriter",
                ),
            },
        )
        # One unresolved site each, and one shared destination for every possible send.
        unresolved = {u["site"] for u in coverage["unresolved"]}
        self.assertLessEqual(set(mine), unresolved)
        sends = [e for e in report["edges"] if e["to"] == UNKNOWN_DESTINATION]
        # Each target owns its possible send: one node per target (D-044).
        self.assertEqual(
            {e["from"] for e in sends},
            {
                "target:externalService:CaseHistory",
                "target:generatePromptResponse:LegacyCaseCount",
                "target:mcpTool:CaseNoteWriter",
                "target:externalService:Shipping_Tracker",
            },
        )
        self.assertTrue(
            all(e["type"] == "sendsTo" and e["confidence"] == "unbounded" for e in sends)
        )
        # A possible send is not a reach entry, so R6 and R4 don't fire for it.
        self.assertFalse([r for r in report["reach"] if r["target"] == UNKNOWN_DESTINATION])
        self.assertFalse(
            [
                f
                for f in report["findings"]
                if f["rule"] in ("R4", "R6") and f["subject"] == UNKNOWN_DESTINATION
            ]
        )
        r7 = next(
            f
            for f in report["findings"]
            if f["rule"] == "R7" and f["subject"] == "target:generatePromptResponse:LegacyCaseCount"
        )
        self.assertEqual(r7["title"], "Unresolved reach: Prompt template LegacyCaseCount")
        self.assertIn("Used by 1 action in Cases: Cases › Count Cases.", r7["explanation"])
        self.assertIn("LegacyCaseCount (Prompt template), isn't analyzed yet", r7["explanation"])
        self.assertTrue(r7["explanation"].endswith(MAY_SEND))
        self.assertIn("Review by hand", r7["fix"]["summary"])
        # The page counts them by type, and the map shows one Unknown destination box.
        summary = "4 actions not analyzed: 2 External Services, 1 MCP tool, 1 Prompt template"
        self.assertIn(summary, page.replace("·", "·"))
        boxes = [b for b in report["map"]["dataBoxes"] if b["id"] == UNKNOWN_DESTINATION]
        self.assertEqual(len(boxes), 1)
        self.assertTrue(boxes[0]["maybe"])
        # Key figures count known reach only; steps not analyzed have their own line (D-044).
        self.assertIn(("1", "sends data out of the org"), figures(report))
        self.assertEqual(
            report["map"]["headlineNote"],
            "Five steps the tool can’t analyze may also read, change or send data.",
        )

    def test_flow_action_not_analyzed_may_send(self) -> None:
        email = (
            "<actionCalls><name>Send_Note</name><label>Send Note</label><locationX>0</locationX>"
            "<locationY>0</locationY><actionName>emailSimple</actionName><actionType>emailSimple</actionType>"
            "</actionCalls>\n"
            "<actionCalls><name>Alert_Owner</name><label>Alert</label><locationX>0</locationX>"
            "<locationY>0</locationY><actionName>Lead.Owner_Alert</actionName><actionType>emailAlert</actionType>"
            "</actionCalls>\n"
            "<actionCalls><name>Do_Thing</name><label>Do</label><locationX>0</locationX>"
            "<locationY>0</locationY><actionName>thing</actionName><actionType>someNewType</actionType>"
            "</actionCalls>"
        )
        with snapshot_copy() as root:
            edit(
                root,
                "metadata/flows/Review_Lead.flow-meta.xml",
                lambda t: t.replace("<apiVersion>", email + "<apiVersion>", 1),
            )
            report, _ = run(root)
        flow = {
            i["site"]: (i["kind"], i["label"])
            for i in report["coverage"]["notAnalyzed"]
            if i["owner"] == "flow:Review_Lead"
        }
        self.assertEqual(
            flow,
            {
                "flow:Review_Lead#Send_Note": ("flowAction", "Send email"),
                "flow:Review_Lead#Alert_Owner": ("flowAction", "Email alert"),
                "flow:Review_Lead#Do_Thing": ("flowAction", "Type 'someNewType'"),
            },
        )
        targets = {
            "target:emailSimple:emailSimple",
            "target:emailAlert:Lead.Owner_Alert",
            "target:someNewType:thing",
        }
        sends = [
            e for e in report["edges"] if e["from"] in targets and e["to"] == UNKNOWN_DESTINATION
        ]
        self.assertEqual(len(sends), 3)
        r7 = next(
            f
            for f in report["findings"]
            if f["rule"] == "R7" and f["subject"] == "target:emailSimple:emailSimple"
        )
        self.assertIn("Called by Review_Lead.", r7["explanation"])
        self.assertIn("Flow element Send_Note on line", r7["explanation"])
        self.assertTrue(r7["explanation"].endswith(MAY_SEND))
        self.assertEqual(r7["explanation"].count(MAY_SEND), 1)
        # Each call is a box under the Flow, with a dashed line to the destination.
        lines = [
            line
            for line in report["map"]["lines"]
            if line["kind"] == "data" and line["from"] in targets
        ]
        self.assertIn(UNKNOWN_DESTINATION, {line["to"] for line in lines})
        parents = {b["id"]: b["parent"] for b in report["map"]["logic"]}
        self.assertEqual({parents[t] for t in targets}, {"flow:Review_Lead"})
        self.assertIn("4 actions not analyzed", report["map"]["notAnalyzed"])
        # A possible send isn't a known one: R6 is unchanged.
        self.assertEqual(sum(f["rule"] == "R6" for f in report["findings"]), 1)

    def test_action_type_labels_and_summary(self) -> None:
        self.assertEqual(action_type_label("generatePromptResponse"), "Prompt template")
        self.assertEqual(action_type_label("retriever"), "Data 360 retriever")
        self.assertEqual(action_type_label("standardInvocableAction"), "Standard action")
        self.assertEqual(action_type_label("somethingNew"), "Type 'somethingNew'")
        self.assertEqual(action_type_label(None), "No target type")
        self.assertEqual(action_type_label("emailSimple", flow=True), "Send email")
        self.assertEqual(action_type_label("emailAlert", flow=True), "Email alert")
        self.assertEqual(action_type_label("externalService", flow=True), "External Service")
        self.assertEqual(action_type_label("", flow=True), "No action type")
        items = [{"label": x} for x in ("Prompt template", "External Service", "External Service")]
        self.assertEqual(
            not_analyzed_summary(items),
            "3 actions not analyzed: 2 External Services, 1 Prompt template",
        )
        self.assertEqual(
            not_analyzed_summary([{"label": "Type 'x'"}] * 2), "2 actions not analyzed: 2 Type 'x'"
        )
        self.assertEqual(not_analyzed_summary([]), "")

    def test_incomplete_diff_never_says_remove(self) -> None:
        """A step that isn't analyzed may use any grant: every text says review, not remove."""

        def retarget(text: str) -> str:
            return text.replace(
                "<invocationTarget>CaseHistory</invocationTarget>\n"
                "            <invocationTargetType>apex</invocationTargetType>",
                "<invocationTarget>CaseHistory</invocationTarget>\n"
                "            <invocationTargetType>externalService</invocationTargetType>",
            )

        with snapshot_copy() as root:
            edit(root, PLANNER, retarget)
            report, page = run(root)
        shared = next(u for u in report["agentUsers"] if u["username"].startswith("agent-user@"))
        self.assertTrue(shared["incomplete"])
        actions = {p["action"] for r in shared["objects"] for p in r["permissions"]}
        self.assertIn("review", actions)
        self.assertNotIn("remove", actions)
        # Everything a person reads: the page, its drawers (templates), not the embedded data.
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
        for word in ("can be removed", "Remove", "not needed"):
            self.assertNotIn(word, text)
        self.assertIn("Bypassed ×3 · review", text)
        self.assertIn("Review them first", text)
        figures_now = dict((label, value) for value, label in figures(report))
        self.assertIn("editable grants never used · review first", figures_now)
        r3 = [f for f in report["findings"] if f["rule"] == "R3"]
        self.assertTrue(r3)
        for item in r3:
            self.assertTrue(item["fix"]["summary"].startswith("Review "), item["fix"]["summary"])

    def test_odd_action_targets_get_plain_messages(self) -> None:
        def retarget(text: str) -> str:
            text = text.replace(
                "<invocationTarget>Get_Case_Status</invocationTarget>",
                "<invocationTarget></invocationTarget>",
            )
            text = text.replace("<invocationTarget>CaseHistory</invocationTarget>\n", "", 1)
            return text.replace(
                "            <invocationTargetType>apex</invocationTargetType>\n"
                "            <isConfirmationRequired>false</isConfirmationRequired>\n"
                "            <isIncludeInProgressIndicator>true</isIncludeInProgressIndicator>\n"
                "            <localDeveloperName>CountCases</localDeveloperName>",
                "            <isConfirmationRequired>false</isConfirmationRequired>\n"
                "            <isIncludeInProgressIndicator>true</isIncludeInProgressIndicator>\n"
                "            <localDeveloperName>CountCases</localDeveloperName>",
            )

        with snapshot_copy() as root:
            edit(root, PLANNER, retarget)
            report, _ = run(root)
        reasons = {u["site"]: u["reason"] for u in report["coverage"]["unresolved"]}
        status = reasons["action:Sample_Service_Agent.Cases.GetCaseStatus"]
        self.assertTrue(status.startswith("This Flow action names no Flow, so"), status)
        history = reasons["action:Sample_Service_Agent.Cases.CaseHistory"]
        self.assertTrue(history.startswith("This Apex action names no class, so"), history)
        count = reasons["action:Sample_Service_Agent.Cases.CountCases"]
        self.assertTrue(count.startswith("This action has no target type"), count)
        self.assertTrue(count.endswith(MAY_SEND), count)
        for text in reasons.values():
            self.assertNotIn("None", text)
        labels = {i["owner"]: i["label"] for i in report["coverage"]["notAnalyzed"]}
        self.assertEqual(labels["action:Sample_Service_Agent.Cases.CountCases"], "No target type")

    def test_unrecognised_run_mode_is_cautious_and_warned(self) -> None:
        with snapshot_copy() as root:
            edit(
                root,
                "metadata/flows/Get_Case_Status.flow-meta.xml",
                lambda t: t.replace("<runInMode>UserMode<", "<runInMode>FutureMode<"),
            )
            report, _ = run(root)
        flow = next(n for n in report["nodes"] if n["id"] == "flow:Get_Case_Status")
        self.assertEqual(flow["attrs"]["effectiveContexts"], ["systemWithoutSharing"])
        self.assertIn(
            "R1:agent:Sample_Service_Agent:flow:Get_Case_Status",
            {f["id"] for f in report["findings"]},
        )
        self.assertIn("flow-unknown-run-mode", {w["code"] for w in report["warnings"]})


class FailureTests(unittest.TestCase):
    def assert_fails_without_report(self, root: Path, message: str) -> None:
        with tempfile.TemporaryDirectory() as out:
            (Path(out) / REPORT_HTML).write_text("stale", encoding="utf-8")
            with self.assertRaisesRegex(ScanError, message):
                scan(root, Path(out), AS_OF)
            self.assertFalse((Path(out) / REPORT_HTML).exists())
            self.assertFalse((Path(out) / REPORT_JSON).exists())

    def test_changed_snapshot_without_new_manifest_fails(self) -> None:
        with snapshot_copy() as root:
            path = root / "records" / "ObjectPermissions.json"
            path.write_text(
                path.read_text(encoding="utf-8").replace("false", "true", 1), encoding="utf-8"
            )
            self.assert_fails_without_report(root, "content hash")

    def test_flow_without_source_and_without_records_fails(self) -> None:
        with snapshot_copy() as root:
            (root / "metadata" / "flows" / "Review_Lead.flow-meta.xml").unlink()
            reseal(root)
            self.assert_fails_without_report(root, "Review_Lead")

    def test_unmanaged_flow_that_was_not_retrieved_fails(self) -> None:
        with snapshot_copy() as root:
            (root / "metadata" / "flows" / "Review_Lead.flow-meta.xml").unlink()
            reseal(root)
            self.assertIn(
                '"ManageableState": "unmanaged"',
                (root / "records" / "FlowDefinitionView.json").read_text(encoding="utf-8"),
            )
            self.assert_fails_without_report(root, "can't be classified")

    def test_xml_with_a_doctype_is_refused(self) -> None:
        bomb = '<?xml version="1.0"?><!DOCTYPE Flow [<!ENTITY x "xx">]><Flow>&x;</Flow>'
        with self.assertRaises(ScanError):
            xml.parse(bomb, "evil.flow-meta.xml", "Flow")
        external = '<?xml version="1.0"?><!DOCTYPE Flow [<!ENTITY x SYSTEM "file:///etc/passwd">]><Flow>&x;</Flow>'
        with self.assertRaises(ScanError):
            xml.parse(external, "evil.flow-meta.xml", "Flow")

    def test_doctype_is_refused_in_any_case(self) -> None:
        """The check before parsing refuses a DTD whatever its case, entity and all."""
        for keyword in ("doctype", "DocType", "DOCTYPE"):
            text = f'<?xml version="1.0"?><!{keyword} Flow [<!ENTITY x "xx">]><Flow>&x;</Flow>'
            with (
                self.subTest(keyword),
                self.assertRaisesRegex(ScanError, "a DOCTYPE isn't allowed"),
            ):
                xml.parse(text, "evil.flow-meta.xml", "Flow")

    def test_link_inside_a_snapshot_is_refused(self) -> None:
        with snapshot_copy() as root, tempfile.TemporaryDirectory() as outside:
            secret = Path(outside) / "secret.txt"
            secret.write_text("outside the snapshot", encoding="utf-8")
            try:
                (root / "metadata" / "classes" / "Linked.cls").symlink_to(secret)
            except OSError:
                skip_unless_ci("this account can't create symbolic links")
            with self.assertRaisesRegex(ScanError, "links aren't allowed"):
                read_content(root)

    def test_oversized_file_is_refused(self) -> None:
        with (
            snapshot_copy() as root,
            mock.patch("blast_radius.extract.snapshot._MAX_FILE_BYTES", 100),
            self.assertRaisesRegex(ScanError, "larger than 100 bytes"),
        ):
            read_content(root)

    def test_scan_needs_no_network(self) -> None:
        def refuse(*_: object, **__: object) -> None:
            raise AssertionError("network access during a scan")

        with (
            mock.patch.object(socket.socket, "connect", refuse),
            mock.patch.object(socket, "create_connection", refuse),
            mock.patch.object(socket, "getaddrinfo", refuse),
        ):
            report, _ = run(SNAPSHOT)
        self.assertTrue(report["findings"])


class SharedUserFixtureTests(unittest.TestCase):
    """The SYNTHETIC R8 fixture scans, and both agents resolve to one user."""

    def test_two_agents_resolve_to_one_agent_user(self) -> None:
        fixture = REPOSITORY / "tests" / "fixtures" / "shared-user"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "snapshot"
            for part in ("metadata", "records"):
                shutil.copytree(fixture / part, root / part)
            reseal(root)
            report, _ = run(root)
        agents = [a["id"] for a in report["agents"] if a["analyzed"]]
        self.assertEqual(agents, ["agent:Lab_Agent", "agent:Sample_Service_Agent"])
        users = {n["attrs"]["userId"] for n in report["nodes"] if n["type"] == "identity"}
        identities = [n["id"] for n in report["nodes"] if n["type"] == "identity"]
        self.assertEqual(len(identities), 2)
        self.assertEqual(len(users), 1)
        key = json.loads((fixture / "expected-findings.json").read_text(encoding="utf-8"))
        self.assertEqual(
            [f["id"] for f in report["findings"]], [e["id"] for e in key["mustReport"]]
        )
        # Two action targets, and the one Flow step both agents reach.
        self.assertEqual(report["coverage"]["overall"], {"resolved": 3, "total": 3})


if __name__ == "__main__":
    unittest.main()
