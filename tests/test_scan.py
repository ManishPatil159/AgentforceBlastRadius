"""The walking skeleton: scan the sample snapshot and check the report.

Run with ``uv run pytest``.
"""

from __future__ import annotations

import base64
import hashlib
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
from conftest import skip_unless_ci
from page_html import parse

from blast_radius.common import ScanError, canonical_json
from blast_radius.extract.snapshot import content_hash, file_counts, read_content
from blast_radius.extract.snapshot import load as load_snapshot
from blast_radius.parse import xml
from blast_radius.parse.logic import parse_logic
from blast_radius.pipeline import REPORT_HTML, REPORT_JSON, scan
from blast_radius.report.html import embed_json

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
        self.assertEqual({site.split("#")[0] for site in unresolved}, owners)
        self.assertEqual(
            coverage["overall"]["total"] - coverage["overall"]["resolved"], len(unresolved)
        )
        # Apex is parsed: only RecordSearch's dynamic query stays unresolved.
        self.assertEqual(coverage["overall"], {"resolved": 36, "total": 37})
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
        cls.page = run(SNAPSHOT)[1]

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
        self.assertIn("emailSimple", site["reason"])
        self.assertEqual(report["coverage"]["overall"], {"resolved": 36, "total": 38})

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
