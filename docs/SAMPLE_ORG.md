# Sample org setup

How to build the synthetic sample org in a Salesforce **Developer Edition** org, and how to run the runtime-context experiment that settles `AGENT_RUNTIME_CONTEXT` (ARCHITECTURE §5.1, §11; SOURCES C5).

Everything here is **synthetic**. Never use an employer's or client's org, and never use real people's data.

The committed snapshot also holds two agents that were never in any org, `Lab_Agent` and `Order_Help_Agent`, marked SYNTHETIC: see `samples/vulnerable-org/synthetic/README.md` (D-035). Nothing in this guide deploys them.

**`Lab_Agent` exists twice, on purpose.** The org also has a real `Lab_Agent`: the second agent this guide creates on the shared agent user (2.4). Its active version is the builder's v1, built from Salesforce's template, whose actions call 16 managed `SvcCopilotTmpl__*` Flows; the version with our script was never retrieved (2.4, open item). The snapshot's SYNTHETIC `Lab_Agent` stands in for that version, so it keeps the name. So `blast-radius scan --org` on this org shows the real v1, not the snapshot's agent: the two reports differ for `Lab_Agent` by design. To compare an org scan with the committed sample, scan `--agent Sample_Service_Agent`; its findings must match the sample's (D-042).

**Who does what.** The project's scripts are read-only against the org: they only run `sf data query` against user and permission objects, and `sf project retrieve start`. **You run every step that changes the org, by hand:** deploys, permission assignments, agent setup, record creation, trace flags and agent conversations.

Steps marked **[verify in the UI]** describe Salesforce UI that could not be checked against an official page when this was written. If the UI differs, follow the **required outcome**, then correct this file.

## Values used throughout

| Name | Value |
|---|---|
| Org alias | `br-sample` (any alias works; pass it to every command) |
| Demo agent | `Sample_Service_Agent`: Service Agent, current builder (Agent Script). **Already created.** |
| Second agent | `Lab_Agent`: Service Agent, planner style if the org offers it, running as the **same** agent user |

**The agent user is never configured by hand.** Whatever user an agent runs as is read from the org: `BotDefinition.BotUserId` for the selected agent (SOURCES C4). The pre-check script and, later, the tool itself both derive it that way.

The agent user's username does end up in the retrieved agent metadata. The platform generated it, and it contains the org ID. It is removed by the scrub (see "Scrubbing retrieved metadata") before anything is committed.

---

## Part 1. Org setup and runtime-context probe (Milestone 1)

> **The probe (1.4–1.12) is optional since ARCHITECTURE Revision 8.** It does not block Milestone 1. Without it, `AGENT_RUNTIME_CONTEXT` stays `systemWithoutSharing` for reach and `user` for the diff. Steps 1.1–1.3 are still needed to create the sample org.

### 1.1 Create and connect the org

1. Sign up for a **Developer Edition** org that includes Agentforce. **[verify in the UI]**: use the Developer Edition sign-up page that offers Agentforce.
2. Log in from the repo root. Don't set it as the default org:
   ```
   sf org login web --alias br-sample
   ```
3. Pass the alias to every command explicitly. Nothing here assumes a default org.

### 1.2 Turn on Agentforce

**[verify in the UI]**: in Setup, turn on Einstein generative AI, then turn on Agentforce (Setup → Agentforce Agents).

**Required outcome:** you can create a new Service Agent in Setup.

### 1.3 The demo agent

**Done:** `Sample_Service_Agent` already exists, built in the current builder (Agent Script), in a Developer Edition org used only for this project. To recreate the sample on another org, create a Service Agent with that API name from the default Service Agent template and let the builder create its agent user.

What a read-only retrieve showed (SOURCES C1, C8, C19, C20):
- The agent user has no role. It holds a managed platform permission set group, two auto-created permission sets with no object permissions, and its profile's own set.
- The template adds 11 topics. Seven have actions: 20 links to 16 managed `SvcCopilotTmpl__*` Flows, whose source can't be retrieved, and 6 links to the standard action `streamKnowledgeSearch`.
- Four structural topics have no actions: `agent_router`, `escalation`, `off_topic`, `ambiguous_question`.

**Don't remove topics by hand.** Part 2 edits the agent's Agent Script.

To see which user any agent runs as, run the pre-check script without `--agent`. It lists the agents and is read-only.

### 1.4 Deploy the probe

From the repo root, run:

```
cd samples/runtime-context-probe
sf project deploy start --source-dir force-app --target-org br-sample --test-level NoTestRun
cd ../..
```

`--test-level NoTestRun`: the probe has no Apex, so there are no tests to run. The deploy contains:

| Component | Purpose |
|---|---|
| `Probe_Open__c` (org-wide default **Public Read Only**) + tab | Step 1: sharing never hides this record, so only a missing object permission can |
| `Probe_Private__c` (org-wide default **Private**) + tab | Step 2: in system context, only "without sharing" can see a record owned by someone else |
| Flow `Probe_Runtime_Context` (autolaunched, **`DefaultMode`**, active) | Counts the records in both objects. Outputs `runningUserId`, `openCount`, `openFault`, `privateCount`, `privateFault`. A count of `-1` means that lookup faulted, and its `*Fault` output holds the fault message. |
| Permission set `Probe_Flow_Access` | Access to the probe Flow only. **No** object permissions. |

### 1.5 Assign, and create the probe records

1. Assign **`Probe_Flow_Access`** to the user `Sample_Service_Agent` runs as (Setup → Users → that user → Permission Set Assignments). Assign nothing else.
2. As **yourself** (the admin), create exactly one record in each probe object:
   - `/lightning/o/Probe_Open__c/new`, Name `Probe open 1`
   - `/lightning/o/Probe_Private__c/new`, Name `Probe private 1`
3. Don't share either record, and don't create sharing rules.

### 1.6 Pre-checks (read-only)

Run the pre-checks:

```
python -I samples/runtime-context-probe/scripts/precheck.py --target-org br-sample --agent Sample_Service_Agent
```

The script finds the agent user from the agent (`BotDefinition.BotUserId`). Run without `--agent`, it only lists the org's agents and their running users.

It checks that the agent runs as a fixed user, and that this user:
- exists and is active
- has **no View All Data or Modify All Data** in any permission set it holds. That includes permission set groups and their aggregate set, and the profile's own set.
- has **no object permission at all** on either probe object, including View All and Modify All
- has **no role**
- and that `Probe_Private__c` has **no sharing rules**

It also prints the agent user's Id, which is used to judge the result.

**If any check fails, stop.** Nothing else happens until the failure is understood.

### 1.7 Add the temporary probe topic

**[verify in the UI]**: in the current builder, add a topic to `Sample_Service_Agent`:

- **Name:** `Runtime Probe`
- **Description:** Diagnostics for the blast-radius runtime-context experiment.
- **Instructions:** When the user says exactly "run runtime probe", run the Probe Runtime Context action once and show all of its outputs.
- **One action:** the Flow `Probe_Runtime_Context` (in Agent Script, the target `flow://Probe_Runtime_Context`), with all outputs shown to the user.

Then activate or publish the agent.

### 1.8 Turn on debug logs

**[verify in the UI]** in Setup → Debug Logs:

1. Add a **user trace flag on the agent user**.
2. Add a second user trace flag on **your own admin user**.
3. Use a debug level with **Workflow = FINER**, **Apex Code = FINE** and **Database = INFO**.
4. Set the expiry to a few hours.

The log that contains the `Probe_Runtime_Context` interview shows **which user actually ran the action**. If a trace flag can't be set on the agent user, stop (see the evidence rules below).

### 1.9 Run the probe

Send the message `run runtime probe` once, through a channel where the action runs **as the agent user**. Try these in order:

1. **CLI preview.** It talks to the live agent, so you run it by hand. First check `sf agent preview --help` for how to pick an Agent Script agent **[verify]**. Then:
   ```
   sf agent preview --target-org br-sample --use-live-actions --apex-debug --output-dir samples/runtime-context-probe/evidence/preview
   ```
2. **A deployed channel,** such as the Messaging for In-App and Web test page **[verify in the UI]**. Use this only if the CLI preview ran the Flow as you instead of as the agent user.

Keep the raw evidence under `samples/runtime-context-probe/evidence/`. That folder is gitignored, because raw logs contain usernames, user IDs and the org ID.

### 1.10 Evidence to record

**Never judge the result by the agent's chat reply** (ARCHITECTURE §11). The model can paraphrase or invent answers. Paste:

1. **The channel** you used, and the **date**.
2. **The action's output,** from the preview trace or transcript, or from the debug log: the values of `runningUserId`, `openCount`, `openFault`, `privateCount`, `privateFault`.
3. **The debug-log lines that show:**
   - the first line of the log, which includes the API version
   - the user the transaction ran as
   - the start of the `Probe_Runtime_Context` interview
   - the `Get_Open` and `Get_Private` elements, and any element error or fault

   Also say which user's log they came from.

Mask the org ID. Redact usernames, user IDs and the org ID before writing anything into `docs/SOURCES.md`.

### 1.11 How the result is read

**First, check that the run is valid.** It is valid only if all of these hold:

- `runningUserId` equals the agent user Id printed by the pre-check.
- The interview appears in the **agent user's** debug log.
- The action actually started: the interview is in the log.
- No `*Fault` mentions access to the Flow itself.

Otherwise the run is **invalid**:
- If the interview ran as the admin, repeat it through another channel (1.9).
- An action that never started is **not** evidence of `user` mode.

**Step 1: user or system context?**

| `openCount` | `openFault` | Meaning |
|---|---|---|
| ≥ 1 | `none` | **System context**: continue to step 2 |
| 0 | `none` | **`user`** |
| -1 | an access or permission error on `Probe_Open__c` | **`user`** |
| -1 | anything else | **inconclusive** |

**Step 2: with or without sharing?** Only if step 1 found a system context.

| `privateCount` | Meaning |
|---|---|
| ≥ 1 | **`systemWithoutSharing`** |
| 0 | **`systemWithSharing`** |
| -1 | **inconclusive** |

**Recording the result:**
- **A valid, conclusive result:** It is recorded in SOURCES C5 as **empirically verified**. The record names the channel, the API version, the date and the redacted log lines. It then sets `AGENT_RUNTIME_CONTEXT` to match.
- **Invalid or inconclusive, after the channels in 1.9:** the constant stays `systemWithoutSharing`, unverified. Answer-key entries that depend on it are tagged `dependsOn: AGENT_RUNTIME_CONTEXT`.

### 1.12 Clean up after the result is recorded

1. Remove the `Runtime Probe` topic from `Sample_Service_Agent`, and re-activate the agent.
2. Remove `Probe_Flow_Access` from the agent user.
3. Delete the two trace flags.
4. Optionally, remove the probe components from the org, so later retrieves and extractions don't include them. The exact steps are written down at that point. The Flow must be deactivated first.

---

## Part 2. Sample org metadata (Milestone 1)

The order is in ARCHITECTURE §11. Done: the scrub script, the test fixtures, the sample metadata and edited Agent Script, the publish of v2, and the post-publish retrieve, scrub and template-text check (2.3). **Open: deploying and assigning the changed permission set (2.3). Open item: retry the `Lab_Agent` retrieve (2.4).**

### 2.1 What the sample contains

Everything is synthetic. The vulnerable parts say `INTENTIONALLY VULNERABLE: <rule>` in an Apex comment or a description. The files in `samples/vulnerable-org/` are what the org returned after publishing, scrubbed, with the limits listed in 2.3. The expected findings are written in Part 3.

| Topic | Action | Target | Set up as | Shows |
|---|---|---|---|---|
| `Cases` | `GetCaseStatus` | Flow `Get_Case_Status` | `UserMode`, read only | **Safe control** |
| `Cases` | `CloseCase` | Flow `Close_Case` | `SystemModeWithoutSharing`; updates and deletes Case; calls `CaseNoteWriter` | R1, R2 |
| `Cases` | `AddCaseNote` | Apex `CaseNoteWriter` | `inherited sharing`, API 68.0. Entry point here, and called from `Close_Case` | R1; one class, two resolutions |
| `Cases` | `CaseHistory` | Apex `CaseHistory` | `with sharing`, API 68.0. One `WITH USER_MODE` query (**safe control**) and one `WITH SYSTEM_MODE` query | R1; mode is decided per operation |
| `Cases` | `CountCases` | Apex `LegacyCaseCount` | No declaration, API 61.0, no access mode stated. Entry point here, and called from `Review_Lead` | R1 |
| `Cases` | `TagCase` | Apex `CaseTagger` | No declaration, API 68.0 | R1; expected with sharing |
| `Customers` | `LookupCustomer` | Apex `CustomerLookup` | `without sharing`; reads `Contact.National_ID__c`; calls out to `Billing_API` | R1, R4, R5, R6 |
| `Customers` | `LogContact` | Apex `AuditLog` extends `AuditBase` | API 61.0, parent declares `without sharing` at 68.0 | R1; expected without sharing |
| `Leads` | `ReviewLead` | Flow `Review_Lead` | `DefaultMode`; reads `Lead.Description`; calls `LegacyCaseCount` | R1, R4; depends on `AGENT_RUNTIME_CONTEXT` |
| `Leads` | `FindLead` | Apex `LeadFinder` extends `LeadFinderBase` | API 61.0, undeclared parent at 68.0 | R1, R4; expected with sharing |
| `Leads` | `SearchPeople` | Apex `RecordSearch` | SOQL built from strings; object name from a local variable | R7, R1 |

| Component | Purpose |
|---|---|
| Subagents `agent_router`, `escalation`, `off_topic`, `ambiguous_question` | The structural ones, with our own text |
| Permission set `Support_Agent_Access` | Apex class and Flow access for the actions; principal access to the external credential; Case read, create, edit and **delete** (R2); Contact and Lead read; `Contact.National_ID__c` readable (R5); Account read, which no action uses (R3); `Agent_Audit__c` read and **View All**, which no action uses (R3) |
| `Contact.National_ID__c` | Sensitive field (classification Restricted, compliance group PII) |
| `Case.Internal_Notes__c` | Marked sensitive by the config |
| `Agent_Audit__c` (private) | Written by `AuditLog` |
| `Billing_API` + `Billing_API_Auth` | Named Credential and external credential. The URL is `https://billing.example.com`, a reserved example domain, so no real service is called. |
| `blast-radius.config.json` | Declares Web-to-Lead input on `Lead`, and the extra sensitive field |

**Access modes.** From API 67.0, a database operation with no stated mode runs in user mode (SOURCES C22). In classes at 67.0 or later, every database operation in the sample states its mode, so none relies on that default. The API 61.0 classes that extend a newer parent state it too. Only `LegacyCaseCount` leaves it out, at 61.0, where the default is system mode. So the sample doesn't depend on the open mixed-version question (C25); unit fixtures cover the new default in Milestone 4.

### 2.2 Commands (you run these)

They were run on 2026-12-01; the results are in 2.3.

Run them in order, from the repo root, in PowerShell. Stop at the first failure. `<agent-user>` is the agent's username; it is never written into this repo.

Step 4 publishes from `out/m1b/publish/`, created beforehand: a gitignored copy of the agent bundle with the real username in `default_agent_user`. Its only difference from the sample's script is that line.

1. **Deploy the logic.** The agent bundle is left out on purpose.
   ```
   cd samples/vulnerable-org
   sf project deploy start --source-dir force-app/main/default/objects --source-dir force-app/main/default/classes --source-dir force-app/main/default/flows --source-dir force-app/main/default/externalCredentials --source-dir force-app/main/default/namedCredentials --source-dir force-app/main/default/permissionsets --target-org br-sample --test-level NoTestRun
   cd ../..
   ```
2. **Check that the three Flows are active** (read-only). All three must show `IsActive` = `true`. If one doesn't, activate it in Setup → Flows **[verify in the UI]**.
   ```
   sf data query --query "SELECT ApiName, IsActive FROM FlowDefinitionView WHERE ApiName IN ('Close_Case','Get_Case_Status','Review_Lead')" --target-org br-sample
   ```
3. **Assign the permission set to the agent user.** The agent user's license may not allow every permission in it **[verify]**. If so, don't edit anything by hand: send the exact error.
   ```
   sf org assign permset --name Support_Agent_Access --on-behalf-of <agent-user> --target-org br-sample
   ```
4. **Publish the agent.** This creates version v2 and deploys the authoring bundle. `--skip-retrieve` keeps publish output out of the project.
   ```
   cd out/m1b/publish
   sf agent publish authoring-bundle --api-name Sample_Service_Agent --skip-retrieve --target-org br-sample
   cd ../../..
   ```
5. **Activate v2.** If publishing reported another version number, use that one.
   ```
   sf agent activate --api-name Sample_Service_Agent --version 2 --target-org br-sample
   ```

**On another org, or to publish again:** the committed bundle is `aiAuthoringBundles/Sample_Service_Agent_2/`, as the org named it, but publishing looks for a folder named after the agent (SOURCES C24). Under `out/`, make a bundle `Sample_Service_Agent/` with the script renamed to `Sample_Service_Agent.agent`, that org's agent username in `default_agent_user`, and a `Sample_Service_Agent.bundle-meta.xml` holding only `<bundleType>AGENT</bundleType>`, with no `target`. Publish from there.

### 2.3 After the commands (read-only checks, 2026-12-01)

**What happened.**

| Step | Result |
|---|---|
| 1. Deploy | The first run failed: Apex doesn't allow a method that is both `protected` and `static` (`AuditBase`, `LeadFinderBase`). Both helpers became `public static`, called by class name. The second run succeeded. |
| 2. Flows | All three active |
| 3. Permission set | **Not assigned.** With `--json`, the CLI shows two errors: the agent user's license (Einstein Agent) doesn't allow **View All Account** or **View All Case** (SOURCES C8). No other error was reported. Deploying the permission set had succeeded. **Decided:** View All moved from Account and Case to `Agent_Audit__c`, with Read. If the license refuses that too, it is removed and View All is covered by a unit fixture. The changed set is not yet deployed or assigned. |
| 4–5. Publish and activate | v2 is active, v1 inactive. The org lists a new authoring bundle, `Sample_Service_Agent_2`, whose `target` is `Sample_Service_Agent.v2`. |

Until step 3 succeeds, the agent user lacks the sample's grants, so the org doesn't yet match 2.1. The retrieved metadata isn't affected, but permission query results would be.

**Retrieve.** 229 files, none failed: `Bot` (with the `v2` `BotVersion` only), the v2 planner bundle, `Sample_Service_Agent_2`, the deployed logic, and the objects `Account`, `Case`, `Contact`, `Lead` and `Agent_Audit__c`.

- **Not in the committed sample:** the standard object definitions, retrieved only so that the permission set came back with its object and field entries; and the 22 action schema files (the exclusion rule, see the scrub log).
- **Changed by the org:** formatting, element order and added default values. It also dropped `getFirstRecordOnly` from the lookups in `Get_Case_Status` and `Review_Lead`. Run modes, API versions, targets, Apex code (apart from trailing whitespace) and the permission set's grants are as deployed. The Agent Script is the one we published.
- **Not returned:** the planner bundle has no `agentScript/` definition file, unlike v1 (SOURCES C20; ARCHITECTURE §2.2).

**Scrub:** 4 replacements in 3 files, and 22 files excluded. Afterwards the identifier check finds nothing (see the scrub log).

**Template-text check: passed.** The scrubbed files, with base64 decoded, were compared with the recon retrieve in `out/m1-recon/`.

- No phrase of four words appears in both.
- Values of two or more words that appear in both are our own text, labels, API identifiers or one platform expression. The ones that aren't ours are variable and dialog labels, the planner type, and that expression.
- Every instruction line and message in the planner bundle and agent graph comes from our script. The graph repeats our instructions with the platform's `template::` prefix and variable references.
- Positive control: run on the recon `Bot` files, the same check reports 122 shared phrases.

**C18 second check:** the retrieved `Get_Case_Status` shows `runInMode` = `UserMode`, API 68.0. The Flow Builder label check is skipped: C18 is verified from the official Flow metadata page.

### 2.4 `Lab_Agent`

R8 needs a second Service Agent that runs as the same agent user.

**State (2026-12-01).** `Lab_Agent` was created with the existing agent user, and also activated it, so the plan's "don't publish" no longer applies: the org has an active v1 with its own planner bundle. Checked read-only: it is a Service Agent whose `BotUserId` equals `Sample_Service_Agent`'s, and creating it didn't change the permission set assignments of that user. v1 was built in the builder, so treat its text as Salesforce's template text: it stays in the org and in `out/`. As with the first agent, our script becomes the next version, and only that version is committed.

**Step 2 is blocked:** on 2026-12-01, every retrieve that included agent metadata ended in a client timeout, including `Sample_Service_Agent_2`, which had retrieved earlier that day. A retrieve of one Apex class succeeded in 13 seconds. The cause is unknown.

**Open item: retry the `Lab_Agent` retrieve.** No more org retries in Milestone 1. Meanwhile R8 is covered by a SYNTHETIC fixture, `tests/fixtures/shared-user/`. The steps below apply when the retry happens.

1. **Done:** create `Lab_Agent` in the builder, choosing the **existing** agent user of `Sample_Service_Agent`.
2. Retrieve it read-only into `out/`, replace the script with our own text and one action, and prepare a publish copy under `out/`. The first retrieve holds Salesforce's template text, so it stays in `out/`.
3. Publish and activate it with the printed commands.
4. Retrieve, scrub and run the template-text check.

## Template text in `Bot` and `BotVersion`

These fields held Salesforce's template text in the recon retrieve. We don't republish it (D-024). **Nothing is edited in the builder** (rev 12). The Agent Script edit rewords rows 1–5, and the scrub script replaces row 6.

"Also in `.agent`" means the same text appeared word for word in the Agent Script, so the field is **probably** generated from it **[verify]**. That is an inference from matching text, and the post-publish check confirms or refutes it. If any of rows 1–5 comes back with template text, the work stops for a decision. The Salesforce text itself is deliberately not copied here; it is in `out/m1-recon/`.

| # | File | Field (owner) | Also in `.agent` | How it is replaced |
|---|---|---|---|---|
| 1 | `v1.botVersion` | `botDialogs/botSteps/botMessages/message` (dialog `Welcome`) | `system` → `messages` → `welcome` | Agent Script edit |
| 2 | `v1.botVersion` | `botDialogs/botSteps/botMessages/message` (dialog `Rich_Content_Error_Handling`) | `system` → `messages` → `error` | Agent Script edit |
| 3 | `bot` | `description` | `config` block | Agent Script edit |
| 4 | `bot` | `contextVariables/description` (5: `EndUserId`, `EndUserLanguage`, `RoutableId`, `ChannelType`, `ContactId`) | `variables` block | Agent Script edit. **These channel context variables are kept**; only their descriptions are reworded. |
| 5 | `v1.botVersion` | `conversationVariables/description` (8: `authenticationKey`, `customerId`, `customerType`, `emailCaseId`, `endUserContactId`, `endUserEmail`, `isVerified`, `VerifiedCustomerId`) | `variables` block | Agent Script edit. **All eight are deleted:** only the removed topics used them. |
| 6 | `v1.botVersion` | `conversationVariables/description` (3: `AgentScriptInternal_next_topic`, `AgentScriptInternal_condition_1`, `AgentScriptInternal_agent_instructions`) | **no**: probably generated by the platform | **Scrub script:** a neutral placeholder. It covers every `AgentScriptInternal_*` variable. |

- **Kept as they are:** labels (dialog labels such as `Welcome`, `Error Handler` and `Transfer To Agent`, variable labels, the agent's own label), the agent name, and identifiers such as `agentTemplate` and `toneType`.
- **Order matters.** Don't publish before the fixtures are saved. Before editing the Agent Script, retrieve the agent again, so a newer change in the org isn't overwritten.

## Part 3. Retrieve and review (Milestone 1)

- **Identifier scan:** every file git would commit, base64 decoded, is checked for org IDs and for addresses outside the `example` and `.invalid` domains (`scrub.find_identifiers`). It is the gate for the first commit.
- **Answer key:** `samples/vulnerable-org/expected-findings.json` states what the full tool must and must not report. Committing it records its review.

## Scrubbing retrieved metadata

Retrieved agent metadata contains the agent username, with the org ID inside it, in three places (SOURCES C20):

| File | Where |
|---|---|
| `bots/<Agent>/<Agent>.bot-meta.xml` | `botUser` |
| `aiAuthoringBundles/<Bundle>/<Bundle>.agent` | `default_agent_user` |
| `genAiPlannerBundles/<Agent>_<version>/agentScript/<Agent>_<version>_definition.agent` | inside the **base64** content: a plain text search misses it |

The planner bundle's definition file isn't always there: the CLI-published v2 bundle doesn't have one.

`scripts/scrub_sample.py` handles this (D-024). The logic is in `src/blast_radius/scrub.py`, which `--redact` will reuse.

```
python -I scripts/scrub_sample.py <directory> [--check] [--forbid <value>]
```

- It replaces the agent username with `agent-user@example.invalid`, including inside base64 files, which it re-encodes in the layout they came in. It reads the username from `botUser`, `default_agent_user` and `records/User.json`; nothing is configured.
- It replaces the description of every `AgentScriptInternal_*` variable (row 6 above).
- It removes the files matched by its fixed exclusion rule, the action schema files (D-026), and prints the rule, the count and each file. So don't run it on `fx/`, whose schema files are kept on purpose.
- It prints every replacement: file, field and reason, never the old value.
- It **fails and writes nothing** if any org ID, or any address outside the `example` and `.invalid` domains (so any username), would remain. It checks file names and decoded content too, including base64, XML entities, `\u` escapes and URL encoding. It also fails on files it can't read as text, and if it finds two different agent usernames.
- `--check` writes nothing, and exits non-zero if the directory still needs scrubbing. `--forbid` adds a value that must not remain.

It is deterministic, and a second run changes nothing. **Never commit retrieved metadata that hasn't been through it.** Its tests run with `python -m unittest discover -s tests`.

**Tried on a copy of the recon retrieve** (2026-11-29): 6 replacements in 4 files (the username in the three places above, and the three row 6 descriptions). A second run changed nothing.

The placeholder isn't a real user. To deploy the committed sample to another org, put that org's agent username back in those places first.

Org-specific record ID suffixes in topic and action names are committed as retrieved. They are not part of any node ID.

Recon retrieves and query results stay under `out/`, which is gitignored.

## Scrub log

Every replacement, by file, field and reason. Old values are never logged.

### Committed sample

From `scripts/scrub_sample.py` on the post-publish retrieve, 2026-12-01. File paths are relative to `force-app/main/default/`.

Revised 2026-12-03: `force-app/` now keeps only what a person deploys. `bots/` and `genAiPlannerBundles/`, which publishing produces, are kept only in `snapshot/metadata/`, and the record IDs in their topic and action names were replaced with made-up ones (same mapping in the log below). `scripts/scrub_sample.py` now replaces any record ID that isn't a documented fake.

Exclusion rule: `genAiPlannerBundles/*/localActions/*/*/{input,output}/schema.json`
Reason: action schema file: its path in the sample would exceed the 160-character limit (D-026).
Files excluded: 22
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/AddCaseNote_179000000000002/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/AddCaseNote_179000000000002/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/CaseHistory_179000000000002/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/CaseHistory_179000000000002/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/CloseCase_179000000000002/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/CloseCase_179000000000002/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/CountCases_179000000000002/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/CountCases_179000000000002/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/GetCaseStatus_179000000000002/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/GetCaseStatus_179000000000002/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/TagCase_179000000000002/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Cases_16j000000000001/TagCase_179000000000002/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Customers_16j000000000001/LogContact_179000000000003/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Customers_16j000000000001/LogContact_179000000000003/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Customers_16j000000000001/LookupCustomer_179000000000003/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Customers_16j000000000001/LookupCustomer_179000000000003/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Leads_16j000000000001/FindLead_179000000000004/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Leads_16j000000000001/FindLead_179000000000004/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Leads_16j000000000001/ReviewLead_179000000000004/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Leads_16j000000000001/ReviewLead_179000000000004/output/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Leads_16j000000000001/SearchPeople_179000000000004/input/schema.json`
- `genAiPlannerBundles/Sample_Service_Agent_v2/localActions/Leads_16j000000000001/SearchPeople_179000000000004/output/schema.json`

| File | Field | Reason |
|---|---|---|
| aiAuthoringBundles/Sample_Service_Agent_2/Sample_Service_Agent_2.agent | access.default_agent_user | agent username (embeds the org ID) |
| bots/Sample_Service_Agent/Sample_Service_Agent.bot-meta.xml | botUser | agent username (embeds the org ID) |
| bots/Sample_Service_Agent/v2.botVersion-meta.xml | conversationVariables[AgentScriptInternal_agent_instructions]/description | platform-generated description (Salesforce text) -> neutral placeholder |
| bots/Sample_Service_Agent/v2.botVersion-meta.xml | conversationVariables[AgentScriptInternal_next_topic]/description | platform-generated description (Salesforce text) -> neutral placeholder |

36 files checked (1 base64), 4 replacements in 3 files, 22 files excluded. No org ID or username remains.

36 files checked (1 base64), 4 replacements in 3 files, 22 files excluded.

### Test fixtures

- **`tests/fixtures/synth/` (committed)** is fully SYNTHETIC: built by `python -I scripts/build_synth_fixture.py` from code, with our own agent, topic, action names and text, and made-up record IDs. Nothing in it comes from an org or a Salesforce template, so it has no scrub log. `tests/test_fixtures.py` checks that it is up to date and that the parser reads it.
- **`fx/real/` (local only, gitignored)** is built by `python -I scripts/build_fixtures.py` from the local recon retrieve under `out/m1-recon/`. It keeps the structure and names of a Salesforce agent template, so it is never committed; its replacement log is printed by the script, not kept here. Tests that need it skip when it is absent.
