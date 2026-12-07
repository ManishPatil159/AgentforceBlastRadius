"""A real org's template agent on the page (D-044, D-045): one box per target, grouped
when there are many, one shared box for what isn't analyzed, managed Flows named by
fact, known reach in the headline, one vocabulary for steps and targets.

The fixture, tests/fixtures/template-agent/, is SYNTHETIC but shaped like the sample
org's builder-made Service Agent: 21 managed Flows, 6 actions on one standard action,
targets shared by several actions (scripts/build_template_fixture.py).
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

import build_template_fixture
from build_showcase import find_chrome
from conftest import sample_scan, skip_unless_ci

from blast_radius.common import Json
from blast_radius.graph.model import MAY_SEND, NOT_ANALYZED_OBJECT, UNKNOWN_DESTINATION
from blast_radius.pipeline import REPORT_HTML, scan
from blast_radius.report.view import join_clauses
from blast_radius.report_text import TEMPLATE_HINT, managed_fix

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "template-agent"
PROBE = Path(__file__).with_name("height_probe.py")
MAX_HEIGHT = 3500
GROUP = "group:Template_Service_Agent:managedFlow:synthtmpl"
KNOWLEDGE = "target:standardInvocableAction:synthKnowledgeSearch"
IDENTIFY = "target:flow:synthtmpl__IdentifyCustomer"
SEND_CODE = "target:flow:synthtmpl__SendVerificationCode"
ORDERS = "target:flow:synthtmpl__GetOrdersByContact"
CREATE = "target:flow:synthtmpl__CreateCase"


class TemplateAgentTests(unittest.TestCase):
    report: ClassVar[Json]
    map: ClassVar[Json]
    open: ClassVar[Json]
    html: ClassVar[bytes]

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as out:
            cls.report = scan(FIXTURE, Path(out), "2026-12-06")
            cls.html = (Path(out) / REPORT_HTML).read_bytes()
        cls.map = cls.report["map"]
        (cls.open,) = cls.map["variants"]

    def box(self, node_id: str, layout: Json | None = None) -> Json:
        return next(b for b in (layout or self.map)["logic"] if b["id"] == node_id)

    def findings(self, rule: str) -> list[Json]:
        return [f for f in self.report["findings"] if f["rule"] == rule]

    def test_the_committed_fixture_is_current(self) -> None:
        self.assertEqual(build_template_fixture.main(["--check"]), 0)

    def test_one_vocabulary_headline_figure_box_and_footer_agree(self) -> None:
        steps = len(self.report["coverage"]["unresolved"])
        self.assertEqual(steps, 30)
        self.assertEqual(
            self.map["headlineNote"],
            "30 steps the tool can’t analyze may also read, change or send data.",
        )
        figure = next(f for f in self.map["figures"] if f["label"].startswith("steps analyzed"))
        self.assertEqual(figure["value"], "2 / 32")
        self.assertEqual(
            figure["label"], "steps analyzed · 30 not: 24 managed Flow, 6 standard action"
        )
        shared = next(b for b in self.map["dataBoxes"] if b["id"] == NOT_ANALYZED_OBJECT)
        self.assertEqual(shared["sub"], "From 22 targets")
        footer = [
            re.match(r".*: (\d+) targets?, (\d+) steps? —$", line["where"])
            for line in self.map["unresolvedLines"]
        ]
        self.assertTrue(all(footer))
        self.assertEqual(sum(int(m.group(1)) for m in footer if m), 22)
        self.assertEqual(sum(int(m.group(2)) for m in footer if m), steps)

    def test_the_mode_bar_counts_known_and_unresolved_connections(self) -> None:
        counts = {m["mode"]: m["count"] for m in self.map["modes"]}
        self.assertEqual(self.map["connections"], sum(counts.values()))
        self.assertEqual(self.map["connections"], self.map["knownConnections"] + counts["pos"])
        figure = next(
            f
            for f in self.map["figures"]
            if f["label"] == "known data connections bypass permissions"
        )
        self.assertEqual(figure["value"], f"{counts['sys']} of {self.map['knownConnections']}")
        self.assertIn(f"Data connections ({self.map['connections']})", self.html.decode("utf-8"))

    def test_every_grouped_card_counts_its_actions(self) -> None:
        card = next(c for c in self.map["fixes"] if "synthKnowledgeSearch" in c["title"])
        self.assertEqual(
            card["evidence"], "6 actions in Template_Service_Agent_v1.genAiPlannerBundle"
        )
        steps = self.map["details"][KNOWLEDGE]["steps"]
        self.assertIn("42", " ".join(s["ev"] for s in steps))

    def test_one_shared_box_with_its_operations_once(self) -> None:
        shared = [b for b in self.map["dataBoxes"] if b["title"] == "Any object"]
        self.assertEqual([b["id"] for b in shared], [NOT_ANALYZED_OBJECT])
        self.assertEqual(shared[0]["tag"], "NOT ANALYZED")
        self.assertEqual(shared[0]["ops"], ["D", "U", "C", "R"])
        perms = [p for p in self.map["permissions"] if p["for"] == NOT_ANALYZED_OBJECT]
        self.assertEqual(len(perms), 1)
        for layout in (self.map, self.open):
            into = [line for line in layout["lines"] if line.get("to") == NOT_ANALYZED_OBJECT]
            self.assertTrue(into)
            self.assertTrue(all(line["icons"] == [] for line in into))
        # Expanded, every target draws its line to it.
        targets = {b["id"] for b in self.open["logic"] if b["id"].startswith("target:")}
        sources = {
            line["from"] for line in self.open["lines"] if line.get("to") == NOT_ANALYZED_OBJECT
        }
        self.assertEqual(sources, targets)

    def test_a_query_built_at_runtime_keeps_its_own_box(self) -> None:
        sample = sample_scan().report()["map"]
        own = [b for b in sample["dataBoxes"] if b["sub"] == "Query built at runtime"]
        self.assertEqual(len(own), 1)
        self.assertNotEqual(own[0]["id"], NOT_ANALYZED_OBJECT)

    def test_managed_flows_collapse_into_one_box_that_expands(self) -> None:
        self.assertEqual(self.map["groups"], [GROUP])
        self.assertEqual(
            [b["id"] for b in self.map["logic"]], ["flow:Get_Case_Status", GROUP, KNOWLEDGE]
        )
        group = self.box(GROUP)
        self.assertEqual(
            (group["title"], group["modeText"]), ("21 managed Flows", "synthtmpl namespace")
        )
        self.assertTrue(group["toggle"])
        self.assertFalse(group["expanded"])
        # Collapsed: one line to the shared box and one to Unknown destination.
        lines = [line["to"] for line in self.map["lines"] if line.get("from") == GROUP]
        self.assertEqual(sorted(lines), sorted([NOT_ANALYZED_OBJECT, UNKNOWN_DESTINATION]))
        # Expanded: the group box with each Flow nested under it.
        self.assertEqual(self.open["open"], [GROUP])
        self.assertTrue(self.box(GROUP, self.open)["expanded"])
        nested = [b for b in self.open["logic"] if b.get("parent") == GROUP]
        self.assertEqual(len(nested), 21)
        details = self.map["details"][GROUP]
        self.assertTrue(details["kind"].startswith("MANAGED FLOWS"))
        self.assertEqual(len(details["steps"]), 21)
        self.assertIn(
            {
                "text": "synthtmpl__IdentifyCustomer · Account Management, Delivery Issues · "
                "run mode: not recorded",
                "ev": "Template_Service_Agent_v1.genAiPlannerBundle:34, 156",
            },
            details["steps"],
        )
        self.assertIn(
            "synthtmpl__SendVerificationCode · Customer Verification › Send Verification Code · "
            "run mode: SystemModeWithoutSharing",
            [s["text"] for s in details["steps"]],
        )

    def test_one_box_per_target_named_by_its_topics_when_expanded(self) -> None:
        ids = [b["id"] for b in self.open["logic"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 24)
        self.assertEqual(self.box(KNOWLEDGE)["top"], "Account Management, Case Management +4")
        self.assertEqual(
            self.box(IDENTIFY, self.open)["top"], "Account Management, Delivery Issues"
        )

    def test_managed_flows_are_labelled_by_fact(self) -> None:
        box = self.box(SEND_CODE, self.open)
        self.assertEqual(box["modeText"], "Managed Flow · synthtmpl namespace")
        self.assertIn("Managed Flow · synthtmpl namespace · source not readable", box["aria"])
        details = self.map["details"][SEND_CODE]
        self.assertIn(TEMPLATE_HINT, details["known"])
        self.assertEqual(
            TEMPLATE_HINT,
            "Installed without a package name, which suggests a Salesforce template "
            "(unverified, SOURCES C31).",
        )
        self.assertIn(
            "Run mode: system mode without sharing (FlowVersionView.RunInMode "
            "SystemModeWithoutSharing)",
            details["known"],
        )
        self.assertEqual(details["fix"], managed_fix("synthtmpl"))
        for card in self.map["fixes"]:
            self.assertNotIn("runtime", card["title"] + card["body"])

    def test_managed_flows_may_also_send_data(self) -> None:
        senders = {
            line["from"] for line in self.open["lines"] if line.get("to") == UNKNOWN_DESTINATION
        }
        self.assertIn(SEND_CODE, senders)
        self.assertEqual(len(senders), 22)
        r7 = next(f for f in self.findings("R7") if f["subject"] == SEND_CODE)
        self.assertTrue(r7["explanation"].endswith(MAY_SEND), r7["explanation"])
        # A possible send isn't a known one: no R6.
        self.assertEqual(self.findings("R6"), [])

    def test_the_grouped_fix_card_is_plural_and_counts_actions(self) -> None:
        card = next(c for c in self.map["fixes"] if "managed Flows" in c["title"])
        self.assertEqual(
            card["title"], "Confirm the agent needs its 21 managed Flows (synthtmpl namespace)"
        )
        self.assertEqual(card["body"], managed_fix("synthtmpl", 21))
        self.assertIn("confirm the agent needs them", card["body"])
        self.assertEqual(
            card["evidence"], "24 actions in Template_Service_Agent_v1.genAiPlannerBundle"
        )
        self.assertEqual(card["select"], GROUP)

    def test_schema_objects_are_shown_as_facts(self) -> None:
        self.assertIn(
            "Takes a Contact (from the action’s input schema)",
            self.map["details"][ORDERS]["known"],
        )
        self.assertIn(
            "Returns a Case (from the action’s output schema)",
            self.map["details"][CREATE]["known"],
        )
        # Display only: reach is unchanged, the step is still the worst case.
        r7 = next(f for f in self.findings("R7") if f["subject"] == ORDERS)
        self.assertEqual(r7["confidence"], "unbounded")

    def test_r1_on_a_managed_flow_only_when_its_run_mode_is_known_system(self) -> None:
        self.assertEqual([f["subject"] for f in self.findings("R1")], [SEND_CODE])

    def test_r7_once_per_target_listing_its_actions_and_topics(self) -> None:
        r7 = self.findings("R7")
        self.assertEqual(len(r7), 22)
        knowledge = next(f for f in r7 if f["subject"] == KNOWLEDGE)
        self.assertTrue(
            knowledge["explanation"].startswith(
                "Used by 6 actions in Account Management, Case Management, Delivery Issues, "
                "Escalation, Order Inquiries and Reservation Management: "
            )
        )

    def test_headline_and_figures_use_known_reach_only(self) -> None:
        self.assertEqual(
            self.map["headline"],
            "No analyzed step deletes records, sends data out of the org or changes records in "
            "system mode.",
        )
        self.assertEqual(self.findings("R2"), [])
        figures = {f["label"]: f["value"] for f in self.map["figures"]}
        self.assertEqual(figures["known data connections bypass permissions"], "0 of 1")

    def test_object_box_counts_fields_and_the_drawer_lists_them(self) -> None:
        case = next(b for b in self.map["dataBoxes"] if b["title"] == "Case")
        self.assertEqual(case["sub"], "Object · 21 fields")
        self.assertIn("Field21__c", self.map["details"][case["id"]]["sub"])

    def test_page_height_at_1440_px(self) -> None:
        try:
            chrome = find_chrome(None)
        except SystemExit as missing:
            skip_unless_ci(f"no Chrome for the browser check: {missing}")
        with tempfile.TemporaryDirectory() as out:
            page = Path(out) / REPORT_HTML
            page.write_bytes(self.html)
            done = subprocess.run(  # noqa: S603 - this interpreter, a fixed script, a local file
                [sys.executable, str(PROBE), str(page), chrome],
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        if done.returncode != 0:
            raise AssertionError(f"height probe failed:\n{done.stderr[-2000:]}")
        self.assertLess(int(done.stdout), MAX_HEIGHT)


class StandardActionGroupTests(unittest.TestCase):
    def test_more_than_three_standard_action_targets_are_one_box(self) -> None:
        topics = {
            topic: [
                (label, kind, f"synthAction{i}" if kind == "standardInvocableAction" else target)
                for label, kind, target in actions
            ]
            for i, (topic, actions) in enumerate(build_template_fixture.TOPICS.items())
        }
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(build_template_fixture, "TOPICS", topics),
        ):
            build_template_fixture.build(Path(folder) / "snap")
            report = scan(Path(folder) / "snap", Path(folder) / "out", "2026-12-06")
        group = "group:Template_Service_Agent:standardAction"
        self.assertIn(group, report["map"]["groups"])
        box = next(b for b in report["map"]["logic"] if b["id"] == group)
        self.assertEqual(box["title"], "6 standard actions")
        # Two groups: every combination of open ones is laid out.
        self.assertEqual(len(report["map"]["variants"]), 3)


class HeadlineClauseTests(unittest.TestCase):
    def test_one_two_and_three_clauses(self) -> None:
        self.assertEqual(
            join_clauses([("two agents can delete Case records", True)]),
            "Two agents can delete Case records. Permissions don’t stop it.",
        )
        self.assertEqual(
            join_clauses(
                [
                    ("two agents can delete Case records", True),
                    ("one agent can delete Lead records", False),
                ]
            ),
            "Two agents can delete Case records, and one agent can delete Lead records.",
        )
        self.assertEqual(
            join_clauses(
                [
                    ("two agents can delete Case records", True),
                    ("one agent can delete Lead records", True),
                    ("one sends Contact data out of the org", True),
                ]
            ),
            "Two agents can delete Case records, one agent can delete Lead records, and one "
            "sends Contact data out of the org. Permissions stop none of them.",
        )
