# Snapshots: what `blast-radius scan` reads

`blast-radius scan` reads a **snapshot**: an org's agent metadata and permission records in one folder. Build one from a metadata retrieve and the exported records, as below. `--org`, the next release, will build it for you with the Salesforce CLI (`sf`) ([ARCHITECTURE §2.1](ARCHITECTURE.md)).

A snapshot is one folder:

```text
snapshot/
  manifest.json          format, versions, file counts and a content hash
  metadata/              the metadata source, as `sf project retrieve start` writes it (source format)
    bots/  genAiPlannerBundles/  flows/  classes/  permissionsets/
  records/               exported permission and definition records, one JSON array per object
    BotDefinition.json  BotVersion.json  User.json  PermissionSet.json  ...
```

This page is the **single list of a snapshot's record files and their fields**; [ARCHITECTURE §2.1](ARCHITECTURE.md) links here, and `--org` will write exactly these.

The scan checks the manifest against [manifest.schema.json](../src/blast_radius/schema/manifest.schema.json), then recomputes the file counts and the content hash. If anything changed after the manifest was written, it fails without writing a report. Links, hard links and files over 5 MB are refused. Everything in a snapshot is treated as untrusted input.

## Build one

### The sample's

The committed sample, [samples/vulnerable-org/snapshot/](../samples/vulnerable-org/snapshot/), is built offline from the sample's own files:

```bash
uv run python -I scripts/build_sample_snapshot.py           # rebuild it
uv run python -I scripts/build_sample_snapshot.py --check   # check it is up to date
```

Its manifest says `"source": "local"` (assembled from files), and lists the sample's SYNTHETIC components.

### Your org's

Assemble the folder from your org's metadata and records, using the sample as the template. Keep it out of git: it holds your org's metadata (see [CONTRIBUTING.md](../CONTRIBUTING.md)).

1. **Metadata.** Retrieve, read-only, the agents' metadata in source format: `Bot` (with its versions), `GenAiPlannerBundle`, and the `Flow`, `ApexClass` and `PermissionSet` components the agents use. Copy the type folders (`bots/`, `genAiPlannerBundles/`, `flows/`, `classes/`, `permissionsets/`) into `metadata/`.
2. **Records.** Export, read-only, the rows below. Each file is a JSON array of the query's records with these fields (Salesforce's `attributes` key removed). Never export business records such as Account, Contact or Case.

   | File | Fields | Needed |
   |---|---|---|
   | `BotDefinition.json` | `Id`, `DeveloperName`, `MasterLabel`, `AgentType`, `BotUserId`, `Type` | yes |
   | `BotVersion.json` | `Id`, `BotDefinitionId`, `DeveloperName`, `Status`, `VersionNumber` | yes |
   | `User.json` | `Id`, `Username`, `ProfileId`, `IsActive` (the agent users) | yes |
   | `PermissionSetAssignment.json` | `AssigneeId`, `PermissionSetId`, `PermissionSetGroupId` | yes |
   | `PermissionSet.json` | `Id`, `Name`, `Label`, `NamespacePrefix`, `IsCustom`, `IsOwnedByProfile`, `ProfileId`, `PermissionSetGroupId`, `PermissionsViewAllData`, `PermissionsModifyAllData` | yes |
   | `ObjectPermissions.json` | `ParentId`, `SobjectType`, `PermissionsRead`, `PermissionsCreate`, `PermissionsEdit`, `PermissionsDelete`, `PermissionsViewAllRecords`, `PermissionsModifyAllRecords` | yes |
   | `Organization.json` | `NamespacePrefix` (one row) | yes |
   | `FieldPermissions.json` | `ParentId`, `SobjectType`, `Field`, `PermissionsRead`, `PermissionsEdit` | optional |
   | `FlowDefinitionView.json` | `DurableId`, `ApiName`, `NamespacePrefix`, `ManageableState`, `ActiveVersionId`, `IsActive`, `ProcessType`, `InstalledPackageName` | when an action targets a Flow whose source you didn't retrieve |
   | `FlowVersionView.json` | `DurableId`, `FlowDefinitionViewId`, `RunInMode`, `ApiVersion` | optional, for managed Flows |

   **Planned for extraction, not read by 0.1.0:** `PermissionSetGroupComponent`, `MutingPermissionSet`, `SetupEntityAccess` and `Profile`, for permission set group expansion, muting, Apex and Flow access, and profile names ([ARCHITECTURE §2.5, §4](ARCHITECTURE.md)).

   The scan fails, naming the file, if a needed row is missing: an agent user with no `User` row or no assignments, an assigned permission set with no `PermissionSet` row, or a Flow target it can't classify.
3. **Manifest.** Write it with the tool's own hash functions, from a clone of this repository:

   ```python
   # write_manifest.py: uv run python write_manifest.py <snapshot folder>
   import json
   import sys
   from pathlib import Path

   from blast_radius import __version__
   from blast_radius.extract.snapshot import content_hash, file_counts, read_content

   root = Path(sys.argv[1])
   files = read_content(root)
   manifest = {
       "snapshotFormat": 1,
       "toolVersion": __version__,
       "orgId": "my-org",  # any label; it appears in the report
       "apiVersion": "68.0",
       "extractedAt": "assembled from a retrieve",
       "source": "local",
       "fileCounts": file_counts(files),
       "contentHash": content_hash(files),
   }
   (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
   ```

   Rewrite the manifest after every change to `metadata/` or `records/`.
4. **Scan it:** `uv run blast-radius scan --snapshot <folder> --out <folder>`.

`--org` will write exactly this layout, with `"source": "org"`; an assembled snapshot and an extracted one are read the same way. A scan of an assembled one reminds you, in the report's warnings, to check that its records cover every agent user and permission set.
