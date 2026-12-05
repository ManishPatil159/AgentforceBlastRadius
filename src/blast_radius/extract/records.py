"""Read an org's agent, identity and permission records into a snapshot's ``records/``.

Only setup and permission objects are queried, never business records. Every field
is checked against the Object Reference (SOURCES C28). The record files and their
fields are the ones docs/SNAPSHOT.md lists.

The agent users are derived from the agents (``BotDefinition.BotUserId``), never
configured. Queries filtered by a list of IDs run in chunks, and a chunk whose result
was cut short by the CLI's record limit is split until it fits (D-041).
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from blast_radius.common import Json, ScanError, canonical_json
from blast_radius.extract.sf import ReadOnlyViolation, Sf

# GenAiPlannerBundle, which the scan reads for every agent, starts at API 64.0 (SOURCES C1).
MIN_API_VERSION = 64.0
# IDs per `IN (...)` list. A chunk the CLI cuts short is split further (D-041).
CHUNK = 100

_ID = re.compile(r"^[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?$")
_ORG_ID = re.compile(r"^00D[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?$")
_API_VERSION = re.compile(r"^\d+\.0$")
AGENT_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
# A metadata API name, with an optional `ns__` prefix (Flow and Apex class names).
API_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
# FlowVersionView.DurableId: a record ID for the org's own Flows, or, for managed Flows, the
# full name, a hyphen and the version number (SOURCES C19, C29).
_FLOW_VERSION_ID = re.compile(
    r"^(?:[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?|[A-Za-z][A-Za-z0-9_]*-[0-9]+)$"
)

_OBJECT_FLAGS = (
    "PermissionsRead",
    "PermissionsCreate",
    "PermissionsEdit",
    "PermissionsDelete",
    "PermissionsViewAllRecords",
    "PermissionsModifyAllRecords",
)
# Each record file and the fields it holds, as docs/SNAPSHOT.md lists them.
RECORD_FIELDS: dict[str, tuple[str, ...]] = {
    "BotDefinition": ("Id", "DeveloperName", "MasterLabel", "AgentType", "BotUserId", "Type"),
    "BotVersion": ("Id", "BotDefinitionId", "DeveloperName", "Status", "VersionNumber"),
    "User": ("Id", "Username", "ProfileId", "IsActive"),
    "PermissionSetAssignment": ("AssigneeId", "PermissionSetId", "PermissionSetGroupId"),
    "PermissionSet": (
        "Id",
        "Name",
        "Label",
        "NamespacePrefix",
        "IsCustom",
        "IsOwnedByProfile",
        "ProfileId",
        "PermissionSetGroupId",
        "PermissionsViewAllData",
        "PermissionsModifyAllData",
    ),
    "ObjectPermissions": ("ParentId", "SobjectType", *_OBJECT_FLAGS),
    "FieldPermissions": ("ParentId", "SobjectType", "Field", "PermissionsRead", "PermissionsEdit"),
    "Organization": ("NamespacePrefix",),
    # Extracted for permission set group expansion and muting; not read by the scan yet.
    "PermissionSetGroup": ("Id", "DeveloperName", "MasterLabel", "NamespacePrefix", "Status"),
    "PermissionSetGroupComponent": ("PermissionSetGroupId", "PermissionSetId"),
    "MutingPermissionSet": ("Id", "DeveloperName", "MasterLabel"),
    # Flows an agent or Flow calls whose source isn't in the snapshot (managed, or missing).
    "FlowDefinitionView": (
        "DurableId",
        "ApiName",
        "NamespacePrefix",
        "ManageableState",
        "ActiveVersionId",
        "IsActive",
        "ProcessType",
        "InstalledPackageName",
    ),
    "FlowVersionView": ("DurableId", "FlowDefinitionViewId", "RunInMode", "ApiVersion"),
}


@dataclass(frozen=True)
class OrgInfo:
    """What ``sf org display`` says about the org."""

    org_id: str
    api_version: str


@dataclass(frozen=True)
class Extracted:
    """An extraction's result: the org, the agents chosen and every record file's rows."""

    org: OrgInfo
    agents: list[str]
    agent_users: list[str]
    records: dict[str, list[Json]]


class _CutShort(ScanError):
    """The CLI returned fewer rows than the query matched."""


def org_info(sf: Sf) -> OrgInfo:
    """The org's ID and API version; fails if it isn't connected or is too old."""
    result = sf.run(("org", "display"))
    status = result.get("connectedStatus")
    if status is not None and status != "Connected":
        raise ScanError(
            f"the org {sf.org} isn't connected ({status}): "
            f"run `sf org login web --alias {sf.org}`, then try again"
        )
    org_id = str(result.get("id") or "")
    api_version = str(result.get("apiVersion") or "")
    if not _ORG_ID.fullmatch(org_id):
        raise ScanError(f"`sf org display` gave no valid org ID for {sf.org}")
    if not _API_VERSION.fullmatch(api_version):
        raise ScanError(f"`sf org display` gave no valid API version for {sf.org}")
    if float(api_version) < MIN_API_VERSION:
        raise ScanError(
            f"the org {sf.org} is at API version {api_version}; blast-radius needs "
            f"{MIN_API_VERSION} or later, where agents have planner bundles"
        )
    return OrgInfo(org_id, api_version)


def query(sf: Sf, soql: str) -> list[Json]:
    """Every row of one SOQL query; fails if the CLI returned only some of them."""
    with tempfile.TemporaryDirectory(prefix="blast-radius-") as folder:
        path = Path(folder) / "query.soql"
        path.write_text(soql, encoding="utf-8")
        try:
            result = sf.run(("data", "query"), file=str(path))
        except ReadOnlyViolation:
            raise
        except ScanError as error:
            raise ScanError(f"{error} (query: {soql})") from error
    rows = result.get("records")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ScanError(f"the query returned no list of records (query: {soql})")
    total = result.get("totalSize")
    if result.get("done") is not True or total != len(rows):
        raise _CutShort(
            f"the query returned {len(rows)} of {total} rows: the Salesforce CLI's record "
            f"limit cut it short; raise it with `sf config set org-max-query-limit=<n>` "
            f"(query: {soql})"
        )
    return rows


def query_in(
    sf: Sf, select: str, field: str, ids: Iterable[str], pattern: re.Pattern[str] = _ID
) -> list[Json]:
    """``<select> WHERE <field> IN (<ids>)``, in chunks; a chunk cut short is split in two.

    Every value must match ``pattern`` (by default, a record ID) before it is quoted.
    """
    values = sorted({_checked(value, pattern) for value in ids})
    rows: list[Json] = []
    for start in range(0, len(values), CHUNK):
        rows += _query_chunk(sf, select, field, values[start : start + CHUNK])
    return rows


def _query_chunk(sf: Sf, select: str, field: str, values: list[str]) -> list[Json]:
    listed = ", ".join(f"'{value}'" for value in values)
    try:
        # Every value matched a pattern without quotes or spaces first (query_in).
        return query(sf, f"{select} WHERE {field} IN ({listed})")
    except _CutShort:
        if len(values) == 1:
            raise
        middle = len(values) // 2
        return _query_chunk(sf, select, field, values[:middle]) + _query_chunk(
            sf, select, field, values[middle:]
        )


def _select(name: str) -> str:
    return f"SELECT {', '.join(RECORD_FIELDS[name])} FROM {name}"  # noqa: S608 - constant names


def _checked(value: object, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ScanError(f"unexpected value from the org: {value!r}")
    return value


def _checked_id(value: object) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ScanError(f"unexpected record ID from the org: {value!r}")
    return value


def _ids(rows: Iterable[Json], field: str) -> set[str]:
    return {_checked_id(row[field]) for row in rows if row.get(field)}


def _choose_agents(definitions: list[Json], wanted: Sequence[str] | None) -> list[Json]:
    """The agents named with ``--agent``, or every agent in the org."""
    if not definitions:
        raise ScanError(
            "the org has no agents: BotDefinition returned no rows (querying it needs "
            "Agents enabled in the org)"
        )
    if not wanted:
        return definitions
    for name in wanted:
        if not AGENT_NAME.fullmatch(name):
            raise ScanError(f"--agent {name!r}: expected an agent API name")
    known = {str(row.get("DeveloperName")): row for row in definitions}
    missing = sorted(set(wanted) - set(known))
    if missing:
        raise ScanError(
            f"no agent named {', '.join(missing)} in the org; its agents are "
            f"{', '.join(sorted(known))}"
        )
    return [known[name] for name in sorted(set(wanted))]


def _permission_sets(
    sf: Sf, assignments: list[Json], groups: set[str], profiles: set[str]
) -> tuple[list[Json], list[Json], list[Json]]:
    """The permission sets, group components and muting sets behind the assignments.

    Fetched: every assigned set; each assigned group's own set and its components;
    the profile-owned set of each agent user's profile.
    """
    components = query_in(
        sf, _select("PermissionSetGroupComponent"), "PermissionSetGroupId", groups
    )
    assigned = _ids(assignments, "PermissionSetId")
    member_ids = _ids(components, "PermissionSetId")
    sets = query_in(sf, _select("PermissionSet"), "Id", assigned | member_ids)
    sets += query_in(sf, _select("PermissionSet"), "PermissionSetGroupId", groups)
    sets += query_in(sf, _select("PermissionSet"), "ProfileId", profiles)
    found = _ids(sets, "Id")
    missing = sorted(assigned - found)
    if missing:
        raise ScanError(
            f"{len(missing)} assigned permission set(s) weren't returned by the PermissionSet "
            "query; the user running the extraction may lack View Setup and Configuration"
        )
    muting = query_in(sf, _select("MutingPermissionSet"), "Id", member_ids - found)
    unknown = sorted(member_ids - found - _ids(muting, "Id"))
    if unknown:
        raise ScanError(
            f"{len(unknown)} permission set group component(s) are neither a permission set "
            "nor a muting permission set"
        )
    return sets, components, muting


def extract_records(sf: Sf, wanted: Sequence[str] | None = None) -> Extracted:
    """Query the records of the chosen agents (all of them by default) and their users."""
    info = org_info(sf)
    agents = _choose_agents(query(sf, _select("BotDefinition")), wanted)
    users = _ids(agents, "BotUserId")
    versions = query_in(sf, _select("BotVersion"), "BotDefinitionId", _ids(agents, "Id"))
    user_rows = query_in(sf, _select("User"), "Id", users)
    if _ids(user_rows, "Id") != users:
        raise ScanError("an agent user wasn't returned by the User query")
    assignments = query_in(sf, _select("PermissionSetAssignment"), "AssigneeId", users)
    groups = _ids(assignments, "PermissionSetGroupId")
    sets, components, muting = _permission_sets(
        sf, assignments, groups, _ids(user_rows, "ProfileId")
    )
    parents = _ids(sets, "Id") | _ids(muting, "Id")
    organization = query(sf, _select("Organization"))
    if len(organization) != 1:
        raise ScanError(f"the Organization query returned {len(organization)} rows, not 1")
    raw = {
        "BotDefinition": agents,
        "BotVersion": versions,
        "User": user_rows,
        "PermissionSetAssignment": assignments,
        "PermissionSet": sets,
        "ObjectPermissions": query_in(sf, _select("ObjectPermissions"), "ParentId", parents),
        "FieldPermissions": query_in(sf, _select("FieldPermissions"), "ParentId", parents),
        "Organization": organization,
        "PermissionSetGroup": query_in(sf, _select("PermissionSetGroup"), "Id", groups),
        "PermissionSetGroupComponent": components,
        "MutingPermissionSet": muting,
    }
    return Extracted(
        org=info,
        agents=sorted(str(row["DeveloperName"]) for row in agents),
        agent_users=sorted(users),
        records={name: normalize(name, rows) for name, rows in raw.items()},
    )


def normalize(name: str, rows: list[Json]) -> list[Json]:
    """Only the listed fields (no ``attributes``), duplicates dropped, rows in a stable order."""
    fields = RECORD_FIELDS[name]
    kept: dict[bytes, Json] = {}
    for row in rows:
        absent = [field for field in fields if field not in row]
        if absent:
            raise ScanError(f"{name}: a row came back without {', '.join(absent)}")
        clean = {field: row[field] for field in fields}
        kept[canonical_json(clean)] = clean
    return [kept[key] for key in sorted(kept)]


def check_out_folder(out: Path) -> None:
    """The output folder must be new or empty, so nothing old mixes with the extraction."""
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ScanError(f"{out} already exists and isn't an empty folder; choose a new --out")


def apex_classes(sf: Sf) -> dict[str, tuple[str, str | None]]:
    """Every Apex class in the org: lower-case name -> (name, namespace prefix)."""
    rows = query(sf, "SELECT Name, NamespacePrefix FROM ApexClass")
    found: dict[str, tuple[str, str | None]] = {}
    for row in rows:
        name = _checked(row.get("Name"), API_NAME)
        namespace = row.get("NamespacePrefix")
        if namespace is not None:
            namespace = _checked(namespace, API_NAME)
        # A managed class and the org's own class can share a name; keep the org's own.
        if name.lower() not in found or namespace is None:
            found[name.lower()] = (name, namespace)
    return found


def full_flow_name(row: Json) -> str:
    """A ``FlowDefinitionView`` row's full name: ``ns__ApiName``, or ``ApiName``."""
    namespace = row.get("NamespacePrefix")
    return f"{namespace}__{row['ApiName']}" if namespace else str(row["ApiName"])


def flow_definitions(sf: Sf, names: Iterable[str]) -> list[Json]:
    """``FlowDefinitionView`` rows of the named Flows (full names).

    A Flow that isn't listed has no row: the scan reports it as missing.
    """
    wanted = {_checked(name, API_NAME) for name in names}
    local = {name.split("__", 1)[1] if "__" in name else name for name in wanted}
    return [
        row
        for row in query_in(sf, _select("FlowDefinitionView"), "ApiName", local, API_NAME)
        if full_flow_name(row) in wanted
    ]


def flow_versions(sf: Sf, definitions: Iterable[Json]) -> list[Json]:
    """The active ``FlowVersionView`` row of each ``FlowDefinitionView`` row that has one."""
    active = {str(row["ActiveVersionId"]) for row in definitions if row.get("ActiveVersionId")}
    # FlowVersionView must be filtered by DurableId or FlowDefinitionViewId (C19).
    return query_in(sf, _select("FlowVersionView"), "DurableId", active, _FLOW_VERSION_ID)
