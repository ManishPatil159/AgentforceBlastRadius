"""Retrieve named metadata components, read-only, in source format (D-042).

``sf project retrieve start`` must run inside an SFDX project, so each retrieve gets a
new, empty project in a temporary folder, with a package.xml naming the components.
Nothing is written anywhere else. The retrieve reports success even when components
failed (SOURCES C19), so every component's state is checked.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from blast_radius.common import ScanError, long_path, temporary_folder
from blast_radius.extract.sf import Sf

# Metadata types the extractor retrieves (SOURCES C29).
TYPES = ("Bot", "GenAiPlannerBundle", "Flow", "ApexClass")
# Components per retrieve; far below the Metadata API's per-retrieve limits (C10).
CHUNK = 200
_MEMBER = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_MAX_FILE_BYTES = 5_000_000


@dataclass(frozen=True)
class Failure:
    """A component the org didn't return, and the reason it gave."""

    type: str
    name: str
    problem: str


@dataclass
class Retrieved:
    """Retrieved files by snapshot path (``metadata/...``), and the components that failed."""

    files: dict[str, bytes] = field(default_factory=dict)
    failures: list[Failure] = field(default_factory=list)


def retrieve(sf: Sf, api_version: str, members: Mapping[str, Iterable[str]]) -> Retrieved:
    """Retrieve the named components of each type, in chunks of ``CHUNK``."""
    wanted = [(kind, name) for kind in TYPES for name in sorted(set(members.get(kind, ())))]
    unknown = sorted(set(members) - set(TYPES))
    if unknown:
        raise ScanError(f"can't retrieve metadata of type {', '.join(unknown)}")
    result = Retrieved()
    for start in range(0, len(wanted), CHUNK):
        part = _retrieve_chunk(sf, api_version, wanted[start : start + CHUNK])
        result.files.update(part.files)
        result.failures += part.failures
    return result


def package_xml(api_version: str, components: list[tuple[str, str]]) -> str:
    """A package.xml that names exactly these components."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<Package xmlns="http://soap.sforce.com/2006/04/metadata">',
    ]
    for kind in TYPES:
        names = sorted(name for k, name in components if k == kind)
        if names:
            lines.append("  <types>")
            lines += [f"    <members>{escape(name)}</members>" for name in names]
            lines += [f"    <name>{kind}</name>", "  </types>"]
    lines += [f"  <version>{escape(api_version)}</version>", "</Package>", ""]
    return "\n".join(lines)


def _retrieve_chunk(sf: Sf, api_version: str, components: list[tuple[str, str]]) -> Retrieved:
    for kind, name in components:
        if not _MEMBER.fullmatch(name):
            raise ScanError(f"can't retrieve {kind} {name!r}: not a valid API name")
    # A short project folder and output folder name ("o"): a planner bundle's deepest
    # files are about 125 characters below the output folder.
    with temporary_folder() as project:
        (project / "force-app").mkdir()
        project_file = {
            "packageDirectories": [{"path": "force-app", "default": True}],
            "sourceApiVersion": api_version,
        }
        (project / "sfdx-project.json").write_text(json.dumps(project_file), encoding="utf-8")
        manifest = project / "package.xml"
        manifest.write_text(package_xml(api_version, components), encoding="utf-8")
        out = project / "o"
        result = sf.run(
            ("project", "retrieve", "start"),
            cwd=project,
            manifest=str(manifest),
            output_dir=str(out),
        )
        failures = _failures(result)
        files = _read_files(out) if out.is_dir() else {}
    return Retrieved(files, failures)


def _failures(result: Mapping[str, object]) -> list[Failure]:
    """Every component the retrieve reported as failed; fails on any problem it can't place."""
    entries = result.get("files")
    if not isinstance(entries, list):
        raise ScanError("the retrieve returned no list of files")
    failures = sorted(
        {
            Failure(str(e.get("type")), str(e.get("fullName")), str(e.get("error") or ""))
            for e in entries
            if isinstance(e, dict) and e.get("state") == "Failed"
        },
        key=lambda f: (f.type, f.name),
    )
    messages = result.get("messages")
    listed = messages if isinstance(messages, list) else [messages] if messages else []
    if listed and not failures:
        raise ScanError(f"the retrieve reported problems: {json.dumps(listed)[:500]}")
    if result.get("success") is False and not failures:
        raise ScanError("the retrieve failed without naming a component")
    return failures


def _read_files(retrieved: Path) -> dict[str, bytes]:
    """Every retrieved file, as ``metadata/<type folder>/...``; links are refused.

    Read in extended-length form on Windows: past 260 characters ``rglob`` would skip a
    file without an error.
    """
    out = long_path(retrieved)
    files: dict[str, bytes] = {}
    inside = out.resolve()
    for path in sorted(out.rglob("*")):
        relative = path.relative_to(out).as_posix()
        if path.is_symlink() or path.resolve() != inside / path.relative_to(out):
            raise ScanError(f"the retrieve wrote a link: {relative}")
        if not path.is_file():
            continue
        if path.stat().st_size > _MAX_FILE_BYTES:
            raise ScanError(f"retrieved file {relative} is larger than {_MAX_FILE_BYTES} bytes")
        files[f"metadata/{relative}"] = path.read_bytes()
    return files
