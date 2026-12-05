"""Shared basics: errors, canonical JSON, hashing and schema validation."""

from __future__ import annotations

import hashlib
import json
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
