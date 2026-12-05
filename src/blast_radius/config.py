"""The optional project config, ``blast-radius.config.json`` (ARCHITECTURE §8).

It is a public input, so it is validated against its JSON Schema when it is loaded.
Only ``sensitiveFields`` and ``untrustedInputs`` are applied so far (rules R4 and
R5). A config that asks for something not applied yet fails the scan instead of
being silently ignored: suppressions, and ``redact: true``.
"""

from __future__ import annotations

import json
from pathlib import Path

from blast_radius.common import Json, ScanError, validate


def load_config(path: Path | None) -> Json | None:
    """The validated config, or None when no path is given."""
    if path is None:
        return None
    if not path.is_file():
        raise ScanError(f"config file not found: {path.name}")
    try:
        config: Json = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ScanError(f"{path.name}: invalid JSON") from error
    validate(config, "config.schema.json")
    if config.get("suppressions"):
        raise ScanError(f"{path.name}: suppressions aren't applied yet, so remove them")
    if config.get("redact"):
        raise ScanError(f"{path.name}: redact isn't applied yet, so the report would not be masked")
    return config


def sensitive_fields(config: Json) -> list[str]:
    """``Object.Field`` names the config marks sensitive, sorted."""
    fields = config.get("sensitiveFields", {})
    return sorted(set(fields.get("add", [])) - set(fields.get("remove", [])))


def untrusted_inputs(config: Json) -> list[Json]:
    """The config's untrusted inputs, sorted by source and object."""
    found = config.get("untrustedInputs", [])
    return sorted(found, key=lambda i: (i["source"], i["object"], i.get("field", "")))
