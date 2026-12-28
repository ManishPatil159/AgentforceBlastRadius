# Architecture

Status: **accepted (2026-11-29)**, after Revision 3. Revisions 4–25 are later corrections and decisions, each listed below. **0.2.1 (released 2026-12-07) builds what the table below marks Built; everything marked Planned, here and where it appears below, is design** (see CHANGELOG.md). Items marked **[verify]** depend on Salesforce behavior that has not yet been checked against an official source (see `docs/SOURCES.md`); they must be verified before the milestone that implements them.

## Built in 0.2.1 / Planned

| Feature | Status | Where |
|---|---|---|
| `blast-radius scan --snapshot`: scan an org's snapshot (format and how to build one: [SNAPSHOT.md](SNAPSHOT.md)) | Built | §2, §2.1 |
| Service Agents from the planner bundle, active version only | Built | §2.2, §4.1 |
| Flow and Apex analysis: run modes, sharing, API-version defaults, confidence labels, coverage | Built | §2.2, §5, §6 |
| Actions and Flow action calls of types that aren't analyzed: worst case, listed by type | Built | §6.2, D-038 |
| Rules R1–R8 and the least-privilege diff per agent user | Built | §2.5 |
| Identity: grants from each assigned permission set's `ObjectPermissions` (§4) | Built | §2.5, §4 |
| JSON report (`schemaVersion` 0.4.0; 0.1.0 wrote 0.2.0) and the one-page HTML org map | Built | §2.6, §7 |
| Config: `sensitiveFields` and `untrustedInputs` (read by R4 and R5) | Built | §8 |
| Extraction from an org with the `sf` CLI, read-only: `extract --org`, `scan --org` | Built | §2.1 |
| Agent Script fallback (an agent with only an authoring bundle) | Planned | §2.2 |
| Unpublished-changes check (authoring bundle against planner bundle) | Planned | §2.2 |
| Permission set groups expanded, muting applied, profile names, Apex/Flow access (`SetupEntityAccess`) | Planned | §2.5, §4 |
| Suppressions and `failOn` (a config with suppressions fails the scan; `failOn` only warns) | Planned | §2.5, §8 |
| `--redact` (and `redact` in the config, which fails the scan) | Planned | §2.6, §4, §7 |
| Markdown report with Mermaid paths | Planned | §2.6 |
| `--max-paths` (0.2.1 keeps K = 3) | Planned | §2.4 |
| `input:` nodes and `feeds` edges from `untrustedInputs`; prompt-template facts | Planned | §2.2, §8 |
| `blast-radius demo` | Planned | §10 |
| `reach`, `why` and `diff` commands | Planned | D-013 |
| AI resolver | Planned: Milestone 9 | §2.3 |
| Employee Agents | Planned | §4 |

## Revision history

- **Revision 25 (2026-12-26):** agent topics are called **subagents** in the report and docs, after Salesforce's rename (SOURCES C33). The metadata names, and so the node type `topic`, its IDs and the edge type `hasTopic`, are unchanged (§3.1).
- **Revision 24 (2026-12-07, after 0.2.0):** §2.5 describes the rules as built (`RuleInput`; R3 and R8 per agent user, the others per agent); §10 lists `pipeline.py`, `common.py`, `config.py` and `report_text.py`, and `schema/` holds only the JSON Schemas; §2.1: on Windows the `sf` runner starts the CLI's own `node.exe` directly in a known install layout, so a temporary folder whose name has `é`, `'`, `&` or `(` works (D-040).
- **Revision 23 (2026-12-06):** one vocabulary for the page and the CLI (steps: unresolved sites; targets: what they call); managed Flows labelled by namespace, with the Salesforce-template inference only in the drawer; a target whose source can't be read may also send data; more than three managed Flows (or standard action targets) of one agent collapse into one box that expands, with the state in the URL hash; operation icons and legend entries trace and filter; the drawer stays in the viewport; action schemas' record types shown in drawers, display only (D-045).
- **Revision 22 (2026-12-06):** a real org's template agent on one page (D-044). A target the tool can't follow (managed or missing Flow, missing class, action target not analyzed) is one `unresolvedTarget` node, `target:<type>:<name>` (§3.1), whatever actions use it; R7 is one finding per target, R1 fires on a managed Flow only when its recorded run mode is system, and R2, the headline and the key figures use declared and inferred reach only, with steps not analyzed on their own line. The map has one logic box per target and one shared "Any object · Not analyzed" box. Report schema `0.4.0`.
- **Revision 21 (2026-12-05, Milestone 2):** permission sets are editable or Salesforce-provided (§2.5, D-043). R3 findings and removal advice cover only grants an editable set gives; a grant a Salesforce-provided set also gives names that set; each Salesforce-provided set gets one low-severity summary; the diff's grant source can be `platform`, and the figure reads "<n> of <m> editable grants never used · <k> more from Salesforce". Profiles are always shown in full; a standard profile's advice is a custom profile instead. Report schema `0.3.0`. Replaces D-025's severity and fix text.
- **Revision 20 (2026-12-05, Milestone 2):** extraction is built (§2.1). `blast-radius extract --org` writes a snapshot and `scan --org` extracts, then scans. Every `sf` call goes through one runner with a read-only allow-list (`org display`, `data query`, `project retrieve start`, `version`), arguments checked for shell characters and files kept in the temporary folder (D-040). Records are queried in chunks, and a result the CLI cut short is never kept (D-041). Metadata is retrieved round by round, from the agents to every Flow and Apex class they reach; only components the org owns are retrieved, and the others are the worst case, as before (D-042). The manifest records the CLI version (`sfCliVersion`).
- **Revision 19 (2026-12-05, after 0.1.0):** a Built/Planned table at the top, and every unbuilt feature marked Planned where it appears; §2.1 links to `docs/SNAPSHOT.md`, the single list of record files and fields, and names the objects planned for extraction; §2.5 and §4 state what 0.1.0 does for identity; the §7 example is the 0.2.0 shape.
- **Revision 18 (2026-12-05):** actions the tool doesn't analyze (D-038). Agent action and Flow action call types get readable labels; a step of a type that isn't analyzed may also send data out of the org, to one shared unknown destination, without a reach `send` entry, so R7 reports it and R6 doesn't; `coverage.notAnalyzed` lists them by type (§6.2); the map shows such an action as its own box; an unresolved invocation or call that may run in user mode marks the least-privilege diff incomplete (§2.5), and every text follows it; R1 doesn't fire for a step that isn't analyzed (R7 does). The sample's SYNTHETIC `Order_Help_Agent` gains an External Service action. Map rows are laid out per group, trying several agent-row weights (D-039).
- **Revision 17 (2026-12-04, round 3):**
  - **Rules R3–R8 and the least-privilege diff are implemented** (§2.5, RULES.md). The diff is computed per agent user and stored in the report as `agentUsers`, with every way each grant is used (user mode, may be user mode, bypassed). R3 findings are keyed per agent user, like R8, and every finding lists its `agents`. R4 and R5 need the config; without it they are reported as "needs config" in `scope.rules`, which lists every rule with its status (D-033).
  - **A finding that depends on an unverified assumption is at most `inferred`.**
  - **Every data and `sendsTo` edge records why it runs in its mode:** `modeReason` (a fixed code, the source token and its line) replaces `modeRule` (§3.3). Output schema `0.2.0`.
  - **Outbound reach is counted:** a `send` reach entry per endpoint, basis `escalation` (no permission governs a callout).
  - **Config (§8):** read only from `--config`. Suppressions and `redact: true` fail the scan, since they aren't applied yet; `failOn` adds a warning (D-034).
  - **The report is one page with an org map** (§2.6, D-032): every agent, the logic it runs, the data it touches and the agent user's permission, laid out in Python and stored in the report as `map`.
  - **The sample snapshot gains two SYNTHETIC agents,** `Lab_Agent` on the same agent user and `Order_Help_Agent` on its own, from `samples/vulnerable-org/synthetic/`. The manifest lists them in `synthetic` (D-035). This replaces the shared-user fixture as the sample's R8 case; the fixture stays as a unit test.
- **Revision 16 (2026-12-01, closing Milestone 1):** View All moves to `Agent_Audit__c` (the agent user's license refuses it on Account and Case); R8 gets a SYNTHETIC fixture; the Flow Builder label check is skipped; the subprocess contract is approved (§11).
- **Revision 15 (2026-12-01, answers on Revision 14):**
  - **Approved:** the Apex entry class is the first Apex class on the path, even when a Flow calls it; `WITH SECURITY_ENFORCED` at API 67.0 or later warns and is then treated as having no stated mode; an access level that isn't a literal is system mode for reach and `user` for the diff. `modeRule` gains `unknown` for it (§3.3, §5.1; draft schema, unreleased).
  - That explicit system mode uses the class's sharing setting is supported by the access-mode page (SOURCES C22). Whether a calling Flow's system context changes the default at API 67.0 or later is part of C25; no flow-caller condition is added.
  - **Unpublished changes are detected by comparing structure,** not the planner bundle's definition file (§2.2, D-023; Planned).
  - **Security and architecture checks** are added to the plan (§11, D-027). Nothing of them is built yet.
  - Docs and the README never claim "compliant" or "certified" (CONTRIBUTING.md).
- **Revision 14 (2026-12-01, after the sample was published):**
  - **At API 67.0 and later, database operations run in user mode by default** (SOURCES C22, verified). An operation's mode comes from its own class's API version. §5.1, §2.5, §3.3, §5.3, D-007, D-009, D-014 and the Milestone 4 parser plan change. The statement that Apex never enforces object and field permissions by default now applies only to API 66.0 and earlier.
  - **Open (SOURCES C25):** that the version rule is per class. Until it is verified, reach is cautious in mixed-version chains and the diff takes `user`.
  - `modeRule` gains the value `apiDefault` (§3.3; draft schema, unreleased).
  - **The committed sample leaves out the action schema files,** by a fixed exclusion rule in the sample scrub (§11, D-024, D-026).
  - The per-running-user diff wording of Revision 13 is **approved**.
  - `Lab_Agent` has a plan (§11).
  - Observed: the published v2 planner bundle has no `agentScript/` definition file, which the "unpublished changes" warning (Planned) relies on (§2.2).
- **Revision 13 (2026-12-01, fixes and Milestone 1 plan items):**
  - **No path in the repo exceeds 160 characters,** and a test enforces it (§9, D-026). The fixtures moved to `fx/real/` and `tests/fixtures/synth/`, without the `metadata/` level (§11).
  - Fixture records hold only fields Salesforce returns. Made-up record IDs have the real key prefix, a zero-padded body and a valid checksum (§11, SOURCES C23).
  - **The least-privilege diff is computed per running user,** across every agent that runs as that user (§2.5, D-014).
  - The sample's authoring bundle is named after the agent, and it is published from a gitignored copy (§11, SOURCES C24).
  - **Open conflict, nothing changed yet:** database operations may default to user mode at API 67.0 and later (§5.1, SOURCES C22).
- **Revision 12 (2026-11-29, decisions during Milestone 1):**
  - **Nothing is edited in the builder.** The Agent Script edit rewords the template text in `Bot` and `BotVersion`. The scrub replaces only the platform-generated `AgentScriptInternal_*` descriptions, with a neutral placeholder (§11, D-024). This replaces the builder step of Revisions 10–11.
  - Channel context variables are kept and reworded. Conversation variables are deleted only if nothing remaining uses them. Labels, the agent name and identifiers stay.
  - The scrub logs every replacement, and the log is recorded in `docs/SAMPLE_ORG.md`.
  - The scrub logic lives in the package, so `--redact` (Planned) can import it; `scripts/scrub_sample.py` is its command line (§10, D-024).
- **Revision 11 (2026-11-29, Revision 10 approved, with follow-ups):**
  - **Standard Salesforce permission sets:** normal severity, with "unassign or replace" fix text, never "remove permission X" (§2.5, D-025; implemented in Milestone 6).
  - A scan that fails over Flow source lists the Flow API names (§6.1).
  - `runInMode = UserMode` is verified (SOURCES C18).
  - Template text in `Bot` and `BotVersion` is changed in the builder. The scrub replaces only fields the UI can't change (§11, D-024).
- **Revision 10 (2026-11-29, answers on Revision 9):**
  - **Platform grants:** only a namespace that differs from the org's own makes a grant "platform (managed)". Profile grants are never platform, and their fixes are labelled "via profile" (§2.1, §2.5, §7).
  - **Flow targets without source:** the three cases are kept exact. An unmanaged Flow that exists but isn't retrieved fails the scan (§6.1).
  - **Managed Flow run mode:** a known `FlowVersionView.RunInMode` sets the context of the `unbounded` step. An empty one is `unknown`, not `DefaultMode` (§5.1, SOURCES C21).
  - **Salesforce's template text is not republished,** in fixtures or in the committed sample. A synthetic `target missing` fixture is added (§11).
  - The node ID additions from Revision 9 are approved (§3.1).
- **Revision 9 (2026-11-29, from the Milestone 1 recon of a Developer Edition org):**
  - The demo agent is `Sample_Service_Agent`.
  - The planner bundle is the primary agent source, with an Agent Script fallback and an "unpublished changes" warning (both Planned). Topic and action node IDs use the agent's developer name and local names (§2.2, §3.1, §4.1, D-023).
  - A Flow target without source is classified from data as `target missing` or `managed: source not readable` (§2.1, §6.1).
  - Managed ("platform default") permission grants count for reach, are info-level in R3, and are never suggested for removal (§2.5).
  - Enforces User Permissions is stored as `runInMode = UserMode` (§5.1, SOURCES C18).
  - One deterministic scrub that decodes base64 is shared with `--redact` (Planned; §4, D-024).
- **Revision 8 (2026-11-29, from three Salesforce Help pages, SOURCES C5):**
  - Flow gets a fourth run context, **User Context–Enforces User Permissions** → `user`, never inherited (API 68.0+; its `runInMode` metadata value is SOURCES C18, open).
  - An unrecognised `runInMode` value is treated as unknown: the cautious mode plus a warning. The tool never crashes on it and never assumes `user` for reach.
  - Service Agents' running user (the agent user) is verified (C5). The context `DefaultMode` flows inherit under the agent runtime is still not stated, so `AGENT_RUNTIME_CONTEXT` stays `systemWithoutSharing` for reach and `user` for the diff.
  - The runtime-context experiment is optional and doesn't block Milestone 1 (§5.1, §11, D-007, D-009).
- **Revision 7 (2026-11-29, Milestone 1 plan):** the `AGENT_RUNTIME_CONTEXT` experiment is made unambiguous. Step 1 reads a **Public Read Only** object, so in user mode "no rows" and "error" both mean `user`, and only a system context can return the record. Read-only pre-checks rule out other ways the agent user could see the private record. Runs that can't prove the agent user ran the action are invalid. The probe lives in its own SFDX project, `samples/runtime-context-probe/` (§11, D-022).
- **Revision 6 (2026-11-29):** the undeclared-class rules are clarified. Rule 1's "declaration" includes `inherited sharing`. The "inheritance chain" is the class and its ancestors only. Rule 1 taking precedence over rule 2 is recorded as a conservative interpretation in C6. A Milestone 1 sample case is added: API ≤ 66.0 undeclared class extending a `without sharing` parent at API ≥ 67.0 → `systemWithoutSharing` (§5.1, §11, D-007).
- **Revision 5 (2026-11-29):** SOURCES C6 is verified (Winter '27, API 68.0). `UNDECLARED_SHARING_DEFAULT_WITH_FROM_API = 67.0` is on. The rule for undeclared classes is refined: extends → the nearest declared ancestor's mode; API ≥ 67.0 in the class or its chain → `systemWithSharing`; otherwise the ≤ 66.0 entry/called rule. A sample class at API ≤ 66.0 extending one at API ≥ 67.0 is added to the Milestone 1 plan (§5.1, §11, D-007, D-009).
- **Revision 4 (2026-11-29, correction at the start of Milestone 1):**
  - Apex sharing now depends on the declaration, the entry point and the class's `apiVersion`. `inherited sharing` at an entry point runs with sharing. Undeclared classes follow the ≤ 66.0 / ≥ 67.0 rules (≤ 66.0 for every version until C6 is verified). Agent actions that invoke Apex make it an entry point (§5.1, D-007, D-009, C6).
  - Evidence rules added for the Milestone 1 `AGENT_RUNTIME_CONTEXT` experiment (§11, C5).
  - The sample org gets one Apex class per sharing variant (§11).
- **Revision 3 (2026-11-29, Milestone 0 review, round 2), accepted:**
  - Execution mode is decided **at each operation site**. Sites in inheriting code (Flow `DefaultMode`, Apex `inherited sharing` or no declaration) resolve up the call chain to the constant `AGENT_RUNTIME_CONTEXT`, which replaces `AGENT_ACTION_FLOW_DEFAULT_MODE`. The reach fixpoint is over (node, inherited context) (§5, D-007, D-018).
  - The least-privilege diff errs towards keeping permissions. It is marked incomplete when user-mode reach is unbounded (§2.5, D-014).
  - The AI cache stores answers only; checks re-run on every scan (§2.3, D-012).
  - Only active agent versions are analyzed. Employee Agents are listed as "not analyzed in v0.1" and the scan continues (§4, C16).
  - `blast-radius demo` (Planned) runs on the sample snapshot shipped as package data (§10).
  - Coverage is stored as integers (§6.2, §7).
- **Revision 2 (2026-11-29, Milestone 0 review):**
  - Language switched to **Python 3.11+**, packaged with `uv`. The HTML explorer is vanilla JavaScript with no build step. The report's JSON Schema is the single source of truth for the output shape (D-001, D-004).
  - Apex parsing via tree-sitter-sfapex; parse errors make sites `unbounded` (D-005).
  - Standard actions default to `systemWithoutSharing` / `unbounded` until a source is recorded (§5.1, D-009).
  - Identity IDs no longer use usernames; `--redact` designed (Planned; §3.1, §4, §7).
  - Flow `DefaultMode` kept conservative in one named constant; Milestone 1 adds an experiment to verify it (§5.1, §11).
  - Path search is bounded, keeping 3 paths per reach entry; reach mode and confidence are computed exhaustively (§2.4, §5.3).
  - Project config file defined (§8).
  - Permission sets removed from the graph; effective permissions stay as a table in identity facts (§3).
  - No automatic untrusted-input detection in v0.1 (§2.2).
  - Runtime schema validation only at public boundaries (§2.7).
  - The answer-key test is the primary gate; golden files only change via `--update-golden` (§9).
  - AI resolver rewritten for the Claude Code subscription only (§2.3, D-012).
  - No vector or graph database (D-013).
  - Open questions resolved (§12).
- **Revision 1 (2026-11-29):** initial proposal (TypeScript).

## 1. Goals in one paragraph

Given a snapshot of one Salesforce org (extracted from the org with the Salesforce CLI, or assembled from a retrieve and exported records), answer for each Agentforce agent: *what can it read, create, update, delete or send out, as which identity, through which path, and why?* Output a versioned JSON report and a self-contained HTML explorer (a Markdown summary is Planned). Same input, byte-identical output. No database, server, hosted service or AI required.

## 2. Pipeline

Five stages. Each stage reads files on disk and writes JSON on disk, so each can be tested and inspected on its own. The graph lives in memory only inside a run.

```
 org (sf CLI, read-only)            samples/vulnerable-org/snapshot/
          │                                     │
          ▼                                     │
 [1] extract ──────────► snapshot/ ◄────────────┘   (either source; [1] is Planned)
                            │
                            ▼          blast-radius.config.json (optional, §8)
 [2] parse ────────────► facts/agents.json
                         facts/logic.json
                         facts/identity.json
                         facts/inputs.json   (Planned)
                            │
          (optional, M9) [2b] ai-resolve ──► facts/ai-resolutions.json
                            │                 (reads/writes blast-radius.ai-cache.json)
                            ▼
 [3] graph ────────────► graph.json        (nodes, edges, reach, paths, coverage)
                            │
                            ▼
 [4] analyze ──────────► findings.json     (rules R1–R8, least-privilege diff; suppressions Planned)
                            │
                            ▼
 [5] report ───────────► blast-radius-report.json  (the versioned output schema)
                         blast-radius-report.html  (self-contained explorer)
                         blast-radius-report.md    (summary + Mermaid; Planned)
```

`blast-radius scan --snapshot` runs stages 2–5. `scan --org` runs stage 1 first, into a temporary folder (or `<out>/snapshot` with `--keep-snapshot`), and `extract --org` runs only stage 1. Intermediate files are written to `<out>/work/` so a failing stage can be inspected; only the stage-5 files are the public contract.

### 2.1 Stage 1: extract

`blast-radius extract --org <alias> [--agent NAME ...] --out DIR` builds a snapshot; `scan --org` builds one and scans it. A snapshot assembled by hand ([SNAPSHOT.md](SNAPSHOT.md)) is read the same way.

- Input: `--org <alias or username>` (required; no default org is ever assumed) and, optionally, the agents (`BotDefinition.DeveloperName`; default: every agent).
- **The `sf` CLI is the only way to the org** (`extract/sf.py`, D-040): a child process with an argument list, never a shell, and no auth code of our own. One runner checks every call against an allow-list before it starts: `org display` (`--target-org`), `data query` (`--target-org`, `--file`), `project retrieve start` (`--target-org`, `--manifest`, `--output-dir`) and `version` (no flags, no org). Anything else raises `ReadOnlyViolation`. On Windows `sf` is a `.cmd` script that `cmd.exe` would read, so the runner starts the CLI's own `node.exe` and entry script directly when it finds them in a known install layout (the Windows installer, preferring its bundled `node.exe` and any update under `%LOCALAPPDATA%\sf\client`; npm, installed globally); an `.exe` shim (Volta's) and other systems need no `cmd.exe` either. Flag values may not hold shell metacharacters; a path may hold any character a folder name can (`é`, `'`, `&`, `(`) only when no `cmd.exe` is involved. SOQL goes in a file, and every file, folder and working folder must be in the system's temporary folder. Telemetry and the CLI's update check are turned off for these calls (SOURCES C27).
- **Records** (`extract/records.py`, D-041): `sf data query --json` against **setup and permission objects only**, never business objects (SOURCES C28). **The record files and their fields are listed once, in [SNAPSHOT.md](SNAPSHOT.md)**; the extractor writes exactly those.
  1. `org display`: the org ID and API version; the org must be connected and at API 64.0 or later.
  2. `BotDefinition` (every agent, then the ones chosen) and their `BotVersion` rows.
  3. The agent users, from `BotDefinition.BotUserId` (never configured), and their `User` rows.
  4. Their `PermissionSetAssignment` rows; the assigned `PermissionSetGroup` rows and their `PermissionSetGroupComponent` rows; the `PermissionSet` rows of every assigned set, each group's own set and members, and the profile-owned set; the `MutingPermissionSet` rows among the members. A member that is neither fails the extraction.
  5. `ObjectPermissions` and `FieldPermissions` of all those sets, muting sets included (a muting set can own `ObjectPermissions` rows, C28), and `Organization`.
  - Queries filtered by IDs run 100 IDs at a time. A result must say `done` with `totalSize` equal to its rows; if the CLI's record limit cut it short, the chunk is split, down to one ID, and then the extraction fails.
  - **Planned:** `SetupEntityAccess` and `Profile`, for Apex/Flow access and profile names (§2.5, §4).
- **Metadata** (`org_snapshot.py`, `extract/retrieve.py`, D-042): `sf project retrieve start --manifest` in **source format**, into a new SFDX project in a temporary folder per retrieve, at most 200 components each (C10 is far above that). Round by round:
  1. `Bot` for each chosen agent (it returns the active version), then the `GenAiPlannerBundle` that version names.
  2. The Flows and Apex classes the agents' actions target.
  3. What those call: each Flow's subflows and Apex actions, and every org class whose name appears in a retrieved class. If a retrieved class can have subclasses or implementations (`interface`, `abstract` or `virtual` anywhere in it), every class the org owns is retrieved, since a call through it may run any of them.
  4. Repeat until nothing new turns up, at most 30 rounds; past that the extraction fails rather than leave calls unfollowed.
  - **Only components the org owns** (no namespace, or the org's own) are retrieved; classes are checked against `ApexClass` (`Name`, `NamespacePrefix`) and Flows against `FlowDefinitionView`. A managed Flow gets its `FlowDefinitionView` row and its active `FlowVersionView` row, and the scan classifies it (§6.1). A managed or missing class, and a Flow the org doesn't have, are the worst case, as for an assembled snapshot; the extraction lists each one.
  - **A retrieve can exit successfully while components failed** (observed, C19): every component's state is checked, and an owned component that isn't returned fails the extraction.
  - `PermissionSet` metadata isn't retrieved: the scan reads permissions from records.
  - Some planner-bundle files are **base64-encoded** as retrieved (C20). The snapshot keeps them byte for byte; the parser decodes them.
- Output: the snapshot folder, written only after every query and retrieve has succeeded, with the manifest last.
  - `manifest.json` ([SNAPSHOT.md](SNAPSHOT.md)): `{ snapshotFormat, toolVersion, sfCliVersion, orgId, apiVersion, extractedAt, source: "org", fileCounts, contentHash }`. `extractedAt` is the only volatile field. It is excluded from `contentHash` and from every downstream hash, so the same org gives byte-identical snapshot files. Validated against its JSON Schema on write and on load.
  - `metadata/`: the retrieved source, laid out as `sf` writes it (`bots/`, `genAiPlannerBundles/`, `flows/`, `classes/`), the same layout as the sample's snapshot.
  - `records/<Object>.json`: only the listed fields (no `attributes`), duplicates dropped, rows sorted by their canonical JSON, keys sorted.
  - The folder holds org data: `--out` must be new or empty, the command warns, and only `out/` (gitignored) is used in this repository.
- Loading a snapshot (`--snapshot <path>`) validates `manifest.json` against its schema, checks `snapshotFormat`, and recomputes `contentHash`.

### 2.2 Stage 2: parse

Turns raw files into normalized **facts**. No cross-referencing yet. Each parser handles one metadata type and records `file` + `line` for everything it emits. XML is parsed with a hardened `lxml` parser (D-004). Apex is parsed with tree-sitter-sfapex, wrapped in the single module `blast_radius/parse/apex` (D-005).

| File | Contents |
|---|---|
| `facts/agents.json` | Agents (name, label, `agentType`, `botUserId`, style `planner`/`agentScript`), their versions with the active one marked (§4.1), and for the active version: topics, actions, and action targets (`invocationTargetType` + target name, or Agent Script `{type}://{name}`). Unknown target types are kept, with a reason. |
| `facts/logic.json` | **Per Flow:** `runInMode`; record lookups, creates, updates and deletes (object, fields); subflows; Apex actions; email and external actions.<br>**Per Apex class:** sharing declaration and methods. For each method: SOQL/SOSL sites (objects, fields, access-mode signals), DML sites (op, object), callouts (`callout:` Named Credential, raw URLs), calls to other classes, and dynamic sites (`Database.query(String)`, `Type.forName`, …) with their resolution status. Any tree-sitter `ERROR`/`MISSING` node inside a method is a site with reason `parse error`.<br>**Per prompt template (Planned):** referenced flows, Apex, objects and fields. |
| `facts/identity.json` | Principals (see §4) and their permission set assignments. A table of **effective permissions**: object, field and system permissions, each row naming the permission set(s) that grant it. **Planned:** PSG composition (`assigned`, `includes`, `mutes`) kept as data, and Apex/Flow access. Permission sets are **not** graph nodes. |
| `facts/inputs.json` (Planned; 0.2.1's R4 reads the config directly) | Untrusted input sources: `input:chat` (always present for Service Agents) plus the `untrustedInputs` declared in the project config (§8). No automatic detection in v0.1 (see §11). |

**Agent sources (rev 9, D-023).** The planner bundle exists for compiled agents of either builder style, so one parser covers both **[verify the classic builder, M3]**. **0.2.1 reads the planner bundle only;** an agent without one fails the scan. The Agent Script fallback and the unpublished-changes check below are **Planned**.

| What the snapshot has for an agent | What is analyzed |
|---|---|
| A planner bundle for the active version | The planner bundle. Primary source. |
| Only an authoring bundle (common in source repos, where developers edit the `.agent` file and publish later) | **Planned:** the Agent Script subagents and action targets (confidence `declared`) |
| A planner bundle and a linked authoring bundle | The planner bundle. **Planned:** the two are compared by structure to detect unpublished changes (below) |

An authoring bundle is **linked** to a version through its `bundle-meta.xml` `target` (`<Agent>.<version>`). Authoring bundles not linked to an active agent version are listed in the report as info, with no reach and no findings.

**Unpublished changes (rev 15; Planned).** The comparison doesn't use the planner bundle's `agentScript/` definition file: the bundle of the sample's v2, published with the CLI, doesn't have one (observed, SOURCES C20). Instead it compares two sets:

- the authoring bundle's **(subagent, action, target)** set
- the planner bundle's **(topic, action, target)** set, with each target written as `<invocationTargetType>://<invocationTarget>`

| Result | Output |
|---|---|
| The sets differ | The warning "unpublished changes: analyzing the active compiled version" |
| The comparison can't be made (for example no linked authoring bundle, or a script that can't be parsed completely) | A note that the published state couldn't be confirmed |
| The sets are equal | No warning |

- **A missing file never means "no changes".**
- **Equal sets don't prove there are none.** An edit that changes only text or other settings keeps the same set. So no output says "no unpublished changes".
- **Observed (2026-12-01):** the sets are equal for the sample's v2 (11 entries) and for `fx/real/`, which is v1 from the builder (5 entries).

Dynamic code: simple cases are resolved deterministically, and their edges are `inferred` (§6.1): string literals, `final` fields, local variables set once in the same method and never reassigned, and `+` concatenation of those. A name that is also a method parameter, or is assigned anywhere in the class (including `this.x = ...`), is never folded. `String.format` isn't folded yet. Anything else stays a dynamic site marked unresolved, with file, line and reason. (Revised 2026-12-03 after the pre-push code review.)

Internal stage files are typed with dataclasses/TypedDicts and checked in tests, not validated at runtime (§2.7).

### 2.3 Stage 2b: AI resolve (Milestone 9, opt-in, off by default)

Uses the **Claude Code subscription only** (D-012). No Anthropic SDK, no API keys.

1. **Enable:** only with an explicit flag (`--ai-resolve`). Off by default. Never runs in CI (see step 7).
2. **Pre-flight:** run `claude auth status` and parse its JSON. Proceed only if `authMethod` is `claude.ai` or `oauth_token`. Anything else (`api_key`, `api_key_helper`, `third_party`, `none`, or a non-zero exit when not logged in) stops the run with a clear message saying how to log in with a subscription.
3. **Invocation:** `claude -p` as a child process, run from a fresh **empty temp folder**, with the code sites sent on **stdin**:
   ```
   claude -p --safe-mode --tools "" --disallowedTools "mcp__*" --no-session-persistence
          --system-prompt-file <resolver-prompt.md> --output-format json
          --json-schema '<inline schema>' --model <pinned model id> --max-turns <small N>
          [--max-budget-usd <cap>]
   ```
   - `--safe-mode` keeps the login but disables project instruction files, plugins, hooks, skills and MCP.
   - `--tools ""` removes all built-in tools, and `--disallowedTools "mcp__*"` blocks MCP tools as a second safeguard.
   - `--no-session-persistence` keeps snippets out of local transcripts.
   - `--json-schema` takes the schema inline (SOURCES C15), and the answer is read from `structured_output`.
   - **Never** `--bare`: it skips the subscription login and needs an API key.
4. **Input minimization:** only the minimal snippet per site (the method body, or a window around the site), with line numbers. String literals that look like secrets (high entropy, key/token/password-like names, URLs with credentials) are redacted. Sites are **batched**, up to 10 per call.
5. **Answer shape:** per site, the objects, operations, the evidence lines in the snippet, and a confidence level.
6. **Deterministic checks before acceptance:** the cited lines exist in the snippet; each named object appears in the snippet or in related metadata; each named object exists in the org schema in the snapshot. Pass → edge becomes `ai-resolved`. Fail → stays `unbounded`, and the rejection reason is recorded.
7. **Cache:**
   - One entry per site, keyed by `sha256(snippet) + modelId + resolverPromptVersion`, in `blast-radius.ai-cache.json` next to the project config.
   - It holds **only the AI answer**: no snippet text and no check results. Every answer is kept, including ones that failed the checks before, so repeat runs don't spend again.
   - The checks in step 6 **re-run on every scan** against the current snapshot, because they depend on it (for example, whether an object exists in that org's schema). A cached answer that fails today's checks stays `unbounded`, with the reason recorded.
   - The cache is meant to be **committed to the scanned project**. CI only reads it: a site missing from the cache stays `unbounded`, with the note "not in AI cache".
8. **Limits:** a cap on sites per run (default 25). `--max-budget-usd` is optional.

Stage 3 reads `facts/ai-resolutions.json` if present. Without it, results are identical to a run with AI off.

### 2.4 Stage 3: graph

Builds the in-memory graph from facts, computes **reach**, picks **witness paths**, computes **coverage**, and writes `graph.json`.

1. Nodes and structural edges from facts (§3). Permission sets are not nodes.
2. Every data and outbound site becomes an edge with an **execution mode** (§5) and a **confidence** (§6).
3. Generic actions that can't be bounded (for example standard query/update actions) get an `unbounded` edge, treated per §6.1. Standard actions are **never** assumed to run in user mode without a recorded source (SOURCES C13).
4. Reach (§5.3) is computed **exhaustively** by a fixpoint over (node, inherited context). Witness paths come from a **bounded search** that stops after K paths per (agent, target, op), with deterministic tie-breaking. K = 3 (a `--max-paths` flag is Planned). Call cycles are cut at the first repeat and noted.
5. Coverage (§6.2).

### 2.5 Stage 4: analyze

Rules R1–R8 are plain Python functions, one module each in `rules/`, each with unit tests. No rules engine. Each returns a list of findings (JSON objects in the §7 shape).

- **Per agent: R1, R2 and R4–R7**, as `evaluate(data: RuleInput)`. `RuleInput` is everything a rule may read for one agent: its walk (the steps and sites it reaches), its agent user's grants (`principal`), the graph's nodes and edges, its reach entries and witness-path candidates, the shared path book, its agent user's usage (`rules/usage.py`), and the project config, or none. R4 and R5 need the config; without it they are reported as "needs config", never as "nothing found".
- **Per agent user: R3 and R8**, once for each agent user, over every analyzed agent that runs as it (rev 13): a grant belongs to the user, whichever agents run as it. They take the agents' walks, the agent users, and the graph's nodes (R3 also the principals and edges) and the path book.

This stage also:

- computes the least-privilege diff per agent user (`rules/usage.py`, below)
- applies suppressions from the config (§8): **Planned**; 0.2.1 fails a scan whose config has suppressions

**What 0.2.1 does for identity.** For each agent user, the grants are the union of what each permission set in its `PermissionSetAssignment` rows grants: that set's `ObjectPermissions` rows (`ParentId` = the set's `Id`) and the View All Data and Modify All Data flags on its `PermissionSet` row. Each grant names the sets behind it. `FieldPermissions` are shown, not analyzed. Each set is classified editable (custom, profile, group) or Salesforce-provided (platform, standard, platformGroup) (below, D-043). **Not done yet:** permission set groups aren't expanded into their component sets, muting permission sets aren't applied, a profile-owned set is named by its own opaque `Name`, not the profile's name, and Apex/Flow access (`SetupEntityAccess`) isn't read. If a group's assignment points at the group's own aggregated `PermissionSet` row (observed, SOURCES C9), its `ObjectPermissions` are read like any set's.

**Salesforce-provided sets (rev 10, rev 21, D-043).** A set is **Salesforce-provided** if its `NamespacePrefix` is **non-null and differs from the org's own namespace**, `Organization.NamespacePrefix` (SOURCES C9) (`platform`); if it has no namespace and `IsCustom = false` and isn't profile-owned (`standard`, D-025's definition); or if it is a group's own set whose members are all Salesforce-provided (`platformGroup`, from `PermissionSetGroupComponent`). It is decided from data, never from a hard-coded name. In a namespaced org, the org's own permission sets therefore stay editable. If the org's namespace can't be read, the scan fails. Every other set is editable: `custom`, `profile` or `group` (SOURCES C30).

- They are **never** suggested for removal, by R3 or by the least-privilege diff. A grant an editable set also gives is advised for removal there, with a note that the Salesforce-provided set keeps the access (`stillGrantedBy`).
- R3 gives each one **low-severity summary**: what it grants, and what the agents' user-mode steps reach through it.
- They **still count for reach.** If an action reaches something only a Salesforce-provided grant allows, the reach entry shows it, and `grantedBy` names that grant. It is never hidden: the objects involved can hold customer profiles.

**Profile grants (rev 10)** (`IsOwnedByProfile = true`) are **never** platform grants, whatever their namespace or origin. A custom profile can grant View All Data, and calling that "platform" would hide the riskiest grant there is. They are always shown in full. A custom profile's unused grant is advised for removal; a standard profile's set (`IsCustom = false`, SOURCES C30) can't be edited, so its advice is "Standard profiles can't be edited: give the agent user a custom profile without this grant, or accept it." (rev 21).

- They are reported like any other grant.
- A fix that touches one is labelled **"via profile"**, because an agent user's profile may be hard to change.
- **Planned:** they are named after the profile (`profile: <Profile name>`) in `grantedBy` and in fixes; 0.2.1 shows the set's own `Name`. The profile-owned permission set's own `Name` is an opaque, ID-like string (observed, C9).

**Standard Salesforce permission sets (rev 11, rev 21).** A permission set with no namespace, `IsCustom = false` and not owned by a profile is a standard Salesforce set (D-025). It can't be edited, so it is Salesforce-provided, as above; D-043 replaces D-025's severity and fix text. No output, including the least-privilege diff, ever says to remove a permission from it.

**Least-privilege diff.** This errs in the **opposite direction from reach**. For reach, over-estimating escalation is safe. For "remove this permission", it is unsafe, because the advice could break the agent.

- **It is computed once per running user, not per agent (rev 13).** Removing a permission affects every agent that runs as that user (R8). Identities are grouped by `userId` (§4).
  - The diff names every agent that runs as the user.
  - A permission is used if **any** of those agents may need it.
  - If one of them is not analyzed (§4.1), the tool can't tell what it needs, so that user's diff is `incomplete`.
- The diff is granted permissions (from `facts/identity.json`) minus **used** permissions.
- **Used** means any reachable operation that **may run in user mode** could need the permission, at any confidence level (`declared`, `inferred`, `ai-resolved` or `unbounded`). An operation may run in user mode if:
  - its effective modes include `user`, **or**
  - its mode depends on an unverified assumption whose less privileged value is `user`. Specifically:
    - a context inherited from `AGENT_RUNTIME_CONTEXT` while that constant is unverified (§5.1)
    - a database operation with no explicit mode in a class at API 67.0 or later. The diff **always** takes `user` for it, whatever the entry class (§5.1, rev 14)
    - a database operation whose access level isn't a literal. The diff takes `user` (§5.1, rev 15)
    - a standard action without a C13 source

  So the diff runs the context fixpoint with the **least privileged** plausible value of each unverified assumption, while reach uses the most privileged.
- **Planned:** access to the Apex classes and Flows of reachable actions counts as used (needs `SetupEntityAccess`).
- **Incomplete diff:** if any reachable site that may run in user mode is `unbounded`, it could use any permission the user has. The diff for that user is then marked `incomplete`, lists those unbounded sites, and labels every removal suggestion **"review"** instead of **"remove"**.
- The diff **never** suggests removing a permission needed by a `user`-mode operation on a witness path.

### 2.6 Stage 5: report

- `blast-radius-report.json`: the versioned output schema (§7). It is validated against its JSON Schema before it is written.
- `blast-radius-report.html`: one file, with the report JSON embedded and a small amount of vanilla JavaScript and CSS inlined. No build step, no framework, no CDN, no network calls. Rev 17 (D-032): one page, light by default with a dark theme, kept in the URL hash with the selection and filters.
  - A headline generated from the worst findings, key figures, and a bar of data connections by mode.
  - **The org map:** Agent → Logic (topic › action as a label; called logic nested under its caller) → Data (endpoints outside the org at the bottom of their group, marked "Leaves the org") → the agent user's permission beside each data box, with every way each grant is used. Lines carry no text: colour is the mode, the box under each name says it in words, and an icon at the data end shows each operation.
  - Agent buttons, "Show only" filters and a legend above the map. Selecting a box traces its lineage and opens a details drawer over the map (kind, chips, why, evidence with file and line, permission, fix); each box also has an info button that opens it. Agent buttons only trace. A line that crosses another agent's trunk hops over it. The theme toggle is in the page header.
  - "Fix these first": findings grouped into the changes to make, by severity, each selecting its box.
  - The layout (layered, barycenter ordering with sweeps, then adjacent swaps that lower the routed crossings; ports on box edges; orthogonal routing) and every word on the page are computed in Python at report time and stored in the report as `map` (D-010), so the page only draws, highlights and shows details. `#view=map` shows the map alone, sized to the window.
- **Planned:** `blast-radius-report.md`: summary strip, findings table, and Mermaid diagrams of the top findings' paths.
- **Planned:** `--redact` masks usernames, user IDs and the org ID in **all** outputs (§4).

### 2.7 Failure behavior and validation

- **Runtime JSON Schema validation only at the public boundaries:** the snapshot manifest (on write and load) and the final report (before writing). Internal stage files are typed with dataclasses/TypedDicts and checked by tests. Each internal file carries the `toolVersion` that wrote it, and a stage refuses files written by a different version (one equality check, not schema validation).
- Any error in any stage fails the whole run with a non-zero exit code. Outputs are written to a temp directory and moved into place only after all stages succeed, so a failed run never leaves a report that looks complete.
- A report with zero findings still shows coverage and the list of unresolved items. It says "no findings at the analyzed coverage", never "safe".

## 3. Data model

### 3.1 Node IDs

Stable and human-readable, derived only from metadata names (never from timestamps, record order, usernames or record IDs).

| Node type | ID format | Example |
|---|---|---|
| `agent` | `agent:<BotDeveloperName>` | `agent:Sample_Service_Agent` |
| `identity` | `identity:agent-user:<AgentDeveloperName>` (fixed user); later `identity:invoking-user:<AgentDeveloperName>` | `identity:agent-user:Sample_Service_Agent` |
| `topic` | A subagent (called topics before April 2026, and `localTopics` in the metadata; SOURCES C33). `topic:<AgentDeveloperName>.<localDeveloperName>` for a subagent defined in an agent's own bundle or Agent Script; `topic:<Name>` for a shared `GenAiPlugin` | `topic:Sample_Service_Agent.CaseManagement` |
| `action` | `action:<AgentDeveloperName>.<topicLocalName>.<actionLocalName>` for a local action; `action:<AgentDeveloperName>.<actionLocalName>` for a local action outside any topic; `action:<Name>` for a shared `GenAiFunction` | `action:Sample_Service_Agent.CaseManagement.AddCaseComment` |
| `flow` | `flow:<ApiName>` | `flow:Close_Case` |
| `apexClass` | `apex:<Class>` | `apex:CaseService` |
| `apexMethod` | `apex:<Class>.<method>` (overloads merged, which over-estimates) | `apex:CaseService.closeCases` |
| `prompt` | `prompt:<TemplateName>` | `prompt:Case_Summary` |
| `standardAction` | `stdaction:<Name>` | `stdaction:QueryRecords` |
| `object` | `object:<ApiName>` | `object:Case` |
| `field` | `field:<Object>.<Field>` | `field:Case.Description` |
| `endpoint` | `endpoint:<kind>:<name>`, where kind is `namedCredential`, `url`, `externalService`, `mcp` or `email` | `endpoint:namedCredential:Billing_API` |
| `input` | `input:<kind>`, where kind is `chat` or a config-declared label | `input:chat`, `input:web-to-lead` |
| `unresolvedTarget` | `target:<target type>:<name>`: a managed or missing Flow, an Apex class without source, or an action or Flow action call target that isn't analyzed; it owns the worst-case step (rev 22, D-044) | `target:flow:SvcCopilotTmpl__VerifyCode`, `target:standardInvocableAction:streamKnowledgeSearch` |
| `unbounded` | `unbounded:<ownerNodeId>@<file>:<line>` | `unbounded:apex:LeadSearch.run@classes/LeadSearch.cls:42` |

**Local topic and action names (rev 9).** In a planner bundle, `developerName` carries an org-specific record ID suffix (for example `CaseManagement_<id>`), and the bundle's own name carries the version (`…_v1`). Neither goes into a node ID: IDs use the agent's developer name and `localDeveloperName`. Otherwise every topic would look new when v2 is activated, which breaks diffs. Record IDs stay in committed metadata as retrieved. If two topics, or two actions in one topic, would get the same ID, the scan fails. A bundle without `localDeveloperName` is **[verify, M3]**.

Permission sets, permission set groups and muting permission sets are **not** nodes (D-014). They live in `facts/identity.json` and appear in reports only as names: `grantedBy`, and the identity node's `permissionSets` and grant tables (§3.2).

### 3.2 Node fields

The JSON Schema in `src/blast_radius/schema/` is the source of truth; this is a readable summary.

```
Node
  id: str                       # see 3.1
  type: NodeType
  label: str                    # display name
  source: Evidence | null       # where it is defined
  attrs: object                 # type-specific, for example:
    agent:      { agentType: "service"|"employee"|<other>, style: "planner"|"agentScript",
                  activeVersion: str | null, analyzed: bool, notAnalyzedReason: str | null }
    identity:   { identityKind: "fixedUser"|"invokingUser", username, userId,   # masked by --redact (Planned)
                  permissionSets: [str],
                  objectAccess: { <Object>: { read|create|edit|delete|viewAll|modifyAll: [permission set] } },
                  systemPermissions: { viewAllData: [permission set], modifyAllData: [permission set] } }
                # the effective grants from facts/identity.json, so the report shows grants no step uses
    flow:       { runInMode, processType, contextRule, effectiveContexts }
    apexClass:  { sharing: "with"|"without"|"inherited"|"none", apiVersion: str,
                  extends: str | null, chainMaxApiVersion: str, isInner: bool, contextRule }
    apexMethod: { class: str, contextRule, effectiveContexts }
    field:      { sensitive: bool, sensitivityReasons: [str] }
    unbounded:  { reason: str }

    contextRule:       a fixed Mode, "inherit", "unknown" (unrecognised Flow runInMode, §5.1),
                       "apexInherited", "apexExtends:<Ancestor>",
                       "apexUndeclaredWithSharing" (API ≥ 67.0 in class or chain) or
                       "apexUndeclaredLegacy" (class and chain ≤ 66.0) (§5.1)
    effectiveContexts: sorted list of the Modes this logic actually runs in, computed in stage 3

Evidence
  file: str                     # relative to the snapshot root
  line: int
```

### 3.3 Edge types

| Edge type | From → To | Meaning |
|---|---|---|
| `runsAs` | agent → identity | The identity the agent acts as. |
| `hasTopic` | agent → topic | |
| `hasAction` | topic → action (or agent → action) | |
| `invokes` | action → flow/apexMethod/prompt/standardAction/endpoint/unbounded | The action's target. |
| `calls` | logic → logic | Subflow, flow→Apex, Apex→Apex, prompt grounding. |
| `reads` / `creates` / `updates` / `deletes` | logic → object or field | A data operation (shown as R/C/U/D). |
| `sendsTo` | logic → endpoint | Callout, email, External Service or MCP. |
| `feeds` | input → object/field | Untrusted data can arrive here. **Planned** (§8). |

```
Edge
  id: str              # "<type>|<from>|<to>" (+ "|<discriminator>" when needed); stable
  type: EdgeType
  from: str
  to: str
  modeReason: { code, token, line } | null     # data and sendsTo edges, and unresolved data sites (rev 17):
                                               #   code: explicit-user-keyword | explicit-system-keyword |
                                               #         api-default-user | legacy-api-system | security-enforced |
                                               #         dynamic-access-level | flow-run-context |
                                               #         inherited-from-caller | unrecognised-run-mode | class-context
                                               #   token: the source text that decides it (e.g. "WITH SYSTEM_MODE",
                                               #          "runInMode=SystemModeWithoutSharing"), or null
                                               #   line: the token's line in the edge's evidence file
  effectiveModes: [Mode]                       # data and sendsTo edges, and edges into an unbounded node:
                                               # sorted list of the modes the operation may run in,
                                               # computed in stage 3. Empty on every other edge.
  confidence: "declared" | "inferred" | "ai-resolved" | "unbounded"
  evidence: [Evidence]  # at least one for every non-structural edge
  reason: str | null    # required for inferred, ai-resolved and unbounded
  attrs: object
```

`Mode` = `"user" | "systemWithSharing" | "systemWithoutSharing"`, ordered from least to most privileged. `graph.json` also holds `Reach` and `Path` records (§5.3).

**An edge has no `mode` field: `effectiveModes` is the edge's mode.** `modeReason` only records why (rev 17; it replaces `modeRule`), so it is `null` on structural and call edges and on unbounded edges that aren't data sites (where the modes are the worst case, `user` and `systemWithoutSharing`). `Reach.mode` and `Path.mode` are single values derived from `effectiveModes`.

## 4. Running identity (and how Employee Agents fit later)

The identity is data, not code. Every agent has one or more `runsAs` edges to `identity` nodes, and every reach entry and path carries the identity it was computed for.

- **Service Agent (v0.1):** `BotDefinition.AgentType` and `BotDefinition.BotUserId` (SOURCES C4) give one `identity` node: `identity:agent-user:<AgentDeveloperName>`, `identityKind: "fixedUser"`. The username and user ID are kept as attributes, never in the ID, so diffs between a sandbox (whose usernames get a suffix) and production still line up, and IDs don't leak company domains.
- **Permissions in 0.2.1:** from `PermissionSetAssignment` for that user, including the profile-owned permission set and the auto-assigned agent PSG (both appeared there in a real org; observed, C8 and C9). Each assigned set's grants come from its own `ObjectPermissions` rows and system-permission flags (§2.5). The result is the effective-permissions table in `facts/identity.json`.
- **Planned:** PSGs expanded and muting applied (how to expand a managed group is **[verify, C9]**), and the profile's name for its profile-owned set.
- **Shared agent users (R8):** two agents that run as the same user get two identity nodes. R8 groups them by the `userId` attribute. Under `--redact` (Planned), user IDs are replaced by stable pseudonyms (`user-1`, `user-2`, … numbered by the sorted name of the first agent using each user), so R8 still works and the output stays deterministic.
- **`--redact` (Planned):** masks `username`, `userId` and `orgId` in every output (JSON, HTML, Markdown). It can be on by default via config (§8). It reuses the sample scrub's logic (D-024), including base64 decoding: a username or org ID can sit inside an encoded planner-bundle file, and the org ID can sit inside a platform-generated username.
- **Employee Agent (later):** the agent gets `identity:invoking-user:<Agent>` with `identityKind: "invokingUser"`. A later milestone decides how it is populated. The node, edge, path and reach shapes don't change; only stage 2's identity parser and a new `identityKind` value are added.

### 4.1 Which agents and versions are analyzed

- **Active version only.** For each agent, only its **active version** is analyzed. Inactive agents, and inactive versions of active agents, are listed in the report as info (`scope.inactive`). They have no reach and no findings. How the active version is identified, for both planner-bundle and Agent Script agents, is **[verify, C16]** in Milestone 3. Observed in a real org: `BotVersion.Status = Active`; the `BotVersion` metadata names its planner bundle (`conversationDefinitionPlanners/genAiPlannerName`); the authoring bundle's `target` names the agent version.
- **Not analyzed:**
  - **Employee Agents** appear in the report as "not analyzed in v0.1", both in `scope.notAnalyzed` and on the agent itself (`analyzed: false`, with a reason). The scan continues.
  - Agents with an **unknown agent type** are listed the same way. They are never dropped silently.
  - An agent with **no active version** is listed as inactive.
- **Service Agents:** if the running user of a Service Agent's active version **can't be resolved**, the scan **fails**. It never guesses a user.

## 5. Execution mode and effective reach

### 5.1 Mode is decided at each operation site

The effective mode of a data or `sendsTo` operation is decided **at the operation site**, never from the most privileged step on the path. A best-practice Apex class that queries `WITH USER_MODE` is user mode even when its caller runs in system mode (D-007).

Resolution happens in two layers.

**1. Context of a logic node.** This is the node's `contextRule`, resolved either as an **entry point** (no caller context) or against the context it was **called** in:

| Logic | Declaration | Entry point | Called from a context C |
|---|---|---|---|
| Flow or prompt template (Planned) invoked by an action | | runs in **`AGENT_RUNTIME_CONTEXT`** (below), then per its own row | |
| Flow | `runInMode = SystemModeWithSharing` | `systemWithSharing` | `systemWithSharing` |
| Flow | `runInMode = SystemModeWithoutSharing` | `systemWithoutSharing` | `systemWithoutSharing` |
| Flow | `runInMode = DefaultMode` (or absent) | n/a (always invoked) | **inherits** C (C5) |
| Flow | `runInMode = UserMode`, shown as **User Context–Enforces User Permissions** (C18), flow `apiVersion ≥ 68.0` | `user` | `user`: **never inherits**, even from a system-context caller |
| Flow | `UserMode` with `apiVersion < 68.0` | n/a (always invoked) | treated as `DefaultMode`: **inherits** C, plus a warning (Salesforce applies the option only from API 68.0, C5) |
| Flow | any **unrecognised** `runInMode` value | **unknown**: `systemWithoutSharing` for reach, may-be-`user` for the diff (D-009), plus a report warning naming the flow and the value. Never a crash, never assumed `user` for reach. | same |
| Prompt template grounding (Flow/Apex it invokes; Planned) | | n/a | **inherits** C **[verify]** |
| Apex class | `with sharing` | `systemWithSharing` | `systemWithSharing` |
| Apex class | `without sharing` | `systemWithoutSharing` | `systemWithoutSharing` |
| Apex class | `inherited sharing` | `systemWithSharing` | **inherits** C, with `user` → `systemWithSharing` |
| Apex class, no declaration | | see **"Undeclared classes"** below | see below |
| Standard action | | `systemWithoutSharing`, or an `unbounded` edge when its target can't be bounded. `user` only after an official source is recorded in C13. | same |

**Apex sharing rules** (SOURCES C6, **verified** 2026-11-29, Winter '27 / API 68.0):

- **Entry points:**
  - An agent action that invokes Apex directly makes that Apex an **entry point**. `AGENT_RUNTIME_CONTEXT` doesn't apply to it.
  - Apex called from a Flow is **called** in the Flow's resolved context.
  - A node reached both ways is resolved separately for each.
- **The declaration that applies** is the one on the class where the executing method is **defined**. A method inherited from a parent class uses the parent's declaration.
- **Inner classes** do **not** take their container's mode. An undeclared inner class is resolved like any other undeclared class, using its own file's `apiVersion`.
- **`apiVersion`** is read from each `*.cls-meta.xml`.
- **Sharing declarations never enforce object or field permissions.** So Apex inheriting a `user` context has the node context `systemWithSharing`. A node context applies to system-mode sites. An Apex site is `user` only through table 2: a user-mode signal, or the default at API 67.0 and later. In user mode the class's sharing keyword doesn't matter (rev 14, C22).
- **Undeclared classes** are resolved by the first rule that matches (`UNDECLARED_SHARING_DEFAULT_WITH_FROM_API = 67.0`):
  1. **Extends a parent** that has an explicit declaration somewhere up its chain: follow the nearest such ancestor's rule. This is the rule "extends → the parent's mode", applied recursively.
     - "Declaration" includes `inherited sharing`. If the nearest declaring ancestor is `inherited sharing`, the class follows that rule: `systemWithSharing` as an entry point, and the caller's mode (with `user` → `systemWithSharing`) when called.
  2. **`apiVersion ≥ 67.0`**, or **any class in its inheritance chain is saved at API ≥ 67.0**: `systemWithSharing`.
     - The **inheritance chain** is the class and its ancestors only, never its subclasses. Including subclasses could only make results less privileged.
  3. **Otherwise** (the class and its whole chain are at API ≤ 66.0, and no ancestor declares a mode):
     - as an entry point: `systemWithoutSharing`
     - when called: the caller's mode, with `user` → `systemWithSharing`

  Rule 1 comes before rule 2, so an explicitly declared `without sharing` ancestor is never overridden by "with sharing from API 67.0". The guide doesn't say what happens when a declared ancestor and an API ≥ 67.0 class are in the same chain. This order is a **conservative interpretation**, recorded as such in SOURCES C6 (D-009).
- **Fixpoint state:** (node, inherited context, Apex entry version). "entry" is a fourth context value. The third part is "no Apex yet", "entry class at API 67.0 or later" or "entry class at API 66.0 or earlier" (see "Mixed-version chains" below). So there are at most 12 states per node (rev 14).

**2. Mode of an operation site** (the edge's `modeRule`):

A **database operation** is a SOQL or SOSL query, a DML statement or a `Database` method call. **Its mode comes from the API version of its own class** (the file it is written in, from that file's `cls-meta.xml`). With no explicit mode, API 67.0 and later means `user`; API 66.0 and earlier means system mode with that class's sharing rules (rev 14, SOURCES C22).

| Site | Signal | Own class's API | Effective mode | `modeRule` |
|---|---|---|---|---|
| Database operation | Explicit user mode: `WITH USER_MODE`, `AccessLevel.USER_MODE`, `insert as user` etc. | any | `user`, regardless of the caller | `user` |
| Database operation | Explicit system mode: `WITH SYSTEM_MODE`, `insert as system` etc., `AccessLevel.SYSTEM_MODE` | any | System mode with the class's sharing setting: the node's context from table 1 | `context` |
| SOQL | `WITH SECURITY_ENFORCED` | ≤ 66.0 | `user` for object and field read on that query only **[verify, C7]** | `context` |
| SOQL | `WITH SECURITY_ENFORCED` | ≥ 67.0 | **Report warning:** it isn't allowed, so the code can't compile and can only appear in source that isn't deployed. The site is then treated as having no explicit mode | `apiDefault` |
| Database operation | An access level that isn't a literal, for example a variable passed to `Database.query` | any | Unresolved. **Reach:** system mode, the node's context. **Least-privilege diff:** `user` | `unknown` |
| Database operation | none | ≥ 67.0 | `user` (reach in mixed-version chains: below) | `apiDefault` |
| Database operation | none | ≤ 66.0 | System mode with the class's sharing rules: the node's context | `context` |
| Anything else: a callout, a Flow element | | | The node's context | `context` |

Manual checks (`isAccessible()`, `stripInaccessible`) are not trusted to narrow reach. The site keeps the mode the table gives it, with a note in its evidence.

**Mixed-version chains (interpretation to verify, SOURCES C25).** The tool reads the version rule as applying **per class**, not set by the chain's entry point. Until that is verified:

- The **Apex entry class** is the first Apex class on the path, whether an action invokes it directly or a Flow (or, when built, a prompt template) calls it (approved, rev 15).
- **Reach:** an `apiDefault` operation counts as `user` only if the Apex entry class is **also** at API 67.0 or later. Otherwise it runs in system mode: the node's context.
- **Least-privilege diff:** an `apiDefault` operation is **always** `user` (§2.5).
- **No flow-caller condition (rev 15).** Whether a calling Flow's system context changes the default of a class at API 67.0 or later is part of C25. If it is still open after Milestone 4, a probe variant in the dedicated org can test it.

**Managed Flows without source (rev 10).** The step is `unbounded` (§6.1). The `RunInMode` of the Flow's active version, from `FlowVersionView`, sets the context it runs in:

| `FlowVersionView.RunInMode` | Context of the `unbounded` step |
|---|---|
| `SystemModeWithoutSharing` | `systemWithoutSharing` |
| `SystemModeWithSharing` | `systemWithSharing` |
| `UserMode` | `user`, following the `UserMode` rows above (including the `ApiVersion < 68.0` row) |
| `DefaultMode` (explicit) | follows the `DefaultMode` row: **inherits** C. The source is still unreadable, so the step stays `unbounded`, with a known context |
| **empty**, no active version, or unrecognised | **`unknown`**: the cautious mode, as in the unrecognised row above. **Empty is not treated as `DefaultMode`** until a source confirms that it means that (SOURCES C21). |

**`AGENT_RUNTIME_CONTEXT`** is one named constant in code, with a comment pointing to SOURCES C5. It is the context the Agentforce runtime invokes Flow and prompt-template actions in. Everything that inherits a context resolves up the call chain either to it or to an Apex entry point.

- **Verified (C5):** a Service Agent without credential-based verification runs as the agent user, and that user is the running user of the flows its actions run. Both the flow's run context and the agent's execution context apply.
- **Not stated by any official source yet:** whether a `DefaultMode` flow run by the agent runtime gets user or system context.
- So its conservative value is `systemWithoutSharing`, used for **reach**. The **least-privilege diff** (§2.5) treats it as `user` while it is unverified.
- The §11 experiment can settle it, but it is **optional** and doesn't block Milestone 1. The sample answer key follows the current value.
- Flows set to **User Context–Enforces User Permissions** don't depend on this constant: they are always `user`.

### 5.2 Effective reach per operation

For each reachable data operation on a target, in each effective mode it can run in:

- **`user` mode:** allowed only if the identity's effective permissions grant that operation on the object (and on the field, for field targets).
  - Allowed → `basis: "permission"`, and `grantedBy` lists the permission sets.
  - Not allowed → `basis: "blocked"`. It is shown, but not counted as reach.
- **System mode:** not limited by permissions, so `basis: "escalation"`. `grantedBy` still lists any permission that would also allow it, so the report can say "escalation, but also granted" vs "escalation beyond granted".
- Object-level reach is the **upper bound**. v0.1 does not use org-wide defaults, role hierarchy or sharing rules to narrow it, and every output says so.
- Whether the identity can run the action's Flow/Apex at all (SetupEntityAccess) is recorded **[verify how the agent runtime enforces it]**. Until verified, it never removes reach.

### 5.3 Reach and witness paths

```
Reach                            # one per (agent, identity, target, op)
  agent, identity, target: str
  op: "R"|"C"|"U"|"D"|"send"
  mode: Mode                     # most privileged EFFECTIVE OPERATION mode over all paths and contexts
  modes: [Mode]                  # every effective mode this operation can run in (sorted)
  basis: "permission" | "escalation" | "blocked"   # from `mode`, per 5.2
  grantedBy: [str]               # permission set names; shown only in the "why" panel
  confidence: Confidence         # best confidence among the paths that achieve `mode`
  paths: [str]                   # witness path ids, at most K (default 3)
  pathsTruncated: bool           # true if more paths exist than were kept

Path
  id: str                        # sha256 of the edge-id sequence
  agent, identity, target: str
  op: "R"|"C"|"U"|"D"|"send"
  edges: [str]                   # ordered edge ids
  contexts: [Mode]               # the context each logic node on the path runs in, in order
  mode: Mode                     # effective mode of the path's FINAL operation
  confidence                     # weakest edge on the path
```

- **Reach is exhaustive; paths are bounded.** A fixpoint over the state space **(node, inherited context, Apex entry version)** computes each logic node's `effectiveContexts`, each operation edge's `effectiveModes`, and each reach entry's `mode`, `modes`, `basis` and `confidence`. There are at most 12 states per node (3 modes plus "entry", times the 3 entry-version values), so this is cheap. A bounded witness search could otherwise miss a longer path that reaches the operation in a more privileged mode.
- The diff (§2.5) re-runs the same fixpoint with the least privileged plausible values of unverified assumptions, and uses `modes` from that run.
- **Witness search:** a breadth-first search over the same state space, visiting neighbors in sorted edge-ID order. It **stops** after K paths per (agent, target, op); it never enumerates every path and truncates afterwards.
- **Path order:** first the shortest path whose final operation runs in the reach entry's `mode`, then the shortest path overall (if different), then further paths by (length, edge-ID sequence).

## 6. Confidence and coverage

### 6.1 Confidence labels

| Label | Assigned when | Example |
|---|---|---|
| `declared` | Read directly from metadata or code. | Flow `recordDeletes` on `Case`; a `SELECT … FROM Lead` literal. |
| `inferred` | Derived by a documented deterministic rule. | Constant-folded dynamic SOQL; a config-declared `input:web-to-lead → object:Lead`. |
| `ai-resolved` | AI proposed it **and** all deterministic checks passed (Milestone 9 only). | A resolved `Database.query(q)`. |
| `unbounded` | Could not be resolved. | An action target type or Flow action call type that isn't analyzed (it may also send data out, §6.2); `Database.query(param)`; `Type.forName(x)`; missing source (managed package); a tree-sitter parse error; a generic standard action. |

- **Path confidence** is its weakest edge (`unbounded` < `ai-resolved` < `inferred` < `declared`).
- **Finding confidence** is the weakest of its evidence paths.
- **`unbounded` edges** point to an `unbounded` node and are treated as worst case. In user mode, the edge reaches everything the identity can do. In system mode, it is reported as an **unbounded escalation**: no object list, flagged by R7 and counted in R1.

**A Flow target with no source (rev 9).** The reason says which case it is, decided from `FlowDefinitionView` rows, matched on the full name (`namespace__ApiName`). The query result must be complete.

| Case | How it is told apart | Reason | Extra |
|---|---|---|---|
| The referenced Flow doesn't exist | no `FlowDefinitionView` row | `unbounded`: `target missing` | **Its own report warning:** the action would also fail at runtime |
| It exists and is managed | a row whose `ManageableState` is a value other than `unmanaged` (observed: `installed`), and no retrieved source | `unbounded`: `managed: source not readable` | Context from `RunInMode` (§5.1) |
| It exists, is unmanaged, but wasn't retrieved | a row with `ManageableState = unmanaged`, and no retrieved source | none | **The scan fails:** an extraction error (§2.7). The error lists the Flow API names |

A row with an empty `ManageableState` and no source can't be classified, so the scan also fails. In both cases the error **lists every affected Flow's API name**, sorted, so the user knows what to check. A managed Flow whose source **is** retrieved is parsed like any other. Whether `FlowDefinitionView` can hide Flows from the extracting user is **[verify, C19]**; until then, `target missing` means "not listed in `FlowDefinitionView`", and the warning says so.

### 6.2 Coverage

- A **site** is one place in reachable logic that can touch data or the outside world: an action target, a Flow element (lookup, create, update, delete, subflow or action), an Apex SOQL/DML/callout/call/dynamic site, a parse-error region, or (Planned) a prompt template reference.
- Only sites in logic reachable from an agent count.
- A site is **resolved** if all its outgoing edges are `declared`, `inferred` or `ai-resolved`. Otherwise it is **unresolved**.
- An agent action or Flow action call of a type that isn't analyzed (D-038) is one unresolved site, treated as the worst case: it may read or change any object, and may send data out of the org, to one shared `unbounded:unknown-destination` node. That possible send isn't a reach `send` entry, so R6 and R4 don't fire for it; R7 says so. Each is also listed in `coverage.notAnalyzed` (`site, file, line, owner, kind, actionType, label, target`), so reports can say "2 actions not analyzed: 1 Prompt template, 1 External Service".
- Coverage is **stored as integers**, `{ "resolved": n, "total": m }`, per agent and overall, with the full unresolved list (`site, file, line, reason`). The percentage is derived only when rendering (HTML, CLI, and the Planned Markdown), so floats never appear in the JSON or the golden files. Coverage is shown in every output.

## 7. Output schema (`schemaVersion: "0.4.0"`)

The JSON Schema file (`src/blast_radius/schema/report.schema.json`) is the single source of truth for this shape. The explorer only reads the JSON embedded in the page. The example below is abridged from the sample's report (`tests/golden/sample-report.json`).

```jsonc
{
  "schemaVersion": "0.4.0",
  "tool": { "name": "blast-radius", "version": "0.1.0" },
  "run": { "asOf": "2026-12-01", "redacted": false },     // asOf: see §8; redacted stays false until --redact (Planned)
  "snapshot": { "orgId": "local-sample", "apiVersion": "68.0", "contentHash": "sha256:…", "source": "local",
                "synthetic": ["agent:Lab_Agent", "agent:Order_Help_Agent", "flow:Get_Order_Status"] },
  "scope": {
    "agentTypes": ["service"],
    "notes": ["Object-level access is an upper bound: record-level sharing is not evaluated in v0.1.", "…"],
    "assumptions": { "AGENT_RUNTIME_CONTEXT": { "value": "systemWithoutSharing", "verified": false, "source": "SOURCES C5" } },
    "notAnalyzed": [{ "agent": "agent:HR_Helper", "reason": "…" }],   // agents not analyzed (Employee Agents, unknown types)
    "inactive":    [{ "agent": "agent:Sample_Service_Agent", "version": "v1", "reason": "inactive version" }],
    "config": false,                                       // whether --config was given
    "rules": [{ "rule": "R1", "name": "System-mode escalation", "status": "found", "findings": 12 }, "…"],  // found | nothingFound | needsConfig
    "rulesEvaluated": ["R1", "R2", "R3", "R6", "R7", "R8"],
    "rulesNotEvaluated": ["R4", "R5"]
  },
  "agents": [
    { "id": "agent:Sample_Service_Agent", "analyzed": true, "activeVersion": "v2",
      "identities": ["identity:agent-user:Sample_Service_Agent"],
      "summary": { "delete": 1, "write": 2, "read": 3, "escalations": 9, "lowerBound": true, "unboundedSteps": 1,
                   "untrustedToOutbound": null, "coverage": { "resolved": 32, "total": 33 } },
      "edgeModes": { "creates|apex:AuditLog|object:Agent_Audit__c|L25": ["systemWithoutSharing"], "…": [] } },
    { "id": "agent:HR_Helper", "analyzed": false, "notAnalyzedReason": "…" }
  ],
  "nodes": [ /* Node[], sorted by id */ ],
  "edges": [ /* Edge[], sorted by id */ ],
  "reach": [ /* Reach[], sorted by agent, target, op */ ],
  "paths": [ /* Path[], sorted by id */ ],
  "findings": [
    { "id": "R2:agent:Lab_Agent:object:Case:D",            // stable: rule + agent + key
      "rule": "R2", "severity": "high", "confidence": "declared",
      "agent": "agent:Lab_Agent", "agents": ["agent:Lab_Agent"], "identity": "identity:agent-user:Lab_Agent",
      "subject": "object:Case", "title": "Agent can delete Case records",
      "explanation": "…plain English…", "dependsOn": [],  // unverified assumptions it rests on
      "paths": ["p:3f2a…"], "grantedBy": ["Support_Agent_Access"],
      "suppressed": null,                                  // always null: suppressions are Planned
      "fix": { "summary": "…",
               "permissionDiff": null } }                  // R3: { "incomplete", "unboundedUserModeSites", "items": [{ "permissionSet", "via", "object", "permissions", "action": "remove" | "review", "stillGrantedBy" }] }
  ],
  "warnings": [{ "code": "snapshot-not-from-org", "message": "…" }],
  "coverage": { "overall": { "resolved": 36, "total": 38 },
                "perAgent": { "agent:Sample_Service_Agent": { "resolved": 32, "total": 33 } },
                "unresolved": [{ "site": "apex:RecordSearch#L33:data:R:", "file": "…", "line": 33, "reason": "…" }],
                "notAnalyzed": [{ "site": "…", "file": "…", "line": 24, "owner": "action:Order_Help_Agent.Orders.TrackOrderShipment",
                                  "kind": "agentAction", "actionType": "externalService", "label": "External Service", "target": "Shipping_Tracker" }] },
  "agentUsers": [ /* per agent user: agents, permission sets and their kinds (setKinds), every way each grant is used, the Salesforce-provided sets that give it (platformGrantedBy), the least-privilege diff */ ],
  "map": { /* the org map's layout and every word on the page (D-032) */ }
}
```

**Planned:** with `--redact`, `snapshot.orgId` becomes `"REDACTED"` and identity `username`/`userId` attributes become pseudonyms.

Output rules:
- Arrays are sorted by stable keys, and object keys are emitted in sorted order.
- No wall-clock timestamps. `run.asOf` is a date the caller supplies, not the run time.
- No absolute paths: every `file` value is relative to the snapshot root.
- Any change to this shape bumps `schemaVersion` and adds a `CHANGELOG.md` entry.

## 8. Project config: `blast-radius.config.json`

Optional, read from `--config <path>` (rev 17: not from the current directory, so a scan's output never depends on where it is run; D-034). It is validated at load time against `src/blast_radius/schema/config.schema.json` (a public input, like the manifest). The sample org ships its own at `samples/vulnerable-org/blast-radius.config.json`.

```jsonc
{
  "configVersion": 1,
  "sensitiveFields": {
    "add":    ["Case.Internal_Notes__c"],
    "remove": ["Lead.Description"]
  },
  "untrustedInputs": [
    { "object": "Lead", "field": "Description", "source": "web-to-lead" }   // field optional = whole object
  ],
  "suppressions": [                                       // Planned: a config with suppressions fails the scan
    { "findingId": "R6:agent:Sample_Service_Agent:endpoint:namedCredential:Billing_API:send",
      "owner": "security-team", "reason": "Approved integration, ticket SEC-123", "expires": "2027-03-31" }
  ],
  "failOn": "high",          // Planned (0.2.1 only warns): severity threshold for a non-zero exit
  "redact": false            // Planned (true fails the scan): default for --redact
}
```

- 0.2.1 reads `sensitiveFields` and `untrustedInputs` for R4 and R5. **Planned:** `untrustedInputs` creates `input:<source>` nodes with `feeds` edges (confidence `inferred`, reason "declared in config").
- **Suppressions (Planned):**
  - A suppressed finding stays in the report, marked `suppressed`, and is excluded from `failOn`.
  - An expired suppression stops applying, and a warning is added to the report and printed.
  - Expiry is evaluated against `run.asOf`, which defaults to today's date and can be set with `--as-of <YYYY-MM-DD>`. So the same snapshot, config and `asOf` always give the same output, and golden tests pin `--as-of`.
- Command-line flags override config values.

## 9. Determinism and tests

- **Canonical JSON writer:** sorted keys, fixed indentation, `\n` line endings, trailing newline, UTF-8.
- All collections are sorted by stable IDs before writing. Searches visit neighbors in sorted order.
- Hashes (`contentHash`, path IDs) use SHA-256 over canonical JSON or normalized file bytes (line endings normalized), excluding `extractedAt`.
- **Path length (rev 13):** `tests/test_paths.py` fails if any tracked path, or any new path that isn't ignored, exceeds 160 characters (D-026).
- **Primary gate: the answer-key test.** The findings for the sample snapshot must match `samples/vulnerable-org/expected-findings.json` exactly, including the findings that must *not* appear.
- **Golden files:** byte-for-byte expected outputs for the sample snapshot are also kept. They change only through an explicit `pytest --update-golden` run, and their diffs are reviewed like code.

## 10. Code layout

```
pyproject.toml           # uv-managed; console script "blast-radius"
scripts/scrub_sample.py  # command line for the sample scrub (D-024)
scripts/build_fixtures.py  # parser fixtures from the local recon retrieve
src/blast_radius/
  cli.py                 # argparse, command dispatch, exit codes
  pipeline.py            # runs the stages; each reads the previous stage's JSON files from <out>/work
  common.py              # errors, canonical JSON, hashing, schema validation, stage files
  config.py              # loads and validates blast-radius.config.json (§8)
  report_text.py         # wording shared by the rules and the report
  scrub.py               # decode, replace, re-encode, identifier checks (D-024)
  extract/               # snapshot loader; sf.py (the read-only sf runner), records.py (queries), retrieve.py
  org_snapshot.py        # builds a snapshot from an org: records, then metadata round by round
  parse/                 # agents, logic (Flow), apex (the only tree-sitter user), identity, xml; Planned: prompt, inputs
  graph/                 # build, reach, witness paths, coverage
  rules/                 # r1_system_mode.py … r8_shared_user.py; RuleInput and finding() in __init__.py; usage.py (least-privilege diff)
  report/                # html (inlined JS/CSS), map layout, view text; Planned: markdown/mermaid
  ai/                    # Milestone 9 (Planned)
  schema/                # the JSON Schemas only: manifest, config and report
tests/                   # unit tests + small fixtures; answer-key and golden tests against samples/
fx/real/                 # local-only real-format fixture, gitignored (D-031)
tests/fixtures/synth/    # SYNTHETIC deep-layout fixture, built from code (D-031)
samples/vulnerable-org/
  sfdx-project.json, force-app/   # synthetic sample org (its own SFDX project)
  snapshot/                       # committed offline snapshot
  blast-radius.config.json        # sample config
  expected-findings.json          # answer key
samples/runtime-context-probe/    # separate SFDX project for the §11 experiment (D-022)
  force-app/, scripts/precheck.py # probe objects, Flow, permission set; read-only pre-checks
docs/
```

**One-command demo, no clone needed (Planned):**

- The sample snapshot and its config are shipped as **package data**: the build copies `samples/vulnerable-org/snapshot/` and `blast-radius.config.json` into the wheel, so there is one copy in git.
- **Planned:** `uvx blast-radius demo` runs the full pipeline on that bundled snapshot, writes the report to `./blast-radius-demo/`, and prints the path to the HTML file.
- From a clone, the same result is `uvx blast-radius scan --snapshot samples/vulnerable-org/snapshot`.
- The PyPI name must be checked before Milestone 10.

## 11. Changes to the milestone plan

- **Milestone 1:**
  - **The demo agent is `Sample_Service_Agent`** (`agent:Sample_Service_Agent`), already created in a Developer Edition org used only for this project (rev 9). It was built in the current builder (Agent Script).
  - **Milestone 1, in order:**
    1. Write `scripts/scrub_sample.py` (D-024). It prints every replacement (file, field, reason), and `docs/SAMPLE_ORG.md` records that log (rev 12).
    2. Save the Milestone 3 fixtures (below) from the recon retrieve in `out/m1-recon/`, with the template text replaced. **Nothing is published until they are saved.**
    3. Write the sample metadata as deploy input: Apex classes, Flows (including `Get_Case_Status` with `runInMode = UserMode`), custom objects and fields, and the config file. **Before editing the Agent Script, retrieve the authoring bundle, `Bot` and `BotVersion` again** (read-only, into `out/`) and edit that copy, so builder changes made in the org aren't overwritten by the older recon copy.
       - The `Support_Agent_Access` permission set grants the agent user **explicit** Flow and Apex class access, as best practice, so R3 has something to check. Whether the runtime enforces it is still [verify], and it never removes reach.
    4. Edit the agent's Agent Script: **write our own short instructions and descriptions for every subagent, including the 4 structural ones, and replace any template text in the system and config blocks** (and any other block), so the text we publish, and later retrieve, is ours. This also rewords the template text in `Bot` and `BotVersion` (rows 1–5 in `docs/SAMPLE_ORG.md`; rev 12). Keep the channel context variables and reword their descriptions. Delete a conversation variable only if nothing remaining uses it. Keep labels, the agent name and identifiers. In the same edit, **remove the 7 default topics that have actions, keep the 4 structural ones** (`agent_router`, `escalation`, `off_topic`, `ambiguous_question`), and add our topics and actions. No separate UI clicks.
       - Why: the 7 topics' 20 Flow actions target managed Flows whose source can't be read, which would swamp coverage and R7. Their standard action `streamKnowledgeSearch` would make the least-privilege diff incomplete.
    5. Apply the per-running-user diff change to §2.5 and D-014 (approved in the Milestone 1 plan review).
    6. Print the deploy and publish commands. **A person runs them;** the project's tooling never deploys or publishes.
       - (rev 13) The sample's authoring bundle is `aiAuthoringBundles/Sample_Service_Agent/`, because `sf agent publish` looks for a local bundle folder named after the agent's developer name (SOURCES C24). The bundle from the builder, `Sample_Service_Agent_1`, stays in the org, linked to v1.
       - (rev 13) Publishing is done from a gitignored copy that holds the real agent username, with `--skip-retrieve`, so no publish output lands in the tracked sample.
    7. After the publish, retrieve again (read-only) and scrub. **The committed sample is whatever comes back,** scrubbed, with these limits:
       - (rev 14) The sample scrub's fixed exclusion rule drops the action schema files, `genAiPlannerBundles/*/localActions/*/*/{input,output}/schema.json`, and its log lists every dropped file (D-024, D-026). The planned parser doesn't read them, and `fx/real/` keeps real examples.
       - (rev 14) Standard objects are retrieved only so that the permission set comes back with its object and field entries. Their definitions aren't part of the sample.
    - **Template text in `Bot` and `BotVersion`** (rev 12; fields listed in `docs/SAMPLE_ORG.md`): nothing is edited in the builder. The Agent Script edit in step 4 rewords it; that the publish regenerates these fields from the script is **[verify]**, and step 8 checks it. The platform-generated `AgentScriptInternal_*` descriptions can't come from the script, so the scrub replaces them with a neutral placeholder.
    8. **Check that no template text came back:** compare the free text in the new retrieve, decoding base64, with the recon copy in `out/m1-recon/`. Some of it, for example in `Bot` and `BotVersion`, may not come from the Agent Script **[verify]**. Report anything identical and stop for a decision. Keep `out/m1-recon/` until this check has passed.
  - **`Lab_Agent`, the second agent for R8 (rev 14):**
    1. Create it in the builder, running as the **existing** agent user, and **doesn't publish**.
    2. Retrieve it (read-only, into `out/`; the retrieve holds template text and stays there) and replaces the script with our own text and one action.
    3. Publish it. Then retrieve, scrub and runs the template-text check, as for the first agent.
    - If the builder doesn't allow an existing user, R8 is covered by a fixture.
    - **Decided (rev 16):** retrieving `Lab_Agent` timed out, so R8 is covered by a SYNTHETIC fixture, `tests/fixtures/shared-user/`. Open item: retry the retrieve. No more org retries in Milestone 1.
  - Whether the org also offers the older (planner-style) builder is to be checked in the org. If it doesn't, planner style is covered by a fixture.
  - Create `samples/vulnerable-org/` as its own SFDX project (`sfdx-project.json` with `sourceApiVersion` 68.0), and make the root the Python package. The unused root SFDX/LWC template (empty `force-app/`, `config/`, `manifest/`, `scripts/`, `package.json`, ESLint/Jest/Prettier/Husky config) was already removed on 2026-11-29.
  - Add `LICENSE` (Apache-2.0).
  - **Optional (rev 8): an experiment to settle `AGENT_RUNTIME_CONTEXT`** (the context the Agentforce runtime invokes actions in). It does not block Milestone 1; without it the constant stays `systemWithoutSharing` for reach and `user` for the diff. A `DefaultMode` flow inherits the context, so the flow shows it directly. The probe is its own SFDX project, `samples/runtime-context-probe/` (D-022), and the full procedure is in `docs/SAMPLE_ORG.md` Part 1.
    1. **Setup.**
       - Two synthetic objects: `Probe_Open__c` (org-wide default **Public Read Only**) and `Probe_Private__c` (org-wide default **Private**).
       - Each has one record, owned by the admin.
       - The agent user has **no** object permission on either.
       - A temporary action on the agent runs the `DefaultMode` Flow `Probe_Runtime_Context`. It counts both objects and outputs `runningUserId` plus each count and fault message.
    2. **Pre-checks** (read-only SOQL plus a metadata retrieve; `samples/runtime-context-probe/scripts/precheck.py`). The agent user must have:
       - no View All Data or Modify All Data
       - no permission of any kind on either probe object
       - no role
       - and `Probe_Private__c` must have no sharing rules

       Any failure stops the experiment.
    3. **Step 1: user or system?** The open record can't be hidden by sharing, so only a missing object permission can hide it.
       - Open count ≥ 1 → a system context.
       - Count 0, or an access fault → `user`.
    4. **Step 2: with or without sharing?** Only if step 1 found a system context.
       - Private count ≥ 1 → `systemWithoutSharing`.
       - Count 0 → `systemWithSharing`.
    5. Record the result in SOURCES C5 as "empirically verified", with the API version and date, and set `AGENT_RUNTIME_CONTEXT` to match.
       - If the result is invalid or inconclusive, the constant stays `systemWithoutSharing`, and answer-key entries that depend on it are tagged `dependsOn: AGENT_RUNTIME_CONTEXT`.

    A person runs the deploy, the assignments, the record creation and the agent conversation (read-only rule). Afterwards the probe topic is removed from the agent, so the probe never appears in the sample answer key.

    **Evidence rules for this experiment:**
    - **Judge the result by the action's output, never by the agent's chat reply.** The model can paraphrase or invent answers. Use the action output in the preview trace or transcript, or the debug log.
    - **Confirm who ran the action.** A debug log trace on the agent user must show the Flow running **as the agent user**, and the Flow's `runningUserId` output must match the agent user's Id. If the preview ran as the logged-in admin, the result is **invalid**. Repeat the test through the deployed channel (for example the messaging test page).
    - **An action that never started is not evidence of `user` mode.** The interview must appear in the log.
    - **Tooling:** `sf agent preview --use-live-actions --apex-debug --output-dir <dir>` saves transcripts and Apex debug logs. It changes nothing in the metadata but talks to the live agent, so it is run by hand, never by the project's tooling.
    - **Record in SOURCES C5:** the channel used, the API version, the date, and the debug-log lines that prove which user ran the action and what the result was.
  - **Apex sharing variants in the sample:** one class each with `with sharing`, `without sharing` and `inherited sharing`, plus undeclared classes at an old (≤ 66.0) and a new (≥ 67.0) API version, **an undeclared class at API ≤ 66.0 that extends an undeclared class at API ≥ 67.0** (expected: `systemWithSharing`, rule 2), and **an undeclared class at API ≤ 66.0 that extends a `without sharing` parent at API ≥ 67.0** (expected: `systemWithoutSharing`, rule 1 takes precedence). At least one is invoked directly by an action (entry point), and at least one is called from a Flow. The answer key covers all of them.
  - The sample ships `blast-radius.config.json` declaring the Web-to-Lead input on `Lead`.
  - **The safe control Flow `Get_Case_Status` uses User Context–Enforces User Permissions** (API 68.0), so it runs in `user` mode whatever `AGENT_RUNTIME_CONTEXT` is, and its answer-key entries carry no `dependsOn` tag (rev 8). Its `runInMode` is `UserMode`. The value is verified (SOURCES C18) from the official Flow metadata page, and the retrieved `.flow-meta.xml` shows it. The Flow Builder label check is skipped (rev 16).
- **Milestone 2:**
  - Confirm C10 (retrieve limits) in a browser first. **Not done:** the page refuses automated fetches and no browser was available; retrieves are kept to 200 components, far below the stated limits.
  - Query `FlowDefinitionView` and `FlowVersionView`, and check per-file retrieve states (§2.1). **Built** (rev 20).
  - `--redact` (Planned) reuses the scrub logic, so there is one implementation (D-024).
- **Milestone 3:**
  - First confirm C2, C4, C11 and C16 in a browser.
  - Implement active-version selection and the "not analyzed" listing (§4.1).
  - Implement the agent sources table, local-name node IDs and unlinked authoring bundles listed as info (§2.2, §3.1, D-023). The sample org's extra bundle `Ruby_1` is a real example (seen in the org's agent list; not yet retrieved or checked).
  - Detect unpublished changes by comparing structure (§2.2; proposed, rev 15). Unit fixtures cover equal sets, a differing target, an added or removed action, a missing authoring bundle and a script that can't be parsed completely.
  - Support the `standardInvocableAction://` scheme. Any unrecognised scheme or target type gives an `unbounded` edge with a warning.
  - Classify Flow targets without source (§6.1).
  - **Fixtures** (saved in Milestone 1):
    - **Revised 2026-12-03 (D-031):** `fx/real/` is local-only and gitignored, and `tests/fixtures/synth/` is fully synthetic, built from code. The two items below describe the earlier plan.
    - **`fx/real/`** (rev 13; was `tests/fixtures/real-format/`): one default topic (`CaseManagement` with its actions, including `streamKnowledgeSearch`), scrubbed and trimmed, labelled "retrieved from a Developer Edition org, scrubbed; template text replaced with placeholders". It is real output for the managed-target and `standardInvocableAction` cases.
    - **A `target missing` variant, labelled SYNTHETIC,** kept outside the real-format fixture, in `tests/fixtures/synth/` (rev 13): a copy of the `CaseManagement` fixture with one action pointed at a Flow that doesn't exist, in every file that names the target (including the base64 ones), and with no `FlowDefinitionView` row for it.
    - **Salesforce's template text is not republished.** All free text the template authored (instructions, descriptions, messages) is replaced with placeholders, in XML, Agent Script, action schemas and the base64 files, which are re-encoded so they stay consistent. API names, labels, targets and structure stay.
    - **As built:** `scripts/build_fixtures.py` writes both. The real-format fixture also keeps the `agent_router` block, reduced to its transition to `CaseManagement`, because it is the script's `start_agent` and the graph's initial node. It includes the `BotDefinition`, `BotVersion`, `FlowDefinitionView` and `FlowVersionView` rows the topic needs, with made-up record IDs. Rows hold only the fields Salesforce returned for the recorded queries; `FlowVersionView.FlowDefinitionViewId` links a version to its `FlowDefinitionView.DurableId`. The record file layout may change when Milestone 2 defines the snapshot format.
  - Open: how to pick the authoring bundle when only authoring bundles exist and there are several (C16).
- **Milestone 4:**
  - Before parsing Apex, do the tree-sitter-sfapex install spike (D-005) and confirm inline SOQL/SOSL parsing (SOURCES C14). The spike also covers `WITH SYSTEM_MODE`, `WITH USER_MODE` and `as system` / `as user` DML.
  - **Apex access modes (rev 14, §5.1):**
    - The parser records each file's `apiVersion`, and for each database operation which explicit mode it states, if any. It detects the **system-mode** signals (`WITH SYSTEM_MODE`, `as system`, `AccessLevel.SYSTEM_MODE`) as well as the user-mode ones.
    - `WITH SECURITY_ENFORCED` in a class at API 67.0 or later gives a report warning.
    - Stage 3 carries the Apex entry version in the fixpoint state (§5.1, §5.3).
    - Unit fixtures cover: each explicit signal on both sides of 67.0; no explicit mode at 66.0 and at 67.0; mixed-version chains in both directions, with reach and diff results; and `WITH SECURITY_ENFORCED` at 67.0.
    - The sample has no operation without an explicit mode in a class at API 67.0 or later, so only these fixtures cover the new default and the mixed-chain rule.
    - **Accepted (rev 15):** an access level that isn't a literal (for example a variable passed to `Database.query`) gives `modeRule: "unknown"`: reach takes the node's context and the diff takes `user`. Unit fixtures cover it on both sides of 67.0.
  - **Flow parser `runInMode` handling (rev 8):** one mapping table in `parse/flow` from `runInMode` value to `contextRule`. It holds the three known values, plus the Enforces User Permissions value once C18 records it. The parser also reads the flow's `apiVersion`, for the API 68.0 condition.
    - Any other value is kept verbatim in `facts/logic.json` as `runInMode` with `contextRule: "unknown"`. Stage 3 resolves `unknown` per §5.1 and adds a report warning.
    - Unit fixtures cover each known value, `UserMode` below API 68.0, and an unrecognised value.
    - Managed Flows without source take their context from `FlowVersionView.RunInMode` (§5.1). Unit fixtures cover each row of that table, including empty.
    - Check whether managed Apex needs the same `managed: source not readable` handling.
- **Milestone 6:** write the platform-grant decision record (§2.5), implement the standard-set rule (D-025, including how the report schema marks such a fix), and cover standard sets, profile grants, platform grants, the incomplete diff and standard actions with unit fixtures. **Done in Milestone 2 (rev 21, D-043)** except standard actions.
- **Milestone 7 (security requirements, rev 15):**
  - Every string that comes from metadata is escaped in the HTML.
  - The embedded JSON can't break out of its script tag.
  - A strict Content-Security-Policy: `default-src 'none'`, scripts and styles allowed by hash, no connections.
- **Milestone 8:** add `blast-radius demo` and the package-data build of the sample snapshot (§10).
- **Milestone 9:** follows §2.3 and D-012.
- **Later milestone (proposed, not v0.1):** automatic detection of untrusted inputs: Web-to-Lead, Email-to-Case, and guest-user create/edit access (SOURCES C12, deferred).
- **Milestone 10 (security requirements, rev 15):** CodeQL, Dependabot, secret scanning, OpenSSF Scorecard, the OpenSSF Best Practices badge (passing level) and PyPI Trusted Publishing.
- **Before Milestone 10:** check that the PyPI package name is free.
- **Security and architecture checks (rev 15, D-027; plan only so far).** They come before more code is written: they are built with the dev tools at the start of Milestone 2, before its other code.
  1. Ruff's `S` rules; `pip-audit`; `gitleaks` with a custom rule for org IDs (`00D…`) and generated agent usernames.
  2. `import-linter` contracts: only `parse/apex` imports tree-sitter; only `extract` and `ai` run `subprocess`; only `extract` runs `sf`; `rules` never import `extract`.
     - **Approved (rev 16):** only `extract` and `ai` may run subprocesses (the AI resolver starts `claude`, D-012), and only `extract` may run `sf`. An import contract sees imports, not which program is run, so the `sf` rule gets its own test. The network test's limit (item 3) is accepted.
  3. A test that blocks network access during a scan. It is added as soon as there is a scan to run. It covers a scan from a snapshot: a live extraction reaches the org through `sf` by design, and blocking this process's network wouldn't see a child process.
  4. `SECURITY.md` (at the repository root, where GitHub shows it; built 2026-12-03): the threat model (report XSS, path traversal and zip slip, subprocess, ReDoS, XXE, prompt injection), each mitigation and its test, and how to report a vulnerability. A mitigation whose code doesn't exist yet is listed as planned, with its milestone.
  - Each new dependency gets its record in `DECISIONS.md` when added (D-004).
  - **The first commit, at the end of Milestone 1, comes before these tools.** Its gate stays the identifier scan.
  - **Built (2026-12-03, D-029):** items 1, 2 and 4 and the network guard, in the pre-push hygiene pass. The `sf` test of item 2 is built with extraction (rev 20): `tests/test_extract.py` checks that the runner refuses every command and flag outside its read-only allow-list.
  - **Wording, in force now:** docs and the README never claim "compliant" or "certified". They say "checked with" or "mapped to", with links.

## 12. Resolved questions (from Revision 1)

1. **Repo layout:** approved. The root template was removed on 2026-11-29; the sample SFDX project is created in Milestone 1 (§11).
2. **Packaging:** a standalone Python CLI installed with `uv`, calling the installed `sf` CLI (`sf … --json`). No `sf` plugin in v0.1 (D-003).
3. **License:** Apache-2.0 (D-015). Added in Milestone 1.
4. **Flow `DefaultMode`:** conservative constant plus a Milestone 1 experiment (§5.1, §11).
5. **Apex parser:** tree-sitter-sfapex (D-005).
