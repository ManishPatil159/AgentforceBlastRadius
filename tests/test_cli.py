"""The command line: documented exit codes, output streams and the version string."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from blast_radius.cli import EXIT_OK, EXIT_SCAN_FAILED, EXIT_USAGE, main
from blast_radius.parse.apex import GRAMMAR
from blast_radius.pipeline import REPORT_HTML, REPORT_JSON

SNAPSHOT = Path(__file__).resolve().parents[1] / "samples" / "vulnerable-org" / "snapshot"


def run_cli(*argv: str) -> tuple[int, str, str]:
    """Run ``main`` and return its exit code, stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as stop:
            code = int(stop.code or 0)
    return code, out.getvalue(), err.getvalue()


class CommandLineTests(unittest.TestCase):
    def test_successful_scan_exits_0_and_prints_a_summary(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "out"
            code, stdout, _ = run_cli(
                "scan", "--snapshot", str(SNAPSHOT), "--out", str(out), "--as-of", "2026-12-01"
            )
            self.assertEqual(code, EXIT_OK)
            self.assertTrue((out / REPORT_HTML).is_file())
            self.assertTrue((out / REPORT_JSON).is_file())
        self.assertIn("findings from rules R1, R2, R3, R6, R7, R8.", stdout)
        self.assertIn(
            "Coverage: 36 of 38 steps analyzed; 2 not: 1 External Service, 1 runtime query, "
            "treated as the worst case.",
            stdout,
        )
        self.assertIn("R4 needs config; R5 needs config", stdout)

    def test_config_runs_r4_and_r5(self) -> None:
        config = SNAPSHOT.parent / "blast-radius.config.json"
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "out"
            code, stdout, _ = run_cli(
                "scan",
                "--snapshot",
                str(SNAPSHOT),
                "--out",
                str(out),
                "--as-of",
                "2026-12-01",
                "--config",
                str(config),
            )
        self.assertEqual(code, EXIT_OK)
        self.assertIn("R4 found 1; R5 found 3", stdout)

    def test_failed_scan_exits_1_logs_to_stderr_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "out"
            code, stdout, stderr = run_cli(
                "scan", "--snapshot", str(Path(folder) / "missing"), "--out", str(out)
            )
            self.assertEqual(code, EXIT_SCAN_FAILED)
            self.assertFalse((out / REPORT_HTML).exists())
        self.assertEqual(stdout, "")
        self.assertIn("ERROR: scan failed, no report written", stderr)

    def test_invalid_usage_exits_2(self) -> None:
        code, _, stderr = run_cli("scan", "--snapshot", str(SNAPSHOT), "--as-of", "yesterday")
        self.assertEqual(code, EXIT_USAGE)
        self.assertIn("expected a date as YYYY-MM-DD", stderr)

    def test_version_names_the_pinned_apex_grammar(self) -> None:
        code, stdout, _ = run_cli("--version")
        self.assertEqual(code, EXIT_OK)
        self.assertIn(GRAMMAR, stdout)


if __name__ == "__main__":
    unittest.main()
