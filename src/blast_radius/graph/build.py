"""Build each agent's part of the graph by walking everything it can invoke.

The walk is a fixpoint over (node, run context) states, so it is exhaustive: a
node is expanded once for each context it can run in (ARCHITECTURE §5.3).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from blast_radius.common import USER_MODE_FROM_API, Json, ScanError
from blast_radius.graph.model import (
    MAY_SEND,
    UNKNOWN_DESTINATION,
    USER,
    WORST_CASE,
    GraphStore,
    State,
    action_type_label,
    resolve_apex_context,
    resolve_flow_context,
    unbounded_reason,
)

_EDGE_FOR_ELEMENT = {
    "lookup": "reads",
    "create": "creates",
    "update": "updates",
    "delete": "deletes",
}
_EDGE_FOR_OP = {"R": "reads", "C": "creates", "U": "updates", "D": "deletes"}
AGENT_KIND = {"flow": "Flow", "apex": "Apex"}
# Node IDs of targets the tool can't follow: ``target:<target type>:<name>`` (D-044).
TARGET_PREFIX = "target:"


def _target_of(owner: State) -> str | None:
    """The unresolved target a site's step belongs to, if it has one."""
    return owner.node if owner.node.startswith(TARGET_PREFIX) else None


_DATA_HOW = {"SOQL": "Query", "SOSL": "Search", "DML": "DML statement"}
_MANAGED_MODES = {
    "SystemModeWithoutSharing": ("systemWithoutSharing",),
    "SystemModeWithSharing": ("systemWithSharing",),
    "UserMode": ("user",),
}


def _api(value: object) -> float:
    """An API version, or 0.0 when it is missing or not a number."""
    try:
        return float(str(value))
    except ValueError:
        return 0.0


@dataclass(frozen=True, order=True)
class Step:
    """Following one edge from one state."""

    edge: str
    target: State | None
    """The logic state reached, or None when the edge is an operation or a dead end."""
    modes: tuple[str, ...] = ()
    """The modes an operation may run in; empty for a structural or call edge."""


@dataclass
class AgentWalk:
    """What one agent reaches: its states, the steps between them, and its sites."""

    agent: str
    identity: str
    user_id: str
    start: State
    steps: dict[State, list[Step]] = field(default_factory=dict)
    sites: dict[str, Json | None] = field(default_factory=dict)
    """Site key -> None when resolved, else the unresolved entry (ARCHITECTURE §6.2)."""
    not_analyzed: dict[str, Json] = field(default_factory=dict)
    """Site key -> an agent action or Flow action call of a type the tool doesn't analyze."""


def canonical_objects(logic: Json, principals: Json) -> None:
    """Spell every object name one way: Apex and SOQL names are case-insensitive.

    The spelling of the permission records wins, then the Flows', then the first in
    sorted order, so grants match whatever case the code used.
    """
    spelling: dict[str, str] = {}
    flow_names = sorted(
        e["object"] for f in logic["flows"].values() for e in f["elements"] if e.get("object")
    )
    apex_names = sorted(
        s["object"] for c in logic["apexClasses"].values() for s in c["sites"] if s.get("object")
    )
    granted = sorted({name for p in principals.values() for name in p["objects"]})
    for name in (*granted, *flow_names, *apex_names):
        spelling.setdefault(name.lower(), name)
    for flow in logic["flows"].values():
        for element in flow["elements"]:
            if element.get("object"):
                element["object"] = spelling[element["object"].lower()]
    for facts in logic["apexClasses"].values():
        for site in facts["sites"]:
            if site.get("object"):
                site["object"] = spelling[site["object"].lower()]


_FLOW_REASONS = {"inherit": "inherited-from-caller", "unknown": "unrecognised-run-mode"}


def _flow_reason(facts: Json) -> Json:
    """Why a Flow element runs in the mode it does: the Flow's run context."""
    line = facts.get("runInModeLine")
    return {
        "code": _FLOW_REASONS.get(facts["contextRule"], "flow-run-context"),
        "token": f"runInMode={facts['runInMode']}" if line else "runInMode absent (DefaultMode)",
        "line": line or facts["line"],
    }


def _site_reason(site: Json) -> Json:
    """Why an Apex database operation runs in the mode it does (§5.1 table 2)."""
    return {"code": site["modeReason"], "token": site["modeToken"], "line": site["modeLine"]}


def _resolved(site: Json) -> bool:
    return bool(site.get("object") or site.get("target") or site.get("endpoint"))


def _crowded_lines(sites: list[Json]) -> set[int]:
    """Lines with more than one unresolved site."""
    lines = [s["line"] for s in sites if s["kind"] != "parseError" and not _resolved(s)]
    return {line for line in lines if lines.count(line) > 1}


class Builder:
    """Builds the graph from parsed facts and walks each agent's reachable states."""

    def __init__(self, logic: Json, principals: Json | None = None) -> None:
        canonical_objects(logic, principals or {})
        self.flows: Json = logic["flows"]
        self.apex: Json = logic["apexClasses"]
        self.unretrieved: Json | None = logic["unretrievedFlows"]
        self.store = GraphStore()
        self.warnings: dict[tuple[str, str], Json] = {}
        self.unclassified: set[str] = set()

    def warn(self, code: str, message: str) -> None:
        """Record a scan warning; it appears in the report."""
        self.warnings[(code, message)] = {"code": code, "message": message}

    def agent(self, facts: Json, principal: Json) -> AgentWalk:
        """Walk everything one agent reaches, in every run context it reaches it in."""
        store = self.store
        name = facts["name"]
        agent_id = f"agent:{name}"
        identity_id = f"identity:agent-user:{name}"
        store.node(
            agent_id,
            "agent",
            facts["label"],
            facts["source"],
            {
                "agentType": "service",
                "style": "planner",
                "activeVersion": facts["activeVersion"],
                "analyzed": True,
                "notAnalyzedReason": None,
            },
        )
        store.node(
            identity_id,
            "identity",
            f"Agent user of {facts['label']}",
            None,
            {
                "identityKind": "fixedUser",
                "username": principal["username"],
                "userId": facts["botUserId"],
                "permissionSets": principal["permissionSets"],
                "objectAccess": principal["objects"],
                "fieldAccess": principal.get("fields", {}),
                "systemPermissions": principal["system"],
            },
        )
        walk = AgentWalk(agent_id, identity_id, facts["botUserId"], State(agent_id))
        self._step(walk, walk.start, Step(store.edge("runsAs", agent_id, identity_id), None))

        topic_states: dict[str, State] = {}
        for topic in facts["topics"]:
            topic_id = f"topic:{name}.{topic['name']}"
            evidence = {"file": topic["file"], "line": topic["line"]}
            store.node(topic_id, "topic", topic["label"], evidence)
            topic_states[topic["name"]] = State(topic_id)
            edge = store.edge("hasTopic", agent_id, topic_id, evidence=evidence)
            self._step(walk, walk.start, Step(edge, topic_states[topic["name"]]))

        pending: list[State] = []
        for action in facts["actions"]:
            owner = topic_states[action["topic"]] if action["topic"] else walk.start
            qualified = ".".join(p for p in (name, action["topic"], action["name"]) if p)
            action_id = f"action:{qualified}"
            evidence = {"file": action["file"], "line": action["line"]}
            store.node(
                action_id,
                "action",
                action["label"],
                evidence,
                {
                    "targetType": action["targetType"],
                    "target": action["target"],
                    "schemaObjects": action.get("schemaObjects", []),
                },
            )
            action_state = State(action_id)
            edge = store.edge("hasAction", owner.node, action_id, evidence=evidence)
            self._step(walk, owner, Step(edge, action_state))
            self._invoke(walk, action_state, action, evidence, pending)

        for item in facts["unsupported"]:
            owner = topic_states[item["topic"]] if item["topic"] else walk.start
            cause = f"Planner bundle line {item['line']}: {item['reason']} isn't analyzed yet"
            self._unbounded(
                walk,
                owner,
                "invokes",
                item,
                unbounded_reason(cause, "", WORST_CASE),
                f"{owner.node}#{item['line']}",
            )

        expanded: set[State] = set()
        while pending:
            state = pending.pop()
            if state in expanded:
                continue
            expanded.add(state)
            if state.node.startswith("flow:"):
                self._expand_flow(walk, state, pending)
            else:
                self._expand_apex(walk, state, pending)
        for steps in walk.steps.values():
            steps.sort()
        return walk

    def _step(self, walk: AgentWalk, state: State, step: Step) -> None:
        steps = walk.steps.setdefault(state, [])
        if step not in steps:
            steps.append(step)

    def _unbounded(
        self,
        walk: AgentWalk,
        owner: State,
        edge_type: str,
        evidence: Json,
        reason: str,
        site: str,
        modes: tuple[str, ...] = WORST_CASE,
        mode_reason: Json | None = None,
    ) -> str:
        """Add a step into an unbounded node; return its edge's ID."""
        file, line = evidence["file"], evidence["line"]
        node_id = f"unbounded:{owner.node}@{file.removeprefix('metadata/')}:{line}"
        if "column" in evidence:
            node_id += f":{evidence['column']}"
        where = {"file": file, "line": line}
        self.store.node(
            node_id, "unbounded", "Unbounded", where, {"reason": reason, "owner": owner.node}
        )
        edge = self.store.edge(
            edge_type,
            owner.node,
            node_id,
            evidence=where,
            confidence="unbounded",
            reason=reason,
            mode_reason=mode_reason,
        )
        self.store.add_modes(edge, set(modes))
        self._step(walk, owner, Step(edge, None, modes))
        walk.sites[site] = {
            "site": site,
            "file": file,
            "line": line,
            "reason": reason,
            "target": _target_of(owner),
        }
        return edge

    def _target(
        self,
        walk: AgentWalk,
        owner: State,
        edge_type: str,
        evidence: Json,
        site: str,
        target_type: str,
        name: str,
        attrs: Json,
    ) -> State:
        """A target the tool can't follow, as one node per target (D-044).

        The action or Flow element that invokes it points at it, and it owns the
        worst-case step, so every action that uses one target shares one node.
        """
        node_id = f"{TARGET_PREFIX}{target_type}:{name}"
        self.store.node(
            node_id, "unresolvedTarget", name, None, {"targetType": target_type, **attrs}
        )
        state = State(node_id, owner.context, owner.assumed, owner.entry)
        edge = self.store.edge(
            edge_type,
            owner.node,
            node_id,
            # A Flow's element name, so two calls on one line stay two edges.
            discriminator=site.split("#", 1)[1] if "#" in site else None,
            evidence={"file": evidence["file"], "line": evidence["line"]},
        )
        self._step(walk, owner, Step(edge, state))
        return state

    def _flow_state(
        self, walk: AgentWalk, name: str, caller: State | None, pending: list[State]
    ) -> State:
        facts = self.flows[name]
        self.store.node(
            f"flow:{name}",
            "flow",
            facts["label"],
            {"file": facts["file"], "line": facts["line"]},
            {
                "runInMode": facts["runInMode"],
                "processType": facts["processType"],
                "contextRule": facts["contextRule"],
                "effectiveContexts": [],
            },
        )
        context, assumed = resolve_flow_context(facts["contextRule"], caller)
        attrs = self.store.nodes[f"flow:{name}"]["attrs"]
        attrs["effectiveContexts"] = sorted({*attrs["effectiveContexts"], context})
        for warning in facts["warnings"]:
            self.warn(warning["code"], warning["message"])
        state = State(f"flow:{name}", context, assumed)
        pending.append(state)
        return state

    def _apex_state(self, name: str, caller: State | None, pending: list[State]) -> State:
        """``caller`` is None when an agent action invokes the class (an entry point)."""
        facts = self.apex[name]
        node_id = f"apex:{name}"
        self.store.node(
            node_id,
            "apexClass",
            name,
            {"file": facts["file"], "line": facts["line"]},
            {
                "sharing": facts["sharing"],
                "apiVersion": facts["apiVersion"],
                "extends": facts["extends"],
                "sharingFrom": facts["sharingFrom"],
                "chainMaxApiVersion": facts["chainMaxApiVersion"],
                "contextRule": facts["contextRule"],
                "effectiveContexts": [],
                "parsed": True,
            },
        )
        context, assumed = resolve_apex_context(facts["contextRule"], caller)
        attrs = self.store.nodes[node_id]["attrs"]
        attrs["effectiveContexts"] = sorted({*attrs["effectiveContexts"], context})
        for warning in facts["warnings"]:
            self.warn(warning["code"], warning["message"])
        if caller is not None and caller.node.startswith("apex:"):
            entry = caller.entry
        else:
            entry = "new" if float(facts["apiVersion"]) >= 67.0 else "old"
        state = State(node_id, context, assumed, entry)
        pending.append(state)
        return state

    def _flow_without_source(
        self, walk: AgentWalk, owner: State, edge_type: str, name: str, evidence: Json, site: str
    ) -> None:
        """ARCHITECTURE §6.1: missing, managed, or an extraction error."""
        if self.unretrieved is None:
            self.unclassified.add(name)
            return
        row = self.unretrieved.get(name)
        if row is None:
            self.warn(
                "flow-target-missing",
                f"flow {name} isn't listed in FlowDefinitionView: the step would also fail at runtime",
            )
            cause = (
                f"Flow {name}, called on line {evidence['line']}, doesn't exist in the org "
                "(it isn't listed in FlowDefinitionView)"
            )
            target = self._target(
                walk, owner, edge_type, evidence, site, "flow", name, {"kind": "missingFlow"}
            )
            self._unbounded(
                walk, target, edge_type, evidence, unbounded_reason(cause, "", WORST_CASE), site
            )
        elif row["manageableState"] and row["manageableState"] != "unmanaged":
            modes = self._managed_modes(row, owner)
            cause = f"Flow {name} is in a managed package, so its source can't be read"
            run_in = row["runInMode"]
            attrs = {
                "kind": "managedFlow",
                "namespace": row.get("namespace"),
                "package": row.get("package"),
                "manageableState": row["manageableState"],
                "runInMode": run_in,
                "apiVersion": row.get("apiVersion"),
                # R1 reports a managed Flow only when its recorded run mode is system (D-044).
                "knownSystem": run_in in ("SystemModeWithSharing", "SystemModeWithoutSharing"),
            }
            target = self._target(walk, owner, edge_type, evidence, site, "flow", name, attrs)
            self._unbounded(
                walk, target, edge_type, evidence, unbounded_reason(cause, "", modes), site, modes
            )
            # Its source can't be read, so it may also send data out, like an action that
            # isn't analyzed (D-045).
            self._possible_send(walk, target, evidence, site, "Managed Flow")
        else:
            self.unclassified.add(name)

    @staticmethod
    def _managed_modes(row: Json, caller: State) -> tuple[str, ...]:
        """A managed Flow's modes from ``FlowVersionView.RunInMode`` (ARCHITECTURE §5.1).

        UserMode below API 68.0, or with no version, inherits like DefaultMode.
        """
        run_in = str(row["runInMode"])
        if run_in == "UserMode" and _api(row.get("apiVersion")) < USER_MODE_FROM_API:
            run_in = "DefaultMode"
        if run_in == "DefaultMode":
            context, _ = resolve_flow_context(
                "inherit", None if caller.node.startswith("action:") else caller
            )
            return (context,)
        return _MANAGED_MODES.get(run_in, WORST_CASE)

    def _invoke(
        self, walk: AgentWalk, state: State, action: Json, evidence: Json, pending: list[State]
    ) -> None:
        kind, target = action["targetType"], action["target"]
        site = state.node
        if kind == "flow" and target in self.flows:
            callee = self._flow_state(walk, target, None, pending)
        elif kind == "apex" and target in self.apex:
            callee = self._apex_state(target, None, pending)
        elif kind == "flow" and target:
            self._flow_without_source(walk, state, "invokes", target, evidence, site)
            return
        elif kind in ("flow", "apex"):
            owner = state
            if not target:
                what = "Flow" if kind == "flow" else "class"
                cause = f"This {AGENT_KIND[kind]} action names no {what}"
            else:
                cause = f"The source of Apex class {target} isn't in the snapshot"
                owner = self._target(
                    walk, state, "invokes", evidence, site, "apex", target, {"kind": "missingClass"}
                )
            reason = unbounded_reason(cause, "", WORST_CASE)
            self._unbounded(walk, owner, "invokes", evidence, reason, site)
            if owner is not state:
                self._possible_send(walk, owner, evidence, site, "Apex class without source")
            return
        else:
            label = action_type_label(kind)
            named = f", {target} ({label})," if target else f" ({label})"
            cause = f"This action's target{named} isn't analyzed yet"
            if not kind:
                cause = "This action has no target type, so its target isn't analyzed"
            item = {"kind": "agentAction", "actionType": kind, "label": label, "target": target}
            owner = state
            if target:
                attrs = {"kind": "notAnalyzed", "label": label}
                owner = self._target(
                    walk, state, "invokes", evidence, site, kind or "none", target, attrs
                )
            self._not_analyzed(walk, owner, "invokes", evidence, site, cause, item, state.node)
            return
        edge = self.store.edge("invokes", state.node, callee.node, evidence=evidence)
        self._step(walk, state, Step(edge, callee))
        walk.sites[site] = None

    def _not_analyzed(
        self,
        walk: AgentWalk,
        owner: State,
        edge_type: str,
        evidence: Json,
        site: str,
        cause: str,
        item: Json,
        site_owner: str,
    ) -> None:
        """A step of a type the tool doesn't analyze: the worst case (ARCHITECTURE §6.1).

        It may read or change any object, and it may send data out of the org to an
        unknown destination: one shared node, so the map shows one box for all of them.
        It is one site in coverage, listed by type in ``coverage.notAnalyzed``.
        """
        reason = unbounded_reason(cause, "", WORST_CASE)
        reach = self._unbounded(walk, owner, edge_type, evidence, reason, site)
        # R7 reports it; R1 skips it (D-038).
        self.store.edges[reach]["attrs"]["notAnalyzed"] = item["label"]
        where = {"file": evidence["file"], "line": evidence["line"]}
        self.store.node(UNKNOWN_DESTINATION, "unbounded", "Unknown destination")
        edge = self.store.edge(
            "sendsTo",
            owner.node,
            UNKNOWN_DESTINATION,
            # A Flow's element name, so two calls on one line stay two edges.
            discriminator=site.split("#", 1)[1] if "#" in site else None,
            evidence=where,
            confidence="unbounded",
            reason=f"{cause}. {MAY_SEND}",
        )
        self.store.edges[edge]["attrs"]["notAnalyzed"] = item["label"]
        self.store.add_modes(edge, set(WORST_CASE))
        self._step(walk, owner, Step(edge, None, WORST_CASE))
        walk.sites[site] = {
            **where,
            "site": site,
            "reason": f"{reason} {MAY_SEND}",
            "target": _target_of(owner),
        }
        walk.not_analyzed[site] = {**where, "site": site, "owner": site_owner, **item}

    def _possible_send(
        self, walk: AgentWalk, owner: State, evidence: Json, site: str, label: str
    ) -> None:
        """A target whose source can't be read may also send data out of the org (D-045).

        The same shared Unknown destination as for a step of a type that isn't analyzed;
        R7 says so and R6 doesn't fire, since nothing is known to be sent (D-038).
        """
        where = {"file": evidence["file"], "line": evidence["line"]}
        self.store.node(UNKNOWN_DESTINATION, "unbounded", "Unknown destination")
        edge = self.store.edge(
            "sendsTo",
            owner.node,
            UNKNOWN_DESTINATION,
            discriminator=site.split("#", 1)[1] if "#" in site else None,
            evidence=where,
            confidence="unbounded",
            reason=f"Its source can't be read. {MAY_SEND}",
        )
        self.store.edges[edge]["attrs"]["notAnalyzed"] = label
        self.store.add_modes(edge, set(WORST_CASE))
        self._step(walk, owner, Step(edge, None, WORST_CASE))
        found = walk.sites.get(site)
        if found and MAY_SEND not in found["reason"]:
            found["reason"] = f"{found['reason']} {MAY_SEND}"

    def _expand_flow(self, walk: AgentWalk, state: State, pending: list[State]) -> None:
        name = state.node.removeprefix("flow:")
        facts = self.flows[name]
        for element in facts["elements"]:
            evidence = {"file": facts["file"], "line": element["line"]}
            site = f"{state.node}#{element['name']}"
            kind = element["kind"]
            if kind in _EDGE_FOR_ELEMENT:
                object_id = self.store.node(
                    f"object:{element['object']}", "object", element["object"]
                )
                edge_type = _EDGE_FOR_ELEMENT[kind]
                edge = self.store.edge(
                    edge_type,
                    state.node,
                    object_id,
                    discriminator=element["name"],
                    evidence=evidence,
                    mode_reason=_flow_reason(facts),
                )
                self.store.add_modes(edge, {state.context})
                self._step(walk, state, Step(edge, None, (state.context,)))
                walk.sites[site] = None
                continue
            target = element["target"]
            callee: State | None = None
            if kind == "apex" and target in self.apex:
                callee = self._apex_state(target, state, pending)
            elif kind == "subflow" and target in self.flows:
                callee = self._flow_state(walk, target, state, pending)
            elif kind == "subflow":
                self._flow_without_source(walk, state, "calls", target, evidence, site)
                continue
            elif kind == "notAnalyzed":
                self._flow_action(walk, state, element, evidence, site)
                continue
            else:
                if element["reason"]:
                    cause = (
                        f"Flow element {element['name']} on line {element['line']}: "
                        f"{element['reason']}"
                    )
                    owner = state
                else:
                    cause = f"The source of Apex class {target} isn't in the snapshot"
                    owner = self._target(
                        walk,
                        state,
                        "calls",
                        evidence,
                        site,
                        "apex",
                        target,
                        {"kind": "missingClass"},
                    )
                reason = unbounded_reason(cause, "", WORST_CASE)
                self._unbounded(walk, owner, "calls", evidence, reason, site)
                if owner is not state:
                    self._possible_send(walk, owner, evidence, site, "Apex class without source")
                continue
            edge = self.store.edge(
                "calls", state.node, callee.node, discriminator=element["name"], evidence=evidence
            )
            self._step(walk, state, Step(edge, callee))
            walk.sites[site] = None

    def _flow_action(
        self, walk: AgentWalk, state: State, element: Json, evidence: Json, site: str
    ) -> None:
        """A Flow action call of a type that isn't analyzed, such as Send email."""
        action_type = element["actionType"]
        label = action_type_label(action_type, flow=True)
        if action_type:
            cause = (
                f"Flow element {element['name']} on line {element['line']} ({label}) "
                "isn't analyzed yet"
            )
        else:
            cause = (
                f"Flow element {element['name']} on line {element['line']} has no action type, "
                "so it isn't analyzed"
            )
        item = {
            "kind": "flowAction",
            "actionType": action_type,
            "label": label,
            "target": element["target"],
        }
        owner = state
        if element["target"]:
            attrs = {"kind": "notAnalyzed", "label": label, "flowAction": True}
            owner = self._target(
                walk,
                state,
                "calls",
                evidence,
                site,
                action_type or "none",
                element["target"],
                attrs,
            )
        self._not_analyzed(walk, owner, "calls", evidence, site, cause, item, state.node)

    def _site_modes(self, reason: str, state: State) -> tuple[str, ...]:
        """The modes of a database operation, for reach, from its ``modeReason`` (§5.1 table 2).

        An explicit user-mode signal is user mode. The API 67.0 default is user mode only
        when the Apex entry class is also at 67.0 or later (mixed-version chains, C25).
        Everything else runs in the node's context: system mode with its sharing.
        """
        if reason == "explicit-user-keyword" or (
            reason == "api-default-user" and state.entry == "new"
        ):
            return (USER,)
        return (state.context,)

    def _expand_apex(self, walk: AgentWalk, state: State, pending: list[State]) -> None:
        facts = self.apex[state.node.removeprefix("apex:")]
        short = facts["file"].rsplit("/", 1)[-1]
        crowded = _crowded_lines(facts["sites"])
        for site in facts["sites"]:
            line = site["line"]
            evidence = {"file": facts["file"], "line": line}
            kind = site["kind"]
            detail = site.get("op") or site.get("target") or site.get("endpoint") or ""
            key = f"{state.node}#L{line}:{kind}:{detail}:{site.get('object') or ''}"
            if line in crowded and not _resolved(site):
                # Two unresolved sites on one line stay two sites.
                key += f":C{site.get('column', 0)}"
                evidence = {**evidence, "column": site.get("column", 0)}
            if kind == "data":
                self._apex_data(walk, state, site, evidence, key, short)
            elif kind == "send":
                self._apex_send(walk, state, site, evidence, key, short)
            elif kind == "call" and site.get("target") in self.apex:
                callee = self._apex_state(site["target"], state, pending)
                edge = self.store.edge(
                    "calls",
                    state.node,
                    callee.node,
                    discriminator=f"L{line}",
                    evidence=evidence,
                    confidence="inferred" if site.get("inferred") else "declared",
                )
                self._step(walk, state, Step(edge, callee))
                walk.sites[key] = None
            elif kind == "call":
                cause = f"Type.forName on line {line} of {short}: {site.get('cause', '')}"
                reason = unbounded_reason(cause, "", WORST_CASE)
                self._unbounded(walk, state, "calls", evidence, reason, key)
            else:
                modes = (USER, state.context)
                cause = f"Line {line} of {short} couldn't be parsed"
                reason = unbounded_reason(cause, "", modes)
                self._unbounded(walk, state, "calls", evidence, reason, key, modes)

    def _apex_data(
        self, walk: AgentWalk, state: State, site: Json, evidence: Json, key: str, short: str
    ) -> None:
        line = site["line"]
        modes = self._site_modes(site["modeReason"], state)
        edge_type = _EDGE_FOR_OP[site["op"]]
        if site["object"] is None:
            how = _DATA_HOW.get(site["how"], f"Dynamic query ({site['how']})")
            if site["how"].startswith("Database.") and site["op"] != "R":
                how = f"{site['how']} call"
            cause = (
                f"{how} on line {line} of {short}: the object can't be determined, because "
                f"{site['cause']}"
            )
            reason = unbounded_reason(cause, site["op"], modes)
            self._unbounded(
                walk, state, edge_type, evidence, reason, key, modes, _site_reason(site)
            )
            return
        object_id = self.store.node(f"object:{site['object']}", "object", site["object"])
        edge = self.store.edge(
            edge_type,
            state.node,
            object_id,
            discriminator=f"L{line}",
            evidence=evidence,
            confidence="inferred" if site.get("inferred") else "declared",
            mode_reason=_site_reason(site),
        )
        self.store.add_modes(edge, set(modes))
        self._step(walk, state, Step(edge, None, modes))
        walk.sites[key] = None

    def _apex_send(
        self, walk: AgentWalk, state: State, site: Json, evidence: Json, key: str, short: str
    ) -> None:
        line = site["line"]
        modes = (state.context,)
        if site["endpoint"] is None:
            cause = (
                f"Callout on line {line} of {short}: the endpoint is chosen at runtime, because "
                f"{site['cause']}"
            )
            reason = unbounded_reason(cause, "send", modes)
            self._unbounded(walk, state, "sendsTo", evidence, reason, key, modes)
            return
        endpoint = f"endpoint:{site['endpoint']}"
        self.store.node(endpoint, "endpoint", site["endpoint"].split(":", 1)[1])
        edge = self.store.edge(
            "sendsTo",
            state.node,
            endpoint,
            discriminator=f"L{line}",
            evidence=evidence,
            mode_reason=self._class_reason(state),
        )
        self.store.add_modes(edge, set(modes))
        self._step(walk, state, Step(edge, None, modes))
        walk.sites[key] = None

    def _class_reason(self, state: State) -> Json:
        """A callout runs in its class's context: the sharing declaration that decides it."""
        facts = self.apex[state.node.removeprefix("apex:")]
        declaring = facts["sharingFrom"]
        token = None
        if declaring is not None:
            token = f"{self.apex[declaring]['sharing']} sharing"
            if declaring != state.node.removeprefix("apex:"):
                token += f" (from {declaring})"
        return {"code": "class-context", "token": token, "line": facts["line"]}

    def check(self) -> None:
        """Fail if a Flow target without source couldn't be classified (ARCHITECTURE §6.1)."""
        if self.unclassified:
            raise ScanError(
                "these Flows have no source in the snapshot and can't be classified, so the "
                "extraction is incomplete: " + ", ".join(sorted(self.unclassified))
            )
