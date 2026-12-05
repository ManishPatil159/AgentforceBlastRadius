"""The agent users' effective object and system permissions, from permission records.

Permission sets are facts, not graph nodes (D-014). Every grant keeps the names of
the permission sets that give it.
"""

from __future__ import annotations

from blast_radius.common import Json, ScanError
from blast_radius.extract.snapshot import Snapshot

OBJECT_PERMISSIONS = {
    "read": "PermissionsRead",
    "create": "PermissionsCreate",
    "edit": "PermissionsEdit",
    "delete": "PermissionsDelete",
    "viewAll": "PermissionsViewAllRecords",
    "modifyAll": "PermissionsModifyAllRecords",
}
SYSTEM_PERMISSIONS = {
    "viewAllData": "PermissionsViewAllData",
    "modifyAllData": "PermissionsModifyAllData",
}


def parse_identity(snapshot: Snapshot, user_ids: list[str]) -> Json:
    """Each agent user's permission sets and the object and system permissions they grant."""
    permission_sets = {str(row["Id"]): row for row in snapshot.records("PermissionSet")}
    assignments = snapshot.records("PermissionSetAssignment")
    object_rows = snapshot.records("ObjectPermissions")
    field_rows = (
        snapshot.records("FieldPermissions")
        if "records/FieldPermissions.json" in snapshot.files
        else []
    )
    users = {str(row["Id"]): row for row in snapshot.records("User")}
    organization = snapshot.records("Organization")
    if len(organization) != 1 or "NamespacePrefix" not in organization[0]:
        raise ScanError("records/Organization.json: the org's namespace can't be read")

    principals: Json = {}
    for user_id in sorted(set(user_ids)):
        if user_id not in users:
            raise ScanError("an agent user has no User record, so the records are incomplete")
        assigned = sorted(
            str(row["PermissionSetId"]) for row in assignments if row.get("AssigneeId") == user_id
        )
        if not assigned:
            raise ScanError(
                "an agent user has no permission set assignments, so the records are incomplete"
            )
        if any(i not in permission_sets for i in assigned):
            raise ScanError(
                "a permission set assigned to an agent user has no PermissionSet record"
            )
        principals[user_id] = {
            "username": users[user_id].get("Username"),
            **_grants([permission_sets[i] for i in assigned], object_rows),
            "fields": _field_grants([permission_sets[i] for i in assigned], field_rows),
            "setKinds": {
                str(permission_sets[i]["Name"]): _set_kind(
                    permission_sets[i], organization[0]["NamespacePrefix"]
                )
                for i in assigned
            },
        }
    return {"principals": principals}


def _field_grants(sets: list[Json], field_rows: list[Json]) -> Json:
    """Field-level grants, ``Object.Field`` -> read/edit -> permission sets. Shown, not analyzed."""
    found: dict[str, dict[str, set[str]]] = {}
    for row in sets:
        for grant in field_rows:
            if grant.get("ParentId") != str(row["Id"]) or not grant.get("Field"):
                continue
            slot = found.setdefault(str(grant["Field"]), {})
            for key, column in (("read", "PermissionsRead"), ("edit", "PermissionsEdit")):
                if grant.get(column) is True:
                    slot.setdefault(key, set()).add(str(row["Name"]))
    return {
        name: {key: sorted(by) for key, by in sorted(grants.items())}
        for name, grants in sorted(found.items())
    }


def _set_kind(row: Json, org_namespace: object) -> str:
    """Who can change a permission set's grants (ARCHITECTURE §2.5, D-025).

    ``profile``: owned by the user's profile. ``platform``: managed, from a namespace
    other than the org's. ``standard``: a standard Salesforce set. ``custom``: the
    org's own set.
    """
    if row.get("IsOwnedByProfile") is True:
        return "profile"
    namespace = row.get("NamespacePrefix")
    if namespace and namespace != org_namespace:
        return "platform"
    if not namespace and row.get("IsCustom") is False:
        return "standard"
    return "custom"


def _grants(sets: list[Json], object_rows: list[Json]) -> Json:
    """What the given permission sets grant together, each grant naming the sets behind it."""
    objects: dict[str, dict[str, set[str]]] = {}
    system: dict[str, set[str]] = {key: set() for key in SYSTEM_PERMISSIONS}
    names = []
    for row in sets:
        name = str(row["Name"])
        names.append(name)
        for key, field in SYSTEM_PERMISSIONS.items():
            if row.get(field) is True:
                system[key].add(name)
        for grant in object_rows:
            if grant.get("ParentId") != str(row["Id"]):
                continue
            granted = objects.setdefault(str(grant["SobjectType"]), {})
            for key, field in OBJECT_PERMISSIONS.items():
                if grant.get(field) is True:
                    granted.setdefault(key, set()).add(name)
    return {
        "permissionSets": sorted(names),
        "objects": {
            obj: {key: sorted(by) for key, by in sorted(granted.items())}
            for obj, granted in sorted(objects.items())
        },
        "system": {key: sorted(by) for key, by in sorted(system.items())},
    }
