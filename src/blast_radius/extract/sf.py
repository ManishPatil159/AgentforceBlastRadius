"""The only way the tool runs the Salesforce CLI: read-only commands, checked before they run.

Every ``sf`` call goes through :meth:`Sf.run` or :meth:`Sf.cli_version`, which refuse any
command or flag that isn't on the allow-list below (D-040). The allow-list holds
read-only commands only; nothing here can deploy, publish, assign, delete or write to an
org. A refused command raises :class:`ReadOnlyViolation` before any process starts.

On Windows ``sf`` is a ``.cmd`` script, whose arguments would pass through ``cmd.exe``. The
runner therefore looks for the CLI's own Node entry point in the known install layouts
(:func:`find_launcher`) and starts ``node.exe`` directly, without ``cmd.exe``. Every
argument is checked against a small character set with no shell metacharacters, except
that a path may hold any character a folder name can (``é``, ``'``, ``&``, ``(``) when
no ``cmd.exe`` is involved. SOQL is passed in a file, and every file or folder a command
reads or writes must be inside the system's temporary folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from blast_radius.common import Json, ScanError

# Each allowed command, with the only flags it may take. Every flag takes one value.
# `--json` is always added by the runner. Flags are verified against the installed
# CLI's help (SOURCES C27).
ALLOWED_COMMANDS: dict[tuple[str, ...], frozenset[str]] = {
    # Org ID, API version and connection status. Never with --verbose (it adds the
    # auth URL, a secret), so --verbose isn't allowed.
    ("org", "display"): frozenset({"--target-org"}),
    # SOQL from a file. Not --query: the text would go through cmd.exe.
    ("data", "query"): frozenset({"--target-org", "--file"}),
    # Source-format retrieve of the components a package.xml names, into a temporary
    # project's output folder.
    ("project", "retrieve", "start"): frozenset({"--target-org", "--manifest", "--output-dir"}),
    # The CLI's own version, for the manifest. Local: it never contacts an org.
    ("version",): frozenset(),
}
# Commands that don't take --target-org.
_LOCAL_COMMANDS = frozenset({("version",)})
# Flags whose value is a path; each must be inside the temporary folder.
_PATH_FLAGS = frozenset({"--file", "--manifest", "--output-dir"})

# Values may hold only these characters: no quotes, no `& | < > ^ % ! ( ) ;`, no newline.
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.@:/\\+~ -]+$")
# A path, when no cmd.exe is involved: any character a folder name may hold, but no control
# characters and no double quote (which Windows doesn't allow in names either).
_DIRECT_PATH = re.compile(r'^[^\x00-\x1f"]+$')
# An org alias or username.
ORG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@+-]*$")
_TIMEOUT_SECONDS = 1800
# sf otherwise starts detached background processes (a telemetry upload and a new-version
# check) that inherit its working folder, which keeps the temporary folder locked on
# Windows; it also sends usage data about the run (SOURCES C27).
_QUIET = {"SF_DISABLE_TELEMETRY": "true", "SF_SKIP_NEW_VERSION_CHECK": "true"}
# sf's error names for an org that has no stored authorization (SOURCES C27, observed).
_NOT_AUTHENTICATED = frozenset({"NamedOrgNotFoundError"})


class ReadOnlyViolation(ScanError):
    """A command that isn't on the read-only allow-list was about to run."""


@dataclass(frozen=True)
class Completed:
    """What a finished ``sf`` process returned."""

    returncode: int
    stdout: str
    stderr: str


Transport = Callable[[list[str], Path | None], Completed]
"""Runs ``sf`` with the given arguments (``sf`` itself not included) in a working folder."""


@dataclass(frozen=True)
class Launcher:
    """How to start the CLI: the program and anything before the command's own arguments."""

    program: tuple[str, ...]
    direct: bool
    """True when no ``cmd.exe`` reads the arguments (Node started directly, an ``.exe``, or
    not Windows)."""


def find_launcher(
    *, windows: bool = os.name == "nt", environ: Mapping[str, str] = os.environ
) -> Launcher:
    """The installed CLI, started without ``cmd.exe`` where its layout is known."""
    found = shutil.which("sf")
    if found is None:
        raise ScanError(
            "the Salesforce CLI (sf) isn't installed or isn't on PATH: install it from "
            "https://developer.salesforce.com/tools/salesforcecli, then run `sf --version`"
        )
    # A POSIX script runs through exec with its arguments as given; an .exe shim (Volta's)
    # is started by CreateProcess. Neither involves cmd.exe.
    if not windows or found.lower().endswith(".exe"):
        return Launcher((found,), True)
    local = environ.get("LOCALAPPDATA")
    entry = node_entry(Path(found), Path(local) if local else None)
    if entry is None:
        return Launcher((found,), False)
    node, run = entry
    return Launcher((str(node), "--no-deprecation", str(run)), True)


def node_entry(sf_cmd: Path, local_app_data: Path | None) -> tuple[Path, Path] | None:
    """The ``node.exe`` and entry script that ``sf.cmd`` would run, in a known layout.

    - The Windows installer: ``<install>\\bin\\sf.cmd`` runs its bundled
      ``<install>\\client\\bin\\node.exe`` with ``run.js``, unless the CLI has updated
      itself under ``%LOCALAPPDATA%\\sf\\client``, whose ``bin\\sf.cmd`` names the version
      folder to run. ``sf.cmd`` itself prefers that update, and so does this.
    - npm, installed globally: ``<prefix>\\sf.cmd`` next to
      ``node_modules\\@salesforce\\cli\\bin\\run.js``, with ``node.exe`` from the same folder,
      or else from PATH.

    None when the layout isn't one of these; the caller then keeps the strict check.
    """
    here = sf_cmd.parent
    bundled = _entry_in(here.parent / "client" / "bin")
    if bundled is not None:  # the installer's bin\sf.cmd
        return _updated_client(local_app_data) or bundled
    if local_app_data is not None and _same(here, local_app_data / "sf" / "client" / "bin"):
        return _updated_client(local_app_data)  # the update's own redirect
    beside_cmd = _entry_in(here)  # a client's bin\sf.cmd, next to its node.exe
    if beside_cmd is not None:
        return beside_cmd
    run = _run_file(here / "node_modules" / "@salesforce" / "cli" / "bin")
    if run is None:
        return None
    beside = here / "node.exe"
    on_path = shutil.which("node")
    if beside.is_file():
        return beside, run
    if on_path is not None and on_path.lower().endswith(".exe"):
        return Path(on_path), run
    return None


# %LOCALAPPDATA%\sf\client\bin\sf.cmd hands over to "%~dp0..\<version>\bin\sf.cmd".
_UPDATED_VERSION = re.compile(r"%~dp0\.\.\\([A-Za-z0-9][A-Za-z0-9._-]*)\\bin\\sf\.cmd")


def _updated_client(local_app_data: Path | None) -> tuple[Path, Path] | None:
    if local_app_data is None:
        return None
    client = local_app_data / "sf" / "client"
    redirect = client / "bin" / "sf.cmd"
    if not redirect.is_file() or redirect.stat().st_size > 4096:
        return None
    found = _UPDATED_VERSION.search(redirect.read_text(encoding="utf-8", errors="replace"))
    return _entry_in(client / found.group(1) / "bin") if found else None


def _entry_in(folder: Path) -> tuple[Path, Path] | None:
    node = folder / "node.exe"
    run = _run_file(folder)
    return (node, run) if node.is_file() and run is not None else None


def _run_file(folder: Path) -> Path | None:
    for name in ("run.js", "run"):
        if (folder / name).is_file():
            return folder / name
    return None


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(a.resolve()) == os.path.normcase(b.resolve())


def launcher_transport(launcher: Launcher) -> Transport:
    """Run the CLI as a child process: an argument list, never a shell."""

    def transport(arguments: list[str], cwd: Path | None) -> Completed:
        return _run([*launcher.program, *arguments], arguments, cwd)

    return transport


def installed() -> tuple[Transport, bool]:
    """The installed CLI's transport, and whether it is started without cmd.exe."""
    launcher = find_launcher()
    return launcher_transport(launcher), launcher.direct


def _run(command: list[str], arguments: list[str], cwd: Path | None) -> Completed:
    try:
        process = subprocess.run(  # noqa: S603 - allow-listed arguments, checked in Sf
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            cwd=cwd,
            env={**os.environ, **_QUIET},
            timeout=_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ScanError(
            f"`sf {' '.join(arguments)}` didn't finish in {_TIMEOUT_SECONDS} seconds"
        ) from error
    return Completed(process.returncode, process.stdout, process.stderr)


def _inside_temp(value: str) -> bool:
    temp = Path(tempfile.gettempdir()).resolve()
    return Path(value).resolve().is_relative_to(temp)


def _check_value(shown: str, name: str, value: str, direct: bool) -> None:
    path = name in _PATH_FLAGS
    if value.startswith("-"):
        raise ReadOnlyViolation(f"`sf {shown}`: the value of {name} has unsafe characters")
    if path and not _inside_temp(value):
        raise ReadOnlyViolation(f"`sf {shown}`: {name} must be inside the temporary folder")
    if _SAFE_VALUE.fullmatch(value) or (path and direct and _DIRECT_PATH.fullmatch(value)):
        return
    temp = tempfile.gettempdir()
    if path and not _SAFE_VALUE.fullmatch(temp):
        # The value is in the temporary folder; its name is what can't pass through cmd.exe.
        raise ReadOnlyViolation(
            f"the temporary folder {temp} has characters (such as é, ', & or () that can't be "
            "passed safely to the Salesforce CLI through cmd.exe, and the CLI's own Node entry "
            "point wasn't found in a known install layout. Point the temporary folder at a "
            "plain path, for example `set TMPDIR=C:\\temp` (create the folder first), and run "
            "again."
        )
    raise ReadOnlyViolation(f"`sf {shown}`: the value of {name} has unsafe characters")


def check_read_only(
    command: Sequence[str],
    flags: Sequence[tuple[str, str]],
    org: str,
    cwd: Path | None = None,
    *,
    direct: bool = False,
) -> None:
    """Fail unless ``sf <command> <flags>`` is on the allow-list and targets ``org``.

    ``direct``: no ``cmd.exe`` reads the arguments, so a path may hold any character a
    folder name can. Every other value is held to the strict character set either way.
    """
    allowed = ALLOWED_COMMANDS.get(tuple(command))
    shown = " ".join(command)
    if allowed is None:
        raise ReadOnlyViolation(f"`sf {shown}` isn't on the read-only allow-list")
    names = [name for name, _ in flags]
    for name, value in flags:
        if name not in allowed:
            raise ReadOnlyViolation(f"`sf {shown}`: the flag {name} isn't allowed")
        _check_value(shown, name, value, direct)
    if cwd is not None and not _inside_temp(str(cwd)):
        raise ReadOnlyViolation(f"`sf {shown}` must run inside the temporary folder")
    if len(set(names)) != len(names):
        raise ReadOnlyViolation(f"`sf {shown}`: a flag is repeated")
    if tuple(command) in _LOCAL_COMMANDS:
        return
    if dict(flags).get("--target-org") != org:
        raise ReadOnlyViolation(f"`sf {shown}` must target the org given, {org}")


class Sf:
    """Read-only ``sf`` commands against one org, named by the human (never a default org)."""

    def __init__(
        self, org: str, transport: Transport | None = None, *, direct: bool = False
    ) -> None:
        """``transport`` replaces the installed CLI (tests); ``direct`` says it uses no cmd.exe."""
        if not ORG.fullmatch(org):
            raise ScanError(f"--org {org!r}: expected an org alias or username")
        self.org = org
        self._transport = transport
        self._direct = direct

    def _launch(self) -> tuple[Transport, bool]:
        """The transport, found on first use: the installed CLI unless one was given."""
        if self._transport is None:
            self._transport, self._direct = installed()
        return self._transport, self._direct

    def run(self, command: Sequence[str], cwd: Path | None = None, **flags: str) -> Json:
        """Run one allowed command against the org and return its JSON ``result``.

        Flag names are given in Python form (``file="…"`` for ``--file``).
        """
        pairs = [("--target-org", self.org)] + [
            ("--" + name.replace("_", "-"), value) for name, value in sorted(flags.items())
        ]
        payload, shown, returncode = self._call(command, pairs, cwd)
        if payload.get("status") != 0 or returncode != 0:
            raise self._failure(shown, payload, returncode)
        result = payload.get("result")
        if not isinstance(result, dict):
            raise ScanError(f"`{shown}` returned no result")
        return result

    def cli_version(self) -> str:
        """The installed CLI's version, such as ``@salesforce/cli/2.159.7``."""
        payload, shown, returncode = self._call(("version",), [], None)
        version = payload.get("cliVersion")
        if returncode != 0 or not isinstance(version, str) or not _SAFE_VALUE.fullmatch(version):
            raise ScanError(f"`{shown}` gave no CLI version")
        return version

    def _call(
        self, command: Sequence[str], pairs: list[tuple[str, str]], cwd: Path | None
    ) -> tuple[Json, str, int]:
        transport, direct = self._launch()
        check_read_only(command, pairs, self.org, cwd, direct=direct)
        arguments = [*command, *(part for pair in pairs for part in pair), "--json"]
        shown = "sf " + " ".join(arguments)
        completed = transport(arguments, cwd)
        try:
            payload = json.loads(completed.stdout)
        except ValueError as error:
            detail = (completed.stderr or completed.stdout).strip()[:500]
            raise ScanError(
                f"`{shown}` didn't return JSON (exit {completed.returncode}): {detail}"
            ) from error
        if not isinstance(payload, dict):
            raise ScanError(f"`{shown}` returned unexpected JSON")
        return payload, shown, completed.returncode

    def _failure(self, shown: str, payload: Json, returncode: int) -> ScanError:
        name = str(payload.get("name") or "")
        message = " ".join(str(payload.get("message") or "").split())[:500]
        if name in _NOT_AUTHENTICATED:
            return ScanError(
                f"the org {self.org} isn't authenticated with the Salesforce CLI: "
                f"run `sf org login web --alias {self.org}`, then try again"
            )
        return ScanError(f"`{shown}` failed (exit {returncode}): {name}: {message}")
