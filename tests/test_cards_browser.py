"""No "Fix these first" card's text runs past the card, at 1440 px, in a real browser.

A long file name or body once overflowed card 03. Whether text fits depends on the
font and the grid, which only a browser computes. Uses Playwright with the installed
Chrome, like tests/test_glyphs_browser.py; skips without it, and fails instead in CI.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from build_showcase import find_chrome
from conftest import sample_scan, skip_unless_ci

from blast_radius.pipeline import REPORT_HTML

PROBE = Path(__file__).with_name("card_probe.py")


class FixCardTests(unittest.TestCase):
    cards: list[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        try:
            chrome = find_chrome(None)
        except SystemExit as missing:
            skip_unless_ci(f"no Chrome for the browser check: {missing}")
        with tempfile.TemporaryDirectory() as out:
            (Path(out) / REPORT_HTML).write_bytes(sample_scan().report_html)
            done = subprocess.run(  # noqa: S603 - this interpreter, a fixed script, a local file
                [sys.executable, str(PROBE), str(Path(out) / REPORT_HTML), chrome],
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        if done.returncode != 0:
            raise AssertionError(f"card probe failed:\n{done.stderr[-2000:]}")
        cls.cards = json.loads(done.stdout)

    def test_every_card_holds_its_text_at_1440_px(self) -> None:
        self.assertEqual(len(self.cards), 5)
        for card in self.cards:
            with self.subTest(card=card["index"] + 1, title=card["title"]):
                self.assertFalse(card["scrolls"], "the card scrolls sideways")
                self.assertEqual(card["outside"], [], "text runs past the card")

    def test_evidence_is_one_file_per_line(self) -> None:
        page = sample_scan().page()
        self.assertIn(
            '<span class="e"><span>Order_Help_Agent_v1.genAiPlannerBundle:24</span></span>', page
        )
        self.assertIn(
            "<span>CaseNoteWriter.cls:38</span><span>CaseTagger.cls:37</span>"
            "<span>AuditLog.cls:25</span>",
            page,
        )
