"""R3, over-privileged agent user: grants no step uses in user mode, and broad grants.

Keyed per agent user, not per agent: removing a grant changes every agent that runs
as the user, so there is one finding per user and object, naming all of those agents
(``R3:agents:<A>,<B>:unused:object:<Object>``). The diff behind it comes from
``rules.usage``. An unused View All is part of the object's unused-grants finding; a
separate View All finding is kept only for a grant the diff can't suggest removing.

Only grants that a set the org can edit gives become findings and removal advice
(D-043). A grant that a Salesforce-provided set also gives is still advised for removal
from the editable set, saying that the access stays and naming the set that keeps it.
Each Salesforce-provided set gets one low-severity summary instead
(``R3:agents:…:platform:<set>``): what it grants, and what user-mode steps reach through it.
"""

from __future__ import annotations

from blast_radius.common import PLATFORM_KINDS, Json
from blast_radius.graph.build import AgentWalk
from blast_radius.graph.reach import Candidate, Contribution, PathBook
from blast_radius.report_text import join_words, label_of
from blast_radius.rules.usage import diff_items

_WORDS = {
    "read": "Read",
    "create": "Create",
    "edit": "Edit",
    "delete": "Delete",
    "viewAll": "View All",
    "modifyAll": "Modify All",
}
_BROAD = ("create", "edit", "delete", "viewAll", "modifyAll")
_REMOVABLE = ("remove", "review")
_SYSTEM_WORDS = {"viewAllData": "View All Data", "modifyAllData": "Modify All Data"}
# Why a set is Salesforce-provided, in words (parse/identity.py).
_PLATFORM_WHY = {
    "platform": "a managed set",
    "standard": "a standard set",
    "platformGroup": "a group made only of Salesforce-provided sets",
}


class _User:
    """One agent user's walks, grants and diff, and how to word and key its findings."""

    def __init__(
        self, user: Json, principal: Json, walks: list[AgentWalk], nodes: dict[str, Json]
    ) -> None:
        self.user = user
        self.principal = principal
        self.walks = sorted(walks, key=lambda w: w.agent)
        self.nodes = nodes
        self.prefix = "R3:agents:" + ",".join(w.agent.removeprefix("agent:") for w in self.walks)

    def agents_text(self) -> str:
        return join_words([label_of(self.nodes, w.agent) for w in self.walks])

    def whose(self) -> str:
        names = self.agents_text()
        if len(self.walks) == 1:
            return f"the agent user of {names}"
        return f"the agent user that {names} share"

    def finding(self, key: str, book: PathBook, **body: object) -> Json:
        first = self.walks[0]
        paths = sorted(
            book.add(
                w,
                Candidate(
                    (f"runsAs|{w.agent}|{w.identity}",),
                    (),
                    Contribution(str(body["subject"]), "R", "user", "declared"),
                    "declared",
                    False,
                ),
            )
            for w in self.walks
        )
        return {
            "id": f"{self.prefix}:{key}",
            "rule": "R3",
            "confidence": "declared",
            "agent": first.agent,
            "agents": [w.agent for w in self.walks],
            "identity": first.identity,
            "dependsOn": [],
            "paths": paths,
            "suppressed": None,
            **body,
        }


def evaluate(
    walks: list[AgentWalk],
    users: list[Json],
    principals: Json,
    nodes: dict[str, Json],
    edges: dict[str, Json],
    book: PathBook,
) -> list[Json]:
    """Per agent user: one finding per object with unused grants, and broad grants left."""
    found = []
    for user in users:
        mine = [w for w in walks if w.agent in user["agents"]]
        owner = _User(user, principals[user["userId"]], mine, nodes)
        found += _unused(owner, edges, book)
        found += _view_all(owner, book)
        found += _platform_sets(owner, book)
    return found


def _still_granted(platform: list[str], editable: list[str], what: str) -> str:
    """The sentence for a grant a Salesforce-provided set also gives."""
    one = len(platform) == 1
    return (
        f"Removing {what} from {', '.join(editable)} won't remove access: "
        f"{', '.join(platform)}, which Salesforce provides and the org can't edit, "
        f"{'also grants' if one else 'also grant'} it."
    )


STANDARD_PROFILE_ADVICE = (
    "Standard profiles can't be edited: give the agent user a custom profile without this "
    "grant, or accept it."
)


def _advice(sets: list[str], kinds: dict[str, str], remove: str, what: str) -> str:
    """``remove`` for the sets the org can edit, and the standard-profile advice for the rest.

    ``remove`` holds ``{sets}``, filled with the editable sets' names.
    """
    profiles = [n for n in sets if kinds.get(n) == "standardProfile"]
    editable = [n for n in sets if n not in profiles]
    parts = [remove.format(sets=", ".join(editable))] if editable else []
    if profiles:
        parts.append(
            f"{what} also comes from {', '.join(profiles)}, the set of the agent user's standard "
            f"profile. {STANDARD_PROFILE_ADVICE}"
            if editable
            else f"{what} comes from {', '.join(profiles)}, the set of the agent user's standard "
            f"profile. {STANDARD_PROFILE_ADVICE}"
        )
    return " ".join(parts)


def _unused(owner: _User, edges: dict[str, Json], book: PathBook) -> list[Json]:
    found = []
    user = owner.user
    review = user["incomplete"]
    for row in user["objects"]:
        unused = [p for p in row["permissions"] if p["action"] in _REMOVABLE]
        if not unused:
            continue
        name = row["object"]
        one = len(unused) == 1
        words = join_words([_WORDS[p["permission"]] for p in unused])
        every = sorted({n for p in unused for n in p["grantedBy"]})
        platform = sorted({n for p in unused for n in p["platformGrantedBy"]})
        sets = [n for n in every if n not in platform]
        bypassers = sorted({edges[e]["from"] for p in unused for e in p["bypassed"]})
        sentences = [
            f"{words} on {name} {'is' if one else 'are'} granted to {owner.whose()} "
            f"({', '.join(sets)}), but no step uses {'it' if one else 'them'} in user mode."
        ]
        kept = [p for p in unused if p["platformGrantedBy"]]
        for still in sorted({tuple(p["platformGrantedBy"]) for p in kept}):
            perms = join_words(
                [_WORDS[p["permission"]] for p in kept if tuple(p["platformGrantedBy"]) == still]
            )
            sentences.append(_still_granted(list(still), sets, f"{perms} on {name}"))
        if bypassers:
            sentences.append(
                f"{join_words([label_of(owner.nodes, b) for b in bypassers])} "
                f"{'uses' if len(bypassers) == 1 else 'use'} {name} in system mode, which bypasses "
                "these permissions, so removing them doesn't stop those steps: fix the steps too."
            )
        if review:
            sentences.append(
                "A user-mode step couldn't be resolved and might use any grant, so review before "
                "removing."
            )
        if len(owner.walks) > 1:
            count = len(owner.walks)
            sentences.append(
                f"Removing a grant changes {'both agents' if count == 2 else f'all {count} agents'}."
            )
        remove = (
            f"Review {words} on {name} in {{sets}}: a step that couldn't be resolved might use "
            f"{'it' if one else 'them'}."
            if review
            else f"Remove {words} on {name} from {{sets}}."
        )
        found.append(
            owner.finding(
                f"unused:object:{name}",
                book,
                subject=f"object:{name}",
                severity="medium" if any(p["permission"] in _BROAD for p in unused) else "low",
                title=f"Unused grants on {name}: {words}",
                explanation=" ".join(sentences),
                grantedBy=every,
                fix={
                    "summary": _advice(sets, user["setKinds"], remove, f"{words} on {name}"),
                    "permissionDiff": {
                        "incomplete": review,
                        "unboundedUserModeSites": user["unboundedUserModeSites"],
                        "items": diff_items(user, name),
                    },
                },
            )
        )
    return found


def _view_all(owner: _User, book: PathBook) -> list[Json]:
    """View All left after the diff, and View All Data, that an editable set gives."""
    kinds: dict[str, str] = owner.user["setKinds"]
    merged = {
        row["object"]
        for row in owner.user["objects"]
        for p in row["permissions"]
        if p["permission"] == "viewAll" and p["action"] in _REMOVABLE
    }
    grants = [
        (f"object:{name}:viewAll", f"object:{name}", f"View All on {name}", by["viewAll"])
        for name, by in sorted(owner.principal["objects"].items())
        if by.get("viewAll") and name not in merged
    ]
    if owner.principal["system"]["viewAllData"]:
        grants.append(
            (
                "system:viewAllData",
                owner.walks[0].identity,
                "View All Data",
                owner.principal["system"]["viewAllData"],
            )
        )
    found = []
    for key, subject, label, names in grants:
        platform = [n for n in names if kinds.get(n) in PLATFORM_KINDS]
        editable = [n for n in names if n not in platform]
        if not editable:
            continue
        explanation = (
            f"{owner.whose()[0].upper()}{owner.whose()[1:]} has {label}, which ignores record "
            f"sharing for reads. Granted by: {', '.join(editable)}."
        )
        summary = _advice(
            editable,
            kinds,
            f"Remove {label} from {{sets}} unless the agents need to see every record.",
            label,
        )
        if platform:
            explanation += " " + _still_granted(platform, editable, label)
            summary += f" Access stays while {', '.join(platform)} grants it."
        found.append(
            owner.finding(
                key,
                book,
                subject=subject,
                severity="medium",
                title=f"Agent user has {label}",
                explanation=explanation,
                grantedBy=names,
                fix={"summary": summary, "permissionDiff": None},
            )
        )
    return found


def _platform_sets(owner: _User, book: PathBook) -> list[Json]:
    """One low-severity summary per Salesforce-provided set that grants anything."""
    kinds: dict[str, str] = owner.user["setKinds"]
    found = []
    for name, kind in sorted(kinds.items()):
        if kind not in PLATFORM_KINDS:
            continue
        counts = {
            permission: sum(
                name in by.get(permission, []) for by in owner.principal["objects"].values()
            )
            for permission in ("read", "create", "edit", "delete", "viewAll", "modifyAll")
        }
        system = [w for key, w in _SYSTEM_WORDS.items() if name in owner.principal["system"][key]]
        granted = [
            f"{_WORDS[p]} on {n} object{'s' if n != 1 else ''}" for p, n in counts.items() if n
        ] + system
        if not granted:
            continue
        reached = sorted(
            {
                row["object"]
                for row in owner.user["objects"]
                for p in row["permissions"]
                if name in p["grantedBy"] and (p["userMode"] or p["mayBeUserMode"])
            }
        )
        agents = owner.agents_text()
        if reached:
            use = (
                f"User-mode steps of {agents} reach {join_words(reached)} through it, so those "
                "grants are in use."
            )
        else:
            use = f"No user-mode step of {agents} uses its grants."
        found.append(
            owner.finding(
                f"platform:{name}",
                book,
                subject=owner.walks[0].identity,
                severity="low",
                title=f"Salesforce-provided permissions: {name}",
                explanation=(
                    f"{name} is {_PLATFORM_WHY[kind]}: Salesforce-provided, so the org can't edit "
                    f"it. It gives {owner.whose()} {join_words(granted)}. {use}"
                ),
                grantedBy=[name],
                fix={
                    "summary": (
                        f"Nothing to remove here: {name} can't be edited. Its grants are listed "
                        "so the agent user's full access is visible."
                        # A custom group can mute its members' grants; a managed one can't be
                        # changed by the org at all.
                        + (
                            " To narrow it, add a muting permission set to this group."
                            if kind == "platformGroup"
                            else ""
                        )
                    ),
                    "permissionDiff": None,
                },
            )
        )
    return found
