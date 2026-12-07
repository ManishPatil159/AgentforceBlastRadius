"""The page in a real browser: the drawer at any scroll position, operation traces and
filters, and group boxes that expand (D-045).

Uses Playwright with the installed Chrome (found like scripts/build_showcase.py finds
it); it skips when Chrome isn't installed, and fails instead in CI.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

from build_showcase import find_chrome
from conftest import sample_scan, skip_unless_ci

from blast_radius.graph.model import NOT_ANALYZED_OBJECT
from blast_radius.pipeline import REPORT_HTML, scan

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "template-agent"
PROBE = Path(__file__).with_name("page_probe.py")
GROUP = "group:Template_Service_Agent:managedFlow:synthtmpl"


def _probe(page: bytes, chrome: str, scenario: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as out:
        path = Path(out) / REPORT_HTML
        path.write_bytes(page)
        done = subprocess.run(  # noqa: S603 - this interpreter, a fixed script, a local file
            [sys.executable, str(PROBE), str(path), chrome, scenario],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    if done.returncode != 0:
        raise AssertionError(f"page probe {scenario} failed:\n{done.stderr[-2000:]}")
    found: dict[str, Any] = json.loads(done.stdout)
    return found


class PageBrowserTests(unittest.TestCase):
    chrome: ClassVar[str]
    found: ClassVar[dict[str, dict[str, Any]]] = {}

    def run_probe(self, scenario: str, page: bytes | None = None) -> dict[str, Any]:
        """Each scenario runs once per test run."""
        if scenario not in self.found:
            self.found[scenario] = _probe(page or sample_scan().report_html, self.chrome, scenario)
        return self.found[scenario]

    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.chrome = find_chrome(None)
        except SystemExit as missing:
            skip_unless_ci(f"no Chrome for the browser check: {missing}")

    def test_the_drawer_opens_in_view_at_the_bottom_of_the_map(self) -> None:
        found = self.run_probe("drawer")
        drawer = found["drawer"]
        self.assertGreater(found["scrollY"], 0)
        self.assertFalse(drawer["hidden"])
        self.assertGreaterEqual(drawer["top"], 0)
        self.assertLess(drawer["top"], found["innerHeight"] / 2)
        self.assertLessEqual(drawer["bottom"], found["innerHeight"])
        self.assertEqual(drawer["scrollTop"], 0)

    def test_an_operation_icon_traces_that_operation_back_to_the_agents(self) -> None:
        found = self.run_probe("ops")
        trace = found["trace"]
        self.assertEqual(trace["hash"], "#trace=D:object:Case")
        # Known paths fully lit: only lines that delete Case.
        self.assertEqual(trace["onLines"], [{"from": "flow:Close_Case", "to": "object:Case"}])
        # Possible reach at reduced emphasis: the target that isn't analyzed, its line to
        # the shared box, and the shared box (D-045).
        self.assertEqual(
            trace["maybeLines"],
            [{"from": "target:externalService:Shipping_Tracker", "to": NOT_ANALYZED_OBJECT}],
        )
        self.assertIn(NOT_ANALYZED_OBJECT, trace["maybeBoxes"])
        self.assertIn("target:externalService:Shipping_Tracker", trace["maybeBoxes"])
        self.assertIn("1 path deletes Case · 1 target not analyzed may also", trace["statusText"])
        # Both agents that run Close_Case lit; Order Help Agent, whose target may delete, possible.
        known = [a for a in trace["agents"] if a not in trace["maybeBoxes"]]
        self.assertEqual(sorted(known), ["agent:Lab_Agent", "agent:Sample_Service_Agent"])
        self.assertIn("agent:Order_Help_Agent", trace["maybeBoxes"])
        self.assertEqual(trace["status"], ["st-opto"])
        self.assertEqual(found["tracePressed"], "true")
        self.assertEqual(found["hit"], [44, 44])
        self.assertEqual(found["cleared"]["hash"], "")
        # The same from the keyboard.
        self.assertEqual(found["keyboard"]["hash"], "#trace=D:object:Case")

    def test_a_legend_operation_filters_the_map(self) -> None:
        found = self.run_probe("ops")
        legend = found["legend"]
        self.assertEqual(legend["hash"], "#op=D")
        self.assertTrue(legend["onLines"])
        self.assertTrue(all("D" in line["ops"] for line in legend["lines"]))
        self.assertIn(NOT_ANALYZED_OBJECT, legend["maybeBoxes"])
        self.assertIn("1 target not analyzed may also", legend["statusText"])
        self.assertEqual(legend["status"], ["st-op"])
        self.assertEqual(found["legendPressed"], "true")
        self.assertGreaterEqual(found["legendSize"][1], 44)
        self.assertEqual(found["legendCleared"]["hash"], "")

    def test_a_group_box_expands_and_collapses(self) -> None:
        with tempfile.TemporaryDirectory() as out:
            scan(FIXTURE, Path(out), "2026-12-06")
            page = (Path(out) / REPORT_HTML).read_bytes()
        found = self.run_probe("toggle", page)
        self.assertEqual(found["expandedBefore"], "false")
        self.assertEqual(found["before"]["layout"], "")
        self.assertEqual(found["open"]["hash"], f"#open={GROUP}")
        self.assertEqual(found["open"]["layout"], GROUP)
        self.assertGreater(len(found["open"]["lines"]), len(found["before"]["lines"]))
        self.assertEqual(found["closed"]["hash"], "")
        self.assertEqual(found["closed"]["layout"], "")
