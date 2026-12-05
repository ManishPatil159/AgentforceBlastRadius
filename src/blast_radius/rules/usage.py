"""How each agent user's grants are used, and the least-privilege diff (ARCHITECTURE §2.5).

Computed once per agent user, over every agent that runs as it (rev 13): removing a
grant affects all of them. Each data site that touches an object counts once, in
each way it may run:

- ``userMode``: it runs in user mode, so the grant applies and is needed.
- ``mayBeUserMode``: it runs in system mode for reach, but only because of an
  unverified assumption or a rule whose less privileged value is user mode. The
  diff errs the other way from reach, so the grant is kept.
- ``bypassed``: it runs in system mode, so the grant doesn't limit it.

A grant is kept if any site may use it in user mode. A grant nothing uses in user
mode is suggested for removal, or only for review when a user-mode site couldn't be
resolved (it might use any grant). Only grants from sets the org can edit are
suggested for removal (D-043): a grant that only Salesforce-provided sets give has the
source ``platform``; one that an editable set and a Salesforce-provided set both give is
suggested for removal from the editable set, and ``platformGrantedBy`` names the sets that
keep the access.
"""

from __future__ import annotations

from blast_radius.common import PLATFORM_KINDS, Json
from blast_radius.graph.build import AgentWalk
from blast_radius.graph.model import OPERATIONS, USER

PERMISSION_FOR_OP = {"R": "read", "C": "create", "U": "edit", "D": "delete"}
GRANTS = ("read", "create", "edit", "delete", "viewAll", "modifyAll")
# Site rules whose less privileged value is user mode (§5.1 table 2).
MAY_BE_USER = frozenset({"api-default-user", "dynamic-access-level"})
# Where a removal would be made, by the kind of the set that gives the grant.
_VIA = {
    "custom": "permissionSet",
    "profile": "profile",
    "standardProfile": "profile",
    "group": "group",
}


def _may_be_user(state_assumed: bool, edge: Json, modes: tuple[str, ...]) -> bool:
    """Whether the less privileged reading of an unverified rule puts the site in user mode.

    The runtime assumption only decides a Flow's own context: an Apex class never
    runs in user mode by context, only by a site's own signal (§5.1).
    """
    reason = edge["modeReason"] or {}
    assumed_flow = state_assumed and str(edge["from"]).startswith("flow:")
    return USER in modes or assumed_flow or reason.get("code") in MAY_BE_USER


def agent_users(
    walks: list[AgentWalk], principals: Json, nodes: dict[str, Json], edges: dict[str, Json]
) -> list[Json]:
    """One entry per agent user: its agents, grants, how each is used, and the diff."""
    by_user: dict[str, list[AgentWalk]] = {}
    for walk in walks:
        by_user.setdefault(walk.user_id, []).append(walk)
    found = []
    for user_id, mine in by_user.items():
        mine.sort(key=lambda w: w.agent)
        found.append(_agent_user(user_id, mine, principals[user_id], nodes, edges))
    return sorted(found, key=lambda u: u["agents"][0])


_Uses = dict[tuple[str, str], dict[str, set[str]]]


def _collect_uses(
    walks: list[AgentWalk], nodes: dict[str, Json], edges: dict[str, Json]
) -> tuple[_Uses, dict[str, Json]]:
    """Each (object, permission)'s sites by kind of use, and the unresolved sites that may
    run in user mode."""
    uses: _Uses = {}
    unbounded: dict[str, Json] = {}
    for walk in walks:
        for state, steps in walk.steps.items():
            for step in steps:
                edge = edges[step.edge]
                target = nodes[edge["to"]]
                # An invocation or call that can't be resolved, such as an action that isn't
                # analyzed, may use any grant, like an unresolved data site.
                unresolved_call = (
                    edge["type"] in ("invokes", "calls") and target["type"] == "unbounded"
                )
                if (edge["type"] not in OPERATIONS and not unresolved_call) or not step.modes:
                    continue
                may_be_user = _may_be_user(state.assumed, edge, step.modes)
                if target["type"] == "unbounded":
                    if may_be_user:
                        unbounded[edge["id"]] = {
                            "site": edge["from"],
                            **edge["evidence"][0],
                            "reason": str(edge["reason"]),
                        }
                    continue
                slot = uses.setdefault(
                    (target["label"], PERMISSION_FOR_OP[OPERATIONS[edge["type"]]]),
                    {"userMode": set(), "mayBeUserMode": set(), "bypassed": set()},
                )
                if USER in step.modes:
                    kind = "userMode"
                else:
                    kind = "mayBeUserMode" if may_be_user else "bypassed"
                slot[kind].add(edge["id"])
    return uses, unbounded


def _rows(principal: Json, uses: _Uses, incomplete: bool) -> list[Json]:
    """Per object, every grant and every used permission, with its uses and the diff."""
    kinds: dict[str, str] = principal.get("setKinds", {})
    rows = []
    for object_name in sorted({*principal["objects"], *(name for name, _ in uses)}):
        granted = principal["objects"].get(object_name, {})
        permissions = []
        for permission in GRANTS:
            by = sorted(granted.get(permission, []))
            used = uses.get((object_name, permission))
            if not by and used is None:
                continue
            counts: Json = {
                key: sorted((used or {}).get(key, set()))
                for key in ("userMode", "mayBeUserMode", "bypassed")
            }
            permissions.append(
                {
                    "permission": permission,
                    "grantedBy": by,
                    "platformGrantedBy": [n for n in by if _is_platform(n, kinds)],
                    **counts,
                    "action": _action(by, counts, kinds, incomplete),
                    "via": _via(by, kinds),
                }
            )
        rows.append({"object": object_name, "permissions": permissions})
    return rows


def _agent_user(
    user_id: str,
    walks: list[AgentWalk],
    principal: Json,
    nodes: dict[str, Json],
    edges: dict[str, Json],
) -> Json:
    uses, unbounded = _collect_uses(walks, nodes, edges)
    incomplete = bool(unbounded)
    return {
        "userId": user_id,
        "username": principal["username"],
        "agents": [w.agent for w in walks],
        "identities": [w.identity for w in walks],
        "permissionSets": principal["permissionSets"],
        "setKinds": dict(sorted(principal.get("setKinds", {}).items())),
        "incomplete": incomplete,
        "unboundedUserModeSites": [unbounded[k] for k in sorted(unbounded)],
        "objects": _rows(principal, uses, incomplete),
    }


def _action(by: list[str], counts: Json, kinds: dict[str, str], incomplete: bool) -> str | None:
    """keep, remove, review, or None when it isn't granted or can't be changed."""
    if not by:
        return None
    if counts["userMode"] or counts["mayBeUserMode"]:
        return "keep"
    if all(_is_platform(name, kinds) for name in by):
        return None
    return "review" if incomplete else "remove"


def _is_platform(name: str, kinds: dict[str, str]) -> bool:
    return kinds.get(name) in PLATFORM_KINDS


def _via(by: list[str], kinds: dict[str, str]) -> str | None:
    """Where the grant comes from: ``platform`` if only Salesforce-provided sets give it;
    otherwise where it would be removed (a permission set, a group or the profile)."""
    if not by:
        return None
    editable = [
        _VIA.get(kinds.get(name, "custom"), "permissionSet")
        for name in by
        if not _is_platform(name, kinds)
    ]
    if not editable:
        return "platform"
    for via in ("profile", "group", "permissionSet"):
        if via in editable:
            return via
    return "permissionSet"


def diff_items(user: Json, object_name: str | None = None) -> list[Json]:
    """The removal suggestions, grouped per editable set, object and action.

    ``stillGrantedBy`` names the Salesforce-provided sets that would keep the access.
    """
    kinds: dict[str, str] = user["setKinds"]
    groups: dict[tuple[str, str, str, str, tuple[str, ...]], list[str]] = {}
    for row in user["objects"]:
        if object_name is not None and row["object"] != object_name:
            continue
        for item in row["permissions"]:
            if item["action"] not in ("remove", "review"):
                continue
            for name in item["grantedBy"]:
                if name in item["platformGrantedBy"]:
                    continue
                via = _VIA.get(kinds.get(name, "custom"), "permissionSet")
                key = (name, via, row["object"], item["action"], tuple(item["platformGrantedBy"]))
                groups.setdefault(key, []).append(item["permission"])
    return [
        {
            "permissionSet": name,
            "via": via,
            "object": obj,
            "permissions": sorted(found, key=GRANTS.index),
            "action": action,
            "stillGrantedBy": list(still),
        }
        for (name, via, obj, action, still), found in sorted(groups.items())
    ]
