"""Shared basics: errors, canonical JSON, hashing, schema validation and temporary folders."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path
from typing import Any

import jsonschema

from blast_radius import __version__

Json = dict[str, Any]

# A Flow's User Context-Enforces User Permissions applies from this API version
# (SOURCES C5, C18). Parsing and the graph both need it.
USER_MODE_FROM_API = 68.0

# Kinds of permission set that Salesforce provides and the org can't edit
# (parse/identity.py, ARCHITECTURE §2.5, D-043). Parsing, rules and the report all need it.
PLATFORM_KINDS = frozenset({"standard", "platform", "platformGroup"})


class ScanError(Exception):
    """A stage failed, so the whole scan fails (ARCHITECTURE §2.7)."""


def canonical_json(value: object) -> bytes:
    """Sorted keys, two-space indent, LF line endings, trailing newline, UTF-8."""
    text = json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
    return (text + "\n").encode("utf-8")


def sha256_hex(data: bytes) -> str:
    """SHA-256 of ``data`` as lowercase hex."""
    return hashlib.sha256(data).hexdigest()


def write_stage_file(path: Path, content: Json) -> None:
    """Write one internal stage file, stamped with the tool version that wrote it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json({**content, "toolVersion": __version__}))


def read_stage_file(path: Path) -> Json:
    """Read a stage file; fail if another tool version wrote it."""
    loaded: Json = json.loads(path.read_text(encoding="utf-8"))
    if loaded.get("toolVersion") != __version__:
        raise ScanError(f"{path.name}: written by another tool version")
    return loaded


def validate(document: object, schema_name: str) -> None:
    """Validate at a public boundary (D-017)."""
    schema_file = resources.files("blast_radius") / "schema" / schema_name
    schema: Json = json.loads(schema_file.read_text(encoding="utf-8"))
    errors = sorted(
        jsonschema.Draft202012Validator(schema).iter_errors(document),
        key=lambda e: [str(part) for part in e.absolute_path],
    )
    if errors:
        first = errors[0]
        where = "/".join(str(part) for part in first.absolute_path) or "(root)"
        raise ScanError(f"doesn't match {schema_name} at {where}: {first.message[:300]}")


# Windows' extended-length prefix: a path written \\?\C:\... isn't held to MAX_PATH (260
# characters), whether or not long paths are enabled on the machine.
_LONG_PREFIX = "\\\\?\\"


def long_path(path: Path) -> Path:
    r"""On Windows, ``path`` in extended-length form (``\\?\C:\...``); elsewhere, unchanged.

    Without it, Python on Windows can't open, list or remove a path past 260 characters
    unless long paths are enabled, and ``rglob`` skips such files without an error.
    """
    if os.name != "nt":
        return path
    text = str(path.absolute())
    if text.startswith(_LONG_PREFIX):
        return path
    if text.startswith("\\\\"):  # a UNC path, \\server\share\...
        return Path(_LONG_PREFIX + "UNC\\" + text[2:])
    return Path(_LONG_PREFIX + text)


@contextmanager
def temporary_folder() -> Iterator[Path]:
    """A new folder in the system's temporary folder, removed afterwards.

    Its name is 8 random characters, so the paths inside it stay well under Windows'
    260-character limit from a typical temporary folder (a retrieved planner bundle's
    deepest files are about 125 characters below the folder).
    """
    folder = Path(tempfile.mkdtemp(prefix=""))
    try:
        yield folder
    finally:
        remove_folder(folder)


def remove_folder(folder: Path, *, windows: bool = os.name == "nt") -> None:
    """Remove a temporary folder and everything in it, past 260 characters too.

    It may hold data from the org, so a folder that can't be removed fails the scan.
    """
    try:
        shutil.rmtree(folder)
        return
    except FileNotFoundError:
        return
    except OSError as error:
        if not windows:
            raise ScanError(_NOT_REMOVED.format(folder=folder, error=error)) from error
    try:
        shutil.rmtree(long_path(folder))
    except OSError as error:
        raise ScanError(_NOT_REMOVED.format(folder=folder, error=error)) from error


_NOT_REMOVED = (
    "couldn't remove the temporary folder {folder}, which may hold data from the org: "
    "remove it by hand ({error})"
)
