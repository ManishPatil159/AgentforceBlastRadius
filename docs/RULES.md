# Rules

What each rule detects, how severity is decided, and how to fix it. All eight rules are implemented (D-033). Every report lists every rule as "found N", "checked, nothing found" or "needs config". A finding that rests on an unverified assumption (`dependsOn`) is at most `inferred` and shows as Unverified.

## Summary

| Rule | Detects | Severity | Needs config |
|---|---|---|---|
| R1 System-mode escalation | A Flow or Apex class the agent reaches runs data steps in system mode. One finding per Flow or class. The explanation says whether it runs with sharing (object and field permissions bypassed, record sharing still applies) or without (neither limits it). | High if it creates, edits or deletes, or has an unresolved system-mode step (it may read or change any object); medium for reads. | No |
| R2 Destructive reach | The agent can delete records of an object, or its user has Modify All. | High | No |
| R3 Over-privileged agent user | Per agent user, not per agent: one finding per user and object for grants no step uses in user mode, naming every agent that runs as the user (`R3:agents:<A>,<B>:unused:object:<Object>`). An unused View All is part of that finding; View All that can't be removed and View All Data get their own. Notes that removing a grant doesn't stop the system-mode steps that bypass it. | Medium if Create, Edit, Delete, View All or Modify All is unused, or for View All; low for an unused Read. | No |
| R4 Untrusted input to outbound | One agent takes untrusted input (the chat, plus config inputs), can read a sensitive field's object and can send data out of the org. | High | Yes |
| R5 Sensitive field exposure | A config-listed sensitive field's object is read in system mode. Field-level reach isn't analyzed yet, so any such read counts. | High | Yes |
| R6 External reach | The agent can send data to an endpoint outside the org. | High if the sending logic reads data in system mode; medium otherwise. | No |
| R7 Unresolved reach | A reachable step whose target can't be resolved, treated as the worst case. An action or Flow action call of a type the tool doesn't analyze (a prompt template, an External Service, an MCP tool, Send email, …) is one too, and may also send data out of the org: R7 says so; neither R6 nor R1 fires for it (D-038). | High if it may run in system mode; medium otherwise. | No |
| R8 Shared agent user | Two or more analyzed agents run as the same user. | Medium | No |

## R1 System-mode escalation

### Fix

**A Flow reachable from an agent that runs in `DefaultMode`, or in system context (`SystemModeWithSharing` / `SystemModeWithoutSharing`):**

- Where the action doesn't need elevated access, set the flow's run context to **User Context–Enforces User Permissions** (`runInMode` = `UserMode` in metadata, SOURCES C18). It is in Flow Builder, under the advanced properties, "How to Run the Flow".
  - The flow then always runs with the running user's access, which for a Service Agent is the agent user's. That holds even when a system-context caller invokes it.
  - Plain "User or System Context" (`DefaultMode`) doesn't guarantee that: a user-context flow inherits system context from a system-context caller.
- The option needs the flow saved at **API version 68.0 or later**, and is available for screen and autolaunched flows.
- Then grant the agent user only the object and field permissions the flow actually needs. The least-privilege diff in the report lists them.
- Keep system context only where the action needs it. Record why, and suppress the finding with an owner, reason and expiry in `blast-radius.config.json`.

**A managed Flow** (no source to read) gets R1 only when `FlowVersionView.RunInMode` says it runs in system mode; otherwise R7 reports it (D-044). Its fix is R7's: confirm the agent needs it, or replace it with your own Flow in user mode.

Source: Salesforce Help, [Set Flow Run Context](https://help.salesforce.com/s/articleView?language=en_US&id=platform.flow_distribute_system_mode.htm&type=5) (checked 2026-11-29; SOURCES C5). Related: [Flow Run Context](https://help.salesforce.com/s/articleView?id=sf.flow_distribute_context.htm&language=en_US&type=5).

## R3 Over-privileged agent user

The least-privilege diff behind R3 is computed per agent user, across every agent that runs as it (ARCHITECTURE §2.5), and R3's findings are keyed the same way: removing a grant changes every one of those agents. A grant is kept if any site may use it in user mode, including sites that are user mode only under the less privileged reading of an unverified assumption. Field permissions are never suggested for removal, because reach is analyzed at object level only.

**Editable and Salesforce-provided sets (D-043, ARCHITECTURE §2.5).** Each assigned set is editable by the org (a custom set, a profile's set, or a group with an editable member) or Salesforce-provided (a managed set: a namespace that isn't the org's; a standard set: `IsCustom = false`, not profile-owned; or a group made only of those).

- **Findings and "remove" advice cover only grants an editable set gives.** If a Salesforce-provided set also gives the grant, the finding says removing it from the editable set won't remove access, and names that set.
- **Each Salesforce-provided set gets one low-severity summary:** how many objects it gives Read, Create, Edit, Delete and View All on, that it is Salesforce-provided and can't be edited, and which objects the agents' user-mode steps reach through it. Nothing is suggested for removal from it. Its grants still count for reach, with its name.
- **Profile grants** are never Salesforce-provided, whatever the profile, and are always shown in full. Their fixes are labelled **"via profile"**. A custom profile's unused grant: "remove". A standard profile's: **"Standard profiles can't be edited: give the agent user a custom profile without this grant, or accept it."**
- **A custom group made only of Salesforce-provided sets** adds to its summary: **"To narrow it, add a muting permission set to this group."** A managed group doesn't: the org can't change it.

**Fix guidance (applies to customer-managed grants):** give the agent user explicit Flow and Apex class access in a dedicated permission set, only for what its actions use, and grant only the object and field permissions those actions need.

## R4–R8 Fix guidance

- **R4:** separate the actions that read sensitive data from the ones that send data out, or send only fixed, non-sensitive fields.
- **R5:** read the object in user mode, and select the sensitive field only where it's needed.
- **R6:** query in user mode, send only the fields the endpoint needs, and confirm the endpoint is approved for that data.
- **R7:** one finding per target, listing the actions and subagents that use it (D-044). For a query or endpoint built at runtime: make the target fixed, or restrict it to an allow-list, and enforce user mode (for a query, pass `AccessLevel.USER_MODE`). For a managed Flow without readable source: confirm the agent needs it, or replace it with your own Flow in user mode; it may also send data out of the org (D-045). For an action or Flow action call the tool doesn't analyze: review by hand what it reads, changes and sends, and where; where you can, use a Flow or Apex action that runs in user mode instead.
- **R8:** give each agent its own agent user, with a permission set granting only what its actions use; then remove the grants the diff marks unused.
