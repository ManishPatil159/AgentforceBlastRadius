"""Read-only pre-checks for the runtime-context probe (docs/SAMPLE_ORG.md, Part 1).

Step 2 of the experiment reports "without sharing" if the agent user can read
the Probe_Private__c record. That result is only meaningful if the agent user
cannot see the record some other way, and step 1 is only meaningful if the agent
user has no object permission on Probe_Open__c.

The agent user is not configured anywhere: it is derived from the selected
agent, BotDefinition.BotUserId (SOURCES C4). This script checks, read-only:

  1. the agent exists, runs as a fixed user, and that user is active
  2. no permission set reachable by the agent user grants View All Data or
     Modify All Data (assigned sets, sets inside assigned groups, the group's own
     aggregate set, and the profile-owned set; muting is ignored, which can only
     make the check stricter)
  3. none of those sets has any object permission on either probe object
     (Read/Create/Edit/Delete/View All/Modify All)
  4. the agent user has no role, so no role can sit above the record owner
  5. Probe_Private__c has no sharing rules

Every check must pass. Any failure, or any error talking to the org, exits
non-zero: stop and find out why before running the probe ("fail loudly").

Only `sf data query` (agent, user and permission objects) and a metadata-format
`sf project retrieve start` into a temporary folder are used. Nothing is written
to the org. Usage, from anywhere:

    python -I samples/runtime-context-probe/scripts/precheck.py \
        --target-org <alias> [--agent <AgentDeveloperName>]

Without --agent, it lists the org's agents and their running users, then exits
without checking anything.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PROBE_OBJECTS = ("Probe_Open__c", "Probe_Private__c")
PRIVATE_OBJECT = "Probe_Private__c"
PROJECT_DIR = Path(__file__).resolve().parent.parent

_ID = re.compile(r"^[A-Za-z0-9]{15,18}$")
_DEVELOPER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_ALIAS = re.compile(r"^[A-Za-z0-9._@\-]+$")
_OBJECT_PERMISSION_FLAGS = (
    "PermissionsRead",
    "PermissionsCreate",
    "PermissionsEdit",
    "PermissionsDelete",
    "PermissionsViewAllRecords",
    "PermissionsModifyAllRecords",
)
_SHARING_RULE_TAGS = (
    "<sharingCriteriaRules>",
    "<sharingOwnerRules>",
    "<sharingGuestRules>",
    "<sharingTerritoryRules>",
)


class PrecheckError(Exception):
    """The org could not be queried; the pre-check result is unknown."""


def _sf() -> str:
    exe = shutil.which("sf")
    if exe is None:
        raise PrecheckError("the 'sf' CLI was not found on PATH")
    return exe


def _run_sf(args: list[str], cwd: Path | None = None) -> dict[str, Any]:
    proc = subprocess.run(
        [_sf(), *args, "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=cwd,
        check=False,
    )
    try:
        payload: dict[str, Any] = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise PrecheckError(
            f"sf {' '.join(args[:3])} did not return JSON "
            f"(exit {proc.returncode}): {proc.stderr.strip()[:500]}"
        ) from exc
    if proc.returncode != 0 or payload.get("status", 1) != 0:
        raise PrecheckError(
            f"sf {' '.join(args[:3])} failed: {payload.get('message', proc.stderr.strip()[:500])}"
        )
    return payload


def _query(org: str, soql: str) -> list[dict[str, Any]]:
    # Pass the query through a file, so no SOQL quoting goes through the shell.
    with tempfile.TemporaryDirectory() as tmp:
        qfile = Path(tmp) / "query.soql"
        qfile.write_text(soql, encoding="utf-8")
        payload = _run_sf(["data", "query", "--file", str(qfile), "--target-org", org])
    result = payload.get("result") or {}
    if not result.get("done", False):
        raise PrecheckError(f"query returned a partial result: {soql}")
    records: list[dict[str, Any]] = result.get("records") or []
    return records


def _ids(values: set[str]) -> str:
    for value in values:
        if not _ID.match(value):
            raise PrecheckError(f"unexpected Id value from the org: {value!r}")
    return ", ".join(f"'{v}'" for v in sorted(values))


def list_agents(org: str) -> int:
    agents = _query(
        org,
        "SELECT DeveloperName, MasterLabel, AgentType, BotUserId FROM BotDefinition "
        "ORDER BY DeveloperName",
    )
    if not agents:
        print("No agents found (BotDefinition is empty, or Agents are not enabled).")
        return 2
    print("Agents in the org (pass one with --agent):")
    for a in agents:
        user = a.get("BotUserId") or "no fixed user"
        print(f"  {a['DeveloperName']}  type={a.get('AgentType')}  runs as={user}")
    return 2


def run(org: str, agent: str) -> int:
    failures: list[str] = []

    def check(ok: bool, label: str, detail: str = "") -> None:
        print(f"[{'PASS' if ok else 'FAIL'}] {label}{(': ' + detail) if detail else ''}")
        if not ok:
            failures.append(label)

    bots = _query(
        org,
        "SELECT DeveloperName, AgentType, BotUserId FROM BotDefinition "
        f"WHERE DeveloperName = '{agent}'",
    )
    if len(bots) != 1:
        check(False, "agent exists", f"{len(bots)} agents named {agent}; run without --agent")
        return 1
    bot = bots[0]
    print(f"       agent: {agent}  type={bot.get('AgentType')}")
    if not bot.get("BotUserId"):
        check(False, "agent runs as a fixed user", "BotUserId is empty")
        return 1
    user_id = str(bot["BotUserId"])

    users = _query(
        org,
        "SELECT Id, Username, ProfileId, UserRoleId, IsActive FROM User "
        f"WHERE Id = '{_ids({user_id})[1:-1]}'",
    )
    if len(users) != 1:
        check(False, "agent user exists", f"{len(users)} users found with Id {user_id}")
        return 1
    user = users[0]
    user_id = str(user["Id"])
    check(bool(user["IsActive"]), "agent user is active")
    print(f"       agent user: {user['Username']}")
    print(f"       agent user Id: {user_id}  (compare with the probe's runningUserId)")

    assignments = _query(
        org,
        "SELECT PermissionSetId, PermissionSetGroupId FROM PermissionSetAssignment "
        f"WHERE AssigneeId = {_ids({user_id})}",
    )
    ps_ids = {str(a["PermissionSetId"]) for a in assignments if a.get("PermissionSetId")}
    group_ids = {
        str(a["PermissionSetGroupId"]) for a in assignments if a.get("PermissionSetGroupId")
    }
    if group_ids:
        components = _query(
            org,
            "SELECT PermissionSetId FROM PermissionSetGroupComponent "
            f"WHERE PermissionSetGroupId IN ({_ids(group_ids)})",
        )
        ps_ids |= {str(c["PermissionSetId"]) for c in components}
        aggregates = _query(
            org,
            f"SELECT Id FROM PermissionSet WHERE PermissionSetGroupId IN ({_ids(group_ids)})",
        )
        ps_ids |= {str(a["Id"]) for a in aggregates}
    profile_sets = _query(
        org, f"SELECT Id FROM PermissionSet WHERE ProfileId = {_ids({str(user['ProfileId'])})}"
    )
    ps_ids |= {str(p["Id"]) for p in profile_sets}
    check(bool(profile_sets), "profile-owned permission set found")
    if not ps_ids:
        check(False, "at least one permission set to check", "none found")
        return 1

    sets = _query(
        org,
        "SELECT Id, Name, PermissionsViewAllData, PermissionsModifyAllData FROM PermissionSet "
        f"WHERE Id IN ({_ids(ps_ids)})",
    )
    print(f"       permission sets checked: {', '.join(sorted(str(s['Name']) for s in sets))}")
    broad = sorted(
        str(s["Name"])
        for s in sets
        if s.get("PermissionsViewAllData") or s.get("PermissionsModifyAllData")
    )
    check(not broad, "no View All Data / Modify All Data", ", ".join(broad))

    object_list = ", ".join(f"'{o}'" for o in PROBE_OBJECTS)
    flags = ", ".join(_OBJECT_PERMISSION_FLAGS)
    perms = _query(
        org,
        f"SELECT ParentId, SobjectType, {flags} FROM ObjectPermissions "
        f"WHERE ParentId IN ({_ids(ps_ids)}) AND SobjectType IN ({object_list})",
    )
    granted = sorted(
        f"{p['SobjectType']}.{flag} via {p['ParentId']}"
        for p in perms
        for flag in _OBJECT_PERMISSION_FLAGS
        if p.get(flag)
    )
    check(not granted, "no object permissions on the probe objects", "; ".join(granted))

    check(
        user.get("UserRoleId") is None,
        "agent user has no role",
        ""
        if user.get("UserRoleId") is None
        else "a role is set; decide whether that is intended before continuing",
    )

    with tempfile.TemporaryDirectory() as tmp:
        retrieved = _run_sf(
            [
                "project",
                "retrieve",
                "start",
                "--metadata",
                f"SharingRules:{PRIVATE_OBJECT}",
                "--target-metadata-dir",
                tmp,
                "--unzip",
                "--target-org",
                org,
            ],
            cwd=PROJECT_DIR,
        )
        messages = (retrieved.get("result") or {}).get("messages") or []
        for message in messages if isinstance(messages, list) else [messages]:
            print(f"       retrieve message: {message}")
        found = list(Path(tmp).rglob(f"{PRIVATE_OBJECT}.sharingRules"))
        print(f"       SharingRules component returned: {'yes' if found else 'no'}")
        rule_tags = sorted(
            {
                tag
                for f in found
                for tag in _SHARING_RULE_TAGS
                if tag in f.read_text(encoding="utf-8")
            }
        )
    check(not rule_tags, f"no sharing rules on {PRIVATE_OBJECT}", ", ".join(rule_tags))

    if failures:
        print(
            f"\nPRE-CHECK FAILED ({len(failures)}). Do not run the probe; resolve the failures first."
        )
        return 1
    print("\nAll pre-checks passed.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target-org", required=True, help="alias of the org to check (read-only)")
    parser.add_argument(
        "--agent", help="agent API name (BotDefinition.DeveloperName); omit to list agents"
    )
    args = parser.parse_args()
    if not _ALIAS.match(args.target_org):
        parser.error("unexpected characters in --target-org")
    if args.agent is not None and not _DEVELOPER_NAME.match(args.agent):
        parser.error("--agent must be an API name (letters, digits, underscores)")
    try:
        if args.agent is None:
            return list_agents(args.target_org)
        return run(args.target_org, args.agent)
    except PrecheckError as exc:
        print(f"PRE-CHECK ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
