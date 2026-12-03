"""No path in the repo may exceed 160 characters.

Windows limits a full path to about 260 characters unless long paths are
enabled, so a long path inside the repo breaks checkouts in deeper folders.
"""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

LIMIT = 160
REPOSITORY = Path(__file__).resolve().parents[1]


def repository_paths() -> list[str]:
    """Tracked files, plus new files that aren't ignored, so a path fails before its commit.

    If git can't be run, the test fails rather than passing with nothing checked.
    """
    output = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],  # noqa: S607
        cwd=REPOSITORY,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return [name for name in output.split("\0") if name]


class PathLengthTests(unittest.TestCase):
    def test_no_path_exceeds_the_limit(self) -> None:
        paths = repository_paths()
        self.assertIn("tests/test_paths.py", paths)
        too_long = sorted(f"{len(p)}: {p}" for p in paths if len(p) > LIMIT)
        self.assertEqual(too_long, [], f"paths longer than {LIMIT} characters")


if __name__ == "__main__":
    unittest.main()
