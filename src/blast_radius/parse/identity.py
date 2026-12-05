"""The agent users' effective object and system permissions, from permission records.

Permission sets are facts, not graph nodes (D-014). Every grant keeps the names of
the permission sets that give it.
"""

from __future__ import annotations

from blast_radius.common import PLATFORM_KINDS, Json, ScanError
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
    kinds = _SetKinds(
        permission_sets,
        organization[0]["NamespacePrefix"],
        snapshot.records("PermissionSetGroupComponent")
        if "records/PermissionSetGroupComponent.json" in snapshot.files
        else None,
    )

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
            "setKinds": {str(permission_sets[i]["Name"]): kinds.of(i) for i in assigned},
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


class _SetKinds:
    """Who can change each permission set's grants (ARCHITECTURE §2.5, D-043, SOURCES C30).

    Editable by the org:

    - ``custom``: a custom permission set (``IsCustom``) with no namespace, or the org's own.
    - ``profile``: the set a custom profile owns (``IsOwnedByProfile``, ``IsCustom``).
    - ``standardProfile``: the set a standard profile owns (``IsCustom`` false, SOURCES C30).
      The org can't edit it, but profile grants are never treated as Salesforce-provided, so
      a broad grant there (View All Data) is shown in full, never summarized (ARCHITECTURE
      §2.5, rev 10); its advice is a custom profile instead.
    - ``group``: the set a permission set group owns (``PermissionSetGroupId``), when the
      group isn't managed and has a member the org can edit, or its members aren't known.

    Provided by Salesforce, not editable:

    - ``platform``: a set from a managed package: a namespace that isn't the org's.
    - ``standard``: ``IsCustom`` false and not owned by a profile: a standard set, tied to a
      permission set license.
    - ``platformGroup``: a group whose members (``PermissionSetGroupComponent``) are all
      Salesforce-provided sets.
    """

    def __init__(
        self, rows: dict[str, Json], org_namespace: object, components: list[Json] | None
    ) -> None:
        self.rows = rows
        self.org_namespace = org_namespace
        self.members: dict[str, list[str]] | None = None
        if components is not None:
            self.members = {}
            for row in components:
                self.members.setdefault(str(row.get("PermissionSetGroupId")), []).append(
                    str(row.get("PermissionSetId"))
                )

    def of(self, set_id: str) -> str:
        row = self.rows[set_id]
        if row.get("IsOwnedByProfile") is True:
            return "standardProfile" if row.get("IsCustom") is False else "profile"
        namespace = row.get("NamespacePrefix")
        if namespace and namespace != self.org_namespace:
            return "platform"
        group = row.get("PermissionSetGroupId")
        if group:
            return self._group(str(group), row)
        return "standard" if row.get("IsCustom") is False else "custom"

    def _group(self, group: str, row: Json) -> str:
        # Members that aren't permission sets are muting sets: they only take grants away.
        members = [m for m in (self.members or {}).get(group, []) if m in self.rows]
        member_rows = [self.rows[m] for m in members]
        if (
            members
            and all(not r.get("PermissionSetGroupId") for r in member_rows)
            and all(self.of(m) in PLATFORM_KINDS for m in members)
        ):
            return "platformGroup"
        return "standard" if row.get("IsCustom") is False else "group"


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
