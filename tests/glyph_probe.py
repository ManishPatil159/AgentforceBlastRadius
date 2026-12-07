"""Read the computed stroke and fill of every operation glyph's shapes in a report.

Run by tests/test_glyphs_browser.py in a child process, because Playwright's event
loop uses local sockets that the test suite's network guard refuses. The browser
context is offline, and the page itself allows no connections (its CSP).

    python tests/glyph_probe.py <report.html> <chrome executable>

Prints JSON: theme -> one entry per shape, in document order.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

_READ_SHAPES = """() => {
  const shown = (colour, opacity) =>
    !!colour && colour !== "none" && colour !== "transparent" &&
    !/rgba\\(.*,\\s*0\\)$/.test(colour) && parseFloat(opacity) > 0;
  const out = [];
  const places = [["legend", ".legend .glyph"], ["map", ".lines .ic .glyph"]];
  for (const [where, selector] of places) {
    document.querySelectorAll(selector).forEach((glyph, index) => {
      glyph.querySelectorAll("path, circle, ellipse, rect, line, polyline, polygon")
        .forEach((shape) => {
          const style = getComputedStyle(shape);
          const stroked = shown(style.stroke, style.strokeOpacity) &&
            parseFloat(style.strokeWidth) > 0;
          const filled = shown(style.fill, style.fillOpacity);
          out.push({
            where, glyph: index, tag: shape.tagName.toLowerCase(),
            cls: shape.getAttribute("class") || "", stroke: style.stroke,
            fill: style.fill, stroked, filled,
          });
        });
    });
  }
  return out;
}"""


def main() -> int:
    page_path, chrome = Path(sys.argv[1]).resolve(), sys.argv[2]
    found = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        try:
            for theme in ("light", "dark"):
                context = browser.new_context(offline=True)
                page = context.new_page()
                page.goto(f"{page_path.as_uri()}#theme={theme}")
                page.wait_for_function(f"document.documentElement.dataset.theme === '{theme}'")
                found[theme] = page.evaluate(_READ_SHAPES)
                context.close()
        finally:
            browser.close()
    sys.stdout.write(json.dumps(found) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
