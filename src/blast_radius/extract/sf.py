"""The only way the tool runs the Salesforce CLI: read-only commands, checked before they run.

Every ``sf`` call goes through :meth:`Sf.run` or :meth:`Sf.cli_version`, which refuse any
command or flag that isn't on the allow-list below (D-040). The allow-list holds
read-only commands only; nothing here can deploy, publish, assign, delete or write to an
org. A refused command raises :class:`ReadOnlyViolation` before any process starts.

On Windows ``sf`` is a ``.cmd`` script, so its arguments pass through ``cmd.exe``. Every
argument is therefore checked against a small character set with no shell
metacharacters, SOQL is passed in a file, and every file or folder a command reads or
writes must be inside the system's temporary folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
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


def default_transport(arguments: list[str], cwd: Path | None) -> Completed:
    """Run the installed ``sf`` as a child process: an argument list, never a shell."""
    executable = shutil.which("sf")
    if executable is None:
        raise ScanError(
            "the Salesforce CLI (sf) isn't installed or isn't on PATH: install it from "
            "https://developer.salesforce.com/tools/salesforcecli, then run `sf --version`"
        )
    try:
        process = subprocess.run(  # noqa: S603 - allow-listed arguments, checked in Sf
            [executable, *arguments],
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


def check_read_only(
    command: Sequence[str], flags: Sequence[tuple[str, str]], org: str, cwd: Path | None = None
) -> None:
    """Fail unless ``sf <command> <flags>`` is on the allow-list and targets ``org``."""
    allowed = ALLOWED_COMMANDS.get(tuple(command))
    shown = " ".join(command)
    if allowed is None:
        raise ReadOnlyViolation(f"`sf {shown}` isn't on the read-only allow-list")
    names = [name for name, _ in flags]
    for name, value in flags:
        if name not in allowed:
            raise ReadOnlyViolation(f"`sf {shown}`: the flag {name} isn't allowed")
        if value.startswith("-") or not _SAFE_VALUE.fullmatch(value):
            raise ReadOnlyViolation(f"`sf {shown}`: the value of {name} has unsafe characters")
        if name in _PATH_FLAGS and not _inside_temp(value):
            raise ReadOnlyViolation(f"`sf {shown}`: {name} must be inside the temporary folder")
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

    def __init__(self, org: str, transport: Transport | None = None) -> None:
        if not ORG.fullmatch(org):
            raise ScanError(f"--org {org!r}: expected an org alias or username")
        self.org = org
        self._transport = transport or default_transport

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
        check_read_only(command, pairs, self.org, cwd)
        arguments = [*command, *(part for pair in pairs for part in pair), "--json"]
        shown = "sf " + " ".join(arguments)
        completed = self._transport(arguments, cwd)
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
