"""Measure every "Fix these first" card's text against the card, at 1440 px wide.

Run by tests/test_cards_browser.py in a child process, for the reason
tests/glyph_probe.py gives. The browser context is offline.

    python tests/card_probe.py <report.html> <chrome executable>

Prints JSON: one entry per card, with each line box of text that reaches past the
card's padding box, and whether the card itself scrolls sideways.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

WIDTH, HEIGHT = 1440, 900

_MEASURE = """() => Array.from(document.querySelectorAll(".fixes .card")).map((card, index) => {
  const box = card.getBoundingClientRect();
  const style = getComputedStyle(card);
  const left = box.left + parseFloat(style.borderLeftWidth);
  const right = box.right - parseFloat(style.borderRightWidth);
  const outside = [];
  const walker = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent.trim()) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const line of range.getClientRects()) {
      if (line.right > right + 0.5 || line.left < left - 0.5) {
        outside.push({text: node.textContent, left: line.left, right: line.right});
      }
    }
  }
  return {
    index, title: card.querySelector(".t").textContent, cardLeft: left, cardRight: right,
    scrolls: card.scrollWidth > card.clientWidth + 1, outside,
  };
})"""


def main() -> int:
    page_path, chrome = Path(sys.argv[1]).resolve(), sys.argv[2]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        try:
            context = browser.new_context(offline=True, viewport={"width": WIDTH, "height": HEIGHT})
            page = context.new_page()
            page.goto(page_path.as_uri())
            page.wait_for_selector(".fixes .card")
            found = page.evaluate(_MEASURE)
            context.close()
        finally:
            browser.close()
    sys.stdout.write(json.dumps(found) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
