"""The commit-msg hook rejects Co-Authored-By trailers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from check_commit_msg import main, problems

REPOSITORY = Path(__file__).resolve().parents[1]


class CommitMessageTests(unittest.TestCase):
    def test_plain_message_is_accepted(self) -> None:
        self.assertEqual(problems("feat: a change\n\nWhy it matters.\n"), [])

    def test_trailer_is_rejected_in_any_case(self) -> None:
        for trailer in (
            "Co-Authored-By: A <a@example.invalid>",
            "co-authored-by: b",
            "CO-AUTHORED-BY:x",
        ):
            with self.subTest(trailer):
                self.assertEqual(len(problems(f"feat: x\n\n{trailer}\n")), 1)

    def test_comment_lines_are_ignored(self) -> None:
        self.assertEqual(problems("feat: x\n# Co-Authored-By: in a git comment\n"), [])

    def test_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            good, bad = Path(folder) / "good", Path(folder) / "bad"
            good.write_text("fix: y\n", encoding="utf-8")
            bad.write_text("fix: y\n\nCo-Authored-By: z\n", encoding="utf-8")
            self.assertEqual(main([str(good)]), 0)
            self.assertEqual(main([str(bad)]), 1)
            self.assertEqual(main([]), 1)
            self.assertEqual(main([str(Path(folder) / "missing")]), 1)

    def test_hook_is_installed_for_commit_msg(self) -> None:
        config = (REPOSITORY / ".pre-commit-config.yaml").read_text(encoding="utf-8")
        self.assertIn("default_install_hook_types: [pre-commit, commit-msg]", config)
        hook = config[config.index("id: no-co-authored-by") :]
        self.assertIn("scripts/check_commit_msg.py", hook.split("- id:")[0])
        self.assertIn("stages: [commit-msg]", hook.split("- id:")[0])


if __name__ == "__main__":
    unittest.main()
