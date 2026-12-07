"""Rebuild the showcase report and its screenshots under docs/assets/showcase/.

The showcase is the only generated output in git. It is the HTML report for the
committed sample snapshot, plus screenshots of it taken with headless Chrome at
1440 x 900. ``screenshots.json`` records the SHA-256 of the report the screenshots
were taken from, so tests/test_golden.py fails when either is out of date.

    uv run python scripts/build_showcase.py [--chrome PATH]

Chrome is found with --chrome, the CHROME environment variable, or the usual
install paths. Nothing is fetched from the network: the report has no external
resources and its Content-Security-Policy blocks connections.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from blast_radius.pipeline import REPORT_HTML, scan

SNAPSHOT = REPOSITORY / "samples" / "vulnerable-org" / "snapshot"
SHOWCASE = REPOSITORY / "docs" / "assets" / "showcase"
AS_OF = "2026-12-01"
VIEWPORT = (1440, 900)
# view=map shows the map without the page summary above it, so each shot frames the map.
_STATES = {
    "map": "",
    # Selecting a box traces it and opens its details (the info button does the same).
    "case-selected": "&sel=object%3ACase&info=object%3ACase",
    "lab-agent-traced": "&sel=agent%3ALab_Agent",
    "leaves-the-org": "&show=out",
    # Order Help Agent's group: an action the tool doesn't analyze, its Any object and the
    # dashed unknown destination, with the agent user's permission beside them.
    "order-help-agent-traced": "&sel=agent%3AOrder_Help_Agent",
    # A target the tool doesn't analyze: what's known, what isn't, and where it may send.
    "action-not-analyzed": "&sel=target%3AexternalService%3AShipping_Tracker"
    "&info=target%3AexternalService%3AShipping_Tracker",
}
SHOTS = {
    f"{name}-{theme}.png": f"view=map{'&theme=dark' if theme == 'dark' else ''}{state}"
    for name, state in _STATES.items()
    for theme in ("light", "dark")
}
_CHROME_PATHS = (
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
)


def build_report() -> bytes:
    """The sample's HTML report, as ``blast-radius scan`` writes it."""
    with tempfile.TemporaryDirectory() as folder:
        scan(SNAPSHOT, Path(folder), AS_OF)
        return (Path(folder) / REPORT_HTML).read_bytes()


def manifest(report: bytes) -> dict[str, object]:
    """What the screenshots were taken from; compared by tests/test_golden.py."""
    return {
        "asOf": AS_OF,
        "report": REPORT_HTML,
        "reportSha256": hashlib.sha256(report).hexdigest(),
        "screenshots": dict(sorted(SHOTS.items())),
        "viewport": f"{VIEWPORT[0]}x{VIEWPORT[1]}",
    }


def find_chrome(given: str | None) -> str:
    """The Chrome executable to use, or exit with a clear message."""
    for candidate in (given, os.environ.get("CHROME"), *_CHROME_PATHS, shutil.which("chrome")):
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("Chrome not found: pass --chrome PATH or set CHROME")


def screenshot(chrome: str, page: Path, fragment: str, target: Path) -> None:
    """One headless screenshot of the report at ``#fragment``."""
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(  # noqa: S603 - fixed arguments, a local file URL
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--no-first-run",
                # No fades: the trace's dimming is complete when the screenshot is taken.
                "--force-prefers-reduced-motion",
                "--virtual-time-budget=1500",
                f"--user-data-dir={profile}",
                f"--window-size={VIEWPORT[0]},{VIEWPORT[1]}",
                f"--screenshot={target}",
                f"{page.as_uri()}#{fragment}",
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
    if not target.is_file():
        raise SystemExit(f"Chrome wrote no screenshot for #{fragment}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild docs/assets/showcase/.")
    parser.add_argument("--chrome", help="path to a Chrome or Chromium executable")
    arguments = parser.parse_args(argv)
    chrome = find_chrome(arguments.chrome)

    report = build_report()
    SHOWCASE.mkdir(parents=True, exist_ok=True)
    for old in SHOWCASE.glob("*.png"):
        if old.name not in SHOTS:
            old.unlink()
    page = SHOWCASE / REPORT_HTML
    page.write_bytes(report)
    for name, fragment in SHOTS.items():
        screenshot(chrome, page, fragment, SHOWCASE / name)
        print(f"{name}: {(SHOWCASE / name).stat().st_size} bytes")
    text = json.dumps(manifest(report), indent=2, sort_keys=True) + "\n"
    (SHOWCASE / "screenshots.json").write_bytes(text.encode("utf-8"))
    print(f"Showcase written to {SHOWCASE.relative_to(REPOSITORY).as_posix()}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
