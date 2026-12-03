"""Golden files: the sample's report JSON, and the committed showcase report and screenshots.

``uv run pytest --update-golden`` rewrites tests/golden/. The showcase is rebuilt with
``uv run python scripts/build_showcase.py``, which also retakes the screenshots.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from build_showcase import AS_OF, SHOTS, SHOWCASE, manifest
from conftest import UPDATE_GOLDEN

from blast_radius.pipeline import REPORT_HTML, REPORT_JSON, scan

REPOSITORY = Path(__file__).resolve().parents[1]
SNAPSHOT = REPOSITORY / "samples" / "vulnerable-org" / "snapshot"
GOLDEN = REPOSITORY / "tests" / "golden"
REBUILD = "Run `uv run python scripts/build_showcase.py` and commit docs/assets/showcase/."


class GoldenTests(unittest.TestCase):
    report_json: bytes
    report_html: bytes

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as folder:
            scan(SNAPSHOT, Path(folder), AS_OF)
            cls.report_json = (Path(folder) / REPORT_JSON).read_bytes()
            cls.report_html = (Path(folder) / REPORT_HTML).read_bytes()

    def test_report_json_matches_the_golden_file(self) -> None:
        golden = GOLDEN / "sample-report.json"
        if os.environ.get(UPDATE_GOLDEN):
            golden.parent.mkdir(exist_ok=True)
            golden.write_bytes(self.report_json)
        self.assertTrue(golden.is_file(), "no golden file: run `uv run pytest --update-golden`")
        self.assertEqual(
            self.report_json,
            golden.read_bytes(),
            "report JSON changed: review, then run `uv run pytest --update-golden`",
        )

    def test_showcase_report_is_the_current_sample_report(self) -> None:
        committed = (SHOWCASE / REPORT_HTML).read_bytes()
        self.assertEqual(self.report_html, committed, f"showcase report is out of date. {REBUILD}")

    def test_screenshots_were_taken_from_the_current_report(self) -> None:
        recorded = json.loads((SHOWCASE / "screenshots.json").read_text(encoding="utf-8"))
        self.assertEqual(
            recorded, manifest(self.report_html), f"screenshots out of date. {REBUILD}"
        )
        for name in SHOTS:
            self.assertTrue((SHOWCASE / name).is_file(), f"{name} missing. {REBUILD}")

    def test_showcase_report_hash_is_recorded(self) -> None:
        recorded = json.loads((SHOWCASE / "screenshots.json").read_text(encoding="utf-8"))
        digest = hashlib.sha256((SHOWCASE / REPORT_HTML).read_bytes()).hexdigest()
        self.assertEqual(recorded["reportSha256"], digest)


if __name__ == "__main__":
    unittest.main()
