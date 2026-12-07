# Snapshots: what `blast-radius scan` reads

`blast-radius scan` reads a **snapshot**: an org's agent metadata and permission records in one folder. `blast-radius extract --org` builds one from your org with the Salesforce CLI (`sf`), read-only, and `scan --org` builds one and scans it ([ARCHITECTURE §2.1](ARCHITECTURE.md)). You can also assemble one from a metadata retrieve and exported records, as below.

A snapshot is one folder:

```text
snapshot/
  manifest.json          format, versions, file counts and a content hash
  metadata/              the metadata source, as `sf project retrieve start` writes it (source format)
    bots/  genAiPlannerBundles/  flows/  classes/
  records/               exported permission and definition records, one JSON array per object
    BotDefinition.json  BotVersion.json  User.json  PermissionSet.json  ...
```

This page is the **single list of a snapshot's record files and their fields**; [ARCHITECTURE §2.1](ARCHITECTURE.md) links here, and the extractor writes exactly these.

The scan checks the manifest against [manifest.schema.json](../src/blast_radius/schema/manifest.schema.json), then recomputes the file counts and the content hash. If anything changed after the manifest was written, it fails without writing a report. Links, hard links and files over 5 MB are refused. Everything in a snapshot is treated as untrusted input.

## Build one

### The sample's

The committed sample, [samples/vulnerable-org/snapshot/](../samples/vulnerable-org/snapshot/), is built offline from the sample's own files:

```bash
uv run python -I scripts/build_sample_snapshot.py           # rebuild it
uv run python -I scripts/build_sample_snapshot.py --check   # check it is up to date
```

Its manifest says `"source": "local"` (assembled from files), and lists the sample's SYNTHETIC components.

### Your org's, with the extractor

Log in once with the Salesforce CLI, then extract, or extract and scan:

```bash
sf org login web --alias my-org
uv run blast-radius extract --org my-org --out out/my-org-snapshot
uv run blast-radius scan --org my-org --out out/my-org                      # snapshot in a temporary folder
uv run blast-radius scan --org my-org --agent My_Agent --keep-snapshot --out out/my-org   # keeps out/my-org/snapshot
```

Only read-only `sf` commands run ([SECURITY.md](../SECURITY.md)). The user you log in as needs View Setup and Configuration to read the permission objects. The snapshot and the reports hold your org's data: keep them out of git (in this repository, `out/` is ignored). An extracted snapshot's manifest says `"source": "org"` and records the CLI version in `sfCliVersion`.

What it contains: the chosen agents' `Bot`, active version and planner bundle; every Flow and Apex class they reach that the org owns, followed call by call; and the records below. A Flow or class in a managed package, or one the org doesn't have, isn't retrieved: the extractor lists it, and the scan treats it as the worst case. `PermissionSet` metadata isn't retrieved, since the scan reads permissions from records.

### Your org's, assembled by hand

Assemble the folder from your org's metadata and records, using the sample as the template. Keep it out of git: it holds your org's metadata (see [CONTRIBUTING.md](../CONTRIBUTING.md)).

1. **Metadata.** Retrieve, read-only, the agents' metadata in source format: `Bot` (with its versions), `GenAiPlannerBundle`, and the `Flow` and `ApexClass` components the agents reach. Copy the type folders (`bots/`, `genAiPlannerBundles/`, `flows/`, `classes/`) into `metadata/`. Other folders, such as the sample's `permissionsets/`, are kept but not read.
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
   | `FlowDefinitionView.json` | `DurableId`, `ApiName`, `NamespacePrefix`, `ManageableState`, `ActiveVersionId`, `IsActive`, `ProcessType`, `InstalledPackageName` | when an action targets a Flow whose source you didn't retrieve (the extractor writes the rows of managed Flow targets) |
   | `FlowVersionView.json` | `DurableId`, `FlowDefinitionViewId`, `RunInMode`, `ApiVersion` | optional, for managed Flows (the extractor writes their active versions) |
   | `PermissionSetGroup.json` | `Id`, `DeveloperName`, `MasterLabel`, `NamespacePrefix`, `Status` (the assigned groups) | extracted; not read by 0.2.0 |
   | `PermissionSetGroupComponent.json` | `PermissionSetGroupId`, `PermissionSetId` (the assigned groups' members) | optional: tells which groups are made only of Salesforce-provided sets (D-043); without it, a group counts as editable |
   | `MutingPermissionSet.json` | `Id`, `DeveloperName`, `MasterLabel` (the muting sets in the assigned groups) | extracted; not read by 0.2.0 |

   `blast-radius extract` also writes, in `PermissionSet.json`, `ObjectPermissions.json` and `FieldPermissions.json`, the rows of each assigned group's member and muting sets and of the agent user's profile-owned set, for group expansion and muting ([ARCHITECTURE §2.5, §4](ARCHITECTURE.md)). **Planned for extraction:** `SetupEntityAccess` and `Profile`, for Apex and Flow access and profile names.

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

The extractor writes exactly this layout, with `"source": "org"`; an assembled snapshot and an extracted one are read the same way. A scan of an assembled one reminds you, in the report's warnings, to check that its records cover every agent user and permission set.
