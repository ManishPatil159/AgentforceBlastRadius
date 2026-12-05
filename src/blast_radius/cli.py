"""The ``blast-radius`` command.

Exit codes:

- 0: the scan finished and the reports were written. Findings don't change the code.
- 1: the scan failed; no report was written (ARCHITECTURE §2.7).
- 2: the command line was invalid (argparse's own code).
"""

from __future__ import annotations

import argparse
import datetime
import logging
import sys
from pathlib import Path

from blast_radius import __version__
from blast_radius.common import Json, ScanError
from blast_radius.graph.model import not_analyzed_summary
from blast_radius.parse.apex import GRAMMAR
from blast_radius.pipeline import REPORT_HTML, REPORT_JSON, scan

EXIT_OK = 0
EXIT_SCAN_FAILED = 1
EXIT_USAGE = 2

log = logging.getLogger("blast_radius")


def _date(value: str) -> str:
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected a date as YYYY-MM-DD") from error


def _summary(report: Json) -> str:
    counts = report["coverage"]["overall"]
    lines = [
        f"{len(report['findings'])} findings from rules {', '.join(report['scope']['rulesEvaluated'])}."
    ]
    if not report["findings"]:
        lines = ["No findings at the analyzed coverage. This doesn't mean safe."]
    coverage = f"Coverage: {counts['resolved']} of {counts['total']} sites resolved."
    not_analyzed = not_analyzed_summary(report["coverage"]["notAnalyzed"])
    if not_analyzed:
        coverage += f" {not_analyzed}, treated as the worst case."
    lines.append(coverage)
    words = {
        "found": "found {n}",
        "nothingFound": "checked, nothing found",
        "needsConfig": "needs config",
    }
    rules = "; ".join(
        f"{r['rule']} {words[r['status']].format(n=r['findings'])}"
        for r in report["scope"]["rules"]
    )
    lines.append(f"Rules: {rules}.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return its exit code."""
    parser = argparse.ArgumentParser(
        prog="blast-radius",
        description=(
            "The security blast radius of Salesforce Agentforce agents, from a local snapshot "
            "of an org's metadata and permission records. It never connects to an org; "
            "extraction with the Salesforce CLI is next (docs/SNAPSHOT.md)."
        ),
        epilog="Exit codes: 0 reports written, 1 scan failed (nothing written), 2 invalid usage.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"blast-radius {__version__} (Apex grammar: {GRAMMAR})",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    scan_command = commands.add_parser("scan", help="scan a local snapshot and write the reports")
    scan_command.add_argument(
        "--snapshot",
        type=Path,
        required=True,
        help="a local snapshot folder: manifest.json, metadata/ and records/ (docs/SNAPSHOT.md)",
    )
    scan_command.add_argument(
        "--out",
        type=Path,
        default=Path("blast-radius-out"),
        help="where to write the reports (default: blast-radius-out)",
    )
    scan_command.add_argument(
        "--as-of", type=_date, default=None, help="the report date, YYYY-MM-DD (default: today)"
    )
    scan_command.add_argument(
        "--config",
        type=Path,
        default=None,
        help="a blast-radius.config.json; rules R4 and R5 need it",
    )
    arguments = parser.parse_args(argv)
    # One handler per run, bound to the current stderr.
    for old in list(log.handlers):
        log.removeHandler(old)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False

    as_of = arguments.as_of or datetime.date.today().isoformat()
    try:
        report = scan(arguments.snapshot, arguments.out, as_of, arguments.config)
    except ScanError as error:
        log.error("scan failed, no report written: %s", error)
        return EXIT_SCAN_FAILED
    except OSError as error:
        log.error("scan failed, no report written: %s: %s", error.__class__.__name__, error)
        return EXIT_SCAN_FAILED
    # The summary is the command's output, not a log message, so it goes to stdout.
    print(_summary(report))
    print(f"Report: {arguments.out / REPORT_HTML}")
    print(f"Data:   {arguments.out / REPORT_JSON}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
