#!/usr/bin/env python3
"""Build ``samples/vulnerable-org/snapshot/`` from the committed sample, offline.

    python -I scripts/build_sample_snapshot.py [--check]

Until Milestone 2 can extract one from an org, the sample snapshot is put together
from local files:

- ``metadata/``: the logic and permission set files that a person deploys, copied
  byte for byte from ``force-app``, and the agent's ``bots`` and
  ``genAiPlannerBundles``, which publishing the agent produces. Those two aren't in
  ``force-app``: the snapshot keeps its own scrubbed copy (record IDs made up).
- ``records/``: the rows an extraction would query, derived from the sample's own
  metadata. Every record ID is made up, with a real key prefix and a valid
  checksum. The permissions come from the committed ``Support_Agent_Access``; the
  agent user's other sets (platform and profile) aren't modelled.

The manifest says ``"source": "local"``, and the report warns about it. ``--check``
fails if the committed snapshot differs from a fresh build.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "src"))
sys.path.insert(0, str(REPOSITORY / "scripts"))

from build_fixtures import synthetic_id

from blast_radius import __version__
from blast_radius.common import canonical_json
from blast_radius.extract.snapshot import content_hash, file_counts
from blast_radius.parse import xml

SAMPLE = REPOSITORY / "samples" / "vulnerable-org"
SOURCE = SAMPLE / "force-app" / "main" / "default"
TARGET = SAMPLE / "snapshot"
# Deployed by a person, from force-app.
FOLDERS = ("classes", "flows", "permissionsets")
# Produced by publishing the agent: kept only in the snapshot, scrubbed.
PUBLISHED = TARGET / "metadata"
PUBLISHED_FOLDERS = ("bots", "genAiPlannerBundles")
AGENT = "Sample_Service_Agent"
PERMISSION_SET = "Support_Agent_Access"
PERMISSIONS = {
    "allowRead": "PermissionsRead",
    "allowCreate": "PermissionsCreate",
    "allowEdit": "PermissionsEdit",
    "allowDelete": "PermissionsDelete",
    "viewAllRecords": "PermissionsViewAllRecords",
    "modifyAllRecords": "PermissionsModifyAllRecords",
}


def read_xml(path: Path, root_tag: str) -> xml.Element:
    return xml.parse(path.read_text(encoding="utf-8"), path.name, root_tag)


def records() -> dict[str, list[dict[str, object]]]:
    bot = read_xml(PUBLISHED / "bots" / AGENT / f"{AGENT}.bot-meta.xml", "Bot")
    versions = sorted(
        p.name.split(".")[0] for p in (PUBLISHED / "bots" / AGENT).glob("*.botVersion-meta.xml")
    )
    if versions != ["v2"]:
        raise SystemExit(f"expected only the v2 BotVersion, found {versions}")
    user, profile, agent_id = synthetic_id("005", 1), synthetic_id("00e", 1), synthetic_id("0Xx", 1)
    permission_set = read_xml(
        SOURCE / "permissionsets" / f"{PERMISSION_SET}.permissionset-meta.xml", "PermissionSet"
    )
    set_id = synthetic_id("0PS", 1)
    object_rows = []
    for grant in xml.children(permission_set, "objectPermissions"):
        row: dict[str, object] = {
            "ParentId": set_id,
            "SobjectType": xml.child_text(grant, "object"),
        }
        for tag, field in PERMISSIONS.items():
            row[field] = xml.child_text(grant, tag) == "true"
        object_rows.append(row)
    field_rows: list[dict[str, object]] = [
        {
            "Field": xml.child_text(grant, "field"),
            "ParentId": set_id,
            "PermissionsEdit": xml.child_text(grant, "editable") == "true",
            "PermissionsRead": xml.child_text(grant, "readable") == "true",
            "SobjectType": str(xml.child_text(grant, "field")).split(".")[0],
        }
        for grant in xml.children(permission_set, "fieldPermissions")
    ]
    flow_rows: list[dict[str, object]] = []
    for path in sorted((SOURCE / "flows").glob("*.flow-meta.xml")):
        name = path.name.removesuffix(".flow-meta.xml")
        flow = read_xml(path, "Flow")
        flow_rows.append(
            {
                "ActiveVersionId": f"{name}-1",
                "ApiName": name,
                "DurableId": name,
                "InstalledPackageName": None,
                "IsActive": xml.child_text(flow, "status") == "Active",
                "ManageableState": "unmanaged",
                "NamespacePrefix": None,
                "ProcessType": xml.child_text(flow, "processType"),
            }
        )
    return {
        "BotDefinition": [
            {
                "AgentType": xml.child_text(bot, "agentType"),
                "BotUserId": user,
                "DeveloperName": AGENT,
                "Id": agent_id,
                "MasterLabel": xml.child_text(bot, "label"),
                "Type": xml.child_text(bot, "type"),
            }
        ],
        "BotVersion": [
            {
                "BotDefinitionId": agent_id,
                "DeveloperName": "v2",
                "Id": synthetic_id("0X9", 2),
                "Status": "Active",
                "VersionNumber": 2,
            }
        ],
        "FieldPermissions": field_rows,
        "FlowDefinitionView": flow_rows,
        "ObjectPermissions": object_rows,
        "Organization": [{"NamespacePrefix": None}],
        "PermissionSet": [
            {
                "Id": set_id,
                "IsCustom": True,
                "IsOwnedByProfile": False,
                "Label": xml.child_text(permission_set, "label"),
                "Name": PERMISSION_SET,
                "NamespacePrefix": None,
                "PermissionSetGroupId": None,
                "PermissionsModifyAllData": False,
                "PermissionsViewAllData": False,
                "ProfileId": None,
            }
        ],
        "PermissionSetAssignment": [
            {"AssigneeId": user, "PermissionSetGroupId": None, "PermissionSetId": set_id}
        ],
        "User": [
            {
                "Id": user,
                "IsActive": True,
                "ProfileId": profile,
                "Username": "agent-user@example.invalid",
            }
        ],
    }


def build(target: Path) -> None:
    files: dict[str, bytes] = {}
    sources = [(SOURCE, f) for f in FOLDERS] + [(PUBLISHED, f) for f in PUBLISHED_FOLDERS]
    for base, folder in sources:
        for path in sorted((base / folder).rglob("*")):
            if path.is_file():
                files[f"metadata/{folder}/{path.relative_to(base / folder).as_posix()}"] = (
                    path.read_bytes()
                )
    for name, rows in records().items():
        files[f"records/{name}.json"] = (
            json.dumps(rows, indent=2, sort_keys=True).encode("utf-8") + b"\n"
        )
    manifest = {
        "apiVersion": json.loads((SAMPLE / "sfdx-project.json").read_text(encoding="utf-8"))[
            "sourceApiVersion"
        ],
        "contentHash": content_hash(files),
        "extractedAt": "not extracted: built from local files",
        "fileCounts": file_counts(files),
        "orgId": "local-sample",
        "snapshotFormat": 1,
        "source": "local",
        "toolVersion": __version__,
    }
    files["manifest.json"] = canonical_json(manifest)
    for name, data in files.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the sample snapshot from local files.")
    parser.add_argument(
        "--check", action="store_true", help="fail if the committed snapshot is stale"
    )
    arguments = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as folder:
        fresh = Path(folder) / "snapshot"
        build(fresh)
        if arguments.check:
            if not TARGET.is_dir() or tree(fresh) != tree(TARGET):
                print(
                    "the sample snapshot is stale: run scripts/build_sample_snapshot.py",
                    file=sys.stderr,
                )
                return 1
            print("the sample snapshot is up to date")
            return 0
        if TARGET.exists():
            shutil.rmtree(TARGET)
        shutil.copytree(fresh, TARGET)
    print(f"wrote {TARGET.relative_to(REPOSITORY).as_posix()} ({len(tree(TARGET))} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
