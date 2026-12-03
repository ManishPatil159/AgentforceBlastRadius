"""Build tests/fixtures/template-text.json from a local retrieve of an agent template.

    python -I scripts/build_template_digests.py <retrieve folder>

Salesforce's default agent text (topic and action instructions, descriptions and
messages of a template such as the Agentforce Service Agent) must never be committed
(D-031). To test that without committing the text itself, this script keeps only a
digest of every run of six words from the template's prose. tests/test_template_text.py
fails if any committable file, with base64 decoded, contains one of those runs.

The retrieve stays local (for example under out/, which is gitignored).
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))

from blast_radius import scrub

TARGET = REPOSITORY / "tests" / "fixtures" / "template-text.json"
RUN = 6
_WORD = re.compile(r"[a-z0-9']+")
_PROSE = (
    re.compile(r"(?m)^\s*\|\s*(.+)$"),  # Agent Script instruction lines
    re.compile(r'(?m)^\s*(?:description|instructions|welcome|error|label):\s*"([^"]+)"'),
    re.compile(r"<(?:description|message|progressIndicatorMessage|label|masterLabel)>([^<]+)</"),
    re.compile(r'"([^"\{}]{25,})"'),  # long JSON strings
)
_CODE = re.compile(r"://|==|state\.|\{!|@\w|__\w|\w_\w")


def runs(text: str) -> set[str]:
    """Every run of six words, lower case, punctuation dropped."""
    words = _WORD.findall(text.lower())
    return {" ".join(words[i : i + RUN]) for i in range(len(words) - RUN + 1)}


def digest(run: str) -> str:
    return hashlib.sha256(run.encode("utf-8")).hexdigest()[:20]


def prose(text: str) -> Iterator[str]:
    """Free text values of six words or more; code expressions and URLs are skipped."""
    for pattern in _PROSE:
        for match in pattern.finditer(text):
            value = html.unescape(match.group(1))
            if not _CODE.search(value) and len(_WORD.findall(value.lower())) >= RUN:
                yield value


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    found: set[str] = set()
    for document in scrub.load_tree(Path(argv[0])):
        for view in scrub.text_views(document.text):
            for value in prose(view):
                found |= {digest(r) for r in runs(value)}
    body = {
        "about": "SHA-256 (first 20 hex digits) of each six-word run of Salesforce default "
        "agent text; see scripts/build_template_digests.py",
        "digests": sorted(found),
    }
    TARGET.write_bytes((json.dumps(body, indent=1) + "\n").encode("utf-8"))
    print(f"wrote {TARGET.relative_to(REPOSITORY).as_posix()}: {len(found)} digests")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
