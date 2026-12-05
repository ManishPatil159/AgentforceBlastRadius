"""Run the stages. Each one reads the previous stage's JSON files from ``<out>/work``.

A failed run never leaves a report that looks complete: old reports are removed
first, and new ones are moved into place only after every stage has succeeded.
"""

from __future__ import annotations

from pathlib import Path

from blast_radius import __version__
from blast_radius.common import (
    Json,
    ScanError,
    canonical_json,
    read_stage_file,
    validate,
    write_stage_file,
)
from blast_radius.config import load_config
from blast_radius.extract import snapshot as snapshots
from blast_radius.graph.build import AgentWalk, Builder, Step
from blast_radius.graph.model import AGENT_RUNTIME_CONTEXT, MODE_ORDER, SYSTEM_MODES, State
from blast_radius.graph.reach import PathBook, coverage_counts, reach_for, search
from blast_radius.parse.agents import parse_agents
from blast_radius.parse.identity import parse_identity
from blast_radius.parse.logic import parse_logic
from blast_radius.report.html import render
from blast_radius.report.view import build_map
from blast_radius.rules import (
    ALL_RULES,
    NEEDS_CONFIG,
    RULE_NAMES,
    RuleInput,
    r1_system_mode,
    r2_destructive,
    r3_overprivileged,
    r4_untrusted,
    r5_sensitive,
    r6_outbound,
    r7_unresolved,
    r8_shared_user,
)
from blast_radius.rules.usage import agent_users

SCHEMA_VERSION = "0.2.0"
PER_AGENT_RULES = (
    r1_system_mode,
    r2_destructive,
    r4_untrusted,
    r5_sensitive,
    r6_outbound,
    r7_unresolved,
)
REPORT_JSON = "blast-radius-report.json"
REPORT_HTML = "blast-radius-report.html"

SCOPE_NOTES = (
    "Object-level access is an upper bound: record-level sharing is not evaluated in v0.1.",
    (
        "Apex is read per class, not per method: every operation in a reachable class counts, "
        "even in methods the agent never calls."
    ),
    "Calls to classes outside the snapshot, such as managed packages, aren't followed.",
    (
        "Reach is analyzed at object level, not field level, so the least-privilege diff never "
        "suggests removing a field permission."
    ),
)
NO_CONFIG_NOTE = (
    "No blast-radius.config.json was given (--config), so rules R4 and R5, which need its "
    "sensitive fields and untrusted inputs, weren't evaluated."
)


def scan(snapshot_path: Path, out: Path, as_of: str, config_path: Path | None = None) -> Json:
    """Scan a snapshot folder and write the reports into ``out``. Returns the report."""
    out.mkdir(parents=True, exist_ok=True)
    for name in (REPORT_JSON, REPORT_HTML):
        (out / name).unlink(missing_ok=True)
    work = out / "work"

    config = load_config(config_path)
    snapshot = snapshots.load(snapshot_path)
    _parse_stage(snapshot, work)
    _graph_and_rules_stage(work, config)
    report = _report(snapshot, work, as_of, config)
    report["map"] = build_map(report)
    validate(report, "report.schema.json")
    written = {REPORT_JSON: canonical_json(report), REPORT_HTML: render(report).encode("utf-8")}
    for name, data in written.items():
        (out / (name + ".tmp")).write_bytes(data)
    for name in written:
        (out / (name + ".tmp")).replace(out / name)
    return report


def _parse_stage(snapshot: snapshots.Snapshot, work: Path) -> None:
    agents = parse_agents(snapshot)
    users = [a["botUserId"] for a in agents["agents"] if a["analyzed"]]
    write_stage_file(work / "facts" / "agents.json", agents)
    write_stage_file(work / "facts" / "logic.json", parse_logic(snapshot))
    write_stage_file(work / "facts" / "identity.json", parse_identity(snapshot, users))


def _graph_and_rules_stage(work: Path, config: Json | None) -> None:
    agents = read_stage_file(work / "facts" / "agents.json")["agents"]
    logic = read_stage_file(work / "facts" / "logic.json")
    principals = read_stage_file(work / "facts" / "identity.json")["principals"]

    builder = Builder(logic, principals)
    walks = [
        (builder.agent(a, principals[a["botUserId"]]), principals[a["botUserId"]])
        for a in agents
        if a["analyzed"]
    ]
    builder.check()
    store = builder.store
    users = agent_users([w for w, _ in walks], principals, store.nodes, store.edges)
    user_of = {agent: u for u in users for agent in u["agents"]}

    book = PathBook()
    reach: list[Json] = []
    findings: list[Json] = []
    summaries: Json = {}
    all_sites: Json = {}
    not_analyzed: Json = {}
    per_agent: Json = {}
    edge_modes: Json = {}
    for walk, principal in walks:
        capped: set[State] = set()
        candidates = search(store, principal, walk, capped)
        mine = reach_for(store, principal, walk, candidates, book, capped)
        data = RuleInput(
            walk,
            principal,
            store.nodes,
            store.edges,
            mine,
            candidates,
            book,
            user_of[walk.agent],
            config,
        )
        found = [f for rule in PER_AGENT_RULES for f in rule.evaluate(data)]
        reach += mine
        findings += found
        all_sites.update(walk.sites)
        not_analyzed.update(walk.not_analyzed)
        per_agent[walk.agent] = coverage_counts(walk.sites)
        edge_modes[walk.agent] = _edge_modes(walk)
        summaries[walk.agent] = _summary(
            store.edges, principal, walk.steps, mine, found, walk.sites, config
        )
        if principal["system"]["modifyAllData"] or principal["system"]["viewAllData"]:
            builder.warn(
                "broad-system-permission",
                f"{walk.agent}: the agent user can view or modify all data, so the listed objects are "
                "only those with object permissions",
            )
    # Per agent user: a grant belongs to the user, whichever agents run as it.
    findings += r3_overprivileged.evaluate(
        [w for w, _ in walks], users, principals, store.nodes, store.edges, book
    )
    findings += r8_shared_user.evaluate([w for w, _ in walks], users, store.nodes, book)
    if config is not None and config.get("failOn"):
        builder.warn(
            "config-fail-on-not-applied",
            "failOn is set in the config, but it isn't applied yet: findings don't change the exit code",
        )

    write_stage_file(
        work / "graph.json",
        {
            "nodes": [store.nodes[k] for k in sorted(store.nodes)],
            "edges": [store.edges[k] for k in sorted(store.edges)],
            "reach": sorted(reach, key=lambda r: (r["agent"], r["target"], r["op"])),
            "paths": [book.paths[k] for k in sorted(book.paths)],
            "summaries": summaries,
            "edgeModes": edge_modes,
            "agentUsers": users,
            "coverage": {
                "overall": coverage_counts(all_sites),
                "perAgent": per_agent,
                "unresolved": [all_sites[k] for k in sorted(all_sites) if all_sites[k] is not None],
                "notAnalyzed": [not_analyzed[k] for k in sorted(not_analyzed)],
            },
            "warnings": [builder.warnings[k] for k in sorted(builder.warnings)],
        },
    )
    write_stage_file(work / "findings.json", {"findings": sorted(findings, key=lambda f: f["id"])})


def rule_status(findings: list[Json], config: Json | None) -> list[Json]:
    """Every rule, with what it found: never silently missing (coverage)."""
    found = []
    for rule in ALL_RULES:
        count = sum(f["rule"] == rule for f in findings)
        if config is None and rule in NEEDS_CONFIG:
            status = "needsConfig"
        else:
            status = "found" if count else "nothingFound"
        found.append({"rule": rule, "name": RULE_NAMES[rule], "status": status, "findings": count})
    return found


def _edge_modes(walk: AgentWalk) -> Json:
    """The modes of each data edge in this agent's walk only (the graph merges agents)."""
    modes: dict[str, set[str]] = {}
    for steps in walk.steps.values():
        for step in steps:
            if step.modes:
                modes.setdefault(step.edge, set()).update(step.modes)
    return {edge: sorted(found, key=MODE_ORDER.index) for edge, found in sorted(modes.items())}


def _summary(
    edges: dict[str, Json],
    principal: Json,
    steps: dict[State, list[Step]],
    reach: list[Json],
    findings: list[Json],
    sites: dict[str, Json | None],
    config: Json | None,
) -> Json:
    def objects(*ops: str) -> int:
        return len({r["target"] for r in reach if r["op"] in ops and r["basis"] != "blocked"})

    unbounded = [
        s for group in steps.values() for s in group if edges[s.edge]["confidence"] == "unbounded"
    ]
    unlisted = any(SYSTEM_MODES.intersection(s.modes) for s in unbounded)
    broad = bool(principal["system"]["modifyAllData"] or principal["system"]["viewAllData"])
    return {
        "delete": objects("D"),
        "write": objects("C", "U"),
        "read": objects("R"),
        "lowerBound": unlisted or (broad and bool(unbounded)),
        "escalations": sum(f["rule"] == "R1" and f["confidence"] != "unbounded" for f in findings),
        "unboundedSteps": len({s.edge for s in unbounded}),
        "untrustedToOutbound": None if config is None else sum(f["rule"] == "R4" for f in findings),
        "coverage": coverage_counts(sites),
    }


def _report(snapshot: snapshots.Snapshot, work: Path, as_of: str, config: Json | None) -> Json:
    agents = read_stage_file(work / "facts" / "agents.json")["agents"]
    graph = read_stage_file(work / "graph.json")
    findings = read_stage_file(work / "findings.json")["findings"]
    if not agents:
        raise ScanError("the snapshot has no agents")

    listed: list[Json] = []
    not_analyzed: list[Json] = []
    inactive: list[Json] = []
    for agent in agents:
        agent_id = f"agent:{agent['name']}"
        if agent["analyzed"]:
            listed.append(
                {
                    "id": agent_id,
                    "analyzed": True,
                    "activeVersion": agent["activeVersion"],
                    "identities": [f"identity:agent-user:{agent['name']}"],
                    "summary": graph["summaries"][agent_id],
                    "edgeModes": graph["edgeModes"][agent_id],
                }
            )
        else:
            reason = agent["notAnalyzedReason"]
            listed.append({"id": agent_id, "analyzed": False, "notAnalyzedReason": reason})
            if reason == "no active version":
                inactive.append({"agent": agent_id, "version": None, "reason": reason})
            else:
                not_analyzed.append({"agent": agent_id, "reason": reason})
        inactive += [
            {"agent": agent_id, "version": v, "reason": "inactive version"}
            for v in agent["inactiveVersions"]
        ]

    rules = rule_status(findings, config)
    warnings = list(graph["warnings"])
    if snapshot.manifest["source"] == "local":
        warnings.append(
            {
                "code": "snapshot-assembled",
                "message": "this snapshot was assembled from files rather than written by the extractor: "
                "check that its records cover every agent user and permission set",
            }
        )
    return {
        "schemaVersion": SCHEMA_VERSION,
        "tool": {"name": "blast-radius", "version": __version__},
        "run": {"asOf": as_of, "redacted": False},
        "snapshot": {
            **{k: snapshot.manifest[k] for k in ("orgId", "apiVersion", "contentHash", "source")},
            "synthetic": snapshot.manifest.get("synthetic", []),
        },
        "scope": {
            "agentTypes": ["service"],
            "notes": [*SCOPE_NOTES, *([] if config is not None else [NO_CONFIG_NOTE])],
            "assumptions": {
                "AGENT_RUNTIME_CONTEXT": {
                    "value": AGENT_RUNTIME_CONTEXT,
                    "verified": False,
                    "source": "SOURCES C5",
                }
            },
            "notAnalyzed": not_analyzed,
            "inactive": sorted(inactive, key=lambda i: (i["agent"], str(i["version"]))),
            "rulesEvaluated": [r["rule"] for r in rules if r["status"] != "needsConfig"],
            "rulesNotEvaluated": [r["rule"] for r in rules if r["status"] == "needsConfig"],
            "rules": rules,
            "config": config is not None,
        },
        "agents": listed,
        "nodes": graph["nodes"],
        "edges": graph["edges"],
        "reach": graph["reach"],
        "paths": graph["paths"],
        "findings": findings,
        "agentUsers": graph["agentUsers"],
        "warnings": sorted(warnings, key=lambda w: (w["code"], w["message"])),
        "coverage": graph["coverage"],
    }
