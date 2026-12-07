"""Building a snapshot from an org: retrieve rounds, worst-case targets, manifest and commands.

The fake org is the committed SYNTHETIC sample (sf_fake.FakeSf.from_sample): an org scan
of it must give the same results as a scan of the snapshot itself.
"""

from __future__ import annotations

import datetime
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

import test_cli
from conftest import SAMPLE_AS_OF, SAMPLE_SNAPSHOT
from sf_fake import FakeSf

from blast_radius import org_snapshot
from blast_radius.cli import EXIT_OK, EXIT_SCAN_FAILED, EXIT_USAGE, KEPT_SNAPSHOT
from blast_radius.common import ScanError
from blast_radius.extract import retrieve, sf
from blast_radius.extract import snapshot as snapshots
from blast_radius.extract.sf import Sf
from blast_radius.org_snapshot import build, write
from blast_radius.pipeline import REPORT_HTML, REPORT_JSON, scan

ORG = "br-test"
NOW = datetime.datetime(2026, 12, 5, 12, 0, tzinfo=datetime.UTC)
PLANNER = "genAiPlannerBundles/Sample_Service_Agent_v2/Sample_Service_Agent_v2.genAiPlannerBundle"


def _build(fake: FakeSf, agents: list[str] | None = None) -> org_snapshot.OrgSnapshot:
    return build(Sf(ORG, fake), agents, NOW)


def _retarget(fake: FakeSf, old: str, new: str) -> None:
    """Point the sample agent's action that targets ``old`` at ``new``."""
    text = fake.metadata[PLANNER].decode("utf-8")
    marker = f"<invocationTarget>{old}</invocationTarget>"
    assert marker in text
    fake.metadata[PLANNER] = text.replace(
        marker, f"<invocationTarget>{new}</invocationTarget>"
    ).encode()


def _scan(snapshot: org_snapshot.OrgSnapshot) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as folder:
        write(snapshot, Path(folder, "s"))
        return scan(Path(folder, "s"), Path(folder, "out"), SAMPLE_AS_OF)


class SampleAsOrgTests(unittest.TestCase):
    fake: ClassVar[FakeSf]
    snapshot: ClassVar[org_snapshot.OrgSnapshot]

    @classmethod
    def setUpClass(cls) -> None:
        cls.fake = FakeSf.from_sample()
        cls.snapshot = _build(cls.fake)

    def test_the_org_scan_matches_the_snapshot_scan(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            expected = scan(SAMPLE_SNAPSHOT, Path(folder, "a"), SAMPLE_AS_OF)
        got = _scan(self.snapshot)
        for key in sorted(set(expected) - {"snapshot", "warnings", "map"}):
            self.assertEqual(got[key], expected[key], key)
        self.assertEqual(got["snapshot"]["source"], "org")
        self.assertEqual(got["warnings"], [])
        # The committed sample labels its made-up agents SYNTHETIC; the org has none.
        self.assertEqual(got["snapshot"]["synthetic"], [])

    def test_rounds_follow_the_agents_then_their_calls(self) -> None:
        kinds = [sorted({kind for kind, _ in components}) for components in self.fake.retrieved]
        self.assertEqual(
            kinds, [["Bot"], ["GenAiPlannerBundle"], ["Flow"], ["ApexClass"], ["ApexClass"]]
        )
        self.assertEqual(
            sorted(name for _, name in self.fake.retrieved[2]),
            ["Close_Case", "Get_Case_Status", "Get_Order_Status", "Review_Lead"],
        )
        # AuditBase can have subclasses, so the classes no action names come next.
        self.assertEqual(
            sorted(name for _, name in self.fake.retrieved[4]), ["AuditBase", "LeadFinderBase"]
        )
        self.assertEqual(
            self.snapshot.notes,
            [
                "Apex class AuditBase may have subclasses or implementations, so every Apex "
                "class the org owns was retrieved"
            ],
        )

    def test_every_retrieve_runs_in_its_own_temporary_project(self) -> None:
        temp = Path(tempfile.gettempdir()).resolve()
        retrieves = [
            cwd
            for call, cwd in zip(self.fake.calls, self.fake.cwds, strict=True)
            if call[:3] == ["project", "retrieve", "start"]
        ]
        self.assertEqual(len(retrieves), 5)
        for cwd in retrieves:
            assert cwd is not None
            self.assertTrue(cwd.resolve().is_relative_to(temp))
            self.assertFalse(cwd.exists(), "the temporary project wasn't removed")

    def test_manifest(self) -> None:
        manifest = self.snapshot.manifest
        self.assertEqual(manifest["source"], "org")
        self.assertEqual(manifest["sfCliVersion"], "@salesforce/cli/2.159.7")
        self.assertEqual(manifest["orgId"], "00D000000000000AAA")
        self.assertEqual(manifest["extractedAt"], "2026-12-05T12:00:00+00:00")
        self.assertEqual(manifest["fileCounts"], {"metadata": 34, "records": 13})

    def test_written_snapshot_loads_and_is_byte_identical_across_runs(self) -> None:
        again = _build(FakeSf.from_sample())
        self.assertEqual(again.files, self.snapshot.files)
        later = build(Sf(ORG, FakeSf.from_sample()), None, NOW + datetime.timedelta(days=1))
        self.assertEqual(later.manifest["contentHash"], self.snapshot.manifest["contentHash"])
        with tempfile.TemporaryDirectory() as folder:
            write(self.snapshot, Path(folder))
            loaded = snapshots.load(Path(folder))
        self.assertEqual(loaded.manifest, self.snapshot.manifest)

    def test_no_permission_set_metadata_is_retrieved(self) -> None:
        self.assertFalse(any("/permissionsets/" in path for path in self.snapshot.files))


class TargetsWithoutSourceTests(unittest.TestCase):
    def test_a_managed_flow_gets_its_records_and_runs_as_the_worst_case_its_mode_allows(
        self,
    ) -> None:
        fake = FakeSf.from_sample()
        _retarget(fake, "Review_Lead", "vend__Lead_Router")
        fake.tables["FlowDefinitionView"].append(
            {
                "DurableId": "vend__Lead_Router",
                "ApiName": "Lead_Router",
                "NamespacePrefix": "vend",
                "ManageableState": "installed",
                "ActiveVersionId": "vend__Lead_Router-3",
                "IsActive": True,
                "ProcessType": "AutoLaunchedFlow",
                "InstalledPackageName": "Vendor",
            }
        )
        fake.tables["FlowVersionView"] = [
            {
                "DurableId": "vend__Lead_Router-3",
                "FlowDefinitionViewId": "vend__Lead_Router",
                "RunInMode": "SystemModeWithoutSharing",
                "ApiVersion": 68,
            }
        ]
        snapshot = _build(fake, ["Sample_Service_Agent"])
        self.assertIn(
            "Flow vend__Lead_Router is in the managed package vend, so its source can't be "
            "retrieved",
            snapshot.notes,
        )
        rows = json.loads(snapshot.files["records/FlowDefinitionView.json"])
        self.assertEqual([row["ApiName"] for row in rows], ["Lead_Router"])
        versions = json.loads(snapshot.files["records/FlowVersionView.json"])
        self.assertEqual([row["DurableId"] for row in versions], ["vend__Lead_Router-3"])
        self.assertFalse(any(name == "vend__Lead_Router" for r in fake.retrieved for _, name in r))
        report = _scan(snapshot)
        causes = [n["attrs"].get("reason") or {} for n in report["nodes"]]
        self.assertTrue(
            any("vend__Lead_Router is in a managed package" in json.dumps(c) for c in causes)
        )

    def test_a_flow_the_org_doesnt_have(self) -> None:
        fake = FakeSf.from_sample()
        _retarget(fake, "Review_Lead", "Gone_Flow")
        snapshot = _build(fake, ["Sample_Service_Agent"])
        self.assertIn("Flow Gone_Flow isn't in the org (not in FlowDefinitionView)", snapshot.notes)
        codes = {w["code"] for w in _scan(snapshot)["warnings"]}
        self.assertIn("flow-target-missing", codes)

    def test_managed_and_missing_classes_are_worst_case_steps(self) -> None:
        fake = FakeSf.from_sample()
        _retarget(fake, "CustomerLookup", "Vendor_Service")
        _retarget(fake, "LeadFinder", "No_Such_Class")
        fake.tables["ApexClass"].append({"Name": "Vendor_Service", "NamespacePrefix": "vend"})
        snapshot = _build(fake, ["Sample_Service_Agent"])
        self.assertIn(
            "Apex class Vendor_Service is in the managed package vend, so its source can't be "
            "retrieved",
            snapshot.notes,
        )
        self.assertIn("Apex class No_Such_Class isn't in the org", snapshot.notes)
        text = json.dumps(_scan(snapshot)["nodes"])
        self.assertIn("The source of Apex class Vendor_Service isn't in the snapshot", text)
        self.assertIn("The source of Apex class No_Such_Class isn't in the snapshot", text)


class FailureTests(unittest.TestCase):
    def test_an_owned_component_the_retrieve_doesnt_return(self) -> None:
        fake = FakeSf.from_sample()
        del fake.metadata["classes/CaseTagger.cls"]
        del fake.metadata["classes/CaseTagger.cls-meta.xml"]
        with self.assertRaisesRegex(
            ScanError, "the org didn't return ApexClass CaseTagger: Entity of type"
        ):
            _build(fake)

    def test_an_agent_whose_active_version_isnt_returned(self) -> None:
        fake = FakeSf.from_sample()
        del fake.metadata["bots/Lab_Agent/v1.botVersion-meta.xml"]
        with self.assertRaisesRegex(ScanError, "agent Lab_Agent: the retrieve didn't return"):
            _build(fake)

    def test_retrieve_problems_that_name_no_component(self) -> None:
        fake = FakeSf.from_sample()
        fake.retrieve_messages = [{"problem": "something else went wrong"}]
        with self.assertRaisesRegex(ScanError, "the retrieve reported problems"):
            _build(fake)

    def test_the_round_cap_fails_instead_of_leaving_calls_unfollowed(self) -> None:
        with (
            mock.patch.object(org_snapshot, "MAX_ROUNDS", 1),
            self.assertRaisesRegex(ScanError, "after 1 rounds"),
        ):
            _build(FakeSf.from_sample())


class RetrieveTests(unittest.TestCase):
    def test_package_xml_names_exactly_the_components(self) -> None:
        text = retrieve.package_xml("68.0", [("Flow", "B"), ("ApexClass", "A"), ("Flow", "A")])
        self.assertIn("<members>A</members>\n    <name>ApexClass</name>", text)
        self.assertIn("<members>A</members>\n    <members>B</members>\n    <name>Flow</name>", text)
        self.assertIn("<version>68.0</version>", text)

    def test_only_the_known_types_and_valid_names(self) -> None:
        runner = Sf(ORG, FakeSf.from_sample())
        with self.assertRaisesRegex(ScanError, "can't retrieve metadata of type PermissionSet"):
            retrieve.retrieve(runner, "68.0", {"PermissionSet": ["X"]})
        with self.assertRaisesRegex(ScanError, "not a valid API name"):
            retrieve.retrieve(runner, "68.0", {"Flow": ["a b"]})

    def test_chunks(self) -> None:
        fake = FakeSf.from_sample()
        with mock.patch.object(retrieve, "CHUNK", 3):
            result = retrieve.retrieve(
                Sf(ORG, fake),
                "68.0",
                {"Flow": ["Close_Case", "Review_Lead"], "ApexClass": ["AuditLog", "CaseTagger"]},
            )
        self.assertEqual([len(r) for r in fake.retrieved], [3, 1])
        self.assertEqual(len(result.files), 6)

    def test_results_that_cant_be_read(self) -> None:
        for result, expected in (
            ({}, "no list of files"),
            ({"files": [], "success": False}, "failed without naming a component"),
        ):
            with self.subTest(expected=expected), self.assertRaisesRegex(ScanError, expected):
                retrieve._failures(result)


class CommandLineTests(unittest.TestCase):
    def test_extract_writes_a_snapshot_the_scan_reads(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(sf, "installed", return_value=(FakeSf.from_sample(), False)),
        ):
            out = Path(folder) / "snap"
            code, stdout, stderr = test_cli.run_cli(
                "extract", "--org", ORG, "--agent", "Sample_Service_Agent", "--out", str(out)
            )
            loaded = snapshots.load(out)
        self.assertEqual(code, EXIT_OK, stderr)
        self.assertEqual(loaded.manifest["source"], "org")
        self.assertIn("WARNING:", stderr)
        self.assertIn("Keep it out of git", stderr)
        self.assertIn("Extracted 1 agent(s) (Sample_Service_Agent) from org 00D", stdout)
        self.assertIn("Note: Apex class AuditBase may have subclasses", stdout)

    def test_extract_failure_writes_nothing(self) -> None:
        fake = FakeSf.from_sample()
        fake.tables["Organization"] = []
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(sf, "installed", return_value=(fake, False)),
        ):
            out = Path(folder) / "snap"
            code, _, stderr = test_cli.run_cli("extract", "--org", ORG, "--out", str(out))
            self.assertFalse(out.exists())
        self.assertEqual(code, EXIT_SCAN_FAILED)
        self.assertIn("extraction failed: the Organization query returned 0 rows", stderr)

    def test_extract_into_a_folder_with_files(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "old.txt").write_text("x", encoding="utf-8")
            code, _, stderr = test_cli.run_cli("extract", "--org", ORG, "--out", folder)
        self.assertEqual(code, EXIT_SCAN_FAILED)
        self.assertIn("isn't an empty folder", stderr)

    def test_scan_org_extracts_then_scans_without_keeping_the_snapshot(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(sf, "installed", return_value=(FakeSf.from_sample(), False)),
        ):
            out = Path(folder) / "out"
            code, stdout, stderr = test_cli.run_cli(
                "scan", "--org", ORG, "--out", str(out), "--as-of", SAMPLE_AS_OF
            )
            written = sorted(p.name for p in out.iterdir())
        self.assertEqual(code, EXIT_OK, stderr)
        self.assertEqual(written, sorted([REPORT_HTML, REPORT_JSON, "work"]))
        self.assertIn("findings from rules", stdout)
        self.assertIn("holds metadata, permission records and findings", stderr)

    def test_scan_org_keeps_the_snapshot_when_asked(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(sf, "installed", return_value=(FakeSf.from_sample(), False)),
        ):
            out = Path(folder) / "out"
            code, stdout, _ = test_cli.run_cli(
                "scan", "--org", ORG, "--agent", "Lab_Agent", "--keep-snapshot", "--out", str(out)
            )
            kept = snapshots.load(out / KEPT_SNAPSHOT)
            report = json.loads((out / REPORT_JSON).read_text(encoding="utf-8"))
            again, _, stderr = test_cli.run_cli(
                "scan", "--org", ORG, "--keep-snapshot", "--out", str(out)
            )
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(kept.manifest["source"], "org")
        self.assertEqual([a["id"] for a in report["agents"]], ["agent:Lab_Agent"])
        self.assertIn(f"Snapshot: {out / KEPT_SNAPSHOT}", stdout)
        # A second run doesn't mix with the kept snapshot.
        self.assertEqual(again, EXIT_SCAN_FAILED)
        self.assertIn("isn't an empty folder", stderr)

    def test_scan_org_failure_writes_no_report(self) -> None:
        fake = FakeSf.from_sample()
        fake.org_display = {"status": 2, "exitCode": 2, "name": "NamedOrgNotFoundError"}
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(sf, "installed", return_value=(fake, False)),
        ):
            out = Path(folder) / "out"
            code, _, stderr = test_cli.run_cli("scan", "--org", ORG, "--out", str(out))
            self.assertFalse((out / REPORT_JSON).exists())
        self.assertEqual(code, EXIT_SCAN_FAILED)
        self.assertIn("run `sf org login web --alias br-test`", stderr)

    def test_org_only_options_need_org(self) -> None:
        for extra in (["--agent", "A"], ["--keep-snapshot"]):
            code, _, stderr = test_cli.run_cli("scan", "--snapshot", str(SAMPLE_SNAPSHOT), *extra)
            self.assertEqual(code, EXIT_USAGE)
            self.assertIn("need --org", stderr)
        code, _, stderr = test_cli.run_cli("scan", "--snapshot", str(SAMPLE_SNAPSHOT), "--org", ORG)
        self.assertEqual(code, EXIT_USAGE)
        self.assertIn("not allowed with argument", stderr)
