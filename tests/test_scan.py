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

from blast_radius.common import ScanError, canonical_json
from blast_radius.extract.snapshot import content_hash, file_counts, read_content
from blast_radius.extract.snapshot import load as load_snapshot
from blast_radius.parse import xml
from blast_radius.parse.logic import parse_logic
from blast_radius.pipeline import REPORT_HTML, REPORT_JSON, scan
from blast_radius.report.html import embed_json
from blast_radius.report.layout import (
    HEADER,
    PERMISSION_TEXT_X,
    TEXT_SIZE,
    TITLE_SIZE,
    Diagram,
    diagram,
    tag_width,
    text_width,
)
from blast_radius.report.view import AgentGraph, matrix

REPOSITORY = Path(__file__).resolve().parents[1]
SAMPLE = REPOSITORY / "samples" / "vulnerable-org"
SNAPSHOT = SAMPLE / "snapshot"
AS_OF = "2026-12-01"
AGENT = "agent:Sample_Service_Agent"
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


def two_agent_snapshot(root: Path) -> None:
    """The sample plus the SYNTHETIC Lab_Agent of the shared-user fixture, on one agent user."""
    shutil.copytree(SNAPSHOT, root)
    fixture = REPOSITORY / "tests" / "fixtures" / "shared-user" / "metadata"
    for part in ("bots/Lab_Agent", "genAiPlannerBundles/Lab_Agent_v1"):
        shutil.copytree(fixture / part, root / "metadata" / part)
    records = root / "records"
    bots = json.loads((records / "BotDefinition.json").read_text(encoding="utf-8"))
    user = bots[0]["BotUserId"]
    bots.append(
        {
            "AgentType": "EinsteinServiceAgent",
            "BotUserId": user,
            "DeveloperName": "Lab_Agent",
            "Id": "0Xx000000000009CAA",
            "MasterLabel": "Lab Agent",
            "Type": "ExternalCopilot",
        }
    )
    versions = json.loads((records / "BotVersion.json").read_text(encoding="utf-8"))
    versions.append(
        {
            "BotDefinitionId": "0Xx000000000009CAA",
            "DeveloperName": "v1",
            "Id": "0X9000000000009CAA",
            "Status": "Active",
            "VersionNumber": 1,
        }
    )
    for name, rows in (("BotDefinition", bots), ("BotVersion", versions)):
        (records / f"{name}.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    reseal(root)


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
        cls.report, cls.page = run(SNAPSHOT)

    def test_findings_match_the_answer_key_for_the_rules_evaluated(self) -> None:
        key = json.loads((SAMPLE / "expected-findings.json").read_text(encoding="utf-8"))
        evaluated = set(self.report["scope"]["rulesEvaluated"])
        self.assertEqual(evaluated, {"R1", "R2"})
        expected = {e["id"] for e in key["mustReport"] if e["id"].split(":")[0] in evaluated}
        found = {f["id"] for f in self.report["findings"]}
        self.assertEqual(found, expected)
        self.assertFalse(found & {e["id"] for e in key["mustNotReport"]})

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
        self.assertEqual({site.split("#")[0] for site in unresolved}, owners)
        self.assertEqual(
            coverage["overall"]["total"] - coverage["overall"]["resolved"], len(unresolved)
        )
        # Apex is parsed: only RecordSearch's dynamic query stays unresolved.
        self.assertEqual(coverage["overall"], {"resolved": 32, "total": 33})
        self.assertTrue(self.report["agents"][0]["summary"]["lowerBound"])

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
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            scan(SNAPSHOT, Path(a), AS_OF)
            scan(SNAPSHOT, Path(b), AS_OF)
            for name in (REPORT_JSON, REPORT_HTML):
                self.assertEqual((Path(a) / name).read_bytes(), (Path(b) / name).read_bytes(), name)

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
        """Edges carry no ``mode``: ``effectiveModes`` is the mode, ``modeRule`` the rule (§3.3)."""
        nodes = {n["id"]: n for n in self.report["nodes"]}
        for edge in self.report["edges"]:
            with self.subTest(edge["id"]):
                self.assertNotIn("mode", edge)
                if nodes[edge["to"]]["type"] == "unbounded":
                    self.assertIsNone(edge["modeRule"])
                    self.assertTrue(edge["effectiveModes"])
                elif edge["type"] in ("reads", "creates", "updates", "deletes", "sendsTo"):
                    self.assertIsNotNone(edge["modeRule"])
                    self.assertTrue(edge["effectiveModes"])
                else:
                    self.assertIsNone(edge["modeRule"])
                    self.assertEqual(edge["effectiveModes"], [])

    def test_identity_carries_the_grants_the_matrix_shows(self) -> None:
        identity = next(n for n in self.report["nodes"] if n["type"] == "identity")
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
        cls.page = run(SNAPSHOT)[1]

    def test_policy_allows_only_this_pages_script_and_style(self) -> None:
        policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', self.page)
        assert policy is not None
        rules = dict(part.strip().split(" ", 1) for part in policy.group(1).split(";"))
        self.assertEqual(rules["default-src"], "'none'")
        self.assertEqual(rules["connect-src"], "'none'")
        scripts = re.findall(r"<script>(.*?)</script>", self.page, re.DOTALL)
        styles = re.findall(r"<style>(.*?)</style>", self.page, re.DOTALL)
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
        hostile = '<img src=x onerror=alert(1)>"\u202e</script>'
        with snapshot_copy() as root:
            edit(
                root,
                "metadata/flows/Close_Case.flow-meta.xml",
                lambda t: t.replace(
                    "<label>Close Case</label>", f"<label>{xml_escape(hostile)}</label>"
                ),
            )
            report, page = run(root)
        labels = {n["id"]: n["label"] for n in report["nodes"]}
        self.assertEqual(labels["flow:Close_Case"], hostile)
        self.assertNotIn("<img", page)
        self.assertNotIn("\u202e", page)
        self.assertEqual(page.count("</script>"), 3)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", page)


def xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def visible_text(page: str) -> str:
    """The text a reader can see, including the inspector templates, without scripts."""
    text = re.sub(r"<script\b.*?</script>", " ", page, flags=re.DOTALL)
    text = re.sub(r"<style\b.*?</style>", " ", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    return html.unescape(re.sub(r"\s+", " ", text))


class ReportViewTests(unittest.TestCase):
    """The HTML view of the sample: matrix, headline, path diagram, wording."""

    report: Json
    page: str
    graph: AgentGraph
    diagram: Diagram

    @classmethod
    def setUpClass(cls) -> None:
        cls.report, cls.page = run(SNAPSHOT)
        cls.graph = AgentGraph(cls.report, AGENT)
        cls.diagram = diagram(cls.graph)

    def test_matrix_states(self) -> None:
        states = {
            (row.label, cell.op): cell.state for row in matrix(self.graph, 0) for cell in row.cells
        }
        self.assertEqual(states[("Case", "D")], "system")
        self.assertEqual(states[("Case", "U")], "system")
        self.assertEqual(states[("Case", "R")], "system")
        self.assertEqual(states[("Case", "C")], "unused")
        self.assertEqual(states[("Contact", "R")], "system")
        self.assertEqual(states[("Agent_Audit__c", "C")], "system")
        self.assertEqual(states[("Agent_Audit__c", "V")], "unused")
        self.assertEqual(states[("Account", "R")], "unused")
        self.assertEqual(states[("Account", "D")], "none")
        # Only the dynamic read is unresolved, so only Read is possible on unlisted objects.
        other = {op: s for (label, op), s in states.items() if label.startswith("Other objects")}
        self.assertEqual(
            other, {"R": "possible", "C": "none", "U": "none", "D": "none", "V": "none"}
        )

    def test_headline_answers_what_it_can_delete_and_why(self) -> None:
        text = visible_text(self.page)
        self.assertIn(
            "This agent can delete Case records, in system mode, which bypasses the agent user's "
            "permissions, through Cases › Close Case.",
            text,
        )
        self.assertIn(
            "1 step couldn't be resolved (RecordSearch.cls, line 33). 32 of 33 steps were analyzed.",
            text,
        )

    def test_plain_language_and_plurals(self) -> None:
        text = visible_text(self.page)
        for raw in (
            "systemWithoutSharing",
            "systemWithSharing",
            "fixedUser",
            "apexClass",
            "escalation",
        ):
            self.assertNotIn(raw, text)
        self.assertNotRegex(
            text, r"\b1 (?:objects|steps|actions|topics|classes|findings|warnings)\b"
        )
        self.assertNotRegex(
            text, r"\b(?:0|[2-9]|[1-9]\d+) (?:object|step|action|topic|finding|warning)\b"
        )

    def test_unanalyzed_findings_never_show_as_high(self) -> None:
        for i, finding in enumerate(self.report["findings"]):
            template = re.search(
                f'<template id="t-finding-{i}">(.*?)</template>', self.page, re.DOTALL
            )
            assert template is not None
            with self.subTest(finding["id"]):
                if finding["confidence"] == "unbounded":
                    self.assertNotIn("High", template.group(1))
                    self.assertIn("Needs analysis", template.group(1))
        needs = re.search(r"<summary>Needs analysis.*?</details>", self.page, re.DOTALL)
        assert needs is not None
        self.assertNotIn("High", needs.group(0))

    def test_every_selectable_item_has_details_and_a_highlight(self) -> None:
        data = re.search(r'id="view-data">(.*?)</script>', self.page)
        assert data is not None
        view = json.loads(data.group(1))
        keys = set(re.findall(r'data-select="([^"]+)"', self.page))
        templates = set(re.findall(r'<template id="t-([^"]+)">', self.page)) - {"empty"}
        self.assertEqual(keys, templates)
        self.assertEqual(set(view["hl"]), templates)

    def test_paths_view_shows_logic_data_and_permission(self) -> None:
        d = self.diagram
        # Helpers that touch no data are hidden; topics and actions are labels, not boxes.
        self.assertEqual(d.hidden_logic, 2)
        self.assertNotIn("apex:AuditBase", d.box_of)
        self.assertFalse([b for b in d.boxes if b.kind in ("topic", "action")])
        close = d.boxes[d.box_of["flow:Close_Case"]]
        self.assertEqual(close.full_context, "Cases › Close Case")
        writer = d.boxes[d.box_of["apex:CaseNoteWriter"]]
        self.assertEqual(writer.layer, 1, "called by Close_Case, so in the Called logic column")
        self.assertEqual([c[2] for c in d.columns][-1], "Agent user's permission")
        # Edge labels are words, never letters.
        words = {link.words for link in d.links if link.words}
        self.assertIn("updates, deletes", words)
        self.assertTrue(all(w not in {"R", "C", "U", "D"} for w in words))
        # Exactly one unresolved box, for RecordSearch's dynamic query.
        (unknown,) = [b for b in d.boxes if b.kind == "unknown"]
        self.assertTrue(d.boxes[d.box_of["apex:RecordSearch"]].tag)
        self.assertEqual(len(unknown.ids), 1)
        case = d.boxes[d.permission_of[d.box_of["object:Case"]]]
        self.assertEqual(
            [(r.label, r.status) for r in case.rows],
            [
                ("Read", "bypassed"),
                ("Create", "unused"),
                ("Edit", "bypassed"),
                ("Delete", "bypassed"),
            ],
        )
        self.assertIn("Bypassed: system mode ignores this permission", visible_text(self.page))

    def test_diagram_has_no_overlaps_and_text_fits(self) -> None:
        d = self.diagram
        rects = [(b.x, b.y, b.w, b.h, f"box {b.index} {b.full_title}") for b in d.boxes]
        rects += [(*link.label, f"label {link.index}") for link in d.links if link.label]
        for i, a in enumerate(rects):
            for b in rects[i + 1 :]:
                overlap = (
                    a[0] < b[0] + b[2]
                    and b[0] < a[0] + a[2]
                    and a[1] < b[1] + b[3]
                    and b[1] < a[1] + a[3]
                )
                self.assertFalse(overlap, f"{a[4]} overlaps {b[4]}")
        self.assertGreaterEqual(min(TITLE_SIZE, TEXT_SIZE), 12)
        for box in d.boxes:
            with self.subTest(box.full_title):
                self.assertLessEqual(text_width(box.title, TITLE_SIZE, bold=True), box.w - 24)
                self.assertLessEqual(text_width(box.subtitle, TEXT_SIZE), box.w - 24)
                self.assertLessEqual(text_width(box.context, TEXT_SIZE), box.w - 24)
                if box.tag:
                    self.assertLessEqual(tag_width(), box.w - 24)
                for row in box.rows:
                    for line in row.lines:
                        room = box.w - PERMISSION_TEXT_X - 8
                        self.assertLessEqual(text_width(line, TEXT_SIZE), room, line)

    def test_no_link_crosses_the_whole_diagram(self) -> None:
        d = self.diagram
        for link in d.links:
            span = abs(link.points[0][1] - link.points[-1][1])
            self.assertLessEqual(span, 0.5 * (d.height - HEADER), link.index)
            xs = [x for x, _ in link.points]
            self.assertEqual(xs, sorted(xs), "links run left to right")


class AllAgentsTests(unittest.TestCase):
    """The sample agent and the SYNTHETIC Lab_Agent, sharing one agent user."""

    report: Json
    page: str

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "snapshot"
            two_agent_snapshot(root)
            cls.report, cls.page = run(root)

    def test_both_agents_are_analyzed_on_one_user(self) -> None:
        agents = [a["id"] for a in self.report["agents"] if a["analyzed"]]
        self.assertEqual(agents, ["agent:Lab_Agent", "agent:Sample_Service_Agent"])
        users = {n["attrs"]["userId"] for n in self.report["nodes"] if n["type"] == "identity"}
        self.assertEqual(len(users), 1)

    def test_all_agents_tab_answers_which_agent_can_delete_what(self) -> None:
        panel = re.search(
            r'<section role="tabpanel" id="panel-all".*?</section></section>', self.page, re.DOTALL
        )
        assert panel is not None
        text = visible_text(panel.group(0))
        self.assertIn("Deletable objects by any agent, confirmed: Case", text)
        self.assertIn("Shared agent users", text)
        self.assertIn("Lab Agent and Sample Service Agent", text)
        # The combined matrix cell for Case and the sample agent says Delete, in system mode.
        cell = re.search(r'aria-label="Case, Sample Service Agent: ([^"]+)"', self.page)
        assert cell is not None
        self.assertTrue(cell.group(1).startswith("Delete, System mode"), cell.group(1))

    def test_agents_table_puts_the_worst_agent_first(self) -> None:
        table = re.search(r'id="agents-table".*?</table>', self.page, re.DOTALL)
        assert table is not None
        rows = re.findall(r'data-select="agent-(\d+)"', table.group(0))
        self.assertEqual(rows, ["1", "0"], "Sample Service Agent (index 1) is worse than Lab Agent")

    def test_each_agent_view_uses_its_own_edge_modes(self) -> None:
        for entry in self.report["agents"]:
            graph = AgentGraph(self.report, entry["id"])
            own = entry["edgeModes"]
            self.assertTrue(own)
            for edge in graph.edges:
                if edge["id"] in own:
                    self.assertEqual(edge["effectiveModes"], own[edge["id"]], edge["id"])

    def test_selection_carries_across_tabs(self) -> None:
        found = re.search(r'id="view-data">(.*?)</script>', self.page)
        assert found is not None
        view = json.loads(found.group(1))
        self.assertEqual(view["agents"], ["Lab_Agent", "Sample_Service_Agent"])
        delete = "cell-1-object:Case-D"
        self.assertEqual(view["hl"][delete]["a"], 1)
        self.assertTrue(any(k.startswith("finding-") for k in view["hl"][delete]["r"]))
        # The same key is selectable in the matrices and in the Access table.
        self.assertGreaterEqual(self.page.count(f'data-select="{delete}"'), 3)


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
        self.assertIn("emailSimple", site["reason"])
        self.assertEqual(report["coverage"]["overall"], {"resolved": 32, "total": 34})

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
        self.assertIn("mcpTool", reasons["action:Sample_Service_Agent.Cases.TagCase"])
        missing = reasons["action:Sample_Service_Agent.Cases.GetCaseStatus"]
        self.assertTrue(missing.startswith("Flow No_Such_Flow, called on line"), missing)
        self.assertIn("so this step is treated as able to", missing)
        self.assertIn("flow-target-missing", {w["code"] for w in report["warnings"]})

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

    def test_link_inside_a_snapshot_is_refused(self) -> None:
        with snapshot_copy() as root, tempfile.TemporaryDirectory() as outside:
            secret = Path(outside) / "secret.txt"
            secret.write_text("outside the snapshot", encoding="utf-8")
            try:
                (root / "metadata" / "classes" / "Linked.cls").symlink_to(secret)
            except OSError:
                self.skipTest("this account can't create symbolic links")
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
        self.assertEqual(report["findings"], [])
        # Two action targets, and the one Flow step both agents reach.
        self.assertEqual(report["coverage"]["overall"], {"resolved": 3, "total": 3})


if __name__ == "__main__":
    unittest.main()
