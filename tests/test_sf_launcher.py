"""How the runner starts the Salesforce CLI, and temporary folders with awkward names.

On Windows ``sf`` is a ``.cmd`` script, whose arguments ``cmd.exe`` would read. The runner
starts the CLI's own ``node.exe`` directly when the install layout is known, so a
temporary folder named like ``C:\\Users\\José O'Brien & (Co)\\…`` works; otherwise the
strict check stays, and its error names the temporary folder as the cause.
No test here runs the real ``sf``: layouts are built as files in a temporary folder.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from blast_radius.extract import sf
from blast_radius.extract.sf import (
    Completed,
    Launcher,
    ReadOnlyViolation,
    Sf,
    find_launcher,
    launcher_transport,
    node_entry,
)

ORG = "br-test"
AWKWARD = "bré O'Brien & (Co)"
REDIRECT = '@echo off\nset SF_REDIRECTED=1\n"%~dp0..\\2.0.1-abc\\bin\\sf.cmd" %*\n'


def _touch(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _never(arguments: list[str], cwd: Path | None) -> Completed:
    raise AssertionError(f"the guard let `sf {' '.join(arguments)}` through")


class LayoutTests(unittest.TestCase):
    """node_entry finds the node.exe and entry script that sf.cmd would run."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.local = self.root / "Local"

    def _installer(self) -> Path:
        _touch(self.root / "sf" / "client" / "bin" / "node.exe")
        _touch(self.root / "sf" / "client" / "bin" / "run.js")
        return _touch(self.root / "sf" / "bin" / "sf.cmd")

    def _update(self) -> tuple[Path, Path]:
        _touch(self.local / "sf" / "client" / "bin" / "sf.cmd", REDIRECT)
        version = self.local / "sf" / "client" / "2.0.1-abc" / "bin"
        return _touch(version / "node.exe"), _touch(version / "run.js")

    def test_the_windows_installer_runs_its_bundled_node(self) -> None:
        cmd = self._installer()
        bundled = self.root / "sf" / "client" / "bin"
        self.assertEqual(node_entry(cmd, self.local), (bundled / "node.exe", bundled / "run.js"))
        self.assertEqual(node_entry(cmd, None), (bundled / "node.exe", bundled / "run.js"))

    def test_an_update_under_local_app_data_wins_as_sf_cmd_does(self) -> None:
        cmd = self._installer()
        updated = self._update()
        self.assertEqual(node_entry(cmd, self.local), updated)

    def test_the_updates_own_redirect(self) -> None:
        updated = self._update()
        redirect = self.local / "sf" / "client" / "bin" / "sf.cmd"
        self.assertEqual(node_entry(redirect, self.local), updated)

    def test_a_redirect_to_a_missing_version_falls_back_to_the_bundled_node(self) -> None:
        cmd = self._installer()
        _touch(self.local / "sf" / "client" / "bin" / "sf.cmd", REDIRECT)
        bundled = self.root / "sf" / "client" / "bin"
        self.assertEqual(node_entry(cmd, self.local), (bundled / "node.exe", bundled / "run.js"))

    def test_npm_global_prefers_the_node_beside_it(self) -> None:
        prefix = self.root / "npm"
        run = _touch(prefix / "node_modules" / "@salesforce" / "cli" / "bin" / "run.js")
        cmd = _touch(prefix / "sf.cmd")
        with mock.patch("blast_radius.extract.sf.shutil.which", return_value="C:/n/node.exe"):
            self.assertEqual(node_entry(cmd, None), (Path("C:/n/node.exe"), run))
            node = _touch(prefix / "node.exe")
            self.assertEqual(node_entry(cmd, None), (node, run))

    def test_npm_global_without_a_node_exe_is_unknown(self) -> None:
        prefix = self.root / "npm"
        _touch(prefix / "node_modules" / "@salesforce" / "cli" / "bin" / "run.js")
        cmd = _touch(prefix / "sf.cmd")
        with mock.patch("blast_radius.extract.sf.shutil.which", return_value=None):
            self.assertIsNone(node_entry(cmd, None))

    def test_an_unknown_layout(self) -> None:
        self.assertIsNone(node_entry(_touch(self.root / "elsewhere" / "sf.cmd"), self.local))


class LauncherTests(unittest.TestCase):
    def test_windows_with_a_known_layout_starts_node_directly(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            _touch(Path(root, "client", "bin", "node.exe"))
            _touch(Path(root, "client", "bin", "run.js"))
            cmd = str(_touch(Path(root, "bin", "sf.cmd")))
            with mock.patch("blast_radius.extract.sf.shutil.which", return_value=cmd):
                found = find_launcher(windows=True, environ={})
        bin_ = Path(root, "client", "bin")
        self.assertEqual(
            found,
            Launcher((str(bin_ / "node.exe"), "--no-deprecation", str(bin_ / "run.js")), True),
        )

    def test_windows_with_an_unknown_layout_keeps_cmd_and_the_strict_check(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            cmd = str(_touch(Path(root, "sf.cmd")))
            with mock.patch("blast_radius.extract.sf.shutil.which", return_value=cmd):
                self.assertEqual(find_launcher(windows=True, environ={}), Launcher((cmd,), False))

    def test_an_exe_shim_and_other_systems_need_no_cmd(self) -> None:
        for found, windows in (("C:/Volta/bin/sf.exe", True), ("/usr/local/bin/sf", False)):
            with (
                self.subTest(found=found),
                mock.patch("blast_radius.extract.sf.shutil.which", return_value=found),
            ):
                self.assertEqual(
                    find_launcher(windows=windows, environ={}), Launcher((found,), True)
                )


@contextmanager
def _awkward_temp() -> Iterator[Path]:
    """A temporary folder whose name has é, ', & and (, used as the system's one."""
    with tempfile.TemporaryDirectory() as base:
        folder = Path(base) / AWKWARD
        folder.mkdir()
        with mock.patch.object(tempfile, "tempdir", str(folder)):
            yield folder


class AwkwardTemporaryFolderTests(unittest.TestCase):
    def test_a_direct_launch_takes_the_path_as_it_is(self) -> None:
        calls: list[list[str]] = []

        def transport(arguments: list[str], cwd: Path | None) -> Completed:
            calls.append(arguments)
            return Completed(0, '{"status": 0, "result": {}}', "")

        with _awkward_temp() as temp:
            soql = str(temp / "q.soql")
            Sf(ORG, transport, direct=True).run(("data", "query"), cwd=temp, file=soql)
        self.assertEqual(calls, [["data", "query", "--target-org", ORG, "--file", soql, "--json"]])

    def test_through_cmd_the_error_names_the_temporary_folder(self) -> None:
        with _awkward_temp() as temp:
            with self.assertRaises(ReadOnlyViolation) as raised:
                Sf(ORG, _never).run(("data", "query"), file=str(temp / "q.soql"))
            message = str(raised.exception)
            self.assertIn(f"the temporary folder {temp} has characters", message)
            self.assertIn("`set TMPDIR=C:\\temp`", message)

    def test_a_direct_launch_still_refuses_other_unsafe_values(self) -> None:
        with _awkward_temp() as temp:
            inside = str(temp / "q.soql")
            for flags, org in (
                ([("--target-org", "a&b")], "a&b"),
                ([("--target-org", ORG), ("--file", inside + '"')], ORG),
                ([("--target-org", ORG), ("--file", inside + "\nx")], ORG),
                ([("--target-org", ORG), ("--file", "C:/elsewhere/é&(.soql")], ORG),
            ):
                with self.subTest(flags=flags), self.assertRaises(ReadOnlyViolation):
                    sf.check_read_only(("data", "query"), flags, org, direct=True)

    def test_a_real_child_process_gets_the_path_unchanged(self) -> None:
        """No cmd.exe: the argument list reaches the program as given, in that folder."""
        with _awkward_temp() as temp:
            echo = _touch(
                temp / "echo.py",
                "import json, os, sys\n"
                "print(json.dumps({'status': 0, 'result': "
                "{'argv': sys.argv[1:], 'cwd': os.getcwd()}}))\n",
            )
            launcher = Launcher((sys.executable, "-I", str(echo)), True)
            runner = Sf(ORG, launcher_transport(launcher), direct=True)
            soql = str(temp / "q.soql")
            result = runner.run(("data", "query"), cwd=temp, file=soql)
        self.assertEqual(
            result["argv"], ["data", "query", "--target-org", ORG, "--file", soql, "--json"]
        )
        self.assertEqual(Path(result["cwd"]).resolve(), temp.resolve())
        self.assertIn(AWKWARD, json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
