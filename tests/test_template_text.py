"""No committed file contains Salesforce's default agent text (D-031).

The known default text is kept only as digests of six-word runs
(tests/fixtures/template-text.json, built by scripts/build_template_digests.py
from a local retrieve of the template), so the test can find it without the
repository containing it.
"""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from build_template_digests import TARGET, digest, runs

from blast_radius.scrub import text_views

REPOSITORY = Path(__file__).resolve().parents[1]
BINARY = (".png", ".jpg", ".ico")


def known() -> set[str]:
    digests: list[str] = json.loads(TARGET.read_text(encoding="utf-8"))["digests"]
    return set(digests)


RECON = REPOSITORY / "out" / "m1-recon"


def committable() -> list[str]:
    output = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],  # noqa: S607
        cwd=REPOSITORY,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return sorted(name for name in output.split("\0") if name)


class TemplateTextTests(unittest.TestCase):
    def test_the_digest_list_is_not_empty(self) -> None:
        self.assertGreater(len(known()), 1000)

    def test_no_committable_file_contains_default_agent_text(self) -> None:
        listed = known()
        found = []
        for name in committable():
            path = REPOSITORY / name
            if name.endswith(BINARY) or path == TARGET or not path.is_file():
                continue
            text = path.read_bytes().decode("utf-8", errors="replace")
            hits = {digest(r) for view in text_views(text) for r in runs(view)} & listed
            if hits:
                found.append(f"{name}: {len(hits)} runs of default agent text")
        self.assertEqual(found, [])

    @unittest.skipUnless(RECON.is_dir(), "the template retrieve is local-only (out/m1-recon)")
    def test_the_check_finds_the_template_itself(self) -> None:
        listed = known()
        for agent in sorted(RECON.rglob("*.agent")):
            text = agent.read_text(encoding="utf-8")
            with self.subTest(agent.name):
                found = {digest(r) for view in text_views(text) for r in runs(view)}
                self.assertGreater(len(found & listed), 100)


if __name__ == "__main__":
    unittest.main()
