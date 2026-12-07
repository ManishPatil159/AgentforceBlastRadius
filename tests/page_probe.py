"""Drive a report page in a browser and report what it shows, for the browser tests.

Run by tests/test_page_browser.py in a child process, because Playwright's event loop
uses local sockets that the test suite's network guard refuses. The browser context is
offline, and the page itself allows no connections (its CSP).

    python tests/page_probe.py <report.html> <chrome executable> <scenario>

Scenarios: ``drawer`` (open a box's details at the bottom of the map), ``ops`` (trace an
operation from a line's icon, then filter by one from the legend), ``toggle`` (expand
and collapse a group box). Prints JSON.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

VISIBLE = ".canvas:not([hidden])"
_STATE = """() => {
  const V = JSON.parse(document.getElementById("view-data").textContent);
  const shown = (sel) => [...document.querySelectorAll(sel)].filter((el) => !el.closest("[hidden]"));
  return {
    hash: decodeURIComponent(location.hash),
    lines: shown(".canvas:not([hidden]) .ln").filter((el) => !el.classList.contains("dim"))
      .map((el) => V.edges[+el.getAttribute("data-e")]).map((e) => ({ to: V.ids[e.to], from: V.ids[e.from], ops: e.ops })),
    agents: shown(".canvas:not([hidden]) .box.agent").filter((el) => !el.classList.contains("dim"))
      .map((el) => V.ids[+el.getAttribute("data-n")]),
    maybeLines: shown(".canvas:not([hidden]) .ln.maybe")
      .map((el) => V.edges[+el.getAttribute("data-e")]).map((e) => ({ to: V.ids[e.to], from: V.ids[e.from] })),
    onLines: shown(".canvas:not([hidden]) .ln").filter((el) => !el.classList.contains("dim") && !el.classList.contains("maybe"))
      .map((el) => V.edges[+el.getAttribute("data-e")]).map((e) => ({ to: V.ids[e.to], from: V.ids[e.from] })),
    maybeBoxes: shown(".canvas:not([hidden]) .box.maybe").map((el) => V.ids[+el.getAttribute("data-n")]),
    status: [...document.querySelectorAll(".status .live > span")].filter((el) => !el.hidden).map((el) => el.id),
    statusText: document.querySelector(".status .live").innerText,
    layout: document.querySelector(".canvas:not([hidden])").getAttribute("data-layout"),
  };
}"""


def drawer(page: Page) -> dict[str, Any]:
    canvas = page.locator(VISIBLE)
    bottom = canvas.evaluate("(el) => el.getBoundingClientRect().bottom + window.scrollY")
    page.evaluate(f"window.scrollTo(0, {bottom} - window.innerHeight + 40)")
    boxes = page.locator(f"{VISIBLE} .box.data")
    tops = [(boxes.nth(i).bounding_box() or {"y": 0.0})["y"] for i in range(boxes.count())]
    last = tops.index(max(tops))
    boxes.nth(last).locator(".info").click()
    page.wait_for_timeout(200)
    return {
        "scrollY": page.evaluate("window.scrollY"),
        "innerHeight": page.evaluate("window.innerHeight"),
        "drawer": page.evaluate(
            "(() => { const d = document.getElementById('drawer'); const r = d.getBoundingClientRect();"
            " return { hidden: d.hidden, top: r.top, bottom: r.bottom, scrollTop: d.scrollTop,"
            " title: d.querySelector('h2').textContent }; })()"
        ),
    }


def ops(page: Page) -> dict[str, Any]:
    found: dict[str, Any] = {}
    icon = page.locator(
        f'{VISIBLE} .icons [data-icop="D"][aria-label="Trace Delete on Case"]'
    ).first
    icon.click()
    found["trace"] = page.evaluate(_STATE)
    found["tracePressed"] = icon.get_attribute("aria-pressed")
    found["hit"] = page.locator(f"{VISIBLE} .ichits rect").first.evaluate(
        "(el) => [+el.getAttribute('width'), +el.getAttribute('height')]"
    )
    page.keyboard.press("Escape")
    found["cleared"] = page.evaluate(_STATE)
    icon.focus()
    page.keyboard.press("Enter")
    found["keyboard"] = page.evaluate(_STATE)
    page.keyboard.press("Escape")
    legend = page.locator('[data-lop="D"]')
    legend.click()
    found["legend"] = page.evaluate(_STATE)
    found["legendPressed"] = legend.get_attribute("aria-pressed")
    box = legend.bounding_box()
    found["legendSize"] = [box["width"], box["height"]] if box else None
    page.locator("#st-op .clear-all").click()
    found["legendCleared"] = page.evaluate(_STATE)
    return found


def toggle(page: Page) -> dict[str, Any]:
    found: dict[str, Any] = {}
    button = page.locator(f"{VISIBLE} [data-toggle]").first
    found["before"] = page.evaluate(_STATE)
    found["expandedBefore"] = button.get_attribute("aria-expanded")
    button.click()
    found["open"] = page.evaluate(_STATE)
    page.locator(f"{VISIBLE} [data-toggle]").first.click()
    found["closed"] = page.evaluate(_STATE)
    return found


def main() -> int:
    page_path, chrome, scenario = Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        try:
            context = browser.new_context(offline=True, viewport={"width": 1440, "height": 900})
            page = context.new_page()
            page.goto(page_path.as_uri())
            page.wait_for_load_state("load")
            result = {"drawer": drawer, "ops": ops, "toggle": toggle}[scenario](page)
        finally:
            browser.close()
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
