"""Render every ```mermaid block in the given Markdown files; fail if one doesn't parse.

    uv run python scripts/check_mermaid.py README.md docs/*.md

GitHub shows a diagram that doesn't parse as an error box, so each block is rendered
with the pinned mermaid-cli (run through npx; needs Node.js) and the Chrome already
installed (the same lookup as scripts/build_showcase.py). Puppeteer's own browser
download is skipped.

Files without a ```mermaid block are ignored, so nothing runs for them. When a block
needs rendering but Node.js or Chrome is missing, the check is skipped with a
one-line warning, except in CI (the ``CI`` environment variable is set), where that
fails. The mermaid-cli version is pinned only here, in ``VERSION``.

Exit codes: 0 all blocks render (or nothing to check, or skipped locally), 1 a block
fails, 2 a tool is missing in CI.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from build_showcase import find_chrome

# The only place the mermaid-cli version is set; npx runs exactly this version.
PACKAGE, VERSION = "@mermaid-js/mermaid-cli", "12.2.0"
MERMAID_CLI = f"{PACKAGE}@{VERSION}"
BLOCK = re.compile(r"^```mermaid[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)


def blocks(text: str) -> list[tuple[int, str]]:
    """Each Mermaid block with the line its fence opens on."""
    return [(text.count("\n", 0, m.start()) + 1, m.group(1)) for m in BLOCK.finditer(text)]


def render(npx: str, config: Path, source: str, folder: Path) -> str | None:
    """None when the block renders, else mermaid-cli's error output."""
    diagram, output = folder / "block.mmd", folder / "block.svg"
    diagram.write_text(source, encoding="utf-8")
    env = {**os.environ, "PUPPETEER_SKIP_DOWNLOAD": "true"}
    result = subprocess.run(  # noqa: S603 - fixed arguments and a pinned package
        [npx, "--yes", MERMAID_CLI, "-q", "-i", str(diagram), "-o", str(output), "-p", str(config)],
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
        check=False,
    )
    if result.returncode != 0 or not output.is_file():
        return (result.stderr or result.stdout).strip()[-800:]
    return None


def installed_chrome() -> str | None:
    """Chrome's path, or None when it isn't installed."""
    try:
        return find_chrome(os.environ.get("CHROME"))
    except SystemExit:
        return None


def main(argv: list[str]) -> int:
    found = [
        (Path(name), line, source)
        for name in argv
        for line, source in blocks(Path(name).read_text(encoding="utf-8"))
    ]
    if not found:
        return 0
    npx, chrome = shutil.which("npx"), installed_chrome()
    if npx is None or chrome is None:
        missing = "Node.js (npx)" if npx is None else "Chrome"
        if os.environ.get("CI"):
            print(f"mermaid: {missing} not found; CI requires this check", file=sys.stderr)
            return 2
        print(f"mermaid: skipped, {missing} not found (CI runs this check)", file=sys.stderr)
        return 0
    failures = 0
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder) / "puppeteer.json"
        config.write_text(
            json.dumps({"executablePath": chrome, "args": ["--no-sandbox"]}), encoding="utf-8"
        )
        for path, line, source in found:
            error = render(npx, config, source, Path(folder))
            if error is not None:
                failures += 1
                print(f"{path}:{line}: Mermaid diagram doesn't render:\n{error}\n", file=sys.stderr)
    print(f"mermaid: {len(found)} diagrams, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
