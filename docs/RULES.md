# Rules

What each rule detects, why it matters, the official Salesforce guidance it rests on, how severity is decided, and how to fix it. Rules R1–R8 are implemented in Milestone 6. Until then, this file only holds fix guidance that earlier decisions depend on.

## R1 System-mode escalation

_Detection, rationale and severity: written in Milestone 6._

### Fix

**A Flow reachable from an agent that runs in `DefaultMode`, or in system context (`SystemModeWithSharing` / `SystemModeWithoutSharing`):**

- Where the action doesn't need elevated access, set the flow's run context to **User Context–Enforces User Permissions** (`runInMode` = `UserMode` in metadata, SOURCES C18). It is in Flow Builder, under the advanced properties, "How to Run the Flow".
  - The flow then always runs with the running user's access, which for a Service Agent is the agent user's. That holds even when a system-context caller invokes it.
  - Plain "User or System Context" (`DefaultMode`) doesn't guarantee that: a user-context flow inherits system context from a system-context caller.
- The option needs the flow saved at **API version 68.0 or later**, and is available for screen and autolaunched flows.
- Then grant the agent user only the object and field permissions the flow actually needs. The least-privilege diff in the report lists them.
- Keep system context only where the action needs it. Record why, and suppress the finding with an owner, reason and expiry in `blast-radius.config.json`.

Source: Salesforce Help, [Set Flow Run Context](https://help.salesforce.com/s/articleView?language=en_US&id=platform.flow_distribute_system_mode.htm&type=5) (checked 2026-11-29; SOURCES C5). Related: [Flow Run Context](https://help.salesforce.com/s/articleView?id=sf.flow_distribute_context.htm&language=en_US&type=5).

## R3 Over-privileged agent user

_Detection, rationale and severity: written in Milestone 6._

**Platform grants (ARCHITECTURE §2.5):** a permission set or group whose namespace is set **and differs from the org's own** is reported as **"platform (managed)"** at info level, and is never suggested for removal. Its grants still appear in reach, with its name.

**Standard Salesforce permission sets** (no namespace, `IsCustom = false`, not profile-owned; D-025) are reported at normal severity. Fix text: **"unassign this standard set, or replace it with a custom set granting only what's needed"**. Never "remove permission X from it".

**Profile grants** are never platform grants. They are reported like any other grant, and their fixes are labelled **"via profile"**: an agent user's profile may be hard to change, but a broad grant there (for example View All Data) must not be hidden.

**Fix guidance (applies to customer-managed grants):** give the agent user explicit Flow and Apex class access in a dedicated permission set, only for what its actions use, and grant only the object and field permissions those actions need.
