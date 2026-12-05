"""Reject a commit message that contains a ``Co-Authored-By`` trailer.

Runs as a commit-msg hook (.pre-commit-config.yaml): git passes the path of the
message file. Comment lines (``#``) are ignored, since git strips them.

    uv run python scripts/check_commit_msg.py .git/COMMIT_EDITMSG

Exit codes: 0 accepted, 1 rejected or unreadable.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

FORBIDDEN = re.compile(r"co-authored-by", re.IGNORECASE)


def problems(message: str) -> list[str]:
    """The lines that make the message unacceptable, numbered from 1."""
    return [
        f"line {number}: {line.strip()[:80]}"
        for number, line in enumerate(message.splitlines(), start=1)
        if not line.lstrip().startswith("#") and FORBIDDEN.search(line)
    ]


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        print("usage: check_commit_msg.py <commit message file>", file=sys.stderr)
        return 1
    try:
        message = Path(arguments[0]).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        print(f"commit message can't be read: {error}", file=sys.stderr)
        return 1
    found = problems(message)
    for problem in found:
        print(
            f"commit message has a Co-Authored-By trailer ({problem}); remove it", file=sys.stderr
        )
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
