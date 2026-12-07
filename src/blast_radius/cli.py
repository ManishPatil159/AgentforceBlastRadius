"""The ``blast-radius`` command.

Exit codes:

- 0: the scan (or extraction) finished and its output was written. Findings don't
  change the code.
- 1: the scan or extraction failed; no report was written (ARCHITECTURE §2.7).
- 2: the command line was invalid (argparse's own code).
"""

from __future__ import annotations

import argparse
import datetime
import logging
import sys
from pathlib import Path

from blast_radius import __version__
from blast_radius.common import Json, ScanError, long_path, temporary_folder
from blast_radius.extract.records import check_out_folder
from blast_radius.extract.sf import Sf
from blast_radius.org_snapshot import OrgSnapshot, build, write
from blast_radius.parse.apex import GRAMMAR
from blast_radius.pipeline import REPORT_HTML, REPORT_JSON, scan

EXIT_OK = 0
EXIT_SCAN_FAILED = 1
EXIT_USAGE = 2
KEPT_SNAPSHOT = "snapshot"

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
    # The page's words: steps for unresolved sites, targets for what they call (D-045).
    coverage = f"Coverage: {counts['resolved']} of {counts['total']} steps analyzed."
    if report["map"]["notWords"]:
        coverage = coverage[:-1] + f"; {report['map']['notWords']}, treated as the worst case."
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


def _org_data_warning(folder: Path, org: str) -> None:
    log.warning(
        "%s holds metadata, permission records and findings from the org %s. Keep it out of "
        "git and share it only as you would the org's setup.",
        folder,
        org,
    )


def _extraction_summary(snapshot: OrgSnapshot) -> str:
    manifest = snapshot.manifest
    lines = [
        f"Extracted {len(snapshot.agents)} agent(s) ({', '.join(snapshot.agents)}) from org "
        f"{manifest['orgId']} (API {manifest['apiVersion']}, {manifest['sfCliVersion']}): "
        f"{manifest['fileCounts']['metadata']} metadata files, "
        f"{manifest['fileCounts']['records']} record files."
    ]
    lines += [f"Note: {note}." for note in snapshot.notes]
    return "\n".join(lines)


def _extract(org: str, agents: list[str] | None, out: Path) -> int:
    """``blast-radius extract``: query and retrieve read-only, and write the snapshot."""
    try:
        check_out_folder(out)
        snapshot = build(Sf(org), agents)
        write(snapshot, out)
    except (ScanError, OSError) as error:
        log.error("extraction failed: %s", _describe(error))
        return EXIT_SCAN_FAILED
    _org_data_warning(out, org)
    print(_extraction_summary(snapshot))
    print(f"Snapshot: {out}")
    return EXIT_OK


def _describe(error: Exception) -> str:
    return str(error) if isinstance(error, ScanError) else f"{error.__class__.__name__}: {error}"


def _scan(arguments: argparse.Namespace) -> int:
    """``blast-radius scan``: from a snapshot folder, or from an org (extract, then scan)."""
    as_of = arguments.as_of or datetime.date.today().isoformat()
    out: Path = arguments.out
    try:
        if arguments.org is None:
            report = scan(arguments.snapshot, out, as_of, arguments.config)
        else:
            report = _scan_org(arguments, as_of)
    except (ScanError, OSError) as error:
        log.error("scan failed, no report written: %s", _describe(error))
        return EXIT_SCAN_FAILED
    if arguments.org is not None:
        _org_data_warning(out, arguments.org)
    # The summary is the command's output, not a log message, so it goes to stdout.
    print(_summary(report))
    print(f"Report: {out / REPORT_HTML}")
    print(f"Data:   {out / REPORT_JSON}")
    if arguments.keep_snapshot:
        print(f"Snapshot: {out / KEPT_SNAPSHOT}")
    return EXIT_OK


def _scan_org(arguments: argparse.Namespace, as_of: str) -> Json:
    """Extract into a temporary folder (or ``<out>/snapshot``), then scan it."""
    if arguments.keep_snapshot:
        folder = arguments.out / KEPT_SNAPSHOT
        check_out_folder(folder)
        return _extract_and_scan(arguments, folder, as_of)
    # In extended-length form on Windows: a snapshot's deepest files are about 130
    # characters below its folder, so a long temporary folder could pass 260.
    with temporary_folder() as temporary:
        return _extract_and_scan(arguments, long_path(temporary), as_of)


def _extract_and_scan(arguments: argparse.Namespace, folder: Path, as_of: str) -> Json:
    snapshot = build(Sf(arguments.org), arguments.agent)
    write(snapshot, folder)
    print(_extraction_summary(snapshot))
    return scan(folder, arguments.out, as_of, arguments.config)


def _agent_argument(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--agent",
        action="extend",
        nargs="+",
        default=None,
        metavar="NAME",
        help="with --org: an agent's API name (BotDefinition.DeveloperName); repeatable "
        "(default: every agent in the org)",
    )


ORG_HELP = (
    "an org's Salesforce CLI alias or username; never a default org. Log in first with "
    "`sf org login web --alias <alias>`. Only read-only sf commands run (SECURITY.md)"
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blast-radius",
        description=(
            "The security blast radius of Salesforce Agentforce agents: what each agent can "
            "read, change, delete or send out, as which identity, and why. Scans a snapshot "
            "folder, or connects to an org with the Salesforce CLI (sf) and builds the "
            "snapshot read-only (docs/SNAPSHOT.md)."
        ),
        epilog="Exit codes: 0 output written, 1 scan or extraction failed (no report "
        "written), 2 invalid usage.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"blast-radius {__version__} (Apex grammar: {GRAMMAR})",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    scan_command = commands.add_parser(
        "scan",
        help="scan a snapshot, or an org (--org), and write the reports",
        description="Write the JSON report and the HTML org map. With --org, first build the "
        "snapshot from the org (as `extract` does), in a temporary folder unless "
        "--keep-snapshot is given. The reports of an org scan hold its data.",
    )
    source = scan_command.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--snapshot",
        type=Path,
        help="a snapshot folder: manifest.json, metadata/ and records/ (docs/SNAPSHOT.md)",
    )
    source.add_argument("--org", help=ORG_HELP)
    _agent_argument(scan_command)
    scan_command.add_argument(
        "--keep-snapshot",
        action="store_true",
        help=f"with --org: keep the snapshot in <out>/{KEPT_SNAPSHOT} (it must be new or empty)",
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
    extract_command = commands.add_parser(
        "extract",
        help="build a snapshot from an org, read-only, without scanning it",
        description="Query the agents, their agent users and those users' permissions, and "
        "retrieve the agents' metadata and every Flow and Apex class they reach, with "
        "read-only Salesforce CLI commands only. The snapshot holds org data: keep it out "
        "of git.",
    )
    extract_command.add_argument("--org", required=True, help=ORG_HELP)
    _agent_argument(extract_command)
    extract_command.add_argument(
        "--out", type=Path, required=True, help="a new or empty folder for the snapshot"
    )
    return parser


def _setup_logging() -> None:
    # One handler per run, bound to the current stderr.
    for old in list(log.handlers):
        log.removeHandler(old)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return its exit code."""
    parser = _parser()
    arguments = parser.parse_args(argv)
    org_only = arguments.command == "scan" and (arguments.agent or arguments.keep_snapshot)
    if org_only and arguments.org is None:
        parser.error("--agent and --keep-snapshot need --org")
    _setup_logging()
    if arguments.command == "extract":
        return _extract(arguments.org, arguments.agent, arguments.out)
    return _scan(arguments)


if __name__ == "__main__":
    sys.exit(main())
