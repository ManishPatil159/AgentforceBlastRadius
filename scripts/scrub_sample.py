#!/usr/bin/env python3
"""Scrub retrieved sample metadata in place before it can be committed (D-024).

    python -I scripts/scrub_sample.py <directory> [--check] [--forbid VALUE ...]

It removes the files the fixed exclusion rule matches, replaces the agent
username (including copies inside base64 files) with a placeholder, replaces the
descriptions of platform-generated variables, and prints the rule, every excluded
file and every replacement. It changes nothing unless the whole remaining result
passes the identifier check.

Exit status: 0 clean; 1 failed, with nothing changed; with --check, 1 also means
the directory still needs scrubbing.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# The logic lives in the package, so that --redact can reuse it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from blast_radius import scrub


def remove_file(root: Path, name: str) -> None:
    """Delete one excluded file, and any folders under ``root`` that it leaves empty."""
    path = root / name
    path.unlink()
    for folder in path.parents:
        if folder == root or any(folder.iterdir()):
            break
        folder.rmdir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scrub retrieved sample metadata.")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--check", action="store_true", help="report only; write nothing")
    parser.add_argument(
        "--forbid",
        action="append",
        default=[],
        metavar="VALUE",
        help="another value that must not remain, for example your own username",
    )
    arguments = parser.parse_args(argv)

    try:
        loaded = scrub.load_tree(arguments.directory)
        excluded = [d.path for d in loaded if scrub.is_excluded_from_sample(d.path)]
        documents = [d for d in loaded if not scrub.is_excluded_from_sample(d.path)]
        originals = {d.path: d.to_bytes() for d in documents}
        entries = scrub.scrub_documents(documents)
        scrub.verify(documents, arguments.forbid)
    except scrub.ScrubError as error:
        print(f"scrub failed, nothing written: {error}", file=sys.stderr)
        return 1

    changed = [d for d in documents if d.to_bytes() != originals[d.path]]
    print(scrub.format_exclusions(excluded))
    print()
    print(scrub.format_log(entries))
    summary = (
        f"{len(documents)} files checked ({sum(d.encoded for d in documents)} base64), "
        f"{len(entries)} replacements in {len(changed)} files, {len(excluded)} files excluded."
    )
    if arguments.check:
        print(f"\n{summary} --check: nothing written.")
        return 1 if changed or excluded else 0
    for name in excluded:
        remove_file(arguments.directory, name)
    for document in changed:
        (arguments.directory / document.path).write_bytes(document.to_bytes())
    print(f"\n{summary} No org ID or username remains.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
