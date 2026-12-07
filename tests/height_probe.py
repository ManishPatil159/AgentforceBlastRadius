"""Measure a report page's height at a 1440 px wide window.

Run by tests/test_page_height.py in a child process, because Playwright's event loop
uses local sockets that the test suite's network guard refuses. The browser context is
offline, and the page itself allows no connections (its CSP).

    python tests/height_probe.py <report.html> <chrome executable>

Prints the page's scroll height in CSS pixels.
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

WIDTH = 1440


def main() -> int:
    page_path, chrome = Path(sys.argv[1]).resolve(), sys.argv[2]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        try:
            context = browser.new_context(offline=True, viewport={"width": WIDTH, "height": 900})
            page = context.new_page()
            page.goto(page_path.as_uri())
            page.wait_for_load_state("load")
            height = page.evaluate("document.documentElement.scrollHeight")
        finally:
            browser.close()
    sys.stdout.write(f"{height}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
