"""The page: the map's layout (round 3 C4-C6), what it shows, and both themes.

The layout is computed in Python and stored in the report JSON (``report["map"]``),
so most checks read that; the rest read the HTML the scan writes.
"""

from __future__ import annotations

import itertools
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

from conftest import sample_scan
from page_html import Element, parse, visible_text

from blast_radius.graph.model import NOT_ANALYZED_OBJECT, UNKNOWN_DESTINATION
from blast_radius.pipeline import scan
from blast_radius.report.html import _CSS, ICONS
from blast_radius.report.map import (
    BOX_TEXT_PAD,
    DATA_X,
    LOGIC_W,
    LOGIC_X,
    MODE_TEXT_PAD,
    text_width,
)

REPOSITORY = Path(__file__).resolve().parents[1]
SNAPSHOT = REPOSITORY / "samples" / "vulnerable-org" / "snapshot"
AS_OF = "2026-12-01"
Json = dict[str, Any]

# The crossings of the routed lines on the sample. Lower is fine (update this);
# higher fails: a layout change must not tangle the map (C4).
SAMPLE_CROSSINGS = 5


def scan_sample() -> tuple[Json, str]:
    """The session's shared scan of the sample: a fresh copy of its report, and its page."""
    shared = sample_scan()
    return shared.report(), shared.page()


def fresh_scan() -> Json:
    """A scan of its own, for a test that compares two runs."""
    with tempfile.TemporaryDirectory() as out:
        return scan(SNAPSHOT, Path(out), AS_OF)


def found(pattern: str, text: str, flags: int = 0) -> re.Match[str]:
    match = re.search(pattern, text, flags)
    assert match is not None, pattern
    return match


class MapLayoutTests(unittest.TestCase):
    """C4: columns, ordering, ports, and the crossing count."""

    report: Json
    map: Json
    page: str
    doc: Element

    @classmethod
    def setUpClass(cls) -> None:
        cls.report, cls.page = scan_sample()
        cls.doc = parse(cls.page)
        cls.map = cls.report["map"]

    def test_crossings_do_not_increase(self) -> None:
        self.assertLessEqual(self.map["crossings"], SAMPLE_CROSSINGS)

    def test_layout_is_deterministic(self) -> None:
        self.assertEqual(fresh_scan()["map"], self.map)

    def test_columns_in_order(self) -> None:
        self.assertEqual(
            [c["label"] for c in self.map["columns"]],
            ["AGENT", "LOGIC IT RUNS", "DATA IT TOUCHES", "AGENT USER'S PERMISSION"],
        )
        agent_x = {a["x"] for a in self.map["agents"]}
        logic_x = {b["x"] for b in self.map["logic"]}
        data_x = {b["x"] for b in self.map["dataBoxes"]}
        perm_x = {b["x"] for b in self.map["permissions"]}
        self.assertLess(max(agent_x), min(logic_x))
        self.assertLess(max(logic_x), min(data_x))
        self.assertLess(max(data_x), min(perm_x))

    def test_boxes_in_a_column_never_overlap(self) -> None:
        for column in ("agents", "logic", "dataBoxes", "permissions"):
            boxes = sorted(self.map[column], key=lambda b: b["y"])
            for upper, lower in itertools.pairwise(boxes):
                with self.subTest(column=column, box=lower.get("id") or lower.get("for")):
                    self.assertLessEqual(upper["y"] + upper["h"], lower["y"])

    def test_called_logic_sits_indented_under_its_caller(self) -> None:
        logic = {b["id"]: b for b in self.map["logic"]}
        called = [b for b in self.map["logic"] if b["parent"]]
        self.assertEqual({b["id"] for b in called}, {"apex:CaseNoteWriter", "apex:LegacyCaseCount"})
        order = [b["id"] for b in self.map["logic"]]
        for box in called:
            self.assertGreater(box["x"], logic[box["parent"]]["x"])
            self.assertEqual(order.index(box["id"]), order.index(box["parent"]) + 1)

    def test_lines_start_and_end_on_box_edges(self) -> None:
        boxes = {b["id"]: b for b in [*self.map["logic"], *self.map["dataBoxes"]]}
        for line in self.map["lines"]:
            if line["kind"] != "data":
                continue
            with self.subTest(line["id"]):
                (x1, y1), (_, y2) = line["points"][0], line["points"][-1]
                source, target = boxes[line["from"]], boxes[line["to"]]
                self.assertEqual(x1, LOGIC_X + LOGIC_W)
                self.assertTrue(source["y"] < y1 < source["y"] + source["h"])
                self.assertTrue(target["y"] < y2 < target["y"] + target["h"])
                # The icons fill the gap between the line's end and the data box; lines
                # into the shared Not analyzed box have none, the box shows them once.
                if line["to"] == NOT_ANALYZED_OBJECT:
                    self.assertEqual(line["icons"], [])
                    continue
                self.assertEqual(len(line["icons"]), len(line["ops"]))
                self.assertLessEqual(line["icons"][-1]["x"] + 18, DATA_X)

    def test_hops_where_an_agent_line_crosses_another_agents_trunk(self) -> None:
        self.assertEqual(self.map["hops"], 2)
        hopped = {line["id"]: line["hops"] for line in self.map["lines"] if line.get("hops")}
        self.assertEqual(
            sorted(hopped),
            [
                "branch|agent:Lab_Agent|flow:Close_Case",
                "branch|agent:Lab_Agent|flow:Get_Case_Status",
            ],
        )
        spine = next(x for x in self.map["lines"] if x["id"] == "spine|agent:Sample_Service_Agent")
        for xs in hopped.values():
            self.assertEqual(xs, [spine["points"][0][0]])
        self.assertIn(" A 4 4 0 0 1 ", self.page)

    def test_labels_fit_their_boxes(self) -> None:
        for column, lines in (
            ("agents", (("title", 13, True, BOX_TEXT_PAD), ("sub", 11, False, BOX_TEXT_PAD))),
            (
                "logic",
                (
                    ("top", 11, False, BOX_TEXT_PAD),
                    ("title", 13, True, BOX_TEXT_PAD),
                    ("modeText", 11, False, MODE_TEXT_PAD),
                ),
            ),
            ("dataBoxes", (("title", 13, True, BOX_TEXT_PAD), ("sub", 11, False, BOX_TEXT_PAD))),
        ):
            for box in self.map[column]:
                for key, size, bold, pad in lines:
                    with self.subTest(box=box["id"], line=key):
                        # The mode line's dot takes about 14 px.
                        extra = 14 if key == "modeText" else 0
                        self.assertLessEqual(
                            text_width(box[key], size, bold) + extra, box["w"] - pad
                        )
        self.assertEqual({b["x"] + b["w"] for b in self.map["logic"]}, {LOGIC_X + LOGIC_W})

    def test_permission_box_sits_beside_its_data_box(self) -> None:
        data = {b["id"]: b for b in self.map["dataBoxes"]}
        self.assertEqual({p["for"] for p in self.map["permissions"]}, set(data))
        for perm in self.map["permissions"]:
            self.assertEqual(
                (perm["y"], perm["h"]), (data[perm["for"]]["y"], data[perm["for"]]["h"])
            )

    def test_endpoints_leave_the_org_at_the_bottom_of_their_group(self) -> None:
        order = [b["id"] for b in self.map["dataBoxes"]]
        billing = order.index("endpoint:namedCredential:Billing_API")
        unknown = order.index(UNKNOWN_DESTINATION)
        order_group = [i for i, b in enumerate(order) if "Order" in b or b == NOT_ANALYZED_OBJECT]
        same_user = [i for i in range(len(order)) if i not in (billing, unknown, *order_group)]
        self.assertGreater(billing, max(same_user))
        # Order Help Agent's group: its objects first, then what may leave the org.
        self.assertEqual(unknown, max([*order_group, unknown]))
        box = self.map["dataBoxes"][billing]
        self.assertTrue(box["leaves"])
        # The unknown destination may leave the org: dashed, never "LEAVES THE ORG".
        maybe = self.map["dataBoxes"][unknown]
        self.assertEqual((maybe["leaves"], maybe["maybe"]), (False, True))

    def test_lines_carry_no_text_and_colour_follows_mode(self) -> None:
        modes = {
            line["to"].split(":")[-1] if line["to"].startswith("object") else line["to"]: line[
                "mode"
            ]
            for line in self.map["lines"]
            if line["kind"] == "data" and line["from"] == "apex:CaseHistory"
        }
        self.assertEqual(modes, {"Case": "sys", "Contact": "usr"})
        review = next(
            item
            for item in self.map["lines"]
            if item["from"] == "flow:Review_Lead" and item["kind"] == "data"
        )
        self.assertEqual(review["mode"], "unv")
        search = next(x for x in self.map["lines"] if x["from"] == "apex:RecordSearch")
        self.assertEqual(search["mode"], "pos")
        counts = {m["mode"]: m["count"] for m in self.map["modes"]}
        # Two more lines that can't be resolved: Track Shipment to Any object and to the
        # unknown destination.
        self.assertEqual(counts, {"sys": 9, "unv": 1, "usr": 3, "pos": 3})


class PageTests(unittest.TestCase):
    report: Json
    page: str
    doc: Element
    map: Json

    @classmethod
    def setUpClass(cls) -> None:
        cls.report, cls.page = scan_sample()
        cls.doc = parse(cls.page)
        cls.map = cls.report["map"]

    def script(self) -> str:
        """The page's own script: the one script element without attributes."""
        return next(s for s in self.doc.find_all("script") if not s.attrs).text()

    def view_ids(self) -> list[str]:
        ids: list[str] = json.loads(self.doc.find("script", id="view-data").text())["ids"]
        return ids

    def test_headline_and_key_figures(self) -> None:
        self.assertEqual(
            self.map["headline"],
            "Two agents can delete Case records, and one sends Contact data out of the org. "
            "Permissions stop neither.",
        )
        figures = [(f["value"], f["label"]) for f in self.map["figures"]]
        self.assertIn(("3", "agents on 2 agent users"), figures)
        # Known reach only: the 3 lines that can't be resolved are in the headline's note.
        self.assertIn(("9 of 13", "known data connections bypass permissions"), figures)
        self.assertIn(("1", "sends data out of the org"), figures)
        self.assertEqual(
            self.map["headlineNote"],
            "Two steps the tool can’t analyze may also read, change or send data.",
        )
        self.assertIn(("12", "Flows and classes they run"), figures)
        self.assertIn(
            ("36 / 38", "steps analyzed · 2 not: 1 External Service, 1 runtime query"), figures
        )
        self.assertIn(("6 of 10", "editable grants never used"), figures)
        text = visible_text(self.page)
        self.assertIn("WHAT YOUR AGENTS CAN DO", text)
        self.assertIn("Bypasses permissions 9", text)

    def test_old_tabs_and_picker_are_gone(self) -> None:
        self.assertNotIn('role="tab"', self.page)
        self.assertNotIn("agent-button", self.page)
        self.assertNotIn("tabpanel", self.page)

    def test_toolbar_has_agents_filters_legend_and_theme(self) -> None:
        picks = [b for b in self.doc.find_all("button") if "data-pick" in b.attrs]
        self.assertEqual(len(picks), 1 + len(self.map["agents"]))
        text = visible_text(self.page)
        for label in (
            "All agents",
            "Show only",
            "Bypasses permissions",
            "Writes and deletes",
            "Leaves the org",
            "Dark theme",
        ):
            self.assertIn(label, text)
        for word in (
            "Read",
            "Create",
            "Edit",
            "Delete",
            "Send out",
            "Unverified",
            "Permission applies",
        ):
            self.assertIn(word, text)
        self.doc.find(id="theme")
        self.assertIn("Showing every path in the org.", text)

    def test_agent_buttons_have_badges_worst_first(self) -> None:
        agents = self.map["agents"]
        buttons = [
            b for b in self.doc.find_all("button", class_="agent-btn") if "all" not in b.classes
        ]
        self.assertEqual([b.find("span", class_="av").text() for b in buttons], ["SS", "LA", "OH"])
        self.assertEqual(
            [b.find("span", class_="t").text() for b in buttons], [a["title"] for a in agents]
        )
        subs = {a["id"]: a["button"]["sub"] for a in agents}
        self.assertEqual(subs["agent:Lab_Agent"], "2 actions · shared user")
        self.assertEqual(subs["agent:Sample_Service_Agent"], "11 actions · shared user")
        self.assertEqual(subs["agent:Order_Help_Agent"], "2 actions · own user")

    def test_every_agent_on_a_shared_user_is_marked_shared(self) -> None:
        boxes = {a["id"]: a["sub"] for a in self.map["agents"]}
        self.assertEqual(boxes["agent:Lab_Agent"], "agent-user · shared")
        self.assertEqual(boxes["agent:Sample_Service_Agent"], "agent-user · shared")
        self.assertEqual(boxes["agent:Order_Help_Agent"], "order-agent-user")

    def test_toolbar_buttons_fit_on_one_line_at_1440px(self) -> None:
        """No button clips: the buttons, at their widest estimated text, fit the toolbar.

        At a 1440 px window: main is 1376 wide less 2 x 32 padding, the card has a 1 px
        border, and the toolbar 24 px padding on each side. Widths come from each
        button's CSS (padding, border, badge, gap) and a conservative text estimate.
        """
        available = 1376 - 2 * 32 - 2 - 2 * 24
        gap, chip_gap = 6, 8

        def agent_button(title: str, sub: str, badge: bool) -> float:
            text = max(text_width(title, 13, True), text_width(sub, 11))
            return 2 + (7 + 30 + 8 if badge else 14) + text + 12

        all_sub = self.doc.find("button", data_pick="-1").find("span", class_="s").text()
        buttons = [agent_button("All agents", all_sub, False)]
        buttons += [agent_button(a["title"], a["button"]["sub"], True) for a in self.map["agents"]]
        agents = sum(buttons) + gap * (len(buttons) - 1)
        separator = 1 + 2 * 4
        show_only = text_width("Show only", 12, True) + 2
        chips = [2 + 24 + text_width(f["label"], 13) for f in self.map["filters"]]
        items = [agents, separator, show_only, *chips]
        total = sum(items) + chip_gap * (len(items) - 1)
        self.assertLessEqual(total, available)
        self.assertIn("white-space:nowrap", found(r"\.agent-btn \.s\{([^}]*)\}", _CSS).group(1))
        self.assertNotIn("overflow", found(r"\.agents\{([^}]*)\}", _CSS).group(1))

    def test_every_box_has_a_drawer_with_why_evidence_permission_and_fix(self) -> None:
        for k, node in enumerate(self.view_ids()):
            with self.subTest(node):
                template = self.doc.find("template", id=f"d-{k}")
                headings = [h.text() for h in template.find_all("h3")]
                self.assertTrue(template.find_all(class_="kind"))
                self.assertIn("WHY", headings)
                self.assertTrue("FIX" in headings or template.find_all(class_="nofix"))
                self.doc.find(data_n=str(k))

    def test_a_box_and_its_info_button_both_trace_and_open_details(self) -> None:
        boxes = self.doc.find_all("div", class_="box")
        self.assertEqual(len(boxes), len(self.view_ids()))
        for box in boxes:
            k = box.attrs["data-n"]
            with self.subTest(box=k):
                self.assertEqual(box.attrs["id"], f"n-{k}")
                self.assertEqual(len(box.find_all("button", data_hit=k)), 1)
                info = box.find("button", data_info=k)
                self.assertTrue(info.attrs["aria-label"].startswith("Details: "))
        # Every permission box has an info button too, for its data box.
        for perm in self.doc.find_all("div", class_="perm"):
            self.assertTrue(perm.find_all("button", data_info=perm.attrs["data-p"]))
        script = self.script()
        start = script.index("A box traces its lineage and opens its details")
        hit = script[start : script.index('all("[data-info]")', start)]
        self.assertIn("{ sel: k, info: k }", hit)
        self.assertIn("S.info >= 0 ? document.getElementById", script)

    def test_info_buttons_have_44px_hit_areas(self) -> None:
        rule = found(r"\.info\{([^}]*)\}", _CSS).group(1)
        self.assertIn("width:44px", rule)
        self.assertIn("height:44px", rule)
        self.assertTrue(self.doc.find_all("span", class_="ic"))

    def test_toolbar_stays_on_one_line(self) -> None:
        self.assertIn("flex-wrap:nowrap", found(r"\.toolbar\{([^}]*)\}", _CSS).group(1))

    def test_hash_changes_update_the_page(self) -> None:
        self.assertIn('addEventListener("hashchange"', self.script())

    def test_theme_toggle_is_in_the_header(self) -> None:
        theme = self.doc.find(id="theme")  # exactly one
        self.assertIn("header", [a.tag for a in theme.ancestors()])

    def test_drawer_says_which_sharing_applies(self) -> None:
        details = self.map["details"]
        self.assertIn(
            "without sharing when Close_Case calls it", details["apex:CaseNoteWriter"]["why"]
        )
        self.assertIn(["No sharing", "red"], details["apex:CustomerLookup"]["chips"])
        self.assertIn(["With sharing", "blue"], details["apex:CaseTagger"]["chips"])
        self.assertIn("record sharing still applies", details["apex:CaseTagger"]["why"])
        boxes = {b["id"]: b["modeText"] for b in self.map["logic"]}
        self.assertEqual(boxes["flow:Close_Case"], "Flow · system · no sharing")
        self.assertEqual(boxes["apex:LeadFinder"], "Apex · system · with sharing")
        self.assertEqual(boxes["flow:Review_Lead"], "Flow · default · unverified")
        evidence = [s["ev"] for s in details["flow:Close_Case"]["steps"]]
        self.assertIn("Close_Case.flow-meta.xml:48", evidence)

    def test_action_not_analyzed_has_a_box_and_a_drawer_split(self) -> None:
        # One box per target, whatever actions use it (D-044).
        action = "target:externalService:Shipping_Tracker"
        box = next(b for b in self.map["logic"] if b["id"] == action)
        self.assertEqual(
            (box["top"], box["title"], box["modeText"], box["mode"]),
            (
                "Orders › Track Order Shipment",
                "Shipping_Tracker",
                "External Service · not analyzed",
                "pos",
            ),
        )
        details = self.map["details"][action]
        self.assertEqual(
            details["known"],
            [
                "Agent: Order Help Agent",
                "Used by: Orders › Track Order Shipment",
                "Target: Shipping_Tracker",
                "Type: External Service · not analyzed",
            ],
        )
        self.assertEqual(
            details["unknown"],
            [
                "Which objects it reads, creates, edits or deletes",
                "Whether it sends data out of the org, and where to",
            ],
        )
        self.assertIn(["May leave the org", "grey"], details["chips"])
        template = self.doc.find("template", id=f"d-{self.view_ids().index(action)}")
        text = template.text()
        self.assertIn("WHAT’S KNOWN", text)
        self.assertIn("NOT ANALYZED", text)
        self.assertLess(text.index("NOT ANALYZED"), text.index("WHY"))
        # Readable everywhere: the drawer, R7; and no R1, since R7 covers it.
        self.assertEqual(details["title"], "Shipping_Tracker")
        mine = {f["rule"]: f for f in self.report["findings"] if f["subject"] == action}
        self.assertEqual(set(mine), {"R7"})
        self.assertEqual(mine["R7"]["title"], "Unresolved reach: External Service Shipping_Tracker")
        self.assertIn(
            "Used by 1 action in Orders: Orders › Track Order Shipment.", mine["R7"]["explanation"]
        )
        # The shared Any object: any grant may apply, for every operation.
        target = next(k["to"] for k in self.map["lines"] if k["from"] == action and "R" in k["ops"])
        self.assertEqual(target, NOT_ANALYZED_OBJECT)
        perm = next(p for p in self.map["permissions"] if p["for"] == target)
        group = perm["groups"][0]
        self.assertEqual([r["label"] for r in group["rows"]], ["Read", "Create", "Edit", "Delete"])
        self.assertEqual(
            group["note"], "Any grant may apply in user mode; none limits it in system mode."
        )

    def test_footer_lists_one_line_per_target_then_each_other_site(self) -> None:
        self.assertEqual(
            self.map["unresolvedLines"],
            [
                {
                    "where": "External Service, not analyzed: 1 target, 1 step —",
                    "what": "in Order_Help_Agent_v1.genAiPlannerBundle: Shipping_Tracker ×1 (line 24)",
                },
                {"where": "RecordSearch.cls:33", "what": "query built at runtime"},
            ],
        )
        footer = self.doc.find("section", class_="fixes").text()
        self.assertIn(
            "External Service, not analyzed: 1 target, 1 step — in "
            "Order_Help_Agent_v1.genAiPlannerBundle: Shipping_Tracker ×1 (line 24)",
            footer,
        )
        # The full reasons stay in the drawers, not the footer.
        self.assertNotIn("so this step is treated as able to", footer)

    def test_leaves_the_org_filter_includes_possible_sends(self) -> None:
        ids = self.view_ids()
        edges = json.loads(self.doc.find("script", id="view-data").text())["edges"]
        maybe = [e for e in edges if ids[e["to"]] == UNKNOWN_DESTINATION]
        self.assertEqual(len(maybe), 1)
        # The filter keeps any line whose ops include "send": the possible send too.
        self.assertIn("send", maybe[0]["ops"])
        self.assertEqual(maybe[0]["mode"], "pos")
        self.assertIn('S.out && e.ops.indexOf("send") < 0', self.script())
        box = self.doc.find("div", id=f"n-{ids.index(UNKNOWN_DESTINATION)}")
        self.assertIn("maybe", box.classes)
        self.assertIn("MAY LEAVE THE ORG", box.text())
        self.assertIn(".box.maybe{border-style:dashed", _CSS)

    def test_permission_states_show_every_use(self) -> None:
        rows = {
            p["for"]: [(r["label"], r["text"]) for g in p["groups"] for r in g["rows"]]
            for p in self.map["permissions"]
        }
        self.assertEqual(
            rows["object:Case"],
            [
                ("Read", "User mode ×1 · bypassed ×4"),
                ("Create", "Never used · remove"),
                ("Edit", "Bypassed ×3 · not needed"),
                ("Delete", "Bypassed ×1 · not needed"),
            ],
        )
        self.assertEqual(rows["object:Lead"], [("Read", "Kept (Review_Lead) · bypassed ×1")])
        self.assertEqual(
            rows["endpoint:namedCredential:Billing_API"], [("Send", "No permission governs it")]
        )

    def test_fix_cards_are_ordered_by_severity_and_select_a_box(self) -> None:
        fixes = self.map["fixes"]
        self.assertEqual(len(fixes), 5)
        ranks = [("high", "medium", "low", "info").index(f["severity"]) for f in fixes]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(
            [f["title"] for f in fixes],
            [
                "Stop CustomerLookup sending Contact data out",
                "Make Close_Case respect permissions",
                "Review External Service Shipping_Tracker by hand",
                "Restrict RecordSearch’s runtime query",
                "Move the system-mode writers to user mode",
            ],
        )
        goes = [
            int(b.attrs["data-go"]) for b in self.doc.find_all("button") if "data-go" in b.attrs
        ]
        self.assertEqual(len(goes), 5)
        self.assertTrue(all(k >= 0 for k in goes))

    def test_footer_marks_synthetic_data_and_lists_every_rule(self) -> None:
        text = visible_text(self.page)
        self.assertIn("Lab Agent and Order Help Agent are synthetic", text)
        self.assertIn("Rules R4 and R5 need blast-radius.config.json", text)
        for rule in self.report["scope"]["rules"]:
            self.assertIn(f"{rule['rule']} {rule['name']}", text)
        self.assertIn("Not affiliated with or endorsed by Salesforce", text)

    def test_meaning_is_never_carried_by_colour_alone(self) -> None:
        for line in self.map["lines"]:
            if line["kind"] == "data":
                self.assertRegex(line["aria"], r"in (system|user) mode|can’t be resolved")
        for box in self.map["logic"]:
            self.assertRegex(
                box["modeText"], r"system|user mode|unverified|runtime|resolved|mixed|not analyzed"
            )
        # The lines draw no text of their own.
        self.assertFalse(self.doc.find("svg", class_="lines").find_all("text"))

    def test_every_operation_has_an_icon(self) -> None:
        self.assertEqual(set(ICONS), {"R", "C", "U", "D", "send"})

    def test_legend_and_map_draw_the_same_glyphs(self) -> None:
        """Both use class "glyph"; the Read glyph's pupil is the only non-path shape.

        tests/test_glyphs_browser.py checks in a browser that each shape is visible.
        """
        shapes = {
            e.tag for icon in ICONS.values() for e in parse(icon).iter() if e.tag != "#document"
        }
        self.assertEqual(shapes, {"path", "circle"})
        self.assertTrue(parse(ICONS["R"]).find_all("circle", class_="pupil"))
        legend = self.doc.find("div", class_="legend")
        self.assertEqual(len(legend.find_all("svg", class_="glyph")), len(ICONS))
        self.assertTrue(self.doc.find_all("g", class_="glyph"))


class ThemeTests(unittest.TestCase):
    """Light by default, dark as in the design; both pass WCAG AA."""

    @staticmethod
    def tokens() -> tuple[dict[str, str], dict[str, str]]:
        light = dict(
            re.findall(r"--([\w-]+):([^;}]+)", found(r":root\{(.*?)\}", _CSS, re.S).group(1))
        )
        dark_block = found(r"html\[data-theme=dark\]\{(.*?)\}", _CSS, re.S).group(1)
        return light, {**light, **dict(re.findall(r"--([\w-]+):([^;}]+)", dark_block))}

    @staticmethod
    def rgb(value: str, over: str) -> tuple[float, ...]:
        value = value.strip()
        if value.startswith("#"):
            return tuple(int(value[i : i + 2], 16) for i in (1, 3, 5))
        r, g, b, a = (
            float(x) for x in found(r"rgba\((\d+),(\d+),(\d+),([\d.]+)\)", value).groups()
        )
        base = ThemeTests.rgb(over, over)
        return tuple(a * c + (1 - a) * o for c, o in zip((r, g, b), base, strict=True))

    @staticmethod
    def contrast(a: tuple[float, ...], b: tuple[float, ...]) -> float:
        def lum(c: tuple[float, ...]) -> float:
            def ch(x: float) -> float:
                x /= 255
                return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4

            r, g, bb = (ch(x) for x in c)
            return 0.2126 * r + 0.7152 * g + 0.0722 * bb

        high, low = sorted((lum(a), lum(b)), reverse=True)
        return (high + 0.05) / (low + 0.05)

    def test_light_is_the_default(self) -> None:
        _, page = scan_sample()
        self.assertIn('<html lang="en" data-theme="light">', page)
        self.assertIn('"theme=" + S.theme', page)

    def test_both_themes_pass_wcag_aa(self) -> None:
        text = [
            ("text", "surface"),
            ("text2", "surface"),
            ("text3", "surface"),
            ("text2", "bg"),
            ("text3", "bg"),
            ("text2", "box"),
            ("text3", "box"),
            ("red-text", "box"),
            ("orange-text", "box"),
            ("blue-text", "box"),
            ("grey-text", "box"),
            ("off-sub", "surface"),
            ("on-fg", "on-bg"),
            ("on-sub", "on-bg"),
            ("red-text", "red-bg"),
            ("orange-text", "orange-bg"),
            ("blue-text", "blue-bg"),
            ("grey-text", "grey-bg"),
            ("green-text", "green-bg"),
            ("nofix", "nofix-bg"),
            ("av-fg", "av-bg"),
            ("av-blue", "av-bg"),
            ("av-dark-fg", "av-dark-bg"),
            ("text", "chip"),
        ]
        graphics = [
            ("red", "bg"),
            ("orange", "bg"),
            ("blue", "bg"),
            ("pos", "bg"),
            ("struct", "bg"),
            ("sel", "surface"),
            ("focus", "surface"),
            ("num", "surface"),
        ]
        for name, theme in zip(("light", "dark"), self.tokens(), strict=True):
            for pairs, need in ((text, 4.5), (graphics, 3.0)):
                for fg, bg in pairs:
                    with self.subTest(theme=name, fg=fg, bg=bg):
                        back = self.rgb(theme[bg], theme["surface"])
                        ratio = self.contrast(self.rgb(theme[fg], theme["surface"]), back)
                        self.assertGreaterEqual(ratio, need)


if __name__ == "__main__":
    unittest.main()
