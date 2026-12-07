# Decisions

Short decision records. Each one names the concrete problem it solves today. All records up to D-021 were **accepted on 2026-11-29** with `ARCHITECTURE.md` (Revision 3). A record changed by a later revision carries that revision's mark, from **(rev 2)** to **(rev 15)** (see the revision history in `ARCHITECTURE.md`). New decisions start as `proposed` until they are accepted in review.

---

## D-001 Python 3.11+ end to end; vanilla JS only inside the HTML explorer (rev 2)
- **Status:** accepted in the Milestone 0 review (2026-11-29). It replaces the Revision 1 TypeScript proposal.
- **Problem:** we need one language for extraction (driving the `sf` CLI), XML and Apex parsing with exact line numbers, graph analysis and report generation, plus a small offline interactive page.
- **Decision:**
  - The whole pipeline (extract, parse, graph, analyze, report) is in **Python 3.11+**.
  - The HTML explorer is a small amount of **vanilla JavaScript with no build step**: no framework, no CDN, everything inlined in the HTML file. The explorer only reads the report JSON embedded in the page.
  - The report's **JSON Schema is the single source of truth** for the output shape. It replaces Revision 1's shared TypeScript types.
- **Why Python rather than TypeScript:**
  - TypeScript was preferred for fit with the `sf` CLI ecosystem, but we only call `sf … --json` as a child process (D-003), so the tool's language is not coupled to the CLI's.
  - Python gives line-accurate XML parsing (`lxml` `sourceline`) and mature tree-sitter bindings for the Apex grammar (D-005).
  - `uv`/`uvx` gives a one-command offline demo.
- **Trade-off:**
  - The explorer's JavaScript has no static types. This is mitigated by keeping it small (render and filter only) and by testing the embedded JSON against the schema.
  - Users need `uv` (or Python 3.11+) in addition to the `sf` CLI.

## D-002 Stages exchange plain JSON files; graph in memory only
- **Status:** accepted
- **Problem:** results must be reproducible and debuggable, and the rules forbid databases, servers and graph databases.
- **Decision:** five stages (extract → parse → graph → analyze → report), each reading and writing JSON on disk. The graph is built in memory per run.
- **Why:** each stage can be tested from fixture files, a failing run leaves inspectable intermediate files, and the sample snapshot can feed stage 2 directly, so the demo needs no org.

## D-003 Standalone Python CLI that shells out to `sf`; no `sf` plugin in v0.1 (rev 2)
- **Status:** accepted
- **Problem:** we need org auth and metadata retrieval without reimplementing auth, and a `blast-radius` command.
- **Decision:** a standalone Python CLI (`blast-radius`, installed with `uv`) that runs `sf … --json` via `subprocess` for `project retrieve start` and `data query`.
- **Why:** it reuses the user's existing `sf` login with no auth code of our own.
- **Trade-off:** we depend on the shape of the `sf` CLI's `--json` output. Extraction tests pin it with recorded fixtures.

## D-004 Minimal dependencies; standard library first (rev 2)
- **Status:** accepted
- **Problem:** every dependency is supply-chain and maintenance risk for a security tool.
- **Decision:**
  - **CLI:** `argparse` (stdlib).
  - **Hashing, child processes, JSON:** `hashlib`, `subprocess`, `json` (stdlib).
  - **XML: `lxml`** (runtime dependency), chosen for element `sourceline` (every fact needs a line number). Org metadata is untrusted input, so one shared hardened parser is used everywhere: `etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, load_dtd=False, dtd_validation=False)`. A test checks that external entities and DTD fetches are refused.
    - *Alternative not chosen:* `defusedxml`. It hardens the stdlib parsers, but `xml.etree` doesn't expose source line numbers, and `defusedxml.lxml` is deprecated. The `lxml` parser options above give the same protections (no entity expansion, no network, no huge trees).
  - **JSON Schema validation: `jsonschema`** (runtime dependency), used only for the public boundaries: the snapshot manifest, the project config and the final report (D-017).
  - **Apex parsing:** tree-sitter (D-005).
  - **Packaging:** `pyproject.toml` managed with `uv`; the one-command demo is `uvx blast-radius demo` (D-020). Check that the PyPI name is free before Milestone 10.
  - **Dev only:** `pytest`, `ruff`, and `mypy --strict` (or `pyright` strict; pick one in Milestone 2).
  - **HTML explorer:** no framework, no D3, no CDN (D-001).
- Every runtime dependency gets its own record here when it is first added, with exact version pins and the lockfile (`uv.lock`) committed.

## D-005 Apex parsing with tree-sitter-sfapex (rev 2)
- **Status:** accepted. Install method decided by the spike on 2026-12-02 (outcome below).
- **Problem:** we need sharing declarations, SOQL/SOSL (objects, fields, `WITH USER_MODE`), DML, callouts, method calls and dynamic-query sites, all with exact line numbers. Wrong parsing silently shrinks the blast radius.
- **Decision:** use the tree-sitter Apex grammar from `aheber/tree-sitter-sfapex` through the Python `tree-sitter` bindings, wrapped in one module (`blast_radius/parse/apex`). No other module imports tree-sitter.
- **Error handling:** tree-sitter tolerates errors instead of failing. **Any `ERROR` or `MISSING` node inside reachable code makes that site `unbounded` with reason "parse error". It is never skipped.**
- **Install options to evaluate (record the outcome here):**
  1. `tree-sitter-language-pack`, with the Apex parser pre-downloaded and pinned.
     - *For:* prebuilt wheels on all platforms, so `uvx` works without a C compiler.
     - *Against:* bundles many grammars we don't need, and we must confirm that it never fetches a parser at runtime and that it pins the exact sfapex grammar version.
  2. Build the sfapex Python binding from a pinned git tag.
     - *For:* exact grammar pin and a small footprint.
     - *Against:* without wheels we publish ourselves, `uvx` users need a C toolchain, which breaks the one-command demo on Windows.
- **Hard requirements, whichever option wins:**
  - The tool never downloads anything during a scan.
  - Installs are reproducible from `uv.lock`.
  - The grammar version is pinned and reported in `--version` output.
- **Verify:** the grammar parses inline SOQL and SOSL inside Apex (SOURCES C14).
- **Outcome (spike, 2026-12-02):** option 2. `tree-sitter-language-pack` 1.28.0 ships no Apex parser in its wheel; it downloads grammars into a user cache, which breaks "never downloads during a scan". `aheber/tree-sitter-sfapex` has Python bindings only on `main` (none in its tags), so it is pinned to commit `9c07659` (v3.0.2) through GitHub's source archive, whose SHA-256 `uv.lock` records, plus `tree-sitter==0.27.0`. `--version` reports the grammar. **Cost:** installing needs a C compiler (MSVC Build Tools on Windows) until wheels exist; the one-command `uvx` demo waits for them.

## D-006 Snapshot = source-format metadata + normalized query results + manifest
- **Status:** accepted
- **Problem:** the sample org, org extractions and the offline demo must all feed the same parser, and two extractions of an unchanged org must be identical.
- **Decision:**
  - `snapshot/metadata/` in SFDX source format.
  - `snapshot/records/*.json`, with audit fields stripped and rows sorted.
  - `snapshot/manifest.json`, whose only volatile field is `extractedAt` (excluded from all hashes).

## D-007 Execution mode is decided at each operation site (rev 15)
- **Status:** accepted
- **Problem:**
  - One Apex class can mix `WITH USER_MODE` queries and system-mode DML. A class-level mode would either hide escalations or invent them.
  - Revision 2's "a path's mode is its most privileged step" got best-practice code wrong. A system-mode class that queries `WITH USER_MODE` was reported as an escalation because of its caller. It also made the least-privilege diff recommend removing permissions such queries need.
- **Decision:**
  - Each data and `sendsTo` edge has a `modeRule`:
    - `user` when the site itself enforces user mode (`WITH USER_MODE`, `AccessLevel.USER_MODE`, `as user`)
    - `apiDefault` for a database operation with no explicit mode in a class at API 67.0 or later (rev 14)
    - `unknown` for a database operation whose access level isn't a literal (rev 15): reach takes the node's context, the diff takes `user`
    - `context` otherwise, meaning it runs in its node's context. This includes explicit system mode (`WITH SYSTEM_MODE`, `as system`, `AccessLevel.SYSTEM_MODE`), which runs with the class's sharing setting, and operations with no explicit mode at API 66.0 and earlier
  - **An operation's mode comes from its own class's API version** (rev 14; SOURCES C22, verified). At API 67.0 and later the default is user mode, enforcing object permissions, field-level security and sharing, whatever the class's sharing keyword says. At 66.0 and earlier it is system mode. `WITH SECURITY_ENFORCED` isn't allowed at 67.0 and later: it gets a warning there and is then treated as having no stated mode (rev 15).
  - **Mixed-version chains** (rev 14): that the rule is per class is an interpretation to verify (SOURCES C25). Until then, reach counts an `apiDefault` operation as `user` only if the Apex entry class (the first Apex class on the path, even when a Flow calls it; rev 15) is also at API 67.0 or later; the diff always takes `user` (D-009).
  - Each logic node has a `contextRule`:
    - fixed for Flow `SystemModeWithSharing`/`SystemModeWithoutSharing` and Apex `with sharing`/`without sharing`
    - fixed `user` for Flow `runInMode = UserMode` (**User Context–Enforces User Permissions**) at API ≥ 68.0: it never inherits, even from a system-context caller (rev 8–9; SOURCES C5, C18)
    - `inherit` for Flow `DefaultMode` and prompt-template grounding
    - `unknown` for an unrecognised Flow `runInMode` value, resolved per D-009 with a report warning (rev 8)
    - Apex-specific rules (rev 4–6; ARCHITECTURE §5.1, SOURCES C6 **verified**):
      - `with` / `without sharing`: the class's own setting, whoever calls it.
      - `inherited sharing`: `systemWithSharing` at an entry point; otherwise the caller's context.
      - No declaration, resolved by the first rule that matches (`UNDECLARED_SHARING_DEFAULT_WITH_FROM_API = 67.0`, rev 5):
        1. extends a class → follow the nearest declaring ancestor's rule, where `inherited sharing` counts as a declaration (entry → `systemWithSharing`; called → the caller's mode)
        2. API ≥ 67.0 in the class or anywhere in its inheritance chain (the class and its ancestors only, never subclasses) → `systemWithSharing`
        - Rule 1 before rule 2 is a conservative interpretation: the guide doesn't cover a declared ancestor and an API ≥ 67.0 class in the same chain (rev 6).
        3. otherwise → `systemWithoutSharing` at an entry point, the caller's mode when called
      - The declaration on the class that **defines** the executing method applies. Inner classes don't take their container's mode. Sharing declarations never enforce object or field permissions.
      - An agent action that invokes Apex directly makes it an **entry point**. Apex called from a Flow is called in the Flow's context.
  - Inherited contexts resolve up the call chain either to an Apex entry point or to the constant **`AGENT_RUNTIME_CONTEXT`**: the context the Agentforce runtime invokes Flow and prompt-template actions in (SOURCES C5). It replaces `AGENT_ACTION_FLOW_DEFAULT_MODE`.
  - **At API 66.0 and earlier,** Apex doesn't enforce object or field permissions by default, in any sharing mode (rev 14; before, this was stated for every version). Sharing declarations never enforce them at any version. So Apex that inherits a `user` context has the node context `systemWithSharing`, and an Apex operation is `user` only through a user-mode signal or the default at API 67.0 and later.
  - `Path.mode` is the effective mode of the path's final operation. `Reach.mode` is the most privileged effective operation mode across all paths.

## D-008 Running identity is a node keyed by agent, not by username (rev 2)
- **Status:** accepted
- **Problem:**
  - v0.1 covers Service Agents (one fixed user), but Employee Agents (which run as the invoking user) must be addable without changing the output schema.
  - Usernames make bad IDs: sandbox usernames get a suffix, which breaks sandbox-vs-production diffs, and they leak company domains into shared reports.
- **Decision:**
  - `identity:agent-user:<AgentDeveloperName>` nodes with `identityKind: "fixedUser"`; later `identity:invoking-user:<AgentDeveloperName>` with `identityKind: "invokingUser"`.
  - Username and user ID are attributes only.
  - `--redact` masks usernames, user IDs and the org ID in all outputs, using deterministic pseudonyms.
  - R8 (shared agent user) groups identities by the `userId` attribute (or its pseudonym).
  - No resolver interface or plugin layer is added now.

## D-009 Conservative defaults for unknowns (rev 15)
- **Status:** accepted
- **Problem:** "no findings" must never mean "we didn't understand it".
- **Decision:**
  - Unresolved targets, dynamic code and parse errors produce `unbounded` nodes and edges. They count against coverage and assume the worst case: full user permissions in user mode, unbounded escalation in system mode.
  - Unverified Salesforce behavior defaults to the more privileged interpretation until an official source is recorded in `SOURCES.md`. Specifically:
    - **Standard actions** are treated as `systemWithoutSharing`, or as `unbounded` when their target can't be bounded. An action gets `user` mode only after an official source is recorded in SOURCES C13.
    - **The agent runtime context** is the named constant `AGENT_RUNTIME_CONTEXT = systemWithoutSharing` (SOURCES C5). Flow `DefaultMode` and inheriting Apex resolve to it (D-007).
      - Official sources now confirm the running user (the agent user), but not the context a `DefaultMode` flow gets under the agent runtime.
      - The constant stays unverified. The §11 experiment that could settle it is optional and doesn't block Milestone 1 (rev 8).
    - **Unrecognised Flow `runInMode` values** (rev 8) are `unknown`: `systemWithoutSharing` for reach, may-be-`user` for the diff, plus a report warning. Never a crash, never `user` for reach.
      - `UserMode` is a known value since rev 9 (SOURCES C18). A flow carrying it below API 68.0 is treated as `DefaultMode`, with a warning.
    - **Undeclared Apex sharing** was handled this way until SOURCES C6 was verified (2026-11-29, rev 5). It now uses the verified rules, with `UNDECLARED_SHARING_DEFAULT_WITH_FROM_API = 67.0` switched on (D-007). Where the verified rules and the tool's rule order could disagree (for example, a declared `without sharing` ancestor above an API ≥ 67.0 class), the more privileged result applies.
    - **Managed Flows without source** (rev 10) take their context from `FlowVersionView.RunInMode` only when it holds a known value. **Empty is `unknown`** (the cautious mode), not `DefaultMode`, until a source says what empty means (SOURCES C21).
    - **SetupEntityAccess** never removes reach until its enforcement by the agent runtime is verified.
    - **Apex mixed-version chains** (rev 14, SOURCES C25): a database operation with no explicit mode, in a class at API 67.0 or later, counts as `user` for reach only if the Apex entry class is also at 67.0 or later. Otherwise it is system mode.
    - **Apex access levels that aren't literals** (rev 15): system mode for reach, `user` for the diff.
  - **The direction flips for the least-privilege diff** (D-014). There, each unverified assumption takes its **least** privileged plausible value (for example `AGENT_RUNTIME_CONTEXT = user`, standard actions possibly user mode, an `unknown` Flow run context possibly user mode, an Apex operation with no explicit mode at API 67.0 or later, or with an access level that isn't a literal, always `user`), so the tool never advises removing a permission that might be needed.

## D-010 Layout computed at report time in Python (rev 2)
- **Status:** accepted
- **Problem:** the HTML must be offline, deterministic and testable. Force-directed layouts in the browser are neither deterministic nor testable.
- **Decision:** the path layout (layered, left to right) is computed in Python with stable ordering, and the coordinates are embedded in the HTML. The explorer only renders and filters.
- **Revised (2026-12-02):** the radius layout is dropped; it didn't work for this data. The page leads with an access matrix, and the path diagram merges an action with its target when it is the target's only caller, orders each column by barycentre, gives links that skip a column a waypoint slot in it so no link crosses a box, and draws all unanalyzed reach into one "Unknown objects" box.
- **Revised again (2026-12-02):** an "All agents" tab comes first. The path diagram drops the topic and action columns (they become a label on each logic box) and shows Logic → Data → the agent user's permission for each object and operation; edge labels are words.

## D-011 Read-only org access is project policy, enforced in code where possible
- **Status:** accepted (Milestone 0, 2026-11-29)
- **Problem:** the tool and its scripts run against real orgs; one write command would break the read-only promise.
- **Decision:**
  - The policy is written in CONTRIBUTING.md and SECURITY.md, with the list of `sf` commands that are never run: deploy, delete, data writes, anonymous Apex, org create/delete/refresh, user and permission assignment, package install/uninstall, agent activate/publish/preview/test, community publish, and raw `sf api request`.
  - `sf api request` is on the list because it can issue arbitrary writes; read-only queries go through `sf data query`.
  - Enforcement: an import-linter contract limits subprocesses to the extraction stage and the AI resolver; a planned test checks that only extraction runs `sf`, and only read commands (ARCHITECTURE §11).

## D-012 AI resolver uses the Claude Code subscription only (rev 2)
- **Status:** accepted (implemented in Milestone 9)
- **Problem:** dynamic SOQL leaves `unbounded` reach. AI can narrow it, but it must not need API keys, must not leak code beyond the minimal snippet, must not run tools, and must keep CI reproducible.
- **Decision:**
  - **Invocation:** `claude -p` as a child process. Never the Anthropic SDK or API keys. **Never `--bare`**, because it skips the subscription login and needs an API key.
  - **Pre-flight:** `claude auth status` (JSON). Proceed only if `authMethod` is `claude.ai` or `oauth_token`. Anything else, or not logged in, stops with a clear message.
  - **Flags:**
    - `--safe-mode`: keeps the login, disables project instruction files, plugins, hooks, skills and MCP.
    - `--tools ""`: no built-in tools.
    - `--disallowedTools "mcp__*"`: blocks MCP tools as a second safeguard.
    - `--no-session-persistence`: snippets aren't saved to transcripts.
    - `--system-prompt-file <resolver prompt>`: replaces the large default prompt, which also cuts usage.
    - `--output-format json --json-schema '<inline schema>'`: structured answers, read from `structured_output`.
    - A pinned `--model`, a small `--max-turns`, and optionally `--max-budget-usd`.
  - **Run context:** from an empty temp folder. Snippets go through stdin, with secret-looking literals redacted.
  - **Batching:** up to 10 sites per call.
  - **Cache (rev 3):**
    - One entry per site, keyed by `sha256(snippet) + modelId + resolverPromptVersion`, stored in `blast-radius.ai-cache.json` and committed to the scanned project.
    - It holds **only the AI answer**: no snippet text and no check results.
    - Check results depend on the snapshot (whether an object exists in that org's schema), so a cached acceptance or rejection could be wrong for another org or snapshot.
  - **Checks re-run on every scan** against the current snapshot: the cited lines exist, the objects appear in the snippet or metadata, and the objects exist in the schema. A cached answer that fails today's checks stays `unbounded`, with the reason recorded.
  - **CI never calls Claude:** it reads the cache, and misses stay `unbounded` with a note.
  - **Limits:** a cap on sites per run.
- **Sources:** SOURCES C15 (Claude Code CLI reference and headless docs).

## D-013 No vector database and no graph database (rev 2)
- **Status:** accepted
- **Problem:** both are common reflexes for "graph + AI" tools. Neither solves a problem we have.
- **Decision:**
  - **No vector database:** similarity search is approximate, which conflicts with determinism (§2.2) and with the over-estimate rule.
  - **No graph database:** the graph is rebuilt per scan, scoped to agents, and small. The questions are fixed (reach, why, diff; 0.2.0 answers reach and why in its report, and the `reach`, `why` and `diff` commands are Planned), and an in-memory search answers them fast. A database would add an install, a service or engine, ordering risk, and nothing worth keeping between runs.
- **When to revisit:** history across many scans or orgs, user-written ad-hoc queries, or graphs that don't fit in memory. Even then, add an **optional export** (for example CSV for Neo4j import), not a database engine.

## D-014 Permission sets are facts, not graph nodes; the least-privilege diff keeps permissions when unsure (rev 15)
- **Status:** accepted
- **Problem:**
  - `grants` edges and permission-set nodes roughly doubled the graph and cluttered the explorer, while the questions users ask ("why can it reach this?") only need the names of the granting permission sets.
  - For reach, over-estimating escalation is safe. For "remove this permission", it is unsafe, because advice built on over-estimated escalation could break the agent.
- **Decision:**
  - Effective permissions are a table in `facts/identity.json`, with `assigned`/`includes`/`mutes` composition kept as data.
  - `Reach.grantedBy` names the permission sets. The identity node also carries the user's permission set names and grant tables (2026-12-02), because the access matrix must show grants that no step uses, such as View All.
  - **The diff is computed once per running user (rev 13),** because removing a permission affects every agent that runs as that user. A permission is used if any of those agents may need it. If one of them isn't analyzed, that user's diff is `incomplete`. Wording settled on 2026-12-01.
  - **Least-privilege diff (R3)** = granted minus **used**:
    - A permission is used if any reachable operation that **may run in user mode** could need it, at any confidence level.
    - "May run in user mode" is computed with the least privileged plausible value of each unverified assumption (D-009). So an Apex operation with no explicit mode at API 67.0 or later always counts (rev 14), as does one whose access level isn't a literal (rev 15).
    - Access to the Apex classes and Flows of reachable actions counts as used.
  - If any reachable site that may run in user mode is `unbounded`, that user's diff is marked **incomplete**: it lists those sites, and labels every suggestion **"review"** instead of **"remove"**.
  - The diff never suggests removing a permission needed by a `user`-mode operation on a witness path.

- **Pending (rev 10):** platform (managed) grants (a namespace that differs from the org's own) are info-level in R3 and never suggested for removal, but still count for reach. **Profile grants are never platform grants**: they are reported normally, with fixes labelled "via profile" (ARCHITECTURE §2.5). The full decision record is written in Milestone 6.

## D-015 License: Apache-2.0 (rev 2)
- **Status:** accepted in the Milestone 0 review (2026-11-29)
- **Decision:** Apache-2.0. The `LICENSE` file is added in Milestone 1.

## D-016 Project config file with dated suppressions (rev 2)
- **Status:** accepted
- **Problem:**
  - Several features need per-project input: sensitive-field overrides, untrusted inputs (no automatic detection in v0.1), accepted risks, the CI threshold and the redaction default.
  - Suppression expiry depends on the date, which would break "same input, same output".
- **Decision:**
  - `blast-radius.config.json`, validated against a JSON Schema, with keys `sensitiveFields` (`add`/`remove`), `untrustedInputs` (`object`, optional `field`, `source`), `suppressions` (`findingId`, `owner`, `reason`, `expires`), `failOn` and `redact`.
  - The evaluation date is an explicit input, `run.asOf` (`--as-of`, default today), and is recorded in the report. So same snapshot + config + `asOf` → same output.
  - Expired suppressions stop applying and produce a warning.
  - Suppressed findings stay visible, but don't count toward `failOn`.

## D-017 Runtime schema validation only at public boundaries (rev 2)
- **Status:** accepted
- **Problem:** validating every internal file at runtime adds cost and a second source of truth without catching anything that tests don't.
- **Decision:**
  - JSON Schema validation at runtime only for the snapshot manifest, the project config and the final report.
  - Internal stage files use dataclasses/TypedDicts, are type-checked, and are tested.
  - Each internal file carries the `toolVersion` that wrote it, and a stage refuses files from another version, so a stale `work/` folder fails loudly.

## D-018 Exhaustive reach, bounded witness paths (rev 3)
- **Status:** accepted
- **Problem:** enumerating every path can explode combinatorially. But a search that simply stops after K paths can miss a longer path that reaches an operation in a more privileged mode, under-reporting a reach entry's mode and shrinking the blast radius.
- **Decision:**
  - A fixpoint over **(node, inherited context)** (at most 4 states per node: the 3 modes plus "entry", rev 4) computes exhaustively:
    - each logic node's effective contexts
    - each operation's effective modes
    - each reach entry's `mode`, `modes`, `basis` and `confidence`
  - `Reach.mode` is the most privileged effective operation mode (D-007).
  - Witness paths come from a bounded breadth-first search with sorted tie-breaking that **stops** at K paths per (agent, target, op). K defaults to 3 and is set with `--max-paths`.
  - The shortest path whose final operation runs in the reach entry's `mode` is kept first, then the shortest overall.
  - `pathsTruncated` records whether more paths exist.

## D-019 Active agent versions only; unsupported agents are listed, not dropped (rev 3)
- **Status:** accepted
- **Problem:**
  - It was not stated which agent version is analyzed.
  - "Fail if the running user can't be determined" would make every scan fail on a real org that also has Employee Agents.
- **Decision:**
  - Analyze only the **active version** of each agent. List inactive agents and inactive versions as info.
  - Employee Agents and unknown agent types are listed as "not analyzed in v0.1" (`scope.notAnalyzed`, and `analyzed: false` on the agent), and the scan continues.
  - A Service Agent whose running user can't be resolved still fails the scan.
  - How the active version is identified is SOURCES C16 (open; verify in Milestone 3).

## D-020 Demo from a bundled sample snapshot (rev 3)
- **Status:** accepted (implemented in Milestone 8)
- **Problem:** `uvx blast-radius scan --snapshot samples/...` only works for people who have cloned the repo.
- **Decision:**
  - The sample snapshot and its config are shipped as package data, built from `samples/vulnerable-org/`, so there is one copy in git.
  - `blast-radius demo` scans it, writes to `./blast-radius-demo/`, and prints the HTML path.
  - The README shows `uvx blast-radius demo` first and the clone-and-run flow further down.

## D-021 Counts, not ratios, in JSON output (rev 3)
- **Status:** accepted
- **Problem:** floating-point ratios add formatting noise to golden files and can differ across platforms.
- **Decision:** coverage (and any future ratio) is stored as integers `{ "resolved": n, "total": m }`. Percentages are derived only when rendering.

## D-022 The runtime-context probe is a separate SFDX project with a read-only pre-check script (rev 7)
- **Status:** accepted. Approved with the Milestone 1 plan on 2026-11-29. Since rev 8 the experiment is **optional**; the project stays so anyone can run it later.
- **Problem:**
  - The `AGENT_RUNTIME_CONTEXT` experiment (ARCHITECTURE §11) needs two probe objects and a `DefaultMode` Flow.
  - Inside `samples/vulnerable-org/`, they would add reach and findings to the sample agent's answer key that have nothing to do with the demo.
  - Others must be able to repeat the experiment on their own org.
  - Step 2 gives a false "without sharing" result if the agent user can see the private record some other way. Checking that by hand is error-prone.
- **Decision:**
  - The probe lives in `samples/runtime-context-probe/`, its own SFDX project. It is deployed separately, and attached to `Sample_Service_Agent` only as a temporary topic, removed before the final retrieve.
  - `scripts/precheck.py` runs the pre-checks:
    - standard library only, so it adds no dependency
    - read-only: `sf data query` on user and permission objects, plus one metadata-format retrieve of the private object's sharing rules into a temp folder
    - exits non-zero on any failed check
  - It is a standalone script, not part of the `blast_radius` package. It runs once per experiment and shares no code with the pipeline.
  - Its permission expansion is deliberately stricter than the tool's will be: it ignores muting, so it can only over-report access.

## D-023 Agent model: planner bundle first, version-free node IDs (rev 15)
- **Status:** accepted (2026-11-29). Implemented in Milestone 3.
- **Problem:**
  - An Agent Script agent comes as two bundles: the authoring bundle (what developers edit) and the planner bundle (what was compiled for a version). They can differ.
  - Source repos often contain only the authoring bundle.
  - Planner bundle names carry the version, and local topic and action names carry record IDs. Either one in a node ID makes every node look new after a version change or in another org.
- **Decision:**
  - **The planner bundle is the primary source.** It is what runs, and it is expected to exist for both builder styles, so one parser covers both **[verify the classic builder, M3]**.
  - Only an authoring bundle → parse the Agent Script subagents and targets (`declared`).
  - **Unpublished changes (rev 15; proposed for the Milestone 3 plan):** compare the authoring bundle's (subagent, action, target) set with the planner bundle's (topic, action, target) set. Different → warn "unpublished changes: analyzing the active compiled version". Can't be compared → note that the published state couldn't be confirmed. A missing file never means "no changes", and equal sets don't prove there are none. This replaces comparing the planner bundle's definition file, which a CLI-published bundle doesn't have (ARCHITECTURE §2.2).
  - Authoring bundles not linked to an active version are listed as info.
  - Node IDs: `topic:<AgentDeveloperName>.<localDeveloperName>` and `action:<AgentDeveloperName>.<topicLocalName>.<actionLocalName>` (ARCHITECTURE §3.1). Colliding IDs fail the scan.
  - Shared `GenAiPlugin` and `GenAiFunction` components keep `topic:<Name>` and `action:<Name>`. A local action outside any topic is `action:<AgentDeveloperName>.<actionLocalName>` (approved, rev 10).
  - Record IDs in names are committed as retrieved, and kept out of node IDs.
  - Targets: `standardInvocableAction://` is supported. Any unrecognised scheme is `unbounded`, with a warning.

## D-024 One deterministic scrub, base64-aware, shared with `--redact` (rev 14)
- **Status:** accepted (2026-11-29). Written in Milestone 1; `--redact` reuses it in Milestone 2.
- **Problem:** the retrieved agent metadata contains the platform-generated agent username, which embeds the org ID. One copy sits inside a base64-encoded file, where a text search doesn't find it. Hand-editing is error-prone and not repeatable.
- **Decision:**
  - **One implementation** of decode, replace, re-encode and identifier checks, standard library only, in `src/blast_radius/scrub.py`. It is in the package so that `--redact` can import it from an installed wheel, with its own pseudonyms (ARCHITECTURE §4). `scripts/scrub_sample.py` is the command line for the sample.
  - It decodes base64 files, replaces the agent username with `agent-user@example.invalid`, and re-encodes them in the layout they were retrieved in. A layout it can't reproduce byte for byte is a failure.
  - It reads the username from the fields that hold it (`botUser`, `default_agent_user`, `records/User.json`). Two different agent usernames are a failure, because one placeholder would merge two identities.
  - It edits text in place and never re-serializes XML, JSON or Agent Script, so the committed files stay as the org returned them.
  - It is deterministic and idempotent: running it again changes nothing.
  - It fails loudly, writing nothing, if any org ID or username remains: any org-ID-shaped value except all zeros, any address outside the `example` and `.invalid` domains, and any value given with `--forbid`. It checks file names and decoded content, including base64, XML entities, `\u` escapes and URL encoding. A file it can't read as text is a failure.
  - **It logs every replacement** (file, field, reason), never the old value. Field names come from keys only, so the log can't republish the text it replaced (rev 12). `docs/SAMPLE_ORG.md` records the log.
  - **Template text (rev 10, 12):** Salesforce's template text is not republished. In the committed sample, our Agent Script edit replaces it before publishing; nothing is edited in the builder. The one exception is the platform-generated `AgentScriptInternal_*` variable descriptions, which the scrub replaces with a neutral placeholder. We then check that none of the template's text came back (ARCHITECTURE §11). In test fixtures, `scripts/build_fixtures.py` replaces it with numbered placeholders, using the same decode and re-encode logic, so base64 copies stay consistent.

  - **Fixed exclusion rule (rev 14):** the sample scrub removes `genAiPlannerBundles/*/localActions/*/*/{input,output}/schema.json` and logs the rule, the count and every removed file (D-026). It isn't configurable. It is kept apart from the replacement logic, so `--redact` never drops files, and the fixtures keep theirs. Nothing is removed unless the whole scrub succeeds.

## D-025 Standard Salesforce permission sets get "unassign or replace" fixes (rev 11)
- **Status:** superseded by D-043 (2026-12-05) for severity and fix text; the definition of a standard set stands.
- **Problem:** standard Salesforce permission sets can't be edited. Advice such as "remove permission X from it" can't be followed.
- **Decision:**
  - **Definition:** no namespace, `IsCustom = false`, and not owned by a profile. Profile-owned sets follow the profile rule instead (ARCHITECTURE §2.5).
  - Its grants are reported at **normal severity**. It is not a platform grant.
  - The fix text is **"unassign this standard set, or replace it with a custom set granting only what's needed"**. Never "remove permission X from it", in any output, including the least-privilege diff.
  - How the report schema marks such a fix is settled in Milestone 6. A third `permissionDiff.via` value, `standardSet`, is the obvious candidate. Any schema change is noted in `CHANGELOG.md`.

## D-026 No path in the repo is longer than 160 characters (rev 13)
- **Status:** accepted (2026-12-01).
- **Problem:** Windows limits a full path to about 260 characters unless long paths are enabled. Retrieved agent metadata nests deeply: from `genAiPlannerBundles/` to an action's `output/schema.json` is 151 characters in the fixtures. At 200 characters inside the repo, a clone in a folder path of more than about 58 characters would fail.
- **Decision:**
  - Every tracked path is at most 160 characters. `tests/test_paths.py` also checks new files that aren't ignored, so a long path fails before it is committed. It fails, rather than skips, if git can't be run.
  - The two deep fixtures keep the real retrieved folder names, which leaves 9 characters in front of them: `fx/real/` (and, until D-031, `fx/synth/`). Small fixtures can stay under `tests/`. Since D-031 the synthetic deep fixture is `tests/fixtures/synth/`, whose own names are short.
- **Decided (rev 14, 2026-12-01):** the committed sample leaves out the action schema files, whose paths would be too long. The sample scrub enforces this with a fixed rule (D-024). With them gone, the published sample passes the test. The planned parser doesn't read these files, and `fx/real/` keeps real examples. This is a limit on "the committed sample is whatever comes back".

## D-027 Security and architecture checks are planned before further code (rev 15)
- **Status:** accepted (2026-12-01). Items 1, 2 and 4 were built on 2026-12-03 in the pre-push hygiene pass (D-029); the network test (item 3) covers every test since then. Still planned: the test that only `extract` runs `sf`.
- **Problem:** the tool reads untrusted org metadata and writes a report that people open in a browser. Rules about security and module boundaries that no tool checks would erode as the code grows.
- **Decision:** the checks and the Milestone 7 and 10 requirements are listed in ARCHITECTURE §11. Docs and the README never claim "compliant" or "certified"; they say "checked with" or "mapped to", with links. The first commit comes before the tools, so its gate stays the identifier scan.
- **Decided (rev 16, 2026-12-01):** only `extract` and `ai` may run subprocesses; only `extract` may run `sf`, with its own test. The network test can't see a child process's traffic; that limit is accepted.

## D-028 Walking skeleton: first runtime dependencies, and a sample snapshot built from local files
- **Status:** accepted (2026-12-01).
- **Problem:** the scan needs XML line numbers and report schema validation now, and an offline snapshot before Milestone 2 can extract one.
- **Decision:**
  - Runtime dependencies, pinned in `pyproject.toml`, with `uv.lock` committed: `lxml==6.2.1` and `jsonschema==4.26.0`, for the reasons in D-004. The build backend is `uv_build`.
  - `samples/vulnerable-org/snapshot/` is built by `scripts/build_sample_snapshot.py` from the committed sample. Its records come from the sample's own permission set, with made-up IDs, and the manifest says `"source": "local"`, which the report states as a warning. A test fails if it is stale. Milestone 2 replaces it with an extracted snapshot.
  - Not built yet, and stated in every report: rules R3–R8, the config file, field-level reach and the least-privilege diff. Apex parsing was added on 2026-12-02 (fast-mode Milestone 4 scope, D-005), per class rather than per method.

## D-029 Quality gates: dev tools, local pre-commit hooks, CI
- **Status:** accepted (2026-12-03, before the first public push; hooks changed the same day after an antivirus alert).
- **Problem:** the project rules (CONTRIBUTING.md, SECURITY.md) and D-027 were only checked by hand. A public repository needs the same gates locally and in CI, and the hooks must not download toolchains or create many unknown executables on contributors' machines (CyberCapture flagged the console-script launchers and the Go toolchain that pre-commit's own hook environments create).
- **Decision:**
  - A `dev` dependency group in `uv.lock`: `pytest`, `pytest-cov`, `ruff`, `mypy`, `lxml-stubs`, `types-jsonschema`, `import-linter`, `vulture`, `pip-audit`, `pre-commit` and `pre-commit-hooks`. None ships to users.
  - Every pre-commit hook is `repo: local` and runs `uv run --frozen python -m <tool>`, so versions come from the lock and pre-commit installs nothing of its own. gitleaks is the official v8.30.1 release binary, downloaded by `scripts/gitleaks.py` into the ignored `.tools/` and checked against the release's pinned SHA-256 before it runs; nothing is built from source.
  - Ruff adds the `S`, `B`, `C90` (max complexity 10), `SIM`, `D1` (public docstrings in the package) and `ANN401` rules, among others. `mypy --strict` covers `src`, `tests` and `scripts`. import-linter enforces the D-027 contracts and the stage layering of ARCHITECTURE §10.
  - CI (GitHub Actions, pinned by commit SHA) runs the hooks, gitleaks over the full history, `pip-audit` over every locked dependency, and pytest with branch coverage (at least 85%) on Python 3.11–3.13, Linux and Windows. CodeQL scans Python and the workflows; Dependabot updates `uv.lock` and the actions weekly.
  - `Json` stays `dict[str, Any]`, the only `Any` in the package: it types documents that are validated against their JSON Schemas at each public boundary (D-017). Typed stage files would remove it; mypy reports 216 errors to fix for that, so it is a later change. `ANN401` keeps `Any` out of signatures.
- **Mermaid diagrams (2026-12-03):** a hook renders every ```` ```mermaid ```` block in Markdown with `@mermaid-js/mermaid-cli` and the installed Chrome (`scripts/check_mermaid.py`, which pins the version in one place and runs exactly it with `npx --yes`). Only files with a Mermaid block are rendered. Without Node.js or Chrome the check is skipped locally with a warning, but fails in CI, because GitHub shows a diagram that doesn't parse as an error. Node.js is a development and CI tool only; the product stays Python (D-001).
- **Limits:** `pip-audit` can't check `tree-sitter-sfapex`, which comes from a pinned source archive (D-005); its hash is checked on every install.

## D-030 One generated showcase in git
- **Status:** accepted (2026-12-03).
- **Problem:** the README needs a screenshot, and reviewers want to see a report without installing anything, but generated output in git goes stale silently.
- **Decision:** `docs/assets/showcase/` holds the sample's HTML report and its screenshots at 1440 x 900 (eight since D-032: four map states, light and dark), rebuilt by `scripts/build_showcase.py` with headless Chrome. `screenshots.json` records the SHA-256 of the report they were taken from. `tests/test_golden.py` fails if the report or that hash is out of date, and compares the report JSON with `tests/golden/sample-report.json` (rewritten only by `pytest --update-golden`). Nothing else generated is committed.

## D-031 No real record IDs, no template content, and only deployable sample source in git
- **Status:** accepted (2026-12-03, before the first commit).
- **Problem:** the staged selection held record IDs from the development org (in topic and action names such as `<Topic>_<record ID>`, and in fixture folder names), the Agentforce Service Agent template's topics, actions and structure in `fx/real/` and `tests/fixtures/synth/`, and files in the sample's `force-app/` that publishing produces rather than a person deploys.
- **Decision:**
  - The identifier check (`find_identifiers`, run by `scripts/check_identifiers.py` in pre-commit and CI) flags any 15- or 18-character Salesforce ID, in paths and content, including inside base64, unless it matches the documented fake pattern: a key prefix, nine zeros, three digits and an optional checksum (for example `005000000000001AAA`). The scrub replaces such IDs with fakes, the same ID always with the same fake, in paths and content.
  - Fixtures are fully synthetic or not committed: `tests/fixtures/synth/` is generated from code (`scripts/build_synth_fixture.py`); `fx/real/` is gitignored and its tests skip when it is absent.
  - `samples/vulnerable-org/force-app/` keeps only what a person deploys: `aiAuthoringBundles`, `classes`, `flows`, `objects`, `permissionsets`, `namedCredentials`, `externalCredentials`. `bots/` and `genAiPlannerBundles/` live only in the scrubbed snapshot, which `scripts/build_sample_snapshot.py` keeps as their source.
  - No Salesforce default agent text (template topic and action instructions, descriptions, messages) is committed. `tests/test_template_text.py` checks every committable file, base64 decoded, against digests of six-word runs of that text (`tests/fixtures/template-text.json`, built by `scripts/build_template_digests.py` from a local retrieve), so the repository holds no copy of the text itself. The sample's default topics (`agent_router`, `escalation`, `off_topic`, `ambiguous_question`) keep their names with instructions written for this project.
  - Planning and review notes are kept out of the repository.
- **Supersedes:** the D-023 and D-026 notes that record ID suffixes are kept as retrieved, and that the synthetic fixture (then `fx/synth/`) is a copy of the real-format fixture. It now lives in `tests/fixtures/synth/`.

## D-032 One page with an org map; layout and wording in the report JSON (round 3)
- **Status:** accepted (2026-12-04).
- **Problem:** the tabbed report split one question, "what can each agent do, and does a permission stop it", across six tabs and an agent picker. With several agents and shared users, the paths had to be read per agent and compared by hand.
- **Decision:** the page leads with a generated headline and key figures, then one map of every agent → logic → data → the agent user's permission (the design in the local mockup). The layout is layered: rows ordered by barycenter sweeps, then improved by adjacent swaps while the crossings of the routed lines go down; lines are orthogonal between ports on box edges. The coordinates, the crossing count and every word on the page (boxes, drawer, headline, fixes) are computed in Python and stored in the report as `map`, extending D-010: the script only draws, highlights and shows details. A test fails if the sample's crossings increase.
- **Interaction (revised again 2026-12-05, before merge):** selecting a box traces its lineage and opens its details; selecting it again clears both. Agent buttons only trace. Each box keeps an info button with a 44 px hit area (the icon stays small). Where one agent's line crosses another agent's trunk, it hops (stored per line as `hops`, counted in `map.hops`). Agent, logic and data boxes are wide enough that no label is cut off, the toolbar stays on one line at 1440 px, and the page follows `hashchange`. Supersedes the 2026-12-04 interaction below.
- **Interaction (revised 2026-12-04, after review):** selecting a box highlights its lineage and nothing else; the details drawer, which covers part of the map, opens only from the box's info button (or a "Fix these first" card) and closes with Esc or its close button, leaving the highlight. The theme toggle is in the page header, as in the design.
- **Constraints kept:** the CSP still allows only the page's own script and style by hash, so positions are rules in that style sheet, not inline styles; all text is escaped; no network; meaning is never carried by colour alone (each box states its mode in words, each line has an accessible label).
- **Colours:** the mockup's palette, except where WCAG AA needs more contrast: light-theme secondary text `#6E6E76` (was `#8B8B93`), the light "unverified" line `#E8590C` (was `#F76B15`, 2.8:1), structural lines `#8B8B93` / `#738091`, and dark secondary text `#9AA4B2`. A test checks both themes.
- **Supersedes:** the tabs, matrix and agent picker of D-010's 2026-12-02 revisions.

## D-033 Rules R3–R8, and "needs config" instead of silence
- **Status:** accepted (2026-12-04).
- **Problem:** only R1 and R2 existed; the report said so, but a reader could still take an absent finding for a clean result.
- **Decision:** R3–R8 are implemented as ARCHITECTURE §2.5 and RULES.md describe. The least-privilege diff is computed once per agent user (rev 13) and stored as `agentUsers`; R3's findings are keyed per agent user (revised 2026-12-05, before merge): one per user and object, `R3:agents:<A>,<B>:unused:object:<Object>`, listing every agent of the user, like R8; an unused View All is merged into that finding. Every finding carries an `agents` list. R4 and R5 need the config's sensitive fields and untrusted inputs: without `--config` they are listed in `scope.rules` as `needsConfig`. Every rule is always listed with `found`, `nothingFound` or `needsConfig`. A finding that rests on an unverified assumption is at most `inferred`.

## D-034 Config: only from `--config`, and unapplied settings fail loudly
- **Status:** accepted (2026-12-04).
- **Problem:** ARCHITECTURE §8 reads the config from the current directory too, so the same scan could give different reports depending on where it runs. Suppressions and redaction aren't implemented, and silently ignoring them would show findings someone accepted, or unmasked user names someone asked to hide.
- **Decision:** the config is read only from `--config`, validated against `config.schema.json`. Non-empty `suppressions` and `redact: true` fail the scan with a clear error; `failOn` is accepted and the report warns that it isn't applied yet.

## D-035 SYNTHETIC demo agents in the sample snapshot
- **Status:** accepted (2026-12-04).
- **Problem:** the committed sample has one agent, so the report couldn't show a shared agent user (R8) or an agent whose permissions do apply, and the `Lab_Agent` retrieve timed out (rev 16).
- **Decision:** `samples/vulnerable-org/synthetic/` holds made-up metadata that is never deployed: `Lab_Agent` (same agent user, Close Case and Get Case Status), `Order_Help_Agent` (its own user and `Order_Help_Access`, one user-mode Flow, `Get_Order_Status`, that reads Order). `scripts/build_sample_snapshot.py` adds them to the snapshot with fake IDs and lists their node IDs in the manifest's optional `synthetic` field. The report labels them SYNTHETIC and says so in its footer.

## D-036 Mode evidence as a fixed code, token and line
- **Status:** accepted (2026-12-04).
- **Problem:** `modeRule: "context"` said only that a site took its node's context, not why, so a reviewer couldn't check a system-mode claim against the source.
- **Decision:** each data and `sendsTo` edge carries `modeReason`: a code from a fixed enum, the source token that decides it, and the token's line. The schema rejects anything else, including `modeRule`. A test confirms that every system-mode site in an API 68.0 sample class has an explicit system-mode token on the recorded line. Schema `0.2.0`. The parse stage's `logic.json` holds the same code (`modeReason`, `modeToken`, `modeLine`) and no raw `mode` or `modeRule`; the graph decides a site's modes from the code alone.

## D-037 Playwright, as a dev dependency, for checks only a browser can make
- **Status:** accepted (2026-12-05).
- **Problem:** the map's Read glyph drew its pupil as an empty outline: the CSS styled only `path`, and the pupil is a `circle`. Text checks of the CSS passed. Whether a shape is visible depends on the cascade, which only a browser computes.
- **Decision:** `playwright` (Python, 1.65) is a dev dependency, never a runtime one. `tests/test_glyphs_browser.py` renders the sample report with the installed Chrome (found as `scripts/build_showcase.py` finds it; no browser download) in an offline context, in both themes, and checks every operation-glyph shape in the legend and on the map has a visible stroke or fill, and that the pupil is filled in its glyph's colour. The probe runs in a child process, because Playwright's event loop uses local sockets that the test suite's network guard refuses. The test skips when Chrome isn't installed; GitHub's hosted runners have it.
- **Also:** the legend and the map now style the glyphs with one pair of rules (stroked paths, a filled pupil) in a `--glyph` colour each place sets.

## D-038 Actions the tool doesn't analyze: named, may send, counted by type
- **Status:** accepted (2026-12-05). The map's one box per action, and R7's one finding per action, are superseded by D-044 (one node and box per target, one shared Any object box).
- **Problem:** an agent action whose target type isn't `flow` or `apex` (a prompt template, an External Service, an MCP tool, a Data 360 retriever, a standard action, …), and a Flow action call that isn't `apex` (Send email, an email alert, an External Service, …), became one unbounded step that could read or change any object. Its message named only the raw type, it never counted as possibly sending data out, though sending is the main thing many of these do, coverage counted it as one site with no type, and the map didn't show it at all.
- **Decision:**
  - Each type gets a readable label (`AGENT_ACTION_TYPES`, `FLOW_ACTION_TYPES` in `graph/model.py`; SOURCES C2, C26). An unknown value is labelled with its raw text; a missing one as "No target type" or "No action type".
  - Such a step is the worst case twice: an unbounded step that may read or change any object, as before, and an unbounded `sendsTo` edge to **one shared node**, `unbounded:unknown-destination`. The possible send is **not** a reach `send` entry, so R6 and R4 don't fire for it: nothing is known to be sent. R7 says "It may also send data out of the org, to an unknown destination." and gives a review-by-hand fix. **R1 doesn't fire for it** (the edge carries `attrs.notAnalyzed`): R7 already says it may run in system mode, and a second finding about the same unknown would only repeat it.
  - Titles and drawers name an action readably, with its type: "Track Order Shipment (External Service)", not its node ID.
  - It stays one unresolved site in coverage, and is also listed by type in `coverage.notAnalyzed` ("1 action not analyzed: 1 External Service").
  - The map draws an action that can't be followed as its own box (topic › action, its target, "External Service · not analyzed"), with dashed lines to Any object and to one dashed "Unknown destination · may leave the org" box, at the bottom of its group like an endpoint. The "Leaves the org" filter includes it; the key figure says "1 sends data out · 1 more may". The action's drawer separates what the metadata says (topic, action, target, type) from what isn't known (data touched, where it sends).
  - An unresolved invocation or call that may run in user mode now also marks the agent user's least-privilege diff incomplete, as an unresolved data site already did: it might use any grant, so unused grants are suggested for review, not removal. Every text then follows the diff: permission rows ("Bypassed ×3 · review", not "not needed"), the agent and object drawers, the fixes, R3's fix, and the figure ("grants never used · review first"). The permission box of such a step's Any object says "Any grant may apply" for Read, Create, Edit and Delete, and "Any grant may apply in user mode; none limits it in system mode."
  - The report footer lists one short line per unresolved site ("Order_Help_Agent_v1.genAiPlannerBundle:24 External Service, not analyzed"); the full reason stays in the drawer.
  - In the sample, the External Service action is on the SYNTHETIC `Order_Help_Agent` (its own agent user), so the shared agent user's diff stays complete and keeps its "remove" advice.
- **Not done:** reading prompt templates, External Service specs or retriever definitions. Each would need its own parser and sources.

## D-039 Map rows: each group laid out on its own, several weights tried
- **Status:** accepted (2026-12-05).
- **Problem:** adding an action to the SYNTHETIC Order Help Agent took the map from 7 crossings to 10, all of them among Sample Service Agent's lines, which hadn't changed. Two things tied the groups together: the vertical channels for bending lines were spread across every bending line on the map, and the row-ordering sweeps were scored on the whole map's crossings. The sweeps' result also depended on how much an agent's row weighs against data rows, a ratio that changed when any group grew.
- **Decision:** each group spreads its own lines over the gutter (groups sit in separate bands of rows, so they never cross); each group keeps the rows of its own best sweep; and the sweeps run once per agent-row weight in `SCALES` (1.0, 2.0, 6.0), each improved by the existing adjacent swaps, keeping the layout with the fewest routed crossings (the first on a tie) and stopping at one with none. It stays deterministic. The sample goes to 5 crossings, from 7 before this change.
- **Performance (profiled 2026-12-05):** trying seven weights made a sample scan take 5.4 s, 97% of it in layout: every row-swap trial rebuilt the geometry, every rebuild re-ran the channel search, and every channel trial counted all segment pairs. A 30-agent, 200-box org didn't finish in 10 minutes. Now:
  - The crossing counts are exact but faster: vertical segments indexed by x (only a horizontal and a vertical segment can cross), and straight-line crossings counted as inversions, O(n log n). Tests check both against the old brute-force counts.
  - The channel search runs at most `LOCAL_PASSES` passes, like the row swaps.
  - Up to `TRIAL_SEARCH_MAX` (24) data lines, row-swap trials search the channels, as before; up to `LOCAL_SEARCH_MAX` (80), trials keep the first channel order and the search runs once at the end; a bigger map keeps its barycenter order. The sample (16 lines) lays out exactly as before.
  - A sample scan takes about 0.4 s; the 200-box org lays out in about 0.4 s. `tests/test_performance.py` holds them under 2 s and 5 s.

## D-040 One read-only `sf` runner with an allow-list
- **Status:** accepted (2026-12-05).
- **Problem:** `blast-radius extract` runs the Salesforce CLI against a real org. The project's first rule is read-only against orgs, and a settings deny-list only guards Claude Code's own shell, not the tool's code. `sf org display --verbose` prints an auth URL (a secret), and `sf data query --query` would put SOQL on a `cmd.exe` command line on Windows, where `sf` is a `.cmd` script.
- **Decision:** every `sf` call goes through `Sf.run` (or `Sf.cli_version`) in `extract/sf.py`, which checks the command and its flags against `ALLOWED_COMMANDS` before any process starts, and raises `ReadOnlyViolation` otherwise. The allow-list is:
  - `org display` (`--target-org`): the org ID, API version and connection status;
  - `data query` (`--target-org`, `--file`);
  - `project retrieve start` (`--target-org`, `--manifest`, `--output-dir`): a package.xml into a temporary SFDX project;
  - `version` (no flags, no org), for the manifest's `sfCliVersion`. It is local and never contacts an org; added with the human's approval (2026-12-05), since no other allowed command reports the CLI version.

  Every other command targets the org the human named. The runner adds `--json` and runs `sf` as an argument list with no shell and no stdin. Every flag value must match a small character set with no shell metacharacters and may not start with `-`. SOQL goes in a temporary file. Every path flag and working folder must be inside the system's temporary folder. `SF_DISABLE_TELEMETRY` and `SF_SKIP_NEW_VERSION_CHECK` are set: otherwise `sf` starts detached background processes that inherit the working folder, which kept the temporary project locked on Windows, and it would send usage data about the run (SOURCES C27). Tests check that write commands, unknown flags, unsafe values and paths outside the temporary folder never reach the transport. Tests use a fake transport that answers from recorded, SYNTHETIC JSON.
- **Windows without `cmd.exe` (2026-12-07):** a temporary folder under a user name such as `José O'Brien & (Co)` failed the character check, because `sf.cmd`'s arguments pass through `cmd.exe`. The runner now finds the CLI's own Node entry point in the known layouts and starts it directly: the Windows installer (`<install>\bin\sf.cmd`, with its bundled `client\bin\node.exe` and `run.js`, or the update `%LOCALAPPDATA%\sf\client\bin\sf.cmd` names, as `sf.cmd` itself prefers), and npm installed globally (`node_modules\@salesforce\cli\bin\run.js`, with the `node.exe` beside it or on PATH). An `.exe` shim (Volta) and non-Windows systems involve no `cmd.exe`. Then a path flag may hold any character but control characters and `"`, still inside the temporary folder and not starting with `-`; every other value keeps the strict set, and the allow-list and arguments are unchanged. If no known layout matches, the strict check stays, and its error names the temporary folder and suggests `set TMPDIR=C:\temp` (SOURCES C27).
- **Long paths on Windows (2026-12-07):** a planner bundle's deepest retrieved files are about 125 characters below the output folder, so a long temporary folder passed Windows' 260-character limit: removal failed (`WinError 145`), and `rglob` skipped those files without an error. Temporary folders (`common.temporary_folder`) have 8-character random names and the retrieve writes to `o`; Python reads inside them, and removes them when plain removal fails, in extended-length form (`\\?\`). A folder that can't be removed fails the scan, since it may hold org data.
- **Also:** import-linter's "only extract and ai run subprocesses" contract now allows indirect imports, so `cli` (and later `pipeline`) may call `extract`; they still may not import `subprocess` themselves.

## D-041 Records in chunks; a result cut short is split, never kept
- **Status:** accepted (2026-12-05).
- **Problem:** `sf data query` fetches at most its configured record limit (`org-max-query-limit`) and, past it, only warns: the JSON still says `status: 0`, with `totalSize` larger than the rows returned (SOURCES C27). A large org's permission rows can pass that limit (one profile-owned set on the sample org has 678 field permissions), and a list of IDs in one query has no fixed bound.
- **Decision:** queries filtered by IDs run with at most `CHUNK` (100) IDs each. Every result must say `done: true` with `totalSize` equal to the rows returned. If not, the chunk is split in two and retried, down to one ID; if one ID's rows still don't fit, extraction fails, naming the query and the setting to raise. Rows keep only the fields docs/SNAPSHOT.md lists, duplicates are dropped, and rows are sorted by their canonical JSON, so the same org gives byte-identical record files.
- **Not done:** Bulk API export (out of scope for v0.1).

## D-042 Metadata retrieved round by round, from the agents to everything they reach
- **Status:** accepted (2026-12-05).
- **Problem:** the scan needs each agent's version and planner bundle, and the source of every Flow and Apex class the agent can reach, however deep. A call to a class that isn't in the snapshot isn't followed (the scan's known gap for managed classes), so a snapshot missing an owned class would under-report reach. Retrieving everything would be simpler but is unbounded in a large org, and `PermissionSet` metadata isn't read at all.
- **Decision:** `org_snapshot.py` retrieves in rounds, each a `sf project retrieve start --manifest` of the new components into a fresh temporary SFDX project (at most 200 components per retrieve):
  1. `Bot` for the chosen agents; then the `GenAiPlannerBundle` each active `BotVersion` names.
  2. The Flows and Apex classes the agents' actions target (read with the scan's own parser, `parse_agents`).
  3. What those call: each Flow's subflows and Apex actions (the scan's `parse_logic`), and every org class whose name appears as an identifier anywhere in a retrieved class. Matching identifiers rather than parsed calls can only retrieve more.
  4. A class that can have subclasses or implementations (`interface`, `abstract` or `virtual` anywhere in its source) makes every class the org owns retrieved once: a call through it may run any descendant, and descendants name their parent, not the other way round. `ApexTypeImplementor` was considered: it covers interfaces only, not subclasses, and its reference says it can return nothing before compilation.
  5. Repeat until no new name turns up, at most `MAX_ROUNDS` (30); past that the extraction fails.

  Only components the org owns are retrieved: classes by `ApexClass.NamespacePrefix` (none, or the org's own), Flows by `FlowDefinitionView.NamespacePrefix`. A managed Flow gets its `FlowDefinitionView` and active `FlowVersionView` rows, so the scan classifies it as today (ARCHITECTURE §6.1). A managed or missing class, and a Flow the org doesn't have, are left out and listed by the extractor; the scan treats them as the worst case, as for an assembled snapshot. An owned component the retrieve doesn't return fails the extraction (a retrieve reports success even when components failed, C19).
- **Checked:** an org scan of the committed sample, served by a fake `sf`, gives the same findings, paths, edges, reach, coverage and agent-user diff as a scan of the snapshot itself (`tests/test_org_snapshot.py`); on the sample org, Sample_Service_Agent's R1, R2, R6 and R7 findings, modes, evidence and per-path bypass status match the committed sample exactly.
- **Not done:** calls from Apex into managed classes are still not followed (a scope note says so); Apex that starts Flows (`Flow.Interview`) isn't followed.

## D-043 Grants the org can edit, and grants Salesforce provides
- **Status:** accepted (2026-12-05). Supersedes D-025's severity and fix text, and the "platform (managed), info level" label of ARCHITECTURE §2.5 (rev 10).
- **Problem:** on the sample org, the agent user's Salesforce-provided sets (`AgentforceServiceAgentSecureBase`, the managed group `AgentforceServiceAgentUserPsg`) gave 263 grants the sample doesn't have. R3 turned 101 of them, each a View All, into medium findings telling the admin to remove a grant nobody in the org can remove, and the "grants never used" figure counted all of them. Where a custom set and a Salesforce-provided set both gave a grant, the advice "remove it from the custom set" didn't say the access would stay.
- **Decision:**
  - **Each assigned set is editable or Salesforce-provided** (`parse/identity.py`, from `PermissionSet` fields; SOURCES C30):
    - editable: `custom` (`IsCustom` true, no namespace or the org's own), `profile` (owned by a custom profile) and `standardProfile` (owned by a standard profile, `IsCustom` false: the org can't edit it, but by rev 10's rule a profile grant is never platform, so it is shown in full, never summarized), `group` (a group's own set, unless the next rule applies);
    - Salesforce-provided: `platform` (a namespace that isn't the org's), `standard` (`IsCustom` false, not profile-owned; D-025's definition), `platformGroup` (a group, not managed, whose members in `PermissionSetGroupComponent` are all Salesforce-provided sets; muting sets only take grants away and don't count). A group without component records stays editable.
  - **Advice by kind:** a custom set, group or custom profile: "remove". A standard profile: "Standard profiles can't be edited: give the agent user a custom profile without this grant, or accept it." A `platformGroup` summary adds "To narrow it, add a muting permission set to this group."; a managed group doesn't, since the org can't change it.
  - **R3 findings and removal advice cover only grants an editable set gives.** A grant that a Salesforce-provided set also gives is still advised for removal from the editable set, and the finding says that removing it there won't remove access, naming the set that keeps it (`stillGrantedBy` in the diff). A View All or View All Data that only Salesforce-provided sets give gets no finding of its own.
  - **One low-severity summary per Salesforce-provided set** that grants anything (`R3:agents:…:platform:<set>`): its counts of Read, Create, Edit, Delete, View All (and Modify All, View All Data, Modify All Data when present), that it is Salesforce-provided and can't be edited, and the objects the agents' user-mode steps reach through it, or that none do. Its fix says there is nothing to remove there.
  - **Diff:** each grant carries `platformGrantedBy`; its source (`via`) is `platform` when only Salesforce-provided sets give it, otherwise `permissionSet`, `group` or `profile`. Diff items name only editable sets. The "grants never used" figure counts editable grants only and reads "<n> of <m> editable grants never used · <k> more from Salesforce" (k: grants only Salesforce-provided sets give that no user-mode step uses). The agent's drawer names the Salesforce-provided sets.
  - Reach is unchanged: a Salesforce-provided grant still allows what it allows, and `grantedBy` names it.
  - Report schema `0.3.0`: `agentUsers[].setKinds`, `platformGrantedBy`, `stillGrantedBy`, and the new `via` values.
- **Result on the sample org (Sample_Service_Agent):** R3 goes from 104 findings to 5: three unused-grant findings for `Support_Agent_Access` (Case's Create also notes `AgentforceServiceAgentSecureBase`) and two platform summaries. The figure reads "6 of 9 editable grants never used · 260 more from Salesforce".
- **Not done:** group expansion and muting (Milestone 2, part C): a group's grants still come from its own aggregated `PermissionSet` row.

## D-044 A real org's template agent on one page: one node per target the tool can't follow
- **Status:** accepted (2026-12-06).
- **Problem:** a full scan of the sample org, whose builder-made `Lab_Agent` calls 16 managed template Flows and one standard action from 26 actions, gave a 7,318 px page: 27 "Any object" boxes, each with its own permission box; one logic box per action, so a Flow used by three actions was three boxes; R7 once per action (27) and R1 on 20 managed Flows whose run mode isn't known; R2 and the headline counting unbounded reach ("One agent can delete DataQueryWorkspace records", capital included); fix cards advising to "restrict the runtime target" of a Flow whose target is fixed and whose source just can't be read; and a 27-line coverage footer.
- **Decision:**
  - **Graph:** a target the tool can't follow is one node of type `unresolvedTarget`, `target:<target type>:<name>`: a managed Flow (`kind: managedFlow`, with its namespace, installed package, `FlowVersionView.RunInMode` and API version), a Flow the org doesn't have (`missingFlow`), an Apex class without source (`missingClass`), or an action or Flow action call target that isn't analyzed (`notAnalyzed`, with its type). The action or Flow element that invokes it points at it (`invokes`/`calls`, declared), and it owns the worst-case step. Coverage stays one site per invocation, and each unresolved site names its `target`. A step inside code (a query built at runtime) keeps its owner, as before.
  - **R7:** one finding per owner, so per target, listing the actions that use it and their topics ("Used by 6 actions in …: Topic › Action, …"). Its fix depends on the kind: a managed Flow with no installed package name, "Salesforce template: confirm the agent needs it, or replace it with your own Flow in user mode." (SOURCES C31); with a package name, the same advice naming the package. Never the runtime-target advice, which stays for queries and endpoints built at runtime.
  - **R1:** on a managed Flow only when `FlowVersionView.RunInMode` is a system mode. With no recorded run mode, or `DefaultMode`, its steps are still the worst case for reach, and R7 reports them.
  - **R2, the headline and the key figures** use declared and inferred reach only. Steps that can't be resolved get their own line under the headline: "N steps not analyzed may also read, change or send data." The headline joins up to three clauses ("A, b, and c."), capitalising only its first letter; with no known clause but high findings it says "No analyzed step deletes records, sends data out of the org or changes records in system mode."
  - **Map:** one logic box per target (Flow, class, standard action), whatever actions and agents use it; with several actions, its top line lists their topics ("Case Management, Delivery Issues +2"). Every step that isn't analyzed draws its line to one shared "Any object · Not analyzed" box with one permission box (only the map has this node; the graph keeps each step's own unbounded node and evidence); a query built at runtime keeps its own box. A managed Flow's box says "Managed Flow · Salesforce template" (the drawer and screen-reader text add "· source not readable") and its drawer gives the run mode. An object box says "Object · 21 fields"; the drawer lists them. One fix card covers all managed Flows from one origin ("Confirm the agent needs its 16 Salesforce template Flows"). The coverage footer is grouped by kind of target, each target with its count and lines.
  - Report schema `0.4.0`: node type `unresolvedTarget`, `coverage.unresolved[].target`.
- **Result:** the sample org's full report goes from 7,318 px to 3,432 px at 1440 px wide; findings from 68 to 37 (R1 30 → 11, R2 4 → 1, R7 27 → 18). `tests/fixtures/template-agent/` (SYNTHETIC, built by `scripts/build_template_fixture.py`, shaped like that agent: 21 managed Flows, 6 actions on one standard action) is held under 3,500 px by a browser test.
- **Not done:** the "Salesforce template" label rests on an observation (no installed package name), not on a documented field.

## D-045 Steps and targets, groups that expand, operations you can trace
- **Status:** accepted (2026-12-06). Refines D-044.
- **Problem:** after D-044 the sample org's page mixed words ("18 steps not analyzed" in the headline, "from 17 steps" on the box, "6 actions not analyzed" in the figure, for 27 unresolved sites across 17 targets), still drew 17 boxes for one agent's template Flows, labelled them "Salesforce template" on an inference, never said that a Flow whose source can't be read may also send data, put op icons on every line into the shared box, and opened the drawer at the top of the map even when the map was scrolled. A read-only check (2026-12-06) found that the template Flows' definitions can't be read (SOURCES C31), but that the action schemas name the records some actions take or return (C32).
- **Decision:**
  - **One vocabulary.** A *step* is an unresolved site (one invocation or call); a *target* is a distinct Flow, class or action it calls. Headline note: "<n> steps the tool can't analyze may also read, change or send data."; figure: "<a> / <b> steps analyzed · <n> not: <x> managed Flow, <y> standard action, <z> runtime query"; shared box: "From <k> targets"; footer: per kind, "<k> targets, <n> steps". The CLI summary uses the figure's words. A test checks that all four agree.
  - **Managed Flows by fact:** "Managed Flow · <namespace> namespace". The drawer adds "Installed without a package name, which suggests a Salesforce template (unverified, SOURCES C31)." when it has no package name, or names the package. Fix: "Managed Flow from the <namespace> namespace, without readable source: confirm the agent needs it, or replace it with your own Flow in user mode."; for several, the plural ("confirm the agent needs them").
  - **Unreadable source may send:** a managed Flow, or an Apex class without source, also gets a possible-send step to the shared Unknown destination, as an action that isn't analyzed does (D-038); R7 says so, R6 doesn't fire.
  - **Shared box:** lines into "Any object · Not analyzed" carry no operation icons; the box shows Delete, Edit, Create and Read once.
  - **Groups:** per agent, more than three managed Flows of one namespace, or more than three standard action targets, that only that agent uses and no logic calls, are one box ("21 managed Flows · <namespace> namespace") with one line to the shared box and one to Unknown destination. Selecting it shows each target nested under it, and again collapses them; the state is in the URL hash (`open=`). The page holds a layout for every combination of open groups, laid out at build time like the rest of the map. **Limit:** this is done for up to three groups (`MAX_GROUP_VARIANTS`, 2³ = 8 layouts); with four or more, the groups open and close together (two layouts), so the page stays small. Its drawer lists each target with its topics, run mode and evidence. One fix card covers a namespace's managed Flows, counts their actions ("20 actions in Lab_Agent_v1.genAiPlannerBundle") and selects the group box, whose drawer has the lines.
  - **Possible reach in traces:** a trace (a box, an agent, an operation icon or a legend operation) walks known edges only. Lines that can't be resolved but may take part (for an object, every unresolved line that may read or change; for an operation, those that may do it; for an agent or logic box, those below it), with the shared box and the boxes above them, show dashed at reduced emphasis; known paths stay fully lit. The status line counts both: "1 path deletes Case · 17 targets not analyzed may also".
  - **Mode bar and figure:** the bar is captioned "Data connections (<total>)" and counts every logic–data line; the figure says "<a> of <b> known data connections bypass permissions", where known = total − can't be resolved.
  - **Operations you can trace:** an operation icon on a line is a button (keyboard reachable, `aria-pressed`, a 44 px hit area drawn under the visible icons so each icon wins over its neighbours' hit areas) that traces every path with that operation to that object, back to the agents (`trace=D:object:Case`). An operation in the legend is a 44 px button that shows only the lines doing it, the others fading (`op=D`). Both show in the status line with a Clear button.
  - **Drawer:** fixed in the viewport, just below the header while it shows, its height the viewport's minus that; it has its own scroll and opens at the top of its content, wherever the page is scrolled.
  - **Action schemas, display only:** a target's drawer says "Takes a Contact (from the action's input schema)" or "Returns a Case (…output schema)" when an action that uses it has a `lightning__recordInfoType` parameter (C32). Reach doesn't change: a schema names the records an action passes, not what its target reads or writes.
- **Not done:** reading Salesforce Help's per-action data-usage tables (they describe default actions, not the installed version, so they can't bound reach).
