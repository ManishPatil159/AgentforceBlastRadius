"""Fail if a file that git would commit holds a Salesforce org ID, a record ID, or a real username.

A record ID is any 15- or 18-character Salesforce ID, in a path or in content, unless it
matches the documented fake pattern: key prefix, nine zeros, three digits and an optional
checksum (for example 005000000000001AAA; D-031).

Checks every tracked file, every new file that isn't ignored, and the staged copy of
each staged file, including text inside base64 files (D-024). It runs as a pre-commit
hook and in CI, alongside gitleaks and its two Salesforce rules in .gitleaks.toml.

It also enforces local forbidden paths: if ``.git/info/forbidden-paths`` exists, each
non-empty line that doesn't start with ``#`` is a pattern (``name``, ``*.glob`` or
``folder/``), and any staged path that matches one fails the check. The file lives in
the clone's git folder, so it is never committed.

    uv run python scripts/check_identifiers.py

Exit codes: 0 nothing found, 1 identifiers found or a file isn't text, 2 git couldn't be run.
"""

from __future__ import annotations

import fnmatch
import subprocess
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from blast_radius.scrub import Document, ScrubError, find_identifiers

# Screenshots are images of the showcase report, whose HTML is checked as text.
BINARY = (".png", ".jpg", ".ico")


def _git(*args: str) -> bytes:
    return subprocess.run(  # noqa: S603 - fixed git arguments
        ["git", *args],  # noqa: S607 - git from PATH, as a developer runs it
        cwd=REPOSITORY,
        check=True,
        capture_output=True,
    ).stdout


def _names(output: bytes) -> list[str]:
    return sorted(name for name in output.decode("utf-8").split("\0") if name)


def documents() -> list[Document]:
    """The working-tree copy of every committable file, then the staged copy of each staged file."""
    found = [
        Document.from_bytes(name, (REPOSITORY / name).read_bytes())
        for name in _names(_git("ls-files", "--cached", "--others", "--exclude-standard", "-z"))
        if (REPOSITORY / name).is_file() and not name.endswith(BINARY)
    ]
    staged = _names(_git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"))
    found += [
        Document.from_bytes(f"(staged) {name}", _git("show", f":{name}"))
        for name in staged
        if not name.endswith(BINARY)
    ]
    return found


def forbidden_patterns() -> list[str]:
    """The local forbidden paths of this clone, or none."""
    location = _git("rev-parse", "--git-path", "info/forbidden-paths").decode("utf-8").strip()
    path = REPOSITORY / location
    if not path.is_file():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def matches(path: str, pattern: str) -> bool:
    """Gitignore-like: ``folder/`` matches anything below it, anywhere; other patterns
    match the whole path or its last part."""
    if pattern.endswith("/"):
        return f"/{path}".find(f"/{pattern}") != -1
    return fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(
        path.rsplit("/", 1)[-1], pattern
    )


def forbidden_staged() -> list[str]:
    """Staged paths that match a local forbidden path, as messages."""
    patterns = forbidden_patterns()
    staged = _names(_git("diff", "--cached", "--name-only", "-z"))
    return [
        f"{name}: matches local forbidden path {pattern!r}"
        for name in staged
        for pattern in patterns
        if matches(name, pattern)
    ]


def main() -> int:
    try:
        checked = documents()
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"identifier check couldn't run git: {error}", file=sys.stderr)
        return 2
    except ScrubError as error:
        print(f"identifier check failed: {error}", file=sys.stderr)
        return 1
    problems = forbidden_staged() + find_identifiers(checked)
    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"identifier check: {len(checked)} files, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
