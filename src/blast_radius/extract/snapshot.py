"""Load a snapshot folder: ``manifest.json``, ``metadata/`` and ``records/``.

A snapshot is untrusted input. Files are listed once, from the folder itself, and
every later lookup is a dictionary lookup, so a name taken from metadata can never
become a file system path.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from blast_radius.common import Json, ScanError, canonical_json, sha256_hex, validate

MANIFEST = "manifest.json"
_CONTENT_FOLDERS = ("metadata", "records")
_MAX_FILE_BYTES = 5_000_000


@dataclass(frozen=True)
class Snapshot:
    """A loaded snapshot: its manifest and every file's bytes, by relative path."""

    manifest: Json
    files: Mapping[str, bytes]
    """Relative POSIX path -> content, for ``metadata/`` and ``records/``."""

    def text(self, path: str) -> str:
        """A snapshot file as UTF-8 text; fails if it isn't there."""
        data = self.files.get(path)
        if data is None:
            raise ScanError(f"the snapshot has no file {path}")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ScanError(f"{path}: not UTF-8 text") from error

    def records(self, name: str) -> list[Json]:
        """The rows of ``records/<name>.json``; fails if the file is missing or malformed."""
        path = f"records/{name}.json"
        try:
            rows = json.loads(self.text(path))
        except ValueError as error:
            raise ScanError(f"{path}: invalid JSON") from error
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ScanError(f"{path}: expected a list of records")
        return rows

    def find(self, folder: str, suffix: str) -> list[str]:
        """Paths under ``metadata/<folder>/`` ending in ``suffix``, sorted."""
        prefix = f"metadata/{folder}/"
        return sorted(p for p in self.files if p.startswith(prefix) and p.endswith(suffix))


def read_content(root: Path) -> dict[str, bytes]:
    """Every file under ``metadata/`` and ``records/``."""
    files: dict[str, bytes] = {}
    for folder in _CONTENT_FOLDERS:
        base = root / folder
        if not base.is_dir():
            raise ScanError(f"not a snapshot: {root} has no {folder}/ folder")
        _refuse_link(base, root, folder)
        inside = base.resolve()
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(root).as_posix()
            # Catches links of every kind, including Windows junctions.
            if path.is_symlink() or path.resolve() != inside / path.relative_to(base):
                raise ScanError(f"{relative}: links aren't allowed in a snapshot")
            if not path.is_file():
                continue
            if path.stat().st_nlink > 1:
                raise ScanError(f"{relative}: hard links aren't allowed in a snapshot")
            if path.stat().st_size > _MAX_FILE_BYTES:
                raise ScanError(f"{relative}: larger than {_MAX_FILE_BYTES} bytes")
            files[relative] = path.read_bytes()
    return files


def _refuse_link(path: Path, root: Path, relative: str) -> None:
    """Fail if ``path`` is a link or junction, or resolves outside ``root/relative``."""
    if path.is_symlink() or path.resolve() != root.resolve() / relative:
        raise ScanError(f"{relative}: links aren't allowed in a snapshot")


def content_hash(files: Mapping[str, bytes]) -> str:
    """Independent of line endings and of the manifest, so of ``extractedAt`` too."""
    digests = {path: sha256_hex(data.replace(b"\r\n", b"\n")) for path, data in files.items()}
    return "sha256:" + sha256_hex(canonical_json(digests))


def file_counts(files: Mapping[str, bytes]) -> Json:
    """How many files each top-level folder holds, for the manifest."""
    return {folder: sum(p.startswith(folder + "/") for p in files) for folder in _CONTENT_FOLDERS}


def load(root: Path) -> Snapshot:
    """Load and verify a snapshot folder: manifest schema, content hash and file counts."""
    manifest_path = root / MANIFEST
    if not manifest_path.is_file():
        raise ScanError(f"not a snapshot: {root} has no {MANIFEST}")
    _refuse_link(manifest_path, root, MANIFEST)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ScanError(f"{MANIFEST}: invalid JSON") from error
    validate(manifest, "manifest.schema.json")
    files = read_content(root)
    if manifest["fileCounts"] != file_counts(files):
        raise ScanError("the snapshot's file counts don't match its manifest")
    if manifest["contentHash"] != content_hash(files):
        raise ScanError("the snapshot's content hash doesn't match its manifest")
    return Snapshot(manifest, files)
