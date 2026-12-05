"""Every operation glyph's shapes are visible in a real browser, in both themes.

The legend and the map draw the same glyphs: paths stroked, the eye's pupil filled,
in one colour per glyph. A shape with neither a stroke nor a fill (an empty outline,
as the map's pupil once was) fails here, which a CSS text check can't catch.

Uses Playwright with the installed Chrome (found like scripts/build_showcase.py
finds it); it skips when Chrome isn't installed, and fails instead in CI.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from build_showcase import find_chrome
from conftest import sample_scan, skip_unless_ci

from blast_radius.pipeline import REPORT_HTML

REPOSITORY = Path(__file__).resolve().parents[1]
SNAPSHOT = REPOSITORY / "samples" / "vulnerable-org" / "snapshot"
PROBE = Path(__file__).with_name("glyph_probe.py")


class GlyphRenderingTests(unittest.TestCase):
    shapes: dict[str, list[dict[str, Any]]]

    @classmethod
    def setUpClass(cls) -> None:
        try:
            chrome = find_chrome(None)
        except SystemExit as missing:
            skip_unless_ci(f"no Chrome for the browser check: {missing}")
        with tempfile.TemporaryDirectory() as out:
            (Path(out) / REPORT_HTML).write_bytes(sample_scan().report_html)
            done = subprocess.run(  # noqa: S603 - this interpreter, a fixed script, a local file
                [sys.executable, str(PROBE), str(Path(out) / REPORT_HTML), chrome],
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        if done.returncode != 0:
            raise AssertionError(f"glyph probe failed:\n{done.stderr[-2000:]}")
        cls.shapes = json.loads(done.stdout)

    def test_every_glyph_shape_has_a_visible_stroke_or_fill(self) -> None:
        for theme, shapes in self.shapes.items():
            for place in ("legend", "map"):
                mine = [s for s in shapes if s["where"] == place]
                self.assertTrue(mine, f"{theme}: no glyphs found in the {place}")
                for shape in mine:
                    with self.subTest(
                        theme=theme, place=place, glyph=shape["glyph"], tag=shape["tag"]
                    ):
                        self.assertTrue(
                            shape["stroked"] or shape["filled"],
                            f"invisible: stroke {shape['stroke']}, fill {shape['fill']}",
                        )

    def test_the_pupil_is_solid_and_matches_its_glyph_in_both_places(self) -> None:
        for theme, shapes in self.shapes.items():
            for place in ("legend", "map"):
                pupils = [s for s in shapes if s["where"] == place and s["cls"] == "pupil"]
                self.assertTrue(pupils, f"{theme}: no Read glyph in the {place}")
                for pupil in pupils:
                    outline = next(
                        s
                        for s in shapes
                        if (s["where"], s["glyph"], s["tag"]) == (place, pupil["glyph"], "path")
                    )
                    with self.subTest(theme=theme, place=place, glyph=pupil["glyph"]):
                        self.assertTrue(pupil["filled"])
                        self.assertFalse(pupil["stroked"])
                        self.assertEqual(pupil["fill"], outline["stroke"])
                        self.assertTrue(outline["stroked"])
                        self.assertFalse(outline["filled"])


if __name__ == "__main__":
    unittest.main()
