"""Apex facts from source, with the pinned tree-sitter-sfapex grammar (D-005).

This is the only module that imports tree-sitter. For each class it records the
sharing declaration, the parent class, the sharing declarations of inner classes,
and its **sites**:

- ``data``: a SOQL or SOSL query, a DML statement or a ``Database`` method, with
  its operation (R, C, U or D), its object, and its access-mode signal;
- ``send``: a callout endpoint set with ``setEndpoint``;
- ``call``: a reference to another class in the snapshot, or ``Type.forName``;
- ``parseError``: code the grammar couldn't read.

Sites are per class, not per method, which over-estimates. A site that can't be
bounded keeps ``object`` (or ``endpoint``, ``target``) None and a ``cause`` naming
why, so the report can say exactly what happened where.
"""

from __future__ import annotations

import re

import tree_sitter_sfapex
from tree_sitter import Language, Node, Parser

from blast_radius.common import Json

GRAMMAR = "aheber/tree-sitter-sfapex 9c07659 (v3.0.2)"

_PARSER = Parser(Language(tree_sitter_sfapex.language_apex()))
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:__[A-Za-z0-9_]+)?")
_DML = {
    "insert": "C",
    "update": "U",
    "upsert": "CU",
    "delete": "D",
    "undelete": "CU",
    "merge": "UD",
}
_DATABASE_DML = {
    "insert": "C",
    "update": "U",
    "upsert": "CU",
    "delete": "D",
    "undelete": "CU",
    "merge": "UD",
    "emptyrecyclebin": "D",
    "convertlead": "CU",
}
_DATABASE_QUERY = {
    "query",
    "querywithbinds",
    "countquery",
    "countquerywithbinds",
    "getquerylocator",
    "getquerylocatorwithbinds",
}
_SHARING = {
    "with_sharing": "with",
    "without_sharing": "without",
    "inherited_sharing": "inherited",
}
# Types that can't be the records of a DML statement.
_NOT_RECORDS = {"sobject", "object", "string", "id", "integer", "boolean", "decimal", "map"}


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node is not None and node.text else ""


def _line(node: Node) -> int:
    return int(node.start_point[0]) + 1


def _walk(node: Node) -> list[Node]:
    found = []
    stack = [node]
    while stack:
        current = stack.pop()
        found.append(current)
        stack.extend(reversed(current.children))
    return found


def _sharing(declaration: Node) -> str:
    for child in declaration.children:
        if child.type == "modifiers":
            for node in _walk(child):
                if node.type in _SHARING:
                    return _SHARING[node.type]
    return "none"


class _Class:
    """One parsed class: the lookups the site rules need."""

    def __init__(self, name: str, top: Node, known: dict[str, str]) -> None:
        self.name = name
        self.top = top
        self.known = known
        self.nodes = _walk(top)
        self.types: dict[str, set[str]] = {}
        # Initial values by variable: (method scope or None for a field, value, final field).
        self.initial: dict[str, list[tuple[int | None, Node, bool]]] = {}
        self.parameters: dict[str, set[int | None]] = {}
        self.assigned: set[str] = set()
        for node in self.nodes:
            if node.type in ("local_variable_declaration", "field_declaration"):
                self._declaration(node)
            elif node.type in ("formal_parameter", "enhanced_for_statement"):
                self._parameter(node)
            elif node.type == "assignment_expression":
                self._assignment(node.child_by_field_name("left"))

    def _assignment(self, left: Node | None) -> None:
        """A reassigned name is never folded: ``x = ...`` and ``this.x = ...`` alike."""
        if left is not None and left.type == "identifier":
            self.assigned.add(_text(left).lower())
        elif left is not None and left.type == "field_access":
            names = [c for c in left.named_children if c.type == "identifier"]
            if names:
                self.assigned.add(_text(names[-1]).lower())

    def _declaration(self, node: Node) -> None:
        """A variable or field: its declared type, and its initial value if it has one."""
        kind = _text(node.child_by_field_name("type"))
        modifiers = next((c for c in node.children if c.type == "modifiers"), None)
        final = "final" in _text(modifiers).lower().split()
        scope = _scope(node)
        for child in node.children:
            if child.type == "variable_declarator":
                variable = _text(child.child_by_field_name("name")).lower()
                self.types.setdefault(variable, set()).add(kind)
                value = child.child_by_field_name("value")
                if value is not None:
                    self.initial.setdefault(variable, []).append((scope, value, final))

    def _parameter(self, node: Node) -> None:
        """A method parameter or a for-each loop variable, and its type."""
        kind = _text(node.child_by_field_name("type"))
        names = [c for c in node.children if c.type == "identifier"]
        if node.type == "enhanced_for_statement":
            names = names[:1]
        for child in names:
            self.types.setdefault(_text(child).lower(), set()).add(kind)
            self.parameters.setdefault(_text(child).lower(), set()).add(_scope(node))

    def type_of(self, variable: str) -> str | None:
        kinds = self.types.get(variable.lower(), set())
        return next(iter(kinds)) if len(kinds) == 1 else None

    def known_class(self, name: str) -> str | None:
        found = self.known.get(name.lower())
        return found if found and found != self.name else None

    # ----- constant folding --------------------------------------------------

    def constant(self, node: Node | None, depth: int = 0) -> tuple[str | None, str]:
        """The string value of an expression built only from literals and constants.

        Returns the value, or None and the cause in words.
        """
        if node is None:
            return None, "an empty expression"
        if depth > 12:
            return None, "an expression nested too deeply"
        if node.type == "string_literal":
            raw = _text(node)[1:-1]
            return re.sub(r"\\(.)", r"\1", raw), ""
        if node.type == "parenthesized_expression":
            inner = [c for c in node.named_children]
            return self.constant(inner[0] if inner else None, depth + 1)
        if node.type == "binary_expression" and _text(node.child_by_field_name("operator")) == "+":
            left, cause = self.constant(node.child_by_field_name("left"), depth + 1)
            if left is None:
                return None, cause
            right, cause = self.constant(node.child_by_field_name("right"), depth + 1)
            if right is None:
                return None, cause
            return left + right, ""
        if node.type == "identifier":
            return self._variable_constant(node, depth)
        return None, f"{_text(node)[:60]}, which is only known at runtime"

    def _variable_constant(self, node: Node, depth: int) -> tuple[str | None, str]:
        """A local set once in the same method, or a final field, never reassigned.

        A name that is a parameter of the method, or assigned anywhere, is runtime.
        """
        name = _text(node)
        key = name.lower()
        scope = _scope(node)
        runtime = (None, f"the variable {name}, which is set at runtime")
        if key in self.assigned or scope in self.parameters.get(key, set()):
            return runtime
        declared = self.initial.get(key, [])
        values = [value for where, value, _ in declared if where is not None and where == scope]
        if not values:
            values = [value for where, value, final in declared if where is None and final]
        if len(values) != 1:
            return runtime
        value, cause = self.constant(values[0], depth + 1)
        if value is not None:
            return value, ""
        return (None, cause) if cause.startswith("the variable") else runtime

    # ----- sites -------------------------------------------------------------

    def access_level(self, arguments: list[Node]) -> str:
        """The mode given by the optional arguments after the query or the records.

        Only the literals ``AccessLevel.USER_MODE`` and ``AccessLevel.SYSTEM_MODE`` decide
        it. Any argument that may be an ``AccessLevel`` chosen at runtime makes it
        ``unknown`` (system mode for reach); booleans, strings and options objects don't.
        """
        found = "none"
        for argument in arguments:
            text = _text(argument).replace(" ", "").lower()
            if text == "accesslevel.user_mode":
                return "user"
            if text == "accesslevel.system_mode":
                return "system"
            if not self._not_access_level(argument):
                found = "unknown"
        return found

    def _not_access_level(self, argument: Node) -> bool:
        """True when the argument certainly isn't an ``AccessLevel``."""
        if argument.type in _LITERALS:
            return True
        if argument.type == "identifier":
            kind = self.type_of(_text(argument))
            return kind is not None and kind.lower() != "accesslevel"
        if argument.type == "object_creation_expression":
            kind = _text(argument.child_by_field_name("type")).lower()
            return kind != "accesslevel"
        return False

    def records_object(self, node: Node | None) -> tuple[str | None, str]:
        """The object of the records a DML statement or Database method acts on."""
        if node is None:
            return None, "no records argument"
        kind: str | None = None
        if node.type == "identifier":
            kind = self.type_of(_text(node))
            if kind is None:
                return None, f"the type of {_text(node)} can't be determined"
        elif node.type in ("object_creation_expression", "array_creation_expression"):
            kind = _text(node.child_by_field_name("type"))
        elif node.type == "query_expression":
            objects = _from_objects(_text(node))
            return (objects[0], "") if len(objects) == 1 else (None, "the query's object")
        elif (
            node.type == "method_invocation"
            and _text(node.child_by_field_name("name")).lower() == "values"
        ):
            owner = node.child_by_field_name("object")
            owner_type = self.type_of(_text(owner)) if owner is not None else None
            match = re.fullmatch(r"(?i)map<[^,]+,(.+)>", (owner_type or "").replace(" ", ""))
            kind = match.group(1) if match else None
        if kind is None:
            return None, f"the records come from {_text(node)[:60]}"
        element = _element_type(kind)
        if element is None or element.lower() in _NOT_RECORDS or self.known.get(element.lower()):
            return None, f"the records have type {kind}, so the object is chosen at runtime"
        return element, ""

    def sites(self) -> list[Json]:
        found: list[Json] = []
        for node in self.nodes:
            before = len(found)
            if node.type == "ERROR" or node.is_missing:
                found.append({"kind": "parseError", "line": _line(node)})
            elif node.type == "query_expression":
                found += self.query_sites(node)
            elif node.type == "dml_expression":
                found += self.dml_sites(node)
            elif node.type == "method_invocation":
                found += self.invocation_sites(node)
            elif node.type == "object_creation_expression":
                target = self.class_of_type(_text(node.child_by_field_name("type")))
                if target:
                    found.append({"kind": "call", "line": _line(node), "target": target})
            else:
                continue
            for site in found[before:]:
                site.setdefault("column", node.start_point[1])
        unique = {_site_key(s): s for s in found}
        return [unique[k] for k in sorted(unique)]

    def query_sites(self, node: Node) -> list[Json]:
        text = _text(node)
        line = _line(node)
        mode = _query_mode(text)
        body = next((c for c in node.named_children), None)
        if body is not None and body.type == "sosl_query_body":
            objects = _returning(text)
            if not objects:
                return [_data(line, "R", None, mode, "SOSL", "the search returns no named object")]
            return [_data(line, "R", o, mode, "SOSL") for o in objects]
        sites = [_data(line, "R", o, mode, "SOQL") for o in _from_objects(text)]
        select = body.child_by_field_name("select_clause") if body is not None else None
        if (
            select is not None
            and "(" in _text(select)
            and re.search(r"(?i)\(\s*select\b", _text(select))
        ):
            sites.append(
                _data(
                    line,
                    "R",
                    None,
                    mode,
                    "SOQL",
                    "a subquery reads a related object by relationship name",
                )
            )
        if not sites:
            sites.append(
                _data(line, "R", None, mode, "SOQL", "the query has no object the parser can read")
            )
        return sites

    def dml_sites(self, node: Node) -> list[Json]:
        kind = _text(node.child_by_field_name("dml_type") or _first(node, "dml_type")).lower()
        security = _first(node, "dml_security_mode")
        mode = {"user": "user", "system": "system"}.get(_text(security).lower(), "none")
        target, cause = self.records_object(node.child_by_field_name("target"))
        return [_data(_line(node), op, target, mode, "DML", cause) for op in _DML.get(kind, "CU")]

    def invocation_sites(self, node: Node) -> list[Json]:
        owner = node.child_by_field_name("object")
        name = _text(node.child_by_field_name("name")).lower()
        arguments_node = node.child_by_field_name("arguments")
        arguments = list(arguments_node.named_children) if arguments_node is not None else []
        owner_text = _text(owner).lower()
        line = _line(node)
        if owner_text == "database" and name in _DATABASE_QUERY:
            return self.dynamic_query(
                line, arguments, f"Database.{_text(node.child_by_field_name('name'))}"
            )
        if (
            owner_text == "database"
            and name.replace("async", "").replace("immediate", "") in _DATABASE_DML
        ):
            ops = _DATABASE_DML[name.replace("async", "").replace("immediate", "")]
            target, cause = self.records_object(arguments[0] if arguments else None)
            mode = self.access_level(arguments[1:])
            return [_data(line, op, target, mode, f"Database.{name}", cause) for op in ops]
        if owner_text == "search" and name in ("query", "find"):
            return self.search_sites(line, arguments)
        if owner_text == "type" and name == "forname":
            return [self.forname_site(line, arguments)]
        if name == "setendpoint":
            value, cause = self.constant(arguments[0] if arguments else None)
            if value is None:
                return [
                    {
                        "kind": "send",
                        "line": line,
                        "endpoint": None,
                        "cause": f"the endpoint includes {cause}",
                    }
                ]
            return [{"kind": "send", "line": line, "endpoint": _endpoint(value)}]
        target = self.called_class(owner)
        return [{"kind": "call", "line": line, "target": target}] if target else []

    def search_sites(self, line: int, arguments: list[Node]) -> list[Json]:
        """``Search.query`` and ``Search.find``: the objects of a constant search."""
        value, cause = self.constant(arguments[0] if arguments else None)
        objects = _returning(value or "")
        mode = self.access_level(arguments[1:])
        if value is None or not objects:
            return [_data(line, "R", None, mode, "Search.query", _runtime(cause))]
        return [{**_data(line, "R", o, mode, "Search.query"), "inferred": True} for o in objects]

    def forname_site(self, line: int, arguments: list[Node]) -> Json:
        """``Type.forName``: a call to the named class, when the name is a known constant."""
        value, cause = self.constant(arguments[-1] if arguments else None)
        target = self.known_class(value or "")
        if target:
            return {"kind": "call", "line": line, "target": target, "inferred": True}
        why = (
            f"the class name is {cause}"
            if value is None
            else f"class {value[:80]} isn't in the snapshot"
        )
        return {"kind": "call", "line": line, "target": None, "cause": why}

    def called_class(self, owner: Node | None) -> str | None:
        """The snapshot class a method is called on.

        By class name or variable type, also through a chain: ``this.svc``,
        ``Outer.Inner`` and ``CaseService.instance`` resolve to the class whose file
        holds the code (inner classes are read with their outer class).
        """
        if owner is None:
            return None
        if owner.type == "identifier":
            names = [owner]
        elif owner.type == "field_access":
            names = [c for c in owner.named_children if c.type == "identifier"]
            if any(c.type == "this" for c in owner.children):
                names = names[-1:]
        else:
            return None
        for name in names:
            target = self.class_of_type(_text(name)) or self.class_of_type(
                self.type_of(_text(name)) or ""
            )
            if target:
                return target
        return None

    def class_of_type(self, kind: str) -> str | None:
        """The snapshot class a type name belongs to: ``Outer.Inner`` and ``List<X>``'s outer part."""
        return self.known_class(re.split(r"[.<\s]", kind.strip(), maxsplit=1)[0])

    def dynamic_query(self, line: int, arguments: list[Node], how: str) -> list[Json]:
        value, cause = self.constant(arguments[0] if arguments else None)
        mode = self.access_level(arguments[1:])
        if value is None:
            return [_data(line, "R", None, mode, how, _runtime(cause))]
        if mode == "none":
            mode = _query_mode(value)
        if re.search(r"(?i)\(\s*select\b", value):
            return [
                _data(line, "R", None, mode, how, "the query text has a subquery on a relationship")
            ]
        objects = _from_objects(value)
        if not objects:
            return [
                _data(
                    line,
                    "R",
                    None,
                    mode,
                    how,
                    "the query text has no FROM clause the parser can read",
                )
            ]
        return [{**_data(line, "R", o, mode, how), "inferred": True} for o in objects]


_LITERALS = frozenset(
    {"boolean", "string_literal", "int", "decimal_floating_point_literal", "null_literal"}
)
_SCOPES = frozenset({"method_declaration", "constructor_declaration"})


def _scope(node: Node) -> int | None:
    """The enclosing method or constructor, by node id; None at class level."""
    parent = node.parent
    while parent is not None:
        if parent.type in _SCOPES:
            return int(parent.id)
        parent = parent.parent
    return None


def _first(node: Node, kind: str) -> Node | None:
    return next((n for n in _walk(node) if n.type == kind), None)


def _runtime(cause: str) -> str:
    return f"the query text includes {cause}"


def _data(line: int, op: str, obj: str | None, mode: str, how: str, cause: str = "") -> Json:
    site: Json = {"kind": "data", "line": line, "op": op, "object": obj, "mode": mode, "how": how}
    if obj is None:
        site["cause"] = cause or "the object can't be determined"
    return site


def _site_key(site: Json) -> tuple[object, ...]:
    """Sites that act on the same thing on one line are one site; unresolved ones never merge."""
    resolved = site.get("object") or site.get("target") or site.get("endpoint")
    return (
        site["line"],
        site["kind"],
        site.get("op", ""),
        str(resolved or ""),
        site.get("mode", ""),
        0 if resolved else site.get("column", 0),
    )


def _element_type(kind: str) -> str | None:
    text = kind.replace(" ", "")
    match = re.fullmatch(r"(?i)(?:list|set)<(.+)>", text) or re.fullmatch(r"(.+)\[\]", text)
    if match:
        text = match.group(1)
    return text if _NAME.fullmatch(text) else None


def _from_objects(query: str) -> list[str]:
    """The outer query's object, and the objects of semi-join subqueries after it.

    String literals are removed first. Subqueries before the outer FROM, in the
    SELECT list, name relationships and are reported separately as unresolved.
    """
    text = re.sub(r"'(?:[^'\\]|\\.)*+'", "''", query)
    depth, depths = 0, []
    for char in text:
        depth += (char == "(") - (char == ")")
        depths.append(depth)
    outer = next((m for m in re.finditer(r"(?i)\bfrom\b", text) if depths[m.start()] == 0), None)
    if outer is None:
        return []
    names = re.findall(r"(?i)\bfrom\s+([A-Za-z][A-Za-z0-9_]*)", text[outer.start() :])
    return sorted({n for n in names if _NAME.fullmatch(n)}, key=names.index)


def _returning(query: str) -> list[str]:
    match = re.search(r"(?is)\breturning\b(.*)$", query)
    if not match:
        return []
    depth, part, parts = 0, "", []
    for char in match.group(1):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append(part)
            part = ""
        else:
            part += char
    parts.append(part)
    names = [re.match(r"\s*([A-Za-z][A-Za-z0-9_]*)", p) for p in parts]
    return [
        m.group(1) for m in names if m and m.group(1).lower() not in ("with", "limit", "update")
    ]


def _query_mode(text: str) -> str:
    upper = text.upper()
    if re.search(r"\bWITH\s+USER_MODE\b", upper):
        return "user"
    if re.search(r"\bWITH\s+SYSTEM_MODE\b", upper):
        return "system"
    if re.search(r"\bWITH\s+SECURITY_ENFORCED\b", upper):
        return "securityEnforced"
    return "none"


# The source token behind each explicit access mode, as the parser read it.
_MODE_TOKENS = {
    "user": r"\bWITH\s+USER_MODE\b|\bas\s+user\b|\bAccessLevel\s*\.\s*USER_MODE\b",
    "system": r"\bWITH\s+SYSTEM_MODE\b|\bas\s+system\b|\bAccessLevel\s*\.\s*SYSTEM_MODE\b",
    "securityEnforced": r"\bWITH\s+SECURITY_ENFORCED\b",
}
# How far below a site's first line its mode token may sit (a multi-line query).
_TOKEN_REACH = 30


def _mode_tokens(sites: list[Json], lines: list[str]) -> None:
    """Give each data site the token that set its mode and that token's line.

    A site with no explicit mode, or whose token sits in a string built elsewhere,
    keeps its own line and no token.
    """
    for site in sites:
        if site["kind"] != "data":
            continue
        site["modeToken"], site["modeLine"] = None, site["line"]
        pattern = _MODE_TOKENS.get(site["mode"])
        if pattern is None:
            continue
        start = site["line"] - 1
        for number in range(start, min(start + _TOKEN_REACH, len(lines))):
            match = re.search(pattern, lines[number], re.IGNORECASE)
            if match:
                site["modeToken"] = " ".join(match.group(0).split())
                site["modeLine"] = number + 1
                break


def _endpoint(value: str) -> str:
    if value.lower().startswith("callout:"):
        name = re.split(r"[/?]", value[len("callout:") :], maxsplit=1)[0]
        return f"namedCredential:{name[:80]}"
    host = re.match(r"(?i)https?://([^/:?#]+)", value)
    return f"url:{host.group(1).lower()[:253]}" if host else f"url:{value[:80]}"


def parse_class(name: str, source: str, known: dict[str, str]) -> Json:
    """Facts for one class. ``known`` maps lower-case class names to their names."""
    tree = _PARSER.parse(source.encode("utf-8"))
    tops = [n for n in tree.root_node.named_children if n.type.endswith("_declaration")]
    if not tops:
        return {
            "line": 1,
            "sharing": "none",
            "extends": None,
            "implements": [],
            "innerSharing": [],
            "sites": [{"kind": "parseError", "line": 1}],
        }
    top = tops[0]
    parsed = _Class(name, top, known)
    superclass = next((c for c in top.children if c.type == "superclass"), None)
    parent = None
    if superclass is not None:
        parent_node = next((c for c in superclass.named_children), None)
        parent = _text(parent_node) or None
    interfaces = next(
        (c for c in top.children if c.type in ("interfaces", "extends_interfaces")), None
    )
    implements = (
        sorted({_text(n) for n in _walk(interfaces) if n.type == "type_identifier"})
        if interfaces
        else []
    )
    inner = sorted(
        {
            _sharing(n)
            for n in parsed.nodes
            if n is not top and n.type == "class_declaration" and _sharing(n) != "none"
        }
    )
    sites = parsed.sites()
    _mode_tokens(sites, source.splitlines())
    for node in tree.root_node.children:
        if node is not top and (node.type == "ERROR" or node.is_missing):
            sites.append({"kind": "parseError", "line": _line(node)})
    return {
        "line": _line(top),
        "sharing": _sharing(top) if top.type == "class_declaration" else "none",
        "extends": parent,
        "implements": implements,
        "innerSharing": inner,
        "sites": sites,
    }
