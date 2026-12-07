"""Flows, read at object level, and Apex classes, read per class (ARCHITECTURE §5.1).

Anything a Flow holds that isn't understood becomes an ``unsupported`` element, so
the graph treats it as unbounded. Apex sites come from ``parse/apex``; this module
adds each class's run-context rule and each data site's ``modeReason``, which replaces
the parser's raw access signal: ``logic.json`` holds no ``mode`` and no ``modeRule``.
"""

from __future__ import annotations

from collections.abc import Callable

from blast_radius.common import USER_MODE_FROM_API, Json, ScanError
from blast_radius.extract.snapshot import Snapshot
from blast_radius.parse import xml
from blast_radius.parse.agents import NAME
from blast_radius.parse.apex import parse_class

# Flow elements that can't read, change or send data by themselves. This is an
# allow list: every other element is treated as unsupported.
_NO_DATA = {
    "apiVersion",
    "areMetricsLoggedToDataCloud",
    "assignments",
    "choices",
    "constants",
    "decisions",
    "description",
    "environments",
    "formulas",
    "interviewLabel",
    "isTemplate",
    "label",
    "loops",
    "processMetadataValues",
    "processType",
    "runInMode",
    "sourceTemplate",
    "stages",
    "status",
    "textTemplates",
    "timeZoneSidKey",
    "triggerOrder",
    "variables",
}
# A start element with any of these isn't a plain autolaunched start.
_TRIGGERED_START = {
    "object",
    "schedule",
    "scheduledPaths",
    "triggerType",
    "recordTriggerType",
    "capabilityTypes",
}
_RECORD_ELEMENTS = {
    "recordLookups": "lookup",
    "recordCreates": "create",
    "recordUpdates": "update",
    "recordDeletes": "delete",
}
_FIXED_MODES = {
    "SystemModeWithSharing": "systemWithSharing",
    "SystemModeWithoutSharing": "systemWithoutSharing",
}


def parse_logic(snapshot: Snapshot) -> Json:
    """Facts for every Flow and Apex class, and the Flows that have no source."""
    flows: Json = {}
    for path in snapshot.find("flows", ".flow-meta.xml"):
        name = path.rsplit("/", 1)[1].removesuffix(".flow-meta.xml")
        flows[name] = _flow(snapshot, path, name)
    return {
        "flows": flows,
        "apexClasses": _apex(snapshot),
        "unretrievedFlows": _flow_records(snapshot, set(flows)),
    }


def _flow_records(snapshot: Snapshot, retrieved: set[str]) -> Json | None:
    """``FlowDefinitionView`` rows of the Flows that have no source, by full name.

    They classify a Flow target without source (ARCHITECTURE §6.1). None when the
    snapshot has no such records, which is only a problem if a target has no source.
    """
    if "records/FlowDefinitionView.json" not in snapshot.files:
        return None
    versions: dict[str, Json] = {}
    if "records/FlowVersionView.json" in snapshot.files:
        versions = {str(v.get("DurableId")): v for v in snapshot.records("FlowVersionView")}
    found: Json = {}
    for row in snapshot.records("FlowDefinitionView"):
        namespace = row.get("NamespacePrefix")
        full_name = f"{namespace}__{row['ApiName']}" if namespace else str(row["ApiName"])
        if full_name in retrieved:
            continue
        active = versions.get(str(row.get("ActiveVersionId")), {})
        found[full_name] = {
            "namespace": namespace,
            "package": row.get("InstalledPackageName"),
            "manageableState": row.get("ManageableState"),
            "runInMode": active.get("RunInMode"),
            "apiVersion": active.get("ApiVersion"),
        }
    return found


_Warn = Callable[[str, str], None]


def _flow(snapshot: Snapshot, path: str, name: str) -> Json:
    """One Flow's facts: its context rule and the data, Apex and subflow elements."""
    root = xml.parse(snapshot.text(path), path, "Flow")
    warnings: list[Json] = []

    def warn(code: str, message: str) -> None:
        warnings.append({"code": code, "message": f"flow {name}: {message}"})

    run_mode = xml.child_text(root, "runInMode") or "DefaultMode"
    run_mode_element = next(xml.children(root, "runInMode"), None)
    api_text = xml.child_text(root, "apiVersion")
    rule = _flow_rule(run_mode, api_text, path, warn)
    if xml.child_text(root, "status") != "Active":
        warn("flow-not-active", "the retrieved version isn't active, and it is the one analyzed")

    object_variables = {
        xml.child_text(v, "name"): xml.child_text(v, "objectType")
        for v in xml.children(root, "variables")
        if xml.child_text(v, "dataType") == "SObject"
    }
    elements: list[Json] = []
    seen: set[str] = set()
    for element in xml.children(root):
        item = _flow_element(element, object_variables)
        if item is None:
            continue
        if item["name"] in seen:
            raise ScanError(f"{path}: two elements named {item['name'][:80]!r}")
        seen.add(item["name"])
        elements.append(item)

    return {
        "file": path,
        "line": 1,
        "label": xml.child_text(root, "label") or name,
        "processType": xml.child_text(root, "processType"),
        "apiVersion": api_text,
        "runInMode": run_mode,
        "runInModeLine": xml.line(run_mode_element) if run_mode_element is not None else None,
        "contextRule": rule,
        "elements": sorted(elements, key=lambda e: str(e["name"])),
        "warnings": warnings,
    }


def _flow_rule(run_mode: str, api_text: str | None, path: str, warn: _Warn) -> str:
    """The Flow's context rule from ``runInMode`` (ARCHITECTURE §5.1)."""
    if run_mode == "DefaultMode":
        return "inherit"
    if run_mode in _FIXED_MODES:
        return _FIXED_MODES[run_mode]
    if run_mode == "UserMode":
        if api_text is not None and _version(api_text, path) >= USER_MODE_FROM_API:
            return "user"
        warn("flow-user-mode-below-68", "UserMode below API 68.0 is treated as DefaultMode")
        return "inherit"
    warn("flow-unknown-run-mode", f"unrecognised runInMode {run_mode[:60]!r}")
    return "unknown"


def _flow_element(
    element: xml.Element, object_variables: dict[str | None, str | None]
) -> Json | None:
    """One element's facts, or None for an element that touches no data."""
    tag = xml.local_name(element)
    if tag in _NO_DATA:
        return None
    if tag == "start" and not {xml.local_name(c) for c in xml.children(element)} & _TRIGGERED_START:
        return None
    item: Json = {
        "name": xml.child_text(element, "name") or f"{tag}@{xml.line(element)}",
        "line": xml.line(element),
        "kind": "unsupported",
        "object": None,
        "target": None,
        "reason": f"{tag} elements aren't analyzed yet",
    }
    if tag in _RECORD_ELEMENTS:
        object_name = xml.child_text(element, "object")
        if object_name is None:
            object_name = object_variables.get(xml.child_text(element, "inputReference"))
        if object_name is not None and NAME.fullmatch(object_name):
            item.update(kind=_RECORD_ELEMENTS[tag], object=object_name, reason=None)
        else:
            item["reason"] = f"the object of this {tag} element can't be determined"
    elif tag == "actionCalls":
        _action_call(element, item)
    elif tag == "subflows":
        target = xml.child_text(element, "flowName")
        if target is not None and NAME.fullmatch(target):
            item.update(kind="subflow", target=target, reason=None)
    return item


def _action_call(element: xml.Element, item: Json) -> None:
    """An Apex action call, or one of a type that isn't analyzed (D-038)."""
    action_type = xml.child_text(element, "actionType")
    target = xml.child_text(element, "actionName")
    if action_type == "apex" and target is not None and NAME.fullmatch(target):
        item.update(kind="apex", target=target, reason=None)
    elif action_type == "apex":
        item["reason"] = "its Apex class name is missing or isn't a valid name"
    else:
        # Its type decides how it is labelled; the graph treats it as the worst case,
        # including sending data out of the org.
        item.update(
            kind="notAnalyzed",
            target=(target or "")[:80] or None,
            actionType=(action_type or "")[:60] or None,
            reason=None,
        )


def _version(text: str, path: str) -> float:
    try:
        return float(text)
    except ValueError as error:
        raise ScanError(f"{path}: apiVersion isn't a number") from error


# Undeclared Apex classes run with sharing from this API version (SOURCES C6), and
# database operations with no stated mode run in user mode from it (SOURCES C22).
UNDECLARED_SHARING_DEFAULT_WITH_FROM_API = 67.0
USER_MODE_DEFAULT_FROM_API = 67.0
# Platform classes an Apex class may extend; they declare no sharing (§5.1 rule 2 applies).
_PLATFORM_PARENTS = frozenset({"exception"})
_DECLARED = {
    "with": "systemWithSharing",
    "without": "systemWithoutSharing",
    "inherited": "apexInherited",
}


def _apex(snapshot: Snapshot) -> Json:
    paths = {
        path.rsplit("/", 1)[1].removesuffix(".cls"): path
        for path in snapshot.find("classes", ".cls")
    }
    known = {name.lower(): name for name in paths}
    classes: Json = {}
    for name, path in sorted(paths.items()):
        meta_path = path + "-meta.xml"
        meta = xml.parse(snapshot.text(meta_path), meta_path, "ApexClass")
        api = xml.child_text(meta, "apiVersion")
        if api is None:
            raise ScanError(f"{meta_path}: no apiVersion")
        facts = parse_class(name, snapshot.text(path), known)
        classes[name] = {"file": path, "apiVersion": api, "parsed": True, **facts}
    _dispatch(classes, known)
    for name in sorted(classes):
        _resolve_class(name, classes, known)
    return classes


def _dispatch(classes: Json, known: dict[str, str]) -> None:
    """A call to a class or interface may run any subclass or implementation in the snapshot.

    Only virtual and abstract classes and interfaces have them, so each call site to
    such a type gets an inferred call site to every descendant.
    """
    children: dict[str, set[str]] = {}
    for name, facts in classes.items():
        for parent in [facts["extends"], *facts.get("implements", [])]:
            found = known.get(str(parent).split(".")[0].lower()) if parent else None
            if found and found != name:
                children.setdefault(found, set()).add(name)

    def descendants(name: str) -> list[str]:
        seen: set[str] = set()
        queue = [name]
        while queue:
            for child in children.get(queue.pop(), set()):
                if child not in seen and child != name:
                    seen.add(child)
                    queue.append(child)
        return sorted(seen)

    for name, facts in classes.items():
        # The calling class's own code is already walked, so it isn't a dispatch target.
        extra = [
            {**site, "target": child, "inferred": True, "dispatchFrom": site["target"]}
            for site in facts["sites"]
            if site["kind"] == "call" and site.get("target")
            for child in descendants(site["target"])
            if child != name
        ]
        facts["sites"] = sorted(
            [*facts["sites"], *extra],
            key=lambda s: (s["line"], s["kind"], str(s.get("target") or s.get("object") or "")),
        )


def _resolve_class(name: str, classes: Json, known: dict[str, str]) -> None:
    """The class's context rule (table 1) and each site's mode rule (table 2)."""
    facts = classes[name]
    warnings: list[Json] = []

    def warn(code: str, message: str) -> None:
        warnings.append({"code": code, "message": f"apex {name}: {message}"})

    chain, missing = _inheritance_chain(name, classes, known, warn)
    versions = [_version(classes[c]["apiVersion"], classes[c]["file"]) for c in chain]
    declaring = next((c for c in chain if classes[c]["sharing"] != "none"), None)
    if declaring is not None:
        rule = _DECLARED[classes[declaring]["sharing"]]
    elif missing is not None:
        rule = "systemWithoutSharing"
        warn(
            "apex-parent-missing",
            f"its parent class {missing[:80]} isn't in the snapshot, so its sharing can't be "
            "followed; the class is treated as without sharing",
        )
    elif max(versions) >= UNDECLARED_SHARING_DEFAULT_WITH_FROM_API:
        rule = "systemWithSharing"
    else:
        rule = "apexUndeclaredLegacy"
    if "without" in facts["innerSharing"] and rule != "systemWithoutSharing":
        rule = "systemWithoutSharing"
        warn(
            "apex-inner-without-sharing",
            "an inner class declares without sharing; sites are read per class, so the whole "
            "class is treated as without sharing",
        )
    for site in facts["sites"]:
        if site["kind"] == "data":
            site["modeReason"] = _site_mode_reason(site, versions[0], warn)
            del site["mode"]
    facts.update(
        contextRule=rule,
        sharingFrom=declaring,
        chainMaxApiVersion=f"{max(versions):.1f}",
        warnings=warnings,
    )


def _site_mode_reason(site: Json, own_api: float, warn: _Warn) -> str:
    """Table 2: why the site runs in the mode it does, as one fixed code (``modeReason``).

    The graph decides the site's modes from this code alone.
    """
    mode = site["mode"]
    if mode == "securityEnforced" and own_api >= USER_MODE_DEFAULT_FROM_API:
        warn(
            "apex-security-enforced-67",
            f"WITH SECURITY_ENFORCED on line {site['line']} isn't allowed from API 67.0, so "
            "this source can't be deployed; the query is read as having no stated mode",
        )
    if mode == "user":
        return "explicit-user-keyword"
    if mode == "system":
        return "explicit-system-keyword"
    if mode == "unknown":
        return "dynamic-access-level"
    if own_api >= USER_MODE_DEFAULT_FROM_API:
        return "api-default-user"
    if mode == "securityEnforced":
        return "security-enforced"
    return "legacy-api-system"


def _inheritance_chain(
    name: str, classes: Json, known: dict[str, str], warn: _Warn
) -> tuple[list[str], str | None]:
    """The class and its ancestors in the snapshot, and the first parent that isn't there."""
    chain = [name]
    parent = classes[name]["extends"]
    while parent is not None and parent.lower() not in _PLATFORM_PARENTS:
        found = known.get(parent.lower())
        if found is None:
            return chain, parent
        if found in chain:
            warn("apex-inheritance-cycle", f"the inheritance chain loops at {found}")
            break
        chain.append(found)
        parent = classes[found]["extends"]
    return chain, None
