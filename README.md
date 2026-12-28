# Agentforce Blast Radius

**See what your Agentforce agents can actually do, and as whom.**

An Agentforce Service Agent runs as one fixed agent user. Through its subagents and actions it calls Flows and Apex, and some of those run in **system mode**, where the agent user's permissions don't apply. None of this is visible in one place in Setup. `blast-radius` reads a **snapshot** of an org (its agent metadata source plus its permission records), built from the org with the Salesforce CLI or assembled by hand, traces every path from each agent through its actions and code to the data it reaches, and shows **what** each agent can read, create, edit or delete, **in which mode**, **through which path**, and **whether a permission actually limits it**. It runs locally, reads the org only through read-only Salesforce CLI commands, never changes it, and works without AI.

![The org map for the sample: three agents, the Flows and Apex classes they run, the objects and endpoint they touch, and whether the agent user's permission applies to each](docs/assets/showcase/map-light.png)

> **Status: 0.2.1.** Scans your org's agents, with rules R1–R8 and the least-privilege diff, from a snapshot that `scan --org` builds for you with the Salesforce CLI, read-only. The `demo` command is planned. See [CHANGELOG.md](CHANGELOG.md).

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and, until the Apex grammar publishes wheels, a C compiler (Visual Studio Build Tools on Windows, gcc or clang elsewhere; see [D-005](docs/DECISIONS.md)). From a clone of this repository:

```bash
uv sync --locked
uv run blast-radius scan --snapshot samples/vulnerable-org/snapshot --out out/demo
# then open out/demo/blast-radius-report.html in a browser
# rules R4 and R5 also need the project config:
uv run blast-radius scan --snapshot samples/vulnerable-org/snapshot --out out/demo \
    --config samples/vulnerable-org/blast-radius.config.json
```

**What it scans:** a snapshot folder with `manifest.json`, the metadata source in `metadata/` and permission records in `records/` ([docs/SNAPSHOT.md](docs/SNAPSHOT.md)). The sample's snapshot is committed (rebuilt by `scripts/build_sample_snapshot.py`).

The scan above reads the committed snapshot of a synthetic sample org; two of its three agents, `Lab_Agent` and `Order_Help_Agent`, are SYNTHETIC additions ([samples/vulnerable-org/synthetic/](samples/vulnerable-org/synthetic/README.md)). No Salesforce org or network access is needed, and the report is one self-contained HTML file. The same report, with screenshots, is in [docs/assets/showcase/](docs/assets/showcase/).

### Scan your org

Needs the [Salesforce CLI](https://developer.salesforce.com/tools/salesforcecli) (`sf`), logged in to the org. The user you log in as needs View Setup and Configuration.

```bash
sf org login web --alias my-org
uv run blast-radius scan --org my-org --out out/my-org
# only some agents, and keep the snapshot in out/my-org/snapshot:
uv run blast-radius scan --org my-org --agent My_Agent --keep-snapshot --out out/my-org
# or build the snapshot only:
uv run blast-radius extract --org my-org --out out/my-org-snapshot
```

`--org` takes an alias or username; there is no default org. The tool reads the agents, their agent users and those users' permissions, and retrieves each agent's metadata and every Flow and Apex class it reaches, using only read-only `sf` commands ([SECURITY.md](SECURITY.md)). The snapshot and the reports hold your org's data: keep them out of git. Flows and classes in managed packages can't be retrieved; they are listed and treated as the worst case.

Exit codes: `0` reports (or the snapshot) written; findings don't change it. `1` the scan or extraction failed and no report was written. `2` invalid command line.

## How it works

```mermaid
flowchart LR
    org[("Salesforce org")] -->|"sf CLI, read-only<br/>(--org), or a retrieve<br/>and exported records"| snap
    snap["Snapshot<br/>metadata + permission records<br/>manifest with content hash"] --> parseStep
    parseStep["Parse<br/>agents, subagents, actions<br/>Flows, Apex (tree-sitter)<br/>permission sets"] --> graphStep
    graphStep["Graph<br/>every reachable step<br/>with its run mode<br/>and confidence"] --> rulesStep
    rulesStep["Rules R1–R8<br/>least-privilege diff<br/>per agent user"] --> reportStep
    reportStep["Report<br/>JSON (versioned schema)<br/>HTML org map (offline, strict CSP)"]
```

Each stage passes plain JSON to the next; there is no database or server. The run mode of every database operation is decided where it happens: the Flow's run context, the Apex class's sharing declaration and API version, and explicit `WITH USER_MODE` or `AccessLevel` arguments ([ARCHITECTURE §5.1](docs/ARCHITECTURE.md)). Every edge carries a confidence label (`declared`, `inferred`, `ai-resolved` or `unbounded`), and every finding carries its full path with file and line for each step. Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Decisions: [docs/DECISIONS.md](docs/DECISIONS.md). Salesforce behaviour it relies on, with sources: [docs/SOURCES.md](docs/SOURCES.md).

## What it covers, and what it doesn't

**Covers today**

- Agentforce **Service Agents** (one fixed agent user), their active version, subagents (called topics before April 2026, and `localTopics` in the metadata) and actions.
- Flows: run context, record operations, Apex actions and subflows.
- Apex: sharing declarations and inheritance, user and system mode (including the API 67.0 user-mode default), SOQL, SOSL, DML, `Database` methods, callouts, calls between classes, and dynamic queries built from constants.
- The agent user's object permissions, View All, Modify All, View All Data and Modify All Data, through permission sets, and every way each grant is used: in user mode, bypassed in system mode, or never.
- Rules **R1–R8**: system-mode escalation, destructive reach, over-privileged agent user (with a least-privilege diff per agent user), untrusted input to outbound, sensitive field exposure, external reach, unresolved reach and shared agent users ([docs/RULES.md](docs/RULES.md)). R4 and R5 need `blast-radius.config.json` (`--config`); without it the report says "needs config". Checked against the sample's answer key, [expected-findings.json](samples/vulnerable-org/expected-findings.json).
- **The report:** one offline page with a generated headline and an org map of every agent → logic → data → the agent user's permission. Select a box or an agent to trace its lineage and see why, the evidence with file and line, and the fix. Light and dark themes.
- **Coverage:** every report counts the steps it resolved and lists the ones it couldn't, with the cause. "No findings" never means "safe".

**What it doesn't cover yet**

Actions it doesn't analyze are reported as the worst case, never skipped. An agent action or Flow action call of any type other than Flow or Apex is treated as able to read or change any object and to send data out of the org, to an unknown destination. Rule R7 flags it, the map shows it with a dashed "may leave the org" line, and the report counts it by type ("1 action not analyzed: 1 External Service").

- **Prompt templates** and their grounding: the records and fields a template pulls in.
- **Data 360** retrievers and data spaces.
- **External Services, MuleSoft and API actions:** what they send, and where.
- **MCP tools and Agent2Agent** calls.
- **Standard actions** (the platform's built-in agent actions).
- **Experience Cloud guest users** as the identity an agent runs as.
- **Record-level sharing** (org-wide defaults, roles, sharing rules) isn't evaluated, so object-level reach is an upper bound.
- **Big maps:** maps with more than 80 data lines are laid out but not untangled; use the agent buttons and filters.
- Apex is read per class, not per method: every operation in a reachable class counts. Calls into classes outside the snapshot, such as managed packages, aren't followed, and neither are calls on a value a method returns (`getService().run()`). A call to an interface or a virtual class also reaches its implementations in the snapshot.
- Flows are analyzed at object level, not field level.
- Automation triggered by the agent's writes isn't followed: Apex triggers and record-triggered Flows on objects the agent creates, edits or deletes also run, but aren't part of the reach yet.
- **Outbound and asynchronous Apex beyond callouts:** `setEndpoint` callouts are shown; `Messaging.sendEmail`, platform events (`EventBus.publish`) and queued or future jobs aren't detected yet, and aren't counted as unresolved.
- Suppressions, `failOn` and `redact` in `blast-radius.config.json` (a config with suppressions or `redact: true` fails the scan rather than be ignored), and field classification from metadata (sensitive fields come from the config).
- Employee Agents.

When the tool can't resolve a step, it assumes the worst: a system-mode step it can't follow is treated as able to reach any object.

## Security model

- **Read-only against orgs.** `--org` runs only allow-listed `sf` commands through your existing CLI login: `org display`, `data query` (setup and permission objects, never business records), `project retrieve start` (into a temporary folder) and `version`. The runner refuses anything else before it starts, and a test checks that deploy, delete, assign and every other write is refused. It never deploys, changes records or runs Apex.
- **Local and offline.** No server and no telemetry; the CLI's own telemetry is turned off for its calls. A scan of a snapshot opens no network connections, and a test enforces this. Only the extraction stage (and the planned AI resolver) may start a subprocess, enforced by an import contract.
- **Metadata is untrusted input.** XML with a DOCTYPE is refused, and the parser resolves no entities and loads nothing from the network. Every string from metadata is escaped in the HTML report, the embedded JSON can't close its script tag, and a strict Content-Security-Policy allows only the page's own script and style by hash, with no connections.
- **No real org data in git.** The sample org is synthetic. Fixtures from a real Developer Edition org are scrubbed of org IDs and usernames, including inside base64 files; gitleaks and an identifier check run on every commit.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The same checks run before each commit and in CI: ruff, mypy `--strict`, import-linter, vulture, gitleaks, pip-audit, CodeQL, and pytest with at least 85% branch coverage on Python 3.11–3.13, Linux and Windows.

## License

Apache-2.0. See [LICENSE](LICENSE).

## Not affiliated with Salesforce

This is an independent open-source project. It is **not affiliated with, sponsored by or endorsed by Salesforce, Inc.** "Salesforce" and "Agentforce" are trademarks of Salesforce, Inc. and are used here only to describe what the tool works with.
