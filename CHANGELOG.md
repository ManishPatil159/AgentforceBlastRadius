# Changelog

All notable changes to this project are documented here. Output schema changes always bump `schemaVersion` and get an entry.

## Unreleased

### Changed
- **Subagents, not topics:** the report and docs use Salesforce's current name for agent topics, which it renamed to subagents as of April 2026 (SOURCES C33). An agent's subtitle reads "2 actions in 1 subagent", and the details of an action that isn't analyzed say "Subagent: <name>". The metadata still says `localTopics`, so the output schema is unchanged: node type `topic`, its IDs (`topic:<Agent>.<name>`) and the edge type `hasTopic` stay as they are.

## 0.2.1 - 2026-12-07

Windows: `scan --org` and `extract` work from temporary folders whose path has `é`, `'`, `&` or `(`, or is long, and leave nothing behind.
Retrieved files are no longer silently skipped when their path passes 260 characters; every file is read.

### Fixed
- **Windows: temporary folders with `é`, `'`, `&` or `(` in their path** (for example under a user name like `José O'Brien & (Co)`). `scan --org` and `extract` start the Salesforce CLI's own `node.exe` directly when its install layout is known (the Windows installer, preferring its bundled Node and any update under `%LOCALAPPDATA%\sf\client`; npm installed globally), so no `cmd.exe` reads the arguments; an `.exe` shim (Volta) needs none either. The allow-list and arguments are unchanged. If no known layout matches, the strict check stays, and its error names the temporary folder and suggests `set TMPDIR=C:\temp` (D-040).
- **Windows: scans from a long temporary folder** failed at the end with `WinError 145` ("The directory is not empty") when a retrieved file's path passed 260 characters, and Python's file listing skipped such files without an error (an action's schema could be missing). Temporary folders now have 8-character random names and the retrieve's output folder is `o`, so from a typical temporary folder the deepest path stays around 170 characters; files inside temporary folders are read in Windows' extended-length form (`\\?\C:\...`), and a folder that plain removal can't remove is removed that way. A folder that still can't be removed fails the scan, since it may hold org data. A test scans from a temporary folder padded to 150 characters and checks that every file was read and nothing is left behind.

### Changed
- Docs: ARCHITECTURE §2.5 describes the rules as built (`RuleInput`; R3 and R8 per agent user, the others per agent) and §10 lists `pipeline.py`, `common.py`, `config.py` and `report_text.py` (Revision 24). SOURCES C9 and C28: the 0 rows `PermissionSetGroupComponent` returned on 2026-11-29 came from the same org and group as the 3 rows of 2026-12-05; that query's `ORDER BY PermissionSet.Name` dropped them. Whether a group's own permission set reflects its muting set stays open.
- CHANGELOG 0.2.0: the D-044 entries use D-045's wording (managed Flows labelled by namespace, the current fix text, the headline note) and the final page height.

## 0.2.0 - 2026-12-07

Connects to any org read-only: `blast-radius scan --org <alias>` builds the snapshot with the Salesforce CLI through an allow-list of read commands and scans it.
Separates editable grants from Salesforce-provided ones: R3 advises only what the org can change, and each Salesforce-provided set gets one summary.
Readable reports for real orgs: a managed Flow, a class without source or an action target that isn't analyzed is one node and one finding, however many actions use it, and traces show what it may also reach.

### Added
- **Connect to an org with the Salesforce CLI** (Milestone 2): `blast-radius scan --org <alias|username> [--agent NAME ...] [--keep-snapshot]` builds a snapshot from the org and scans it; `blast-radius extract --org … --out DIR` builds the snapshot only. There is no default org.
  - Records: the agents (`BotDefinition`, `BotVersion`), their agent users (from `BotDefinition.BotUserId`), those users' assignments, permission sets (with each group's members and the profile-owned set), object and field permissions, permission set groups, group components, muting sets and the org's namespace. Queries run in chunks, and a result the CLI cut short is split or fails, never kept (D-041).
  - Metadata: each agent's `Bot`, active version and planner bundle, then every Flow and Apex class it reaches that the org owns, round by round. A class that can have subclasses or implementations brings in every class the org owns. Managed or missing Flows and classes are listed and treated as the worst case; a managed Flow gets its `FlowDefinitionView` and `FlowVersionView` rows (D-042).
  - Read-only by construction: every `sf` call goes through one runner whose allow-list holds `org display`, `data query`, `project retrieve start` (into a temporary project) and `version`; anything else raises before it runs. Arguments are checked for shell characters, and the CLI's telemetry is turned off for these calls (D-040).
  - The snapshot and an org scan's reports hold org data: the output folder must be new or empty, and the command warns.
- Snapshot manifest: optional `sfCliVersion` (the Salesforce CLI that wrote an extracted snapshot). `snapshotFormat` stays 1; older snapshots still load.
- docs/SNAPSHOT.md lists three more record files the extractor writes: `PermissionSetGroup`, `PermissionSetGroupComponent` (optional; read to find groups made only of Salesforce-provided sets, D-043) and `MutingPermissionSet` (not read yet).

### Changed
- **Steps and targets** (D-045): the headline note ("<n> steps the tool can't analyze may also read, change or send data"), the figure ("<a> / <b> steps analyzed · <n> not: <x> managed Flow, <y> standard action, <z> runtime query"), the shared box ("From <k> targets"), the footer and the CLI summary use one vocabulary.
- **Managed Flows** are labelled "Managed Flow · <namespace> namespace"; the drawer says that no package name suggests a Salesforce template (unverified). A managed Flow, or a class without source, may also send data out (a line to Unknown destination; R7 says so). More than three of one agent's managed Flows (or standard action targets) are one box that expands and collapses, kept in the URL hash; its drawer lists each with its topics, run mode and evidence. The grouped fix card is plural and counts actions.
- **Possible reach in traces:** a trace from a box, an agent, an operation icon or a legend operation also shows, dashed at reduced emphasis, the unresolved lines that may take part, the shared Not analyzed box and the boxes above them; known paths stay fully lit. The status line counts both ("1 path deletes Case · 17 targets not analyzed may also").
- The mode bar is captioned "Data connections (<total>)"; the figure reads "<a> of <b> known data connections bypass permissions". Fix cards align their content to the top, and a card for a target several actions use says "<n> actions in <file>" (the lines are in its drawer).
- **Map interactions:** an operation icon traces every path with that operation to that object; an operation in the legend shows only the lines that do it; both are buttons with 44 px hit areas, in the status line with Clear, and in the URL hash. Lines into the shared Not analyzed box carry no icons; the box shows its operations once. The details drawer stays in the viewport and opens at its top.
- The page turns its fades off when the browser asks for reduced motion; the showcase screenshots are taken that way, so a trace is never captured mid-fade.
- A target's drawer shows the record types its actions' schemas take or return ("Takes a Contact (from the action's input schema)"), display only.
- **Output schema `0.4.0`** (D-044): node type `unresolvedTarget` (`target:<type>:<name>`), and `coverage.unresolved[].target`.
- **A real org's template agent on one page** (D-044): a managed or missing Flow, a class without source, or an action target that isn't analyzed is one node, whatever actions use it. R7 reports each target once, listing its actions and topics; R1 fires on a managed Flow only when its recorded run mode is system; R2, the headline and the key figures use declared and inferred reach only, and steps not analyzed get their own line ("<n> steps the tool can't analyze may also read, change or send data."). The headline capitalises only its first letter and joins up to three clauses.
- **Map:** one logic box per target, its top line listing the topics that use it; one shared "Any object · Not analyzed" box with one permission box (a query built at runtime keeps its own); managed Flows labelled "Managed Flow · <namespace> namespace" with their recorded run mode and the fix "Managed Flow from the <namespace> namespace, without readable source: confirm the agent needs it, or replace it with your own Flow in user mode.", never the runtime-target advice; object boxes say "Object · 21 fields"; one fix card per namespace ("Confirm the agent needs its <n> managed Flows (<namespace> namespace)"); the coverage footer is grouped by kind of target, with counts. Permission box text no longer runs past the box. On the sample org, the full report goes from 7,318 px to 2,577 px and from 68 findings to 37.
- `tests/fixtures/template-agent/` (SYNTHETIC, `scripts/build_template_fixture.py`): shaped like a real template Service Agent; a browser test keeps its page under 3,500 px at 1440 px.
- **Output schema `0.3.0`** (D-043): `agentUsers[]` gains `setKinds` (each assigned set: `custom`, `profile`, `group`, or Salesforce-provided `standard`, `platform`, `platformGroup`); each grant gains `platformGrantedBy`; its `via` is `permissionSet`, `profile`, `group`, `platform` or null (no longer `standard` or `custom`); diff items gain `stillGrantedBy`, and their `via` may be `group`.
- **R3 advises only what the org can change** (D-043): findings and removal advice cover only grants an editable set gives. A grant a Salesforce-provided set also gives says removing it from the editable set won't remove access, naming that set. Each Salesforce-provided set (a managed or standard set, or a group made only of them) gets one low-severity summary with its grant counts and what user-mode steps reach through it. Replaces D-025's "normal severity, unassign or replace". On the sample org, R3 goes from 104 findings to 5.
- Profiles are always shown in full: a custom profile's unused grant is advised for removal, a standard profile's says "Standard profiles can't be edited: give the agent user a custom profile without this grant, or accept it." A custom group made only of Salesforce-provided sets adds "To narrow it, add a muting permission set to this group." (`setKinds` gains `standardProfile`.)
- The figure reads "<n> of <m> editable grants never used · <k> more from Salesforce"; permission rows say "Salesforce-provided", or "Salesforce keeps it" when a Salesforce-provided set also gives the grant.
- A snapshot assembled from files gets the warning `snapshot-assembled` ("check that its records cover every agent user and permission set"), replacing `snapshot-not-from-org`; the report header says "Snapshot" ("Extracted snapshot" once `--org` writes one).
- ARCHITECTURE starts with a Built in 0.1.0 / Planned table; docs/SNAPSHOT.md is the single list of record files and fields.

## 0.1.0 - 2026-12-05

The first release. It scans an org's Agentforce Service Agents from a snapshot of their metadata source and exported permission records, and writes a versioned JSON report and a one-page HTML org map.
Rules R1–R8 and a least-privilege diff per agent user; every finding carries its full path, run mode and file:line evidence, and anything the tool doesn't analyze is reported as the worst case, never skipped.
Checked against a synthetic sample org and its answer key. Next: `--org`, which builds the snapshot with the Salesforce CLI.

### Changed
- **Output schema `0.2.0`**:
  - Edges: `modeReason` (`code`, `token`, `line`) replaces `modeRule`; the schema rejects `modeRule` and any code outside the enum (D-036).
  - New top-level `agentUsers` (per agent user: agents, grants, every way each grant is used, and the least-privilege diff) and `map` (the org map's layout and text, D-032).
  - `scope.rules` lists every rule with `found`, `nothingFound` or `needsConfig`; `scope.config` says whether a config was given. `rulesEvaluated` and `rulesNotEvaluated` follow it.
  - `snapshot.synthetic` lists made-up demo components; the manifest gains an optional `synthetic` field.
  - `coverage.notAnalyzed` lists each agent action and Flow action call of a type the tool doesn't analyze, with its type and label (D-038).
  - `fix.permissionDiff` is filled for R3; reach gains `send` entries for outbound calls (basis `escalation`).
  - Identity node `attrs` gain `fieldAccess`.
- **Report rebuilt as one page** (D-032): headline, key figures, a bar of data connections by mode, the org map (Agent → Logic → Data → the agent user's permission), agent buttons, "Show only" filters, a details drawer (selecting a box traces it and opens its details; each box also has an info button with a 44 px hit area), hops where one agent's line crosses another's trunk, and "Fix these first". The theme toggle is in the header; the toolbar stays on one line at 1440 px; boxes are wide enough that labels aren't cut off; the page follows `hashchange`. Light by default, dark as an option; theme, selection and filters are kept in the URL hash, and `#view=map` shows the map alone. The tabs, access matrix and agent picker are gone. The CSP, escaping and offline rules are unchanged. Both themes pass WCAG AA.
- Agent buttons fit on one line at 1440 px with short subtitles ("2 actions · shared user"); every agent on a shared agent user is marked shared, in its box and its button. R8 says "the other" and "both" for two agents.
- The Read glyph's pupil is filled on the map as in the legend: both style the operation glyphs with one pair of rules. A Playwright test checks in Chrome, in both themes, that every glyph shape is visible (D-037; `playwright` is a dev dependency).
- A commit-msg hook rejects messages with a `Co-Authored-By` trailer; `pre-commit install` installs it.
- Showcase: twelve screenshots (map, Case selected, Lab Agent traced, "Leaves the org" filter, Order Help Agent traced, an action that isn't analyzed; light and dark). The README shows the light map.
- **Actions the tool doesn't analyze** (D-038):
  - Agent action and Flow action call types are named in every message, R7 and the map: "Prompt template", "External Service", "MCP tool", "Data 360 retriever", "Send email", "Email alert" and so on. An unknown type falls back to its raw value.
  - Such a step is the worst case: it may read or change any object, and it may send data out of the org, to an unknown destination. The map shows one shared, dashed "Unknown destination · may leave the org" box; the "Leaves the org" filter includes it; the key figure reads "1 sends data out of the org · 1 more may". R6, R4 and R1 don't fire for it; R7's explanation says it may send, and its title names it readably: "Unresolved reach: Track Order Shipment (External Service)".
  - The permission box of its Any object says "Any grant may apply" for Read, Create, Edit and Delete: "Any grant may apply in user mode; none limits it in system mode."
  - The map shows each such action as its own box, and its drawer separates what's known (topic, action, target, type) from what isn't analyzed (data touched, where it sends).
  - Coverage lists them by type: "1 action not analyzed: 1 External Service", in the CLI summary, the key figures and the report footer. The footer gives one short line per unresolved site; the full reason is in the drawer.
  - Clearer messages for an action that names no Flow or class, or has no target type.
  - An unresolved invocation or call that may run in user mode marks the agent user's least-privilege diff incomplete: its unused grants are suggested for review, not removal, and every text follows it: permission rows, drawers, fixes, R3 and the "grants never used · review first" figure.
  - The sample's SYNTHETIC Order Help Agent gains Track Order Shipment, an External Service action. Answer key version 4.
- The map lays out each group on its own and tries several agent-row weights, keeping the fewest crossings: the sample goes from 7 crossings to 5 (D-039).
- [docs/SNAPSHOT.md](docs/SNAPSHOT.md) describes the snapshot format and how to build one from an org's metadata retrieve and exported records.
- "Fix these first" cards wrap long text and list their evidence one `file:line` per line; a browser test checks no card's text overflows at 1440 px.
- Faster layout (D-039): exact crossing counts in O(n log n), a bounded channel search, and local searches only on maps of up to 80 data lines. A sample scan takes about 0.4 s; a 30-agent, 200-box org lays out in about 0.4 s.
- Tests scan the sample once per session and share the result; tests that change inputs still scan their own copy. New performance tests (layout under 5 s, sample scan under 2 s) always run in CI; `pytest --fast` skips them locally.

### Added
- Round 3 accuracy (D-033):
  - Rules **R3–R8** and the least-privilege diff per agent user. R3 is keyed per agent user (one finding per user and object, listing its agents; an unused View All is part of it), and every finding gains an `agents` list.
  - `logic.json` holds only `modeReason` for each data site, no raw `mode` or `modeRule`; the graph takes a site's modes from it. For the sample's agent user: keep Case, Contact and Lead Read; remove Account Read, Agent_Audit__c Read and View All, and Case Create, Edit and Delete (removing Case Edit and Delete doesn't stop the system-mode steps).
  - Permission states show every way a grant is used, for example "User mode ×1 · bypassed ×4".
  - Explanations, box labels and drawers say whether system-mode code runs with or without sharing.
  - A finding that depends on an unverified assumption is at most `inferred`.
  - R6: CustomerLookup reads Contact in system mode without sharing and calls Billing_API: high. R7 and R1: an unresolved system-mode read of any object is high.
  - `--config` reads `blast-radius.config.json` for R4 and R5; without it they report "needs config". Suppressions and `redact: true` fail the scan; `failOn` warns (D-034). The sample config also marks `Contact.National_ID__c` sensitive.
  - Answer key version 3: every finding with its severity and confidence, for all three agents, and the expected diff; the test fails on any difference.
- SYNTHETIC demo data in the sample snapshot (D-035): `Lab_Agent` on the same agent user, `Order_Help_Agent` on its own user with `Order_Help_Access` and the user-mode Flow `Get_Order_Status`.
- Pre-push hygiene pass (no feature changes):
  - Quality gates, the same locally and in CI (D-029): ruff with the S, B, C90 (max complexity 10) and SIM rules, `mypy --strict` on all code, import-linter contracts for module boundaries, vulture, gitleaks with Salesforce org-ID and agent-username rules, an identifier check, pip-audit, CodeQL and Dependabot. Pre-commit hooks run from `uv.lock` and install nothing of their own.
  - CI on Python 3.11–3.13, Linux and Windows, with branch coverage of at least 85%.
  - Golden tests for the report JSON, and a committed showcase report with screenshots that a test keeps current (D-030).
  - Tests for the command line's exit codes, links and oversized files in a snapshot, and a network guard over every test.
  - README rewritten (pitch, screenshot, quick start, pipeline, coverage, security model); `SECURITY.md` with the threat model; `CONTRIBUTING.md`; package classifiers and keywords; `.editorconfig`.
  - Decision: hooks run tools with `python -m` from the project environment, and gitleaks as a checksum-verified release binary, after an antivirus alert on pre-commit's own tool environments.
- Commit selection corrected before the first commit (D-031):
  - The identifier check also flags any Salesforce record ID that isn't a documented fake, in paths and content, including base64; the scrub replaces them. The sample snapshot's topic and action names now carry made-up IDs.
  - `tests/fixtures/synth/` is rebuilt as a fully SYNTHETIC fixture from code; `fx/real/`, which keeps a Salesforce template's structure, is gitignored and its tests skip when absent.
  - The sample's `force-app/` keeps only deployable source; `bots/` and `genAiPlannerBundles/` are kept only in the scrubbed snapshot.
  - Personal and tool-specific local files are kept out of the repository through `.git/info/exclude`; the identifier hook also refuses any staged path listed in the clone's local forbidden paths (`.git/info/forbidden-paths`).
  - A test checks every committable file, base64 decoded, against digests of Salesforce's default agent text; the repository holds digests only. The synthetic fixture moved to `tests/fixtures/synth/`.
  - Project policy (read-only org access, the commands that are never run, no real org data in git, the scrub requirement) is written in CONTRIBUTING.md and SECURITY.md.
- Fixes from the independent pre-push reviews:
  - Security: crafted metadata could stall a scan for hours (label fitting, the table sort value, and the paths layout of a very long call chain) or crash it (a recursive ordering); all now take bounded time. A snapshot's folders, manifest and hard links are checked like its files. XML is decoded as UTF-8 whatever its declaration says, and a DOCTYPE in the parsed tree is refused. The scrub's address and comment patterns are linear.
  - Analysis, each of which could under-report reach: an `AccessLevel` chosen at runtime is now `unknown` (system mode for reach); object names match grants case-insensitively; constant folding is limited to one method and `final` fields; calls through `this.x`, `Outer.Inner` and similar chains are followed; calls to an interface or virtual class also reach its implementations in the snapshot; a managed Flow in UserMode below API 68.0 inherits its caller's context; a FROM inside a string or a SELECT-list subquery no longer names an object, while semi-join objects are read; two unresolved sites on one line stay two; `pathsTruncated` is set when the search stopped early.
  - Folded dynamic queries, resolved `Type.forName` calls and dispatch calls are now `inferred`, and R1's confidence is the weakest on its paths.
  - A class that extends `Exception` takes the API-version rule instead of a missing-parent warning.
  - Draft output schema `0.1.0` (unreleased): analyzed agents gain `edgeModes`, their own modes per data edge; the report's per-agent views use them instead of the modes merged across agents.
- Milestone 1, part 2:
  - The sample scrub (`src/blast_radius/scrub.py`, `scripts/scrub_sample.py`): base64-aware, fails if any org ID or username remains, and logs every replacement (D-024). Tests in `tests/test_scrub.py`.
  - Parser fixtures built by `scripts/build_fixtures.py`: `fx/real/` and the synthetic `tests/fixtures/synth/` (Flow target missing). Their records hold only fields Salesforce returns, with well-formed made-up IDs.
  - A test that fails if any path in the repo exceeds 160 characters (D-026).
  - Sample org deploy input under `samples/vulnerable-org/`: 10 Apex classes, 3 Flows, a custom object and two custom fields, a Named Credential with its external credential, the `Support_Agent_Access` permission set, an Agent Script with our own text, and `blast-radius.config.json`.
  - The sample is published as `Sample_Service_Agent` v2 and committed as the scrubbed post-publish retrieve. The template-text check against the recon copy passed.
  - The sample scrub has a fixed exclusion rule for action schema files, and logs what it removes.
  - Decision: `Support_Agent_Access` grants View All on `Agent_Audit__c` instead of Account and Case, which the agent user's license refuses.
  - Decision: R8 is covered by a SYNTHETIC fixture; retrying the `Lab_Agent` retrieve is an open item.
  - Decision: the Flow Builder label check for C18 is skipped; the official metadata page is enough.
  - Decision: only `extract` and `ai` may run subprocesses, and only `extract` may run `sf` (D-027). The network test's limit is accepted.
  - The sample's answer key, `expected-findings.json`.
  - Decision: walking skeleton: `blast-radius scan --snapshot` writes the JSON report and a self-contained HTML radius view, with rules R1 and R2, unsupported parts counted as unbounded, and the draft schema `0.1.0` (unreleased) in `src/blast_radius/schema/` (D-028).
  - Apex parsing (fast-mode Milestone 4 scope, D-005): sharing declarations and inheritance, access modes including the API 67.0 user-mode default, SOQL, SOSL, DML, `Database` methods, callouts, Apex-to-Apex calls and constant-folded dynamic queries. The sample resolves 32 of 33 steps; RecordSearch's dynamic query stays unresolved by design. Answer key: Apex entries added.
  - Decision: the Apex grammar is pinned to `aheber/tree-sitter-sfapex` commit `9c07659` by source archive (D-005); installing needs a C compiler until wheels exist.
  - Report: "All agents" home tab, agent selector kept in the URL hash, paths view Logic → Data → Permission with word labels, specific wording for unresolved steps, keyboard shortcuts, sortable and filterable tables, glossary, drawer inspector below 1100 px.
  - Report redesign (D-010 revised): the radius view is replaced by an access matrix, a left-to-right path diagram with an inspector panel, findings split into confirmed and needs-analysis, plain-language labels, and light and dark themes. The CSP, escaping and offline rules are unchanged.
  - Fix: `logic.json`'s `unretrievedFlows` no longer lists Flows whose source was retrieved.
  - Docs: an edge's mode is `effectiveModes`, which is also set on edges into an unbounded node; `modeRule` is only the rule (ARCHITECTURE §3.3).
  - Draft output schema `0.1.0` (unreleased), schema file unchanged: identity node `attrs` gain `permissionSets`, `objectAccess` and `systemPermissions` (ARCHITECTURE §3.2, D-014).
  - Architecture Revision 15: approved readings of the Apex access-mode rules; draft output schema `0.1.0` (unreleased): `modeRule` gains `unknown`. Unpublished agent changes will be detected by comparing structure (D-023). Security and architecture checks added to the plan (D-027).
  - Architecture Revision 14: **Apex database operations default to user mode at API 67.0 and later** (SOURCES C22, verified); mixed-version chains are open as C25. Draft output schema `0.1.0` (unreleased): `modeRule` gains `apiDefault`.
  - Architecture Revision 13: 160-character path limit; the least-privilege diff is computed per running user; SOURCES C22 (user mode may be the default at API 67.0+) recorded as an open conflict, plus C23 and C24.
  - Architecture Revision 12: template text in `Bot` and `BotVersion` is reworded by the Agent Script edit, not in the builder; the scrub replaces only the platform-generated `AgentScriptInternal_*` descriptions.
- Milestone 1, part 1:
  - Apache-2.0 `LICENSE`.
  - Minimal Python skeleton: `pyproject.toml` (no dependencies) and `src/blast_radius/__init__.py`.
  - `samples/vulnerable-org/` SFDX project shell (`sourceApiVersion` 68.0). Its metadata is added in part 2.
  - `samples/runtime-context-probe/`: probe objects, a `DefaultMode` Flow and a Flow-only permission set for the `AGENT_RUNTIME_CONTEXT` experiment, plus `scripts/precheck.py`, which runs read-only pre-checks (D-022).
  - `docs/SAMPLE_ORG.md`: org setup and the runtime-context experiment procedure.
- Milestone 0: project rules for read-only org access, and gitignore rules for secrets and scan output.
- Architecture proposal (`docs/ARCHITECTURE.md`) with draft output schema `0.1.0`, initial decision records (`docs/DECISIONS.md`) and source list (`docs/SOURCES.md`).
- README skeleton.

### Removed
- Unused root SFDX/LWC template: empty `force-app/`, `config/`, `manifest/`, `scripts/`, `sfdx-project.json`, `.forceignore`, `package.json`, ESLint/Jest/Prettier config and `.husky/`.

### Changed
- README: the pipeline diagram renders on GitHub (no node named after a Mermaid keyword), the title is "Agentforce Blast Radius", and the automation bullet is reworded; a hook renders every Mermaid diagram. pyproject gains project URLs.
- The command line exits with 1 when a scan fails (was 2), so 2 means only an invalid command line. Errors go through `logging` to stderr.
- Functions over complexity 10 were split; the sample's reports are byte-identical before and after.
- The runtime-context pre-check passes every Id through its Id check before putting it into SOQL.
- `.vscode/launch.json` and `.vscode/settings.json` (SFDX template leftovers) are no longer tracked.
- Architecture Revision 11: standard Salesforce permission sets get "unassign or replace" fix text (D-025, Milestone 6). A scan that fails over Flow source lists the Flow API names. `runInMode = UserMode` verified (C18). `Bot` and `BotVersion` template text is changed in the builder, with the scrub as the only fallback.
- Architecture Revision 10:
  - Platform grants are decided by a namespace that differs from the org's own. Profile grants are never platform. Draft output schema `0.1.0` (unreleased): `permissionDiff` items gain `via` (`permissionSet` or `profile`).
  - An unmanaged Flow that exists but isn't retrieved fails the scan.
  - Managed Flows take their context from `FlowVersionView.RunInMode`; an empty value is `unknown` (SOURCES C21).
  - Salesforce's template text is replaced in fixtures and rewritten in the sample. A synthetic `target missing` fixture is planned.
- Architecture Revision 9, from a read-only recon of the sample org:
  - The demo agent is `Sample_Service_Agent`.
  - Planner bundle first, with an Agent Script fallback. Topic and action node IDs no longer use the planner bundle name (D-023).
  - Flow targets without source are `target missing` or `managed: source not readable`. The extractor must check per-file retrieve states.
  - Managed platform permission grants count for reach and are never suggested for removal.
  - `runInMode = UserMode` is recorded for Enforces User Permissions (C18).
  - A shared, base64-aware scrub is planned (D-024). SOURCES gains an `observed` status, C19 and C20.
- Architecture Revision 8, based on three Salesforce Help pages (SOURCES C5):
  - **Flow run contexts:** a fourth one, User Context–Enforces User Permissions → `user`, never inherited (API 68.0+; its metadata value is open as C18). Unrecognised `runInMode` values become `unknown`: cautious mode plus a warning.
  - **`AGENT_RUNTIME_CONTEXT`:** the agent user is verified as the flow's running user. The constant stays `systemWithoutSharing` for reach and `user` for the diff, and the runtime-context experiment is now optional.
  - **Sample:** the safe control Flow `Get_Case_Status` will use Enforces User Permissions.
  - **Docs:** `docs/RULES.md` started with R1 fix guidance. D-007, D-009 and D-022 updated.
- Pre-check script: the agent user is derived from the selected agent (`BotDefinition.BotUserId`, `--agent`) instead of a configured username.
- Architecture Revision 7: the runtime-context experiment uses a Public Read Only object for step 1, so "no rows" and "error" both mean user mode. Read-only pre-checks guard step 2. Runs that can't prove the agent user ran the action are invalid. D-022 added. Status labels in `ARCHITECTURE.md` and `DECISIONS.md` updated for Revisions 4–7.
- `.gitignore`: experiment evidence, agent preview output, logs and Python tool caches. `.vscode/extensions.json`: dropped the ESLint and Prettier recommendations left over from the SFDX template.
- Milestone 0 reviews: architecture accepted at Revision 3 (2026-11-29). Python 3.11+ instead of TypeScript; operation-site execution modes with `AGENT_RUNTIME_CONTEXT`; least-privilege diff that keeps permissions when unsure; AI cache stores answers only; active agent versions only, Employee Agents listed as not analyzed; `blast-radius demo`; integer coverage. Draft output schema stays `0.1.0` (not yet released).
- Architecture Revision 6: undeclared-class rules clarified (`inherited sharing` counts as a declaring ancestor; the inheritance chain excludes subclasses; declared-ancestor precedence recorded as a conservative interpretation in C6). The Milestone 1 sample adds an API ≤ 66.0 class extending a `without sharing` API ≥ 67.0 parent (expected `systemWithoutSharing`).
- Architecture Revision 5: SOURCES C6 verified (Winter '27, API 68.0). Undeclared Apex classes at API ≥ 67.0 (or with an API ≥ 67.0 class in their inheritance chain) run with sharing (`UNDECLARED_SHARING_DEFAULT_WITH_FROM_API = 67.0`). The Milestone 1 sample adds an API ≤ 66.0 class extending an API ≥ 67.0 class.
- Architecture Revision 4: Apex sharing depends on declaration, entry point and class `apiVersion`; evidence rules for the Milestone 1 runtime-context experiment.
