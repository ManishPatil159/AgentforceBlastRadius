r"""Temporary folders: short names, removal past 260 characters, and a long TMPDIR.

On Windows without long paths enabled, Python can't list, read or remove a path past 260
characters (MAX_PATH) unless it is written in extended-length form (``\\?\C:\...``), and
``rglob`` skips such files without an error. Temporary folders have 8-character names, the
retrieve's output folder is ``o``, reads and the fallback removal use the long form, and a
scan from a temporary folder padded to ~150 characters still finds every file.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import test_cli
from sf_fake import FakeSf

from blast_radius import common
from blast_radius.cli import EXIT_OK
from blast_radius.common import ScanError, long_path, remove_folder, temporary_folder
from blast_radius.extract import sf

ORG = "br-test"
TEMPLATE = Path(__file__).resolve().parent / "fixtures" / "template-agent"
PADDED_LENGTH = 150
WINDOWS = os.name == "nt"


def _deepest_metadata_path(root: Path) -> int:
    """The longest path below ``metadata/``: the retrieve writes these below its output."""
    base = root / "metadata"
    return max(len(p.relative_to(base).as_posix()) for p in base.rglob("*") if p.is_file())


@contextmanager
def _padded_temp() -> Iterator[Path]:
    """The system's temporary folder, replaced by one whose path is ~150 characters long."""
    with tempfile.TemporaryDirectory() as base:
        padded = Path(base) / ("p" * (PADDED_LENGTH - len(base) - 1))
        padded.mkdir()
        with mock.patch.object(tempfile, "tempdir", str(padded)):
            yield padded


class ShortNameTests(unittest.TestCase):
    def test_a_temporary_folder_has_an_8_character_name_and_is_removed(self) -> None:
        with temporary_folder() as folder:
            self.assertEqual(len(folder.name), 8)
            self.assertEqual(folder.parent, Path(tempfile.gettempdir()))
            (folder / "q.soql").write_text("SELECT Id FROM Organization", encoding="utf-8")
        self.assertFalse(folder.exists())

    def test_the_folder_is_removed_when_the_body_fails(self) -> None:
        with self.assertRaises(ValueError), temporary_folder() as folder:
            raise ValueError("stage failed")
        self.assertFalse(folder.exists())


class LongPathTests(unittest.TestCase):
    @unittest.skipUnless(WINDOWS, "the extended-length form is Windows-only")
    def test_the_extended_length_form(self) -> None:
        self.assertEqual(str(long_path(Path("C:/Temp/ab"))), "\\\\?\\C:\\Temp\\ab")
        self.assertEqual(
            str(long_path(Path("\\\\server\\share\\ab"))), "\\\\?\\UNC\\server\\share\\ab"
        )
        once = long_path(Path("C:/Temp/ab"))
        self.assertEqual(long_path(once), once)

    @unittest.skipIf(WINDOWS, "elsewhere, paths have no 260-character limit")
    def test_other_systems_keep_the_path(self) -> None:
        self.assertEqual(long_path(Path("/home/user/ab")), Path("/home/user/ab"))

    def test_removal_falls_back_to_the_extended_length_form(self) -> None:
        calls: list[object] = []

        def rmtree(path: object) -> None:
            calls.append(path)
            if len(calls) == 1:
                raise OSError(145, "The directory is not empty")

        folder = Path("C:/Temp/abcdefgh")
        with (
            mock.patch("blast_radius.common.shutil.rmtree", rmtree),
            mock.patch.object(common, "long_path", lambda p: Path("long-form", p.name)),
        ):
            remove_folder(folder, windows=True)
        self.assertEqual(calls, [folder, Path("long-form", "abcdefgh")])

    def test_a_folder_that_cant_be_removed_fails_loudly(self) -> None:
        def rmtree(path: object) -> None:
            raise OSError(5, "Access is denied")

        for windows in (True, False):
            with (
                self.subTest(windows=windows),
                mock.patch("blast_radius.common.shutil.rmtree", rmtree),
                self.assertRaisesRegex(ScanError, "couldn't remove the temporary folder .*by hand"),
            ):
                remove_folder(Path(tempfile.gettempdir(), "abcdefgh"), windows=windows)

    def test_a_folder_already_gone_is_fine(self) -> None:
        remove_folder(Path(tempfile.gettempdir(), "gone-already-x"))


class LongTemporaryFolderScanTests(unittest.TestCase):
    """A scan from a temporary folder padded to ~150 characters (D-040)."""

    def test_an_org_scan_reads_every_file_and_leaves_nothing_behind(self) -> None:
        deepest = PADDED_LENGTH + len("\\abcdefgh\\o\\") + _deepest_metadata_path(TEMPLATE)
        self.assertGreater(deepest, 260, "the fixture no longer reaches past 260 characters")
        with tempfile.TemporaryDirectory() as where:
            # The same org scanned from the usual temporary folder, then from the long one.
            usual = _org_scan(Path(where, "usual"))
            with _padded_temp() as padded:
                long = _org_scan(Path(where, "long"))
                self.assertEqual(list(long_path(padded).iterdir()), [])
        # Every retrieved file was read: the same graph, findings and coverage. The deepest
        # files are the actions' schemas, which only add schemaObjects to action nodes.
        self.assertEqual(long["graph"], usual["graph"])
        self.assertEqual(long["findings"], usual["findings"])
        self.assertEqual(long["coverage"], usual["coverage"])
        self.assertTrue(long["schemaObjects"], "no action schema was read")


def _org_scan(out: Path) -> dict[str, object]:
    """``scan --org`` of the template fixture as an org; the parts of the report compared."""
    with mock.patch.object(sf, "installed", return_value=(FakeSf.from_snapshot(TEMPLATE), False)):
        code, _, stderr = test_cli.run_cli("scan", "--org", ORG, "--out", str(out))
    if code != EXIT_OK:
        raise AssertionError(stderr)
    report = json.loads((out / "blast-radius-report.json").read_bytes())
    nodes = sorted(report["nodes"], key=lambda node: str(node["id"]))
    return {
        "graph": nodes,
        "schemaObjects": [n["id"] for n in nodes if n.get("attrs", {}).get("schemaObjects")],
        "findings": sorted(finding["id"] for finding in report["findings"]),
        "coverage": report["coverage"],
    }


if __name__ == "__main__":
    unittest.main()
