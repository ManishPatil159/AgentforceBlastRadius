"""Local forbidden paths: the pattern matching of scripts/check_identifiers.py."""

from __future__ import annotations

import unittest

from check_identifiers import matches


class ForbiddenPathTests(unittest.TestCase):
    def test_a_name_matches_the_file_anywhere(self) -> None:
        self.assertTrue(matches("NOTES.md", "NOTES.md"))
        self.assertTrue(matches("docs/NOTES.md", "NOTES.md"))
        self.assertFalse(matches("docs/NOTES.md.bak", "NOTES.md"))

    def test_a_folder_matches_everything_below_it(self) -> None:
        self.assertTrue(matches("scratch/a.txt", "scratch/"))
        self.assertTrue(matches("docs/scratch/a.txt", "scratch/"))
        self.assertFalse(matches("scratchpad/a.txt", "scratch/"))

    def test_a_glob_matches_the_last_part(self) -> None:
        self.assertTrue(matches("out/x.local.json", "*.local.json"))
        self.assertFalse(matches("out/x.json", "*.local.json"))


if __name__ == "__main__":
    unittest.main()
