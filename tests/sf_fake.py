"""A fake ``sf`` for tests: answers the allow-listed commands from recorded JSON and files.

Two fake orgs, both SYNTHETIC:

- ``FakeSf()``: tables in tests/fixtures/sf/org.json, whose shapes were recorded from a
  real org (a permission set group with members and a muting set).
- ``FakeSf.from_sample()``: the committed sample snapshot, as an org. Its records are the
  tables and its ``metadata/`` folder answers retrieves, so an org scan of it can be
  checked against a scan of the snapshot.

The fake understands exactly the queries the extractor builds:
``SELECT <fields> FROM <Object> [WHERE <Field> IN ('<value>', ...)]``.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from lxml import etree

from blast_radius.common import long_path
from blast_radius.extract.sf import Completed

REPOSITORY = Path(__file__).resolve().parents[1]
FIXTURE = REPOSITORY / "tests" / "fixtures" / "sf" / "org.json"
SAMPLE = REPOSITORY / "samples" / "vulnerable-org" / "snapshot"
_SOQL = re.compile(
    r"^SELECT (?P<fields>[A-Za-z, ]+) FROM (?P<object>\w+)"
    r"(?: WHERE (?P<field>\w+) IN \((?P<values>[^)]*)\))?$"
)
_NS = {"m": "http://soap.sforce.com/2006/04/metadata"}
# Where each retrieved type's files live, relative to metadata/.
_FOLDERS = {
    "Bot": "bots/{name}/",
    "GenAiPlannerBundle": "genAiPlannerBundles/{name}/",
    "Flow": "flows/{name}.flow-meta.xml",
    "ApexClass": "classes/{name}.cls",
}

Json = dict[str, Any]


class FakeSf:
    """Records every call; answers from the fixture tables and metadata files."""

    def __init__(
        self, tables: dict[str, list[Json]] | None = None, metadata: dict[str, bytes] | None = None
    ) -> None:
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.org_display: Json = data["orgDisplay"]
        self.tables: dict[str, list[Json]] = tables if tables is not None else data["tables"]
        self.tables.setdefault(
            "ApexClass",
            [{"Name": "Support_Helper", "NamespacePrefix": None}],
        )
        for name in ("FlowDefinitionView", "FlowVersionView"):
            self.tables.setdefault(name, [])
        self.metadata: dict[str, bytes] = metadata if metadata is not None else {}
        """Relative path under metadata/ -> content: the org's retrievable source."""
        self.cli = "@salesforce/cli/2.159.7"
        self.max_rows: int | None = None
        """Return at most this many rows per query, as the CLI's record limit does."""
        self.failures: dict[str, Json] = {}
        """Object name -> the error payload a query on it returns."""
        self.raw_output: str | None = None
        """When set, every call prints this instead of JSON."""
        self.retrieve_messages: list[Json] = []
        self.calls: list[list[str]] = []
        self.cwds: list[Path | None] = []
        self.queries: list[str] = []
        self.retrieved: list[list[tuple[str, str]]] = []

    @classmethod
    def from_sample(cls) -> FakeSf:
        """The committed sample snapshot as an org."""
        return cls.from_snapshot(SAMPLE)

    @classmethod
    def from_snapshot(cls, root: Path) -> FakeSf:
        """A committed snapshot folder as an org: its records and its metadata files."""
        tables = {
            path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in sorted((root / "records").glob("*.json"))
        }
        for name in ("PermissionSetGroup", "PermissionSetGroupComponent", "MutingPermissionSet"):
            tables[name] = []
        tables["Organization"] = [{"NamespacePrefix": None}]
        metadata = {
            path.relative_to(root / "metadata").as_posix(): path.read_bytes()
            for path in sorted((root / "metadata").rglob("*"))
            if path.is_file()
        }
        tables["ApexClass"] = [
            {"Name": path.removeprefix("classes/").removesuffix(".cls"), "NamespacePrefix": None}
            for path in sorted(metadata)
            if path.startswith("classes/") and path.endswith(".cls")
        ]
        return cls(tables, metadata)

    def __call__(self, arguments: list[str], cwd: Path | None) -> Completed:
        self.calls.append(list(arguments))
        self.cwds.append(cwd)
        if self.raw_output is not None:
            return Completed(1, self.raw_output, "boom")
        if arguments[:1] == ["version"]:
            return Completed(0, json.dumps({"cliVersion": self.cli}), "")
        if arguments[:2] == ["org", "display"]:
            payload = self.org_display
        elif arguments[:2] == ["data", "query"]:
            soql = Path(arguments[arguments.index("--file") + 1]).read_text(encoding="utf-8")
            self.queries.append(soql)
            payload = self._answer(soql)
        elif arguments[:3] == ["project", "retrieve", "start"]:
            payload = self._retrieve(arguments)
        else:
            raise AssertionError(f"the fake sf can't run {arguments}")
        code = 0 if payload.get("status") == 0 else int(payload.get("exitCode", 1))
        return Completed(code, json.dumps(payload), "")

    def _answer(self, soql: str) -> Json:
        match = _SOQL.fullmatch(soql)
        if match is None:
            raise AssertionError(f"the fake sf can't read {soql!r}")
        name = match["object"]
        if name in self.failures:
            return self.failures[name]
        fields = [field.strip() for field in match["fields"].split(",")]
        rows = self.tables[name]
        if match["field"]:
            wanted = {value.strip().strip("'") for value in match["values"].split(",")}
            rows = [row for row in rows if row.get(match["field"]) in wanted]
        records = [
            {"attributes": {"type": name, "url": f"/services/data/v68.0/sobjects/{name}"}}
            | {field: copy.deepcopy(row.get(field)) for field in fields}
            for row in rows
        ]
        total = len(records)
        if self.max_rows is not None:
            records = records[: self.max_rows]
        return {
            "status": 0,
            "result": {"records": records, "totalSize": total, "done": True},
            "warnings": [],
        }

    def _retrieve(self, arguments: list[str]) -> Json:
        manifest = Path(arguments[arguments.index("--manifest") + 1])
        # As the real CLI (Node) does, write past Windows' 260-character limit.
        out = long_path(Path(arguments[arguments.index("--output-dir") + 1]))
        root = etree.fromstring(manifest.read_bytes())
        wanted = [
            (str(kind), str(member))
            for types in root.findall("m:types", _NS)
            for kind in [types.findtext("m:name", namespaces=_NS)]
            for member in [m.text for m in types.findall("m:members", _NS)]
        ]
        self.retrieved.append(wanted)
        files: list[Json] = []
        for kind, name in wanted:
            prefix = _FOLDERS[kind].format(name=name)
            found = sorted(
                path
                for path in self.metadata
                if path == prefix
                or (prefix.endswith("/") and path.startswith(prefix))
                or path == prefix + "-meta.xml"
            )
            if not found:
                files.append(
                    {
                        "fullName": name,
                        "type": kind,
                        "state": "Failed",
                        "filePath": None,
                        "problemType": "Error",
                        "error": f"Entity of type '{kind}' named '{name}' cannot be found",
                    }
                )
                continue
            for path in found:
                target = out / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(self.metadata[path])
                files.append(
                    {"fullName": name, "type": kind, "state": "Created", "filePath": str(target)}
                )
        failed = [f for f in files if f["state"] == "Failed"]
        messages = [{"fileName": "unpackaged/package.xml", "problem": f["error"]} for f in failed]
        return {
            "status": 0,
            "result": {
                "done": True,
                "status": "Succeeded",
                "success": True,
                "files": files,
                "messages": messages + self.retrieve_messages,
            },
            "warnings": [],
        }
