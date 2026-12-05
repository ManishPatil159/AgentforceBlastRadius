"""R3, over-privileged agent user: grants no step uses in user mode, and broad grants.

Keyed per agent user, not per agent: removing a grant changes every agent that runs
as the user, so there is one finding per user and object, naming all of those agents
(``R3:agents:<A>,<B>:unused:object:<Object>``). The diff behind it comes from
``rules.usage``. An unused View All is part of the object's unused-grants finding; a
separate View All finding is kept only for a grant the diff can't suggest removing.
"""

from __future__ import annotations

from blast_radius.common import Json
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
    return found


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
        sets = sorted({n for p in unused for n in p["grantedBy"]})
        bypassers = sorted({edges[e]["from"] for p in unused for e in p["bypassed"]})
        sentences = [
            f"{words} on {name} {'is' if one else 'are'} granted to {owner.whose()} "
            f"({', '.join(sets)}), but no step uses {'it' if one else 'them'} in user mode."
        ]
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
        found.append(
            owner.finding(
                f"unused:object:{name}",
                book,
                subject=f"object:{name}",
                severity="medium" if any(p["permission"] in _BROAD for p in unused) else "low",
                title=f"Unused grants on {name}: {words}",
                explanation=" ".join(sentences),
                grantedBy=sets,
                fix={
                    "summary": (
                        f"Review {words} on {name} in {', '.join(sets)}: a step that couldn't be "
                        f"resolved might use {'it' if one else 'them'}."
                        if review
                        else f"Remove {words} on {name} from {', '.join(sets)}."
                    ),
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
    """View All left after the diff (it can't be removed here), and View All Data."""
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
    return [
        owner.finding(
            key,
            book,
            subject=subject,
            severity="medium",
            title=f"Agent user has {label}",
            explanation=(
                f"{owner.whose()[0].upper()}{owner.whose()[1:]} has {label}, which ignores record "
                f"sharing for reads. Granted by: {', '.join(names)}."
            ),
            grantedBy=names,
            fix={
                "summary": f"Remove {label} unless the agents need to see every record.",
                "permissionDiff": None,
            },
        )
        for key, subject, label, names in grants
    ]
