# Security

## Reporting a vulnerability

Please report vulnerabilities **privately**, through this repository's **Security** tab → **Report a vulnerability** (GitHub private vulnerability reporting). Don't open a public issue. Include the version or commit, what an attacker controls (for example, metadata in a scanned org), and what they gain.

Reports are acknowledged as soon as possible. Fixes are released when ready, and reporters are credited unless they ask otherwise.

**Salesforce platform issues are out of scope.** If you believe you have found a vulnerability in Salesforce itself rather than in this tool, report it to Salesforce through its own disclosure process, not here.

Only the latest commit on `main` is supported until the first release.

## What the tool is trusted with

`blast-radius` reads a snapshot of an org's metadata and permission records, which it can build from the org with the Salesforce CLI (`extract --org`, `scan --org`), and writes a JSON and an HTML report on the user's machine. Its own security rules:

- **Read-only against orgs.** Extraction runs `sf` under the user's existing login, and only through one runner (`src/blast_radius/extract/sf.py`) whose allow-list holds four read-only commands: `org display`, `data query` (from a file), `project retrieve start` (a package.xml into a temporary project) and `version`. Any other command or flag raises before a process starts. It never deploys, publishes, assigns, deletes, changes records, runs Apex or queries business records, and it targets only the org the user names; there is no default org.
- **No network during a scan** from a snapshot, no telemetry and no server. The CLI's own telemetry and update check are turned off for the tool's calls.
- **Org data stays local.** A snapshot or an org scan's reports hold the org's metadata, permissions and findings. The output folder must be new or empty, the command warns that the folder holds org data, and temporary folders are removed when the command ends.
- **No real org data in git**: only the synthetic sample org and scrubbed fixtures are committed.

## Org safety policy

The tool, its tests and its scripts are read-only against orgs, connect only to the org alias the user names, and read only metadata and permission objects, never business records. Contributors follow the same policy (CONTRIBUTING.md).

### Commands that are never run

No code, test or script in this repository runs any of these. When an org change is needed, the command is printed for a person to run:

- `sf project deploy`, `sf project delete`, `sf deploy`, and their `sfdx force:source:*` / `force:mdapi:deploy` equivalents
- `sf data create`, `update`, `upsert`, `delete`, `import`, `resume`, `bulk` (and `sfdx force:data`)
- `sf apex run` (anonymous Apex) and `sfdx force:apex:execute`
- `sf org create`, `sf org delete`, `sf org refresh`
- `sf user create`, `sf user assign`, `sf user password`, `sf org assign` (and `sfdx force:user`)
- `sf package install`, `uninstall`, `push-upgrade`, `sf package1 version create`
- `sf agent activate`, `deactivate`, `create`, `publish`, `preview`, `test run`, `test create`
- `sf community create`, `sf community publish`
- `sf api request`, which can issue arbitrary writes; read-only queries use `sf data query`

### Responsible disclosure of platform issues

If work on this project suggests a vulnerability in the Salesforce platform itself, rather than a misconfiguration, it is reported to Salesforce privately and never written into the repository, issues or docs.

## Threat model

Everything read from an org is **untrusted input**: labels, descriptions, agent and topic instructions, code comments and file contents may be written by an attacker who can change metadata in that org, and the report may be opened by an administrator.

| Threat | Mitigation | Test or check |
|---|---|---|
| Script injection in the HTML report | Every metadata string is HTML-escaped; inspector content is cloned from `<template>` elements, never built from strings; invisible and bidirectional control characters are replaced | `test_hostile_metadata_text_is_escaped_everywhere` |
| Breaking out of the embedded JSON | `<`, `>` and `&` are escaped inside the `<script type="application/json">` block | `test_embedded_json_cannot_close_its_script` |
| Report loading or sending anything | Content-Security-Policy `default-src 'none'`, the page's single script and style allowed by SHA-256 hash, `connect-src 'none'`, no external resources | `test_policy_allows_only_this_pages_script_and_style`, `test_page_loads_nothing_from_outside` |
| XML external entities and entity expansion | A DOCTYPE is refused, both in the text and in the parsed tree; the bytes are always decoded as UTF-8, whatever the XML declaration says; the parser resolves no entities, loads no DTD and fetches nothing | `test_xml_with_a_doctype_is_refused` |
| Path traversal through links in a snapshot | Symbolic links, junctions and hard links are refused, for the manifest, the `metadata/` and `records/` folders and every file below them; nothing else is read | `test_link_inside_a_snapshot_is_refused` |
| Oversized input | Each snapshot file is limited to 5 MB | `test_oversized_file_is_refused` |
| Denial of service through crafted metadata | Label fitting and table sort values take linear time whatever their length; long Apex values in causes and endpoints are truncated; the paths drawing is skipped, with an explanation, past 2,500 boxes and waypoints; graph orderings are iterative, so call depth can't exhaust the stack; the scrub's regular expressions are linear | `test_scan.py`, pre-push review probes (see CHANGELOG) |
| Tampered or partial snapshot | The manifest's content hash and file counts must match, and the manifest is schema-validated | `test_changed_snapshot_without_new_manifest_fails` |
| Network access during a scan | No network modules in the scanning packages; no socket opened in any test | import-linter contract, `tests/conftest.py`, `test_scan_needs_no_network` |
| Running programs | Only the extraction stage (and the planned AI resolver) may import `subprocess`; arguments are lists, never a shell | import-linter contract |
| A write command against the org | Every `sf` call goes through one runner with a read-only allow-list of commands and flags; anything else raises `ReadOnlyViolation` before a process starts; every call names the user's org | `test_write_and_unknown_commands_are_refused`, `test_flags_outside_the_allow_list_are_refused`, `test_retrieve_takes_only_a_manifest_and_an_output_folder` |
| Command injection through `sf` arguments (on Windows `sf` is a `.cmd` script run by `cmd.exe`) | In a known install layout the CLI's own `node.exe` is started directly, without `cmd.exe`; otherwise every argument must match a character set with no quotes or shell metacharacters. No argument may start with `-`, and only a path (inside the temporary folder) may hold other characters, and only without `cmd.exe`; SOQL is passed in a file; IDs and names from the org are checked against strict patterns before they go into a query | `test_shell_metacharacters_and_flag_like_values_are_refused`, `test_a_direct_launch_still_refuses_other_unsafe_values`, `test_a_real_child_process_gets_the_path_unchanged`, `test_an_id_from_the_org_that_isnt_an_id` |
| Writing outside the temporary folder, or links in retrieved files | Every file, output folder and working folder passed to `sf` must be in the system's temporary folder; retrieved links are refused; the snapshot is written only into a new or empty folder | `test_paths_and_working_folders_must_be_in_the_temporary_folder`, `test_extract_into_a_folder_with_files` |
| A partial or cut-short extraction that looks complete | Every query must return all its rows; every retrieved component's state is checked; an owned component that isn't returned, or calls still unfollowed after the round cap, fail the extraction; the manifest is written last | `test_one_parent_with_too_many_rows_fails_loudly`, `test_an_owned_component_the_retrieve_doesnt_return`, `test_the_round_cap_fails_instead_of_leaving_calls_unfollowed` |
| Secrets from the CLI | `org display` never runs with `--verbose` (it would print the auth URL); only its org ID, API version and connection status are read, and its output is never logged | allow-list: `org display` takes only `--target-org` |
| A partial report that looks complete | Any stage error fails the scan; reports are written to temporary files and moved into place only on success; exit code 1 | `test_failed_scan_exits_1_logs_to_stderr_and_writes_nothing` |
| Org identifiers committed to git | Base64-aware scrub of fixtures (D-024); gitleaks with Salesforce org-ID and agent-username rules; identifier check | pre-commit and CI: `gitleaks`, `scripts/check_identifiers.py` |
| Vulnerable or tampered dependencies | Every dependency locked with hashes in `uv.lock`; the Apex grammar pinned to one commit by hash; GitHub Actions pinned by commit SHA; Dependabot | CI: `uv sync --locked`, `pip-audit`, CodeQL |

**Planned, with their milestone** (ARCHITECTURE §11):

- A systematic review of every regular expression applied to metadata (the ones found in the pre-push review are fixed).
- Prompt-injection handling for the opt-in AI resolver: its answers are never trusted until deterministic checks confirm them (Milestone 9, D-012).

`pip-audit` can't check the Apex grammar, which is installed from a pinned source archive rather than from PyPI; its hash is verified on every install.
