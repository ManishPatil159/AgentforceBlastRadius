"""Build a snapshot from an org: records, then the agents' metadata, followed call by call (D-042).

1. Records (extract/records.py): the agents, their users and those users' permissions.
2. ``Bot`` (with its versions) for each chosen agent, then the ``GenAiPlannerBundle``
   each active version names.
3. The Flows and Apex classes the agents' actions target, then everything those call:
   subflows and Apex actions of each Flow, and every org class an Apex class names.
   When a retrieved class can have subclasses or implementations, every class the org
   owns is retrieved, since a call through it may run any of them. This repeats until
   nothing new turns up, for at most ``MAX_ROUNDS`` rounds.

Only components the org owns (no namespace, or the org's own) are retrieved. A target
in a managed package, or one that doesn't exist, isn't: the scan reports it as the
worst case, as for an assembled snapshot. A Flow without source gets its
``FlowDefinitionView`` and ``FlowVersionView`` rows. A component the org owns that the
retrieve doesn't return fails the extraction.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path

from blast_radius import __version__
from blast_radius.common import Json, ScanError, canonical_json, validate
from blast_radius.extract.records import (
    Extracted,
    apex_classes,
    extract_records,
    flow_definitions,
    flow_versions,
    full_flow_name,
    normalize,
)
from blast_radius.extract.retrieve import retrieve
from blast_radius.extract.sf import Sf
from blast_radius.extract.snapshot import MANIFEST, Snapshot, content_hash, file_counts
from blast_radius.parse import xml
from blast_radius.parse.agents import parse_agents
from blast_radius.parse.logic import parse_logic

SNAPSHOT_FORMAT = 1
MAX_ROUNDS = 30
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# A class with any of these words may have subclasses or implementations. Matching
# anywhere in the source, comments included, can only retrieve more.
_EXTENSIBLE = re.compile(r"\b(?:interface|abstract|virtual)\b", re.IGNORECASE)


@dataclass
class OrgSnapshot:
    """A snapshot built from an org, before it is written."""

    manifest: Json
    files: dict[str, bytes]
    agents: list[str]
    notes: list[str] = field(default_factory=list)
    """What wasn't retrieved and why, and when every class was retrieved."""


def build(sf: Sf, agents: list[str] | None, now: datetime.datetime | None = None) -> OrgSnapshot:
    """Query and retrieve, read-only, everything the scan needs for the chosen agents."""
    extracted = extract_records(sf, agents)
    cli_version = sf.cli_version()
    crawl = _Crawl(sf, extracted)
    crawl.run()
    records = {
        **extracted.records,
        "FlowDefinitionView": normalize("FlowDefinitionView", crawl.flow_rows),
        "FlowVersionView": normalize("FlowVersionView", crawl.flow_versions),
    }
    files = {
        **crawl.files,
        **{f"records/{name}.json": canonical_json(rows) for name, rows in records.items()},
    }
    stamp = (now or datetime.datetime.now(datetime.UTC)).isoformat(timespec="seconds")
    manifest: Json = {
        "snapshotFormat": SNAPSHOT_FORMAT,
        "toolVersion": __version__,
        "sfCliVersion": cli_version,
        "orgId": extracted.org.org_id,
        "apiVersion": extracted.org.api_version,
        "extractedAt": stamp,
        "source": "org",
        "fileCounts": file_counts(files),
        "contentHash": content_hash(files),
    }
    validate(manifest, "manifest.schema.json")
    return OrgSnapshot(manifest, files, extracted.agents, crawl.notes)


def write(snapshot: OrgSnapshot, out: Path) -> None:
    """Write the snapshot's files, then its manifest last, into ``out`` (new or empty)."""
    for relative, data in sorted(snapshot.files.items()):
        path = out / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (out / MANIFEST).write_bytes(canonical_json(snapshot.manifest))


class _Crawl:
    """Retrieves the agents' metadata and follows every call, round by round."""

    def __init__(self, sf: Sf, extracted: Extracted) -> None:
        self.sf = sf
        self.extracted = extracted
        self.api_version = extracted.org.api_version
        namespace = extracted.records["Organization"][0]["NamespacePrefix"]
        self.own_namespaces = {None, namespace}
        self.classes = apex_classes(sf)
        self.files: dict[str, bytes] = {}
        self.requested: set[tuple[str, str]] = set()
        # Every Flow and class name considered, retrieved or not, so each is handled once.
        self.seen: set[tuple[str, str]] = set()
        self.flow_rows: list[Json] = []
        self.flow_versions: list[Json] = []
        self.notes: list[str] = []
        self.all_classes = False

    def run(self) -> None:
        self._fetch("Bot", set(self.extracted.agents))
        self._fetch("GenAiPlannerBundle", self._planners())
        flows, classes = self._agent_targets()
        for _ in range(MAX_ROUNDS):
            if not flows and not classes:
                return
            flows, classes = self._round(flows, classes)
        raise ScanError(
            f"the agents' calls still reached new Flows or classes after {MAX_ROUNDS} rounds; "
            "the extraction stopped instead of leaving calls unfollowed"
        )

    def _fetch(self, kind: str, names: set[str]) -> dict[str, bytes]:
        """Retrieve components not asked for yet; any failure fails the extraction."""
        new = sorted(name for name in names if (kind, name) not in self.requested)
        if not new:
            return {}
        self.requested |= {(kind, name) for name in new}
        result = retrieve(self.sf, self.api_version, {kind: new})
        if result.failures:
            first = result.failures[0]
            raise ScanError(
                f"the org didn't return {first.type} {first.name}: {first.problem[:300]} "
                f"({len(result.failures)} component(s) failed)"
            )
        self.files.update(result.files)
        return result.files

    def _snapshot(self, files: dict[str, bytes] | None = None) -> Snapshot:
        records = {
            f"records/{name}.json": canonical_json(rows)
            for name, rows in self.extracted.records.items()
        }
        return Snapshot({}, {**records, **(self.files if files is None else files)})

    def _planners(self) -> set[str]:
        """The planner bundle each chosen agent's active version names."""
        versions = self.extracted.records["BotVersion"]
        planners: set[str] = set()
        for agent in self.extracted.records["BotDefinition"]:
            active = [
                str(v["DeveloperName"])
                for v in versions
                if v["BotDefinitionId"] == agent["Id"] and v["Status"] == "Active"
            ]
            if len(active) != 1:
                continue
            path = f"metadata/bots/{agent['DeveloperName']}/{active[0]}.botVersion-meta.xml"
            if path not in self.files:
                raise ScanError(
                    f"agent {agent['DeveloperName']}: the retrieve didn't return its active "
                    f"version {active[0]}"
                )
            root = xml.parse(self.files[path].decode("utf-8"), path, "BotVersion")
            names = [
                xml.child_text(link, "genAiPlannerName")
                for link in xml.children(root, "conversationDefinitionPlanners")
            ]
            planners |= {name for name in names if name}
        return planners

    def _agent_targets(self) -> tuple[set[str], set[str]]:
        flows: set[str] = set()
        classes: set[str] = set()
        for agent in parse_agents(self._snapshot())["agents"]:
            for action in agent["actions"]:
                target = action["target"]
                if action["targetType"] == "flow" and target:
                    flows.add(str(target))
                elif action["targetType"] == "apex" and target:
                    classes.add(str(target))
        return flows, classes

    def _round(self, flows: set[str], classes: set[str]) -> tuple[set[str], set[str]]:
        """Retrieve these Flows and classes; return what they call that is new."""
        self.seen |= {("Flow", name) for name in flows} | {("ApexClass", n) for n in classes}
        new_flows = self._fetch("Flow", self._own_flows(flows))
        new_classes = self._fetch("ApexClass", self._own_classes(classes))
        next_flows: set[str] = set()
        next_classes: set[str] = set()
        for facts in parse_logic(self._snapshot(new_flows))["flows"].values():
            for element in facts["elements"]:
                if element["kind"] == "subflow" and element["target"]:
                    next_flows.add(str(element["target"]))
                elif element["kind"] == "apex" and element["target"]:
                    next_classes.add(str(element["target"]))
        for path, data in sorted(new_classes.items()):
            if not path.endswith(".cls"):
                continue
            source = data.decode("utf-8", errors="replace")
            next_classes |= {
                self.classes[token.lower()][0]
                for token in set(_IDENTIFIER.findall(source))
                if token.lower() in self.classes
            }
            if not self.all_classes and _EXTENSIBLE.search(source):
                self.all_classes = True
                name = path.rsplit("/", 1)[1].removesuffix(".cls")
                self.notes.append(
                    f"Apex class {name} may have subclasses or implementations, so every Apex "
                    "class the org owns was retrieved"
                )
                next_classes |= {
                    name
                    for name, namespace in self.classes.values()
                    if namespace in self.own_namespaces
                }
        return (
            {name for name in next_flows if ("Flow", name) not in self.seen},
            {name for name in next_classes if ("ApexClass", name) not in self.seen},
        )

    def _own_flows(self, names: set[str]) -> set[str]:
        """The Flows to retrieve; the others get their FlowDefinitionView rows."""
        by_name = {full_flow_name(row): row for row in flow_definitions(self.sf, names)}
        managed: list[Json] = []
        own: set[str] = set()
        for name in sorted(names):
            row = by_name.get(name)
            if row is None:
                self.notes.append(f"Flow {name} isn't in the org (not in FlowDefinitionView)")
            elif row.get("NamespacePrefix") in self.own_namespaces:
                own.add(name)
            else:
                self.notes.append(
                    f"Flow {name} is in the managed package {row.get('NamespacePrefix')}, so its "
                    "source can't be retrieved"
                )
                managed.append(row)
        self.flow_rows += managed
        self.flow_versions += flow_versions(self.sf, managed)
        return own

    def _own_classes(self, names: set[str]) -> set[str]:
        """The classes to retrieve, by their org names; the others are noted."""
        own: set[str] = set()
        for name in sorted(names):
            found = self.classes.get(name.lower())
            if found is None:
                self.notes.append(f"Apex class {name} isn't in the org")
            elif found[1] in self.own_namespaces:
                own.add(found[0])
            else:
                self.notes.append(
                    f"Apex class {name} is in the managed package {found[1]}, so its source "
                    "can't be retrieved"
                )
        return own
