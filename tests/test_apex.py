"""The Apex parser and the Apex rules of ARCHITECTURE §5.1, on small snippets and the sample."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from blast_radius.graph.build import Builder, canonical_objects
from blast_radius.graph.model import State, resolve_apex_context
from blast_radius.graph.reach import PathBook, reach_for, search
from blast_radius.parse.apex import GRAMMAR, parse_class
from blast_radius.parse.logic import _dispatch, _resolve_class
from blast_radius.pipeline import scan

REPOSITORY = Path(__file__).resolve().parents[1]
Json = dict[str, Any]
SAMPLE = REPOSITORY / "samples" / "vulnerable-org"


def parse(source: str, name: str = "Probe", known: tuple[str, ...] = ()) -> Json:
    names = {n.lower(): n for n in (name, *known)}
    return parse_class(name, source, names)


def data(facts: Json) -> list[tuple[str, str | None, str]]:
    return [(s["op"], s["object"], s["mode"]) for s in facts["sites"] if s["kind"] == "data"]


def resolve(classes: dict[str, tuple[str, str]]) -> Json:
    """classes: name -> (source, apiVersion). Returns the resolved facts by name."""
    known = {n.lower(): n for n in classes}
    facts = {
        name: {
            "file": f"metadata/classes/{name}.cls",
            "apiVersion": api,
            "parsed": True,
            **parse_class(name, source, known),
        }
        for name, (source, api) in classes.items()
    }
    for name in sorted(facts):
        _resolve_class(name, facts, known)
    return facts


class ParserTests(unittest.TestCase):
    def test_grammar_is_pinned_to_one_commit(self) -> None:
        self.assertIn("9c07659", GRAMMAR)

    def test_sharing_keyword_and_parent_class_are_read(self) -> None:
        facts = parse("public without sharing class Probe extends Base { }", known=("Base",))
        self.assertEqual((facts["sharing"], facts["extends"]), ("without", "Base"))
        self.assertEqual(parse("public inherited sharing class Probe {}")["sharing"], "inherited")
        self.assertEqual(parse("public class Probe {}")["sharing"], "none")

    def test_soql_and_sosl_read_their_objects_in_the_stated_mode(self) -> None:
        facts = parse(
            "public class Probe { void run() {"
            " List<Case> a = [SELECT Id FROM Case WITH USER_MODE];"
            " List<Lead> b = [SELECT Id FROM Lead WITH SYSTEM_MODE];"
            " List<Account> c = [SELECT Id FROM Account];"
            " List<List<SObject>> d = [FIND 'x' IN ALL FIELDS RETURNING Account(Name), Contact];"
            " } }"
        )
        self.assertEqual(
            sorted(data(facts), key=str),
            sorted(
                [
                    ("R", "Case", "user"),
                    ("R", "Lead", "system"),
                    ("R", "Account", "none"),
                    ("R", "Contact", "none"),
                ],
                key=str,
            ),
        )

    def test_dml_and_database_methods_map_to_operations(self) -> None:
        facts = parse(
            "public class Probe { void run(List<Contact> people) {"
            " Map<Id, Lead> leads = new Map<Id, Lead>();"
            " insert as user new Case(Subject = 'x');"
            " update as system people;"
            " delete leads.values();"
            " upsert people;"
            " Database.insert(new List<Opportunity>(), AccessLevel.USER_MODE);"
            " Database.delete(people, AccessLevel.SYSTEM_MODE);"
            " } }"
        )
        self.assertEqual(
            sorted(data(facts), key=str),
            sorted(
                [
                    ("C", "Case", "user"),
                    ("U", "Contact", "system"),
                    ("D", "Lead", "none"),
                    ("C", "Contact", "none"),
                    ("U", "Contact", "none"),
                    ("C", "Opportunity", "user"),
                    ("D", "Contact", "system"),
                ],
                key=str,
            ),
        )

    def test_dml_on_generic_records_is_unresolved_with_its_cause(self) -> None:
        facts = parse("public class Probe { void run(List<SObject> rows) { delete rows; } }")
        (site,) = [s for s in facts["sites"] if s["kind"] == "data"]
        self.assertEqual((site["op"], site["object"]), ("D", None))
        self.assertIn("SObject", site["cause"])

    def test_dynamic_queries_fold_constants_only(self) -> None:
        facts = parse(
            "public class Probe {"
            " private static final String OBJ = 'Account';"
            " void run(String kind, AccessLevel level) {"
            " Database.query('SELECT Id FROM ' + OBJ);"
            " String q = 'SELECT Id FROM Lead WITH USER_MODE'; Database.query(q);"
            " Database.query('SELECT Id FROM ' + kind, AccessLevel.SYSTEM_MODE);"
            " Database.query('SELECT Id FROM Case', level);"
            " } }"
        )
        sites = [s for s in facts["sites"] if s["kind"] == "data"]
        self.assertEqual(
            sorted(((s["object"] or ""), s["mode"]) for s in sites),
            [("", "system"), ("Account", "none"), ("Case", "unknown"), ("Lead", "user")],
        )
        (dynamic,) = [s for s in sites if s["object"] is None]
        self.assertIn("the variable kind", dynamic["cause"])

    def test_calls_callouts_and_type_forname_become_sites(self) -> None:
        facts = parse(
            "public class Probe { void run(String name) {"
            " Helper.go(); new Other().run(); Other o; o.run();"
            " Type.forName(name); Type.forName('Helper');"
            " HttpRequest r = new HttpRequest();"
            " r.setEndpoint('callout:Billing/x'); r.setEndpoint('https://API.example.com/v1');"
            " r.setEndpoint(name);"
            " } }",
            known=("Helper", "Other"),
        )
        calls = [(s["line"], s.get("target")) for s in facts["sites"] if s["kind"] == "call"]
        self.assertEqual({t for _, t in calls}, {"Helper", "Other", None})
        sends = [s.get("endpoint") for s in facts["sites"] if s["kind"] == "send"]
        self.assertEqual(
            sorted(s or "" for s in sends), ["", "namedCredential:Billing", "url:api.example.com"]
        )

    def test_parse_errors_are_sites(self) -> None:
        facts = parse("public class Probe { void run() { insert ; [SELECT FROM; } }")
        self.assertIn("parseError", {s["kind"] for s in facts["sites"]})


class ContextRuleTests(unittest.TestCase):
    def test_undeclared_class_takes_sharing_from_an_ancestor_or_its_api(self) -> None:
        facts = resolve(
            {
                "Old": ("public class Old {}", "61.0"),
                "New": ("public class New {}", "68.0"),
                "ChildOfNew": ("public class ChildOfNew extends New {}", "61.0"),
                "Without": ("public without sharing virtual class Without {}", "68.0"),
                "ChildOfWithout": ("public class ChildOfWithout extends Without {}", "61.0"),
                "Orphan": ("public class Orphan extends Missing {}", "68.0"),
                "Inner": ("public with sharing class Inner { without sharing class I {} }", "68.0"),
            }
        )
        rules = {n: f["contextRule"] for n, f in facts.items()}
        self.assertEqual(
            rules,
            {
                "Old": "apexUndeclaredLegacy",
                "New": "systemWithSharing",
                "ChildOfNew": "systemWithSharing",
                "Without": "systemWithoutSharing",
                "ChildOfWithout": "systemWithoutSharing",
                "Orphan": "systemWithoutSharing",
                "Inner": "systemWithoutSharing",
            },
        )
        self.assertEqual(facts["Orphan"]["warnings"][0]["code"], "apex-parent-missing")

    def test_mode_rules_follow_the_class_api_version(self) -> None:
        body = (
            "{ void run() { List<Case> a = [SELECT Id FROM Case];"
            " List<Lead> b = [SELECT Id FROM Lead WITH SECURITY_ENFORCED]; } }"
        )
        facts = resolve(
            {"A": (f"public class A {body}", "68.0"), "B": (f"public class B {body}", "61.0")}
        )
        self.assertEqual({s["modeReason"] for s in facts["A"]["sites"]}, {"api-default-user"})
        self.assertEqual(
            {s["modeReason"] for s in facts["B"]["sites"]},
            {"legacy-api-system", "security-enforced"},
        )
        for name in ("A", "B"):
            for site in facts[name]["sites"]:
                self.assertNotIn("mode", site)
                self.assertNotIn("modeRule", site)
        self.assertEqual(facts["A"]["warnings"][0]["code"], "apex-security-enforced-67")

    def test_inherited_and_legacy_take_the_callers_context(self) -> None:
        flow = State("flow:F", "systemWithoutSharing", True)
        user_flow = State("flow:G", "user", False)
        self.assertEqual(resolve_apex_context("apexInherited", None), ("systemWithSharing", False))
        self.assertEqual(
            resolve_apex_context("apexUndeclaredLegacy", None), ("systemWithoutSharing", False)
        )
        self.assertEqual(
            resolve_apex_context("apexInherited", flow), ("systemWithoutSharing", True)
        )
        self.assertEqual(
            resolve_apex_context("apexUndeclaredLegacy", user_flow), ("systemWithSharing", False)
        )
        self.assertEqual(
            resolve_apex_context("systemWithSharing", flow), ("systemWithSharing", False)
        )

    def test_api_default_is_user_only_for_a_new_entry_class(self) -> None:
        builder = Builder({"flows": {}, "apexClasses": {}, "unretrievedFlows": None})
        new = State("apex:A", "systemWithSharing", False, "new")
        old = State("apex:A", "systemWithSharing", False, "old")
        self.assertEqual(builder._site_modes("api-default-user", new), ("user",))
        self.assertEqual(builder._site_modes("api-default-user", old), ("systemWithSharing",))
        for reason in (
            "explicit-system-keyword",
            "legacy-api-system",
            "security-enforced",
            "dynamic-access-level",
        ):
            self.assertEqual(builder._site_modes(reason, new), ("systemWithSharing",), reason)
        self.assertEqual(builder._site_modes("explicit-user-keyword", old), ("user",))


class SampleApexTests(unittest.TestCase):
    """The sample's classes resolve as the answer key says."""

    def test_every_sample_class_resolves_as_the_answer_key_says(self) -> None:
        key = json.loads((SAMPLE / "expected-findings.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as out:
            report = scan(SAMPLE / "snapshot", Path(out), "2026-12-01")
        nodes = {n["id"]: n for n in report["nodes"]}
        for entry in key["apex"]["classes"]:
            node_id = f"apex:{entry['class']}"
            with self.subTest(entry["class"]):
                attrs = nodes[node_id]["attrs"]
                self.assertEqual(attrs["contextRule"], entry["contextRule"])
                self.assertEqual(attrs["effectiveContexts"], entry["contexts"])
                operations = sorted(
                    f"{e['to'].split(':', 1)[1]}:{ {'reads': 'R', 'creates': 'C', 'updates': 'U', 'deletes': 'D'}[e['type']] }:"
                    + ",".join(e["effectiveModes"])
                    for e in report["edges"]
                    if e["from"] == node_id
                    and e["type"] in ("reads", "creates", "updates", "deletes")
                    and e["to"].startswith("object:")
                )
                self.assertEqual(operations, sorted(entry["operations"]))
                sends = sorted(
                    e["to"].removeprefix("endpoint:")
                    for e in report["edges"]
                    if e["from"] == node_id and e["type"] == "sendsTo"
                )
                self.assertEqual(sends, entry.get("sends", []))
                unresolved = sorted(
                    u["line"]
                    for u in report["coverage"]["unresolved"]
                    if u["site"].split("#")[0] == node_id
                )
                self.assertEqual(unresolved, entry.get("unresolved", []))


if __name__ == "__main__":
    unittest.main()


class ReviewRegressionTests(unittest.TestCase):
    """Cases from the pre-push code review: each must over-estimate, never drop reach."""

    def test_access_level_chosen_at_runtime_is_unknown(self) -> None:
        facts = parse(
            "public class Probe { void run(List<Case> recs, Boolean admin, Database.DMLOptions o) {"
            " Database.delete(recs, false, admin ? AccessLevel.SYSTEM_MODE : AccessLevel.USER_MODE);"
            " Database.insert(recs, false); Database.update(recs, o);"
            " Database.query('SELECT Id FROM Case', this.level); } }"
        )
        modes = {(s["how"], s["op"]): s["mode"] for s in facts["sites"] if s["kind"] == "data"}
        self.assertEqual(modes[("Database.delete", "D")], "unknown")
        self.assertEqual(modes[("Database.insert", "C")], "none")
        self.assertEqual(modes[("Database.update", "U")], "none")
        self.assertEqual(modes[("Database.query", "R")], "unknown")

    def test_folding_is_scoped_to_one_method_and_final_fields(self) -> None:
        facts = parse(
            "public class Probe {"
            " static final String FIXED = 'SELECT Id FROM Lead';"
            " String q = 'SELECT Id FROM Account';"
            " void one() { String s = 'SELECT Id FROM Case'; Database.query(FIXED); }"
            " void two(String s) { Database.query(s); }"
            " void three() { Database.query(q); }"
            " void four(String x) { this.q = x; } }"
        )
        self.assertEqual(sorted(o or "" for _, o, _ in data(facts)), ["", "", "Lead"])

    def test_calls_through_fields_and_qualified_names_are_followed(self) -> None:
        facts = parse(
            "public class Probe { Svc svc; void run() {"
            " this.svc.purge(); Outer.Inner.go(); new Outer.Inner(); } }",
            known=("Svc", "Outer"),
        )
        targets = {s["target"] for s in facts["sites"] if s["kind"] == "call"}
        self.assertEqual(targets, {"Svc", "Outer"})

    def test_from_ignores_select_list_subqueries_and_string_literals(self) -> None:
        facts = parse(
            "public class Probe { void run() {"
            " List<Account> a = [SELECT Id, (SELECT Id FROM Contacts) FROM Account];"
            " List<Case> c = [SELECT Id FROM Case WHERE Subject = 'mail from Portal'];"
            " List<Lead> l = [SELECT Id FROM Lead WHERE Id IN (SELECT LeadId FROM Task)]; } }"
        )
        objects = {o for _, o, _ in data(facts) if o}
        self.assertEqual(objects, {"Account", "Case", "Lead", "Task"})

    def test_two_unresolved_sites_on_one_line_stay_two(self) -> None:
        facts = parse(
            "public class Probe { void run(String a, String b) { Database.query(a); Database.query(b); } }"
        )
        self.assertEqual(len([s for s in facts["sites"] if s["kind"] == "data"]), 2)

    def test_custom_exception_takes_the_api_rule(self) -> None:
        facts = resolve({"AppError": ("public class AppError extends Exception {}", "68.0")})
        self.assertEqual(facts["AppError"]["contextRule"], "systemWithSharing")
        self.assertEqual(facts["AppError"]["warnings"], [])

    def test_calls_to_an_interface_reach_its_implementations(self) -> None:
        classes = {
            "Caller": ("public class Caller { void run(IHandler h) { h.handle(); } }", "68.0"),
            "IHandler": ("public interface IHandler { void handle(); }", "68.0"),
            "Purge": (
                "public without sharing class Purge implements IHandler {"
                " public void handle() { delete [SELECT Id FROM Case]; } }",
                "68.0",
            ),
        }
        known = {n.lower(): n for n in classes}
        facts = {
            n: {"file": f"metadata/classes/{n}.cls", "apiVersion": api, **parse_class(n, s, known)}
            for n, (s, api) in classes.items()
        }
        _dispatch(facts, known)
        calls = {
            (s["target"], s.get("inferred", False))
            for s in facts["Caller"]["sites"]
            if s["kind"] == "call"
        }
        self.assertEqual(calls, {("IHandler", False), ("Purge", True)})


class GraphRegressionTests(unittest.TestCase):
    def test_object_names_take_the_spelling_of_the_grants(self) -> None:
        logic: Json = {
            "flows": {},
            "apexClasses": {
                "P": {
                    "sites": [
                        {"kind": "data", "object": "case"},
                        {"kind": "data", "object": "CASE"},
                    ]
                }
            },
        }
        canonical_objects(logic, {"005": {"objects": {"Case": {"delete": ["Set"]}}}})
        self.assertEqual(
            [s["object"] for s in logic["apexClasses"]["P"]["sites"]], ["Case", "Case"]
        )

    def test_managed_user_mode_below_68_inherits(self) -> None:
        action = State("action:A.T.X")
        flow = State("flow:Caller", "user")
        self.assertEqual(
            Builder._managed_modes({"runInMode": "UserMode", "apiVersion": "68.0"}, action),
            ("user",),
        )
        self.assertEqual(
            Builder._managed_modes({"runInMode": "UserMode", "apiVersion": "60.0"}, action),
            ("systemWithoutSharing",),
        )
        self.assertEqual(
            Builder._managed_modes({"runInMode": "UserMode", "apiVersion": None}, flow), ("user",)
        )

    def test_paths_truncated_when_the_search_stopped_early(self) -> None:
        flow = {
            "file": "f",
            "line": 1,
            "label": "X",
            "runInMode": "SystemModeWithoutSharing",
            "processType": "",
            "contextRule": "systemWithoutSharing",
            "warnings": [],
            "elements": [
                {
                    "name": "Del",
                    "line": 3,
                    "kind": "delete",
                    "object": "Case",
                    "target": None,
                    "reason": None,
                }
            ],
        }
        builder = Builder({"apexClasses": {}, "unretrievedFlows": {}, "flows": {"X": flow}})
        principal: Json = {
            "username": "agent-user@example.invalid",
            "permissionSets": ["P"],
            "objects": {},
            "system": {"viewAllData": [], "modifyAllData": []},
        }
        actions = [
            {
                "topic": None,
                "name": f"a{i}",
                "label": "a",
                "targetType": "flow",
                "target": "X",
                "file": "f",
                "line": i,
            }
            for i in range(1, 6)
        ]
        agent = {
            "name": "A",
            "label": "A",
            "source": None,
            "activeVersion": "v1",
            "botUserId": "005",
        }
        walk = builder.agent(
            {**agent, "topics": [], "unsupported": [], "actions": actions}, principal
        )
        capped: set[State] = set()
        found = search(builder.store, principal, walk, capped)
        (entry,) = reach_for(builder.store, principal, walk, found, PathBook(), capped)
        self.assertEqual(len(entry["paths"]), 3)
        self.assertTrue(entry["pathsTruncated"], "five actions reach the delete; three are listed")
