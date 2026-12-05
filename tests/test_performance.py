"""Performance: the layout and a scan stay fast, and the fast crossing counts stay exact.

The timed tests always run in CI. Locally, ``pytest --fast`` skips them.
"""

from __future__ import annotations

import itertools
import os
import random
import tempfile
import time
from pathlib import Path

import pytest
from conftest import FAST, SAMPLE_AS_OF, SAMPLE_SNAPSHOT, SampleScan

from blast_radius.pipeline import scan
from blast_radius.report.map import (
    Content,
    Link,
    _components,
    _cross,
    _inversions,
    _segments,
    count_crossings,
    layout,
)

LAYOUT_SECONDS = 5.0
SCAN_SECONDS = 2.0


def timed() -> None:
    """Skip a timed test only on a developer machine that asked for --fast."""
    if os.environ.get(FAST) and not os.environ.get("CI"):
        pytest.skip("--fast: timed tests skipped (they always run in CI)")


def synthetic_org(agents: int = 30, logic: int = 200, objects: int = 40) -> Content:
    """A made-up org: every agent's actions touch shared objects, so it is one big group."""
    names = [f"agent:A{i:02d}" for i in range(agents)]
    boxes = [f"apex:L{i:03d}" for i in range(logic)]
    data = [f"object:O{i:02d}" for i in range(objects)]
    agent_logic: dict[str, list[str]] = {a: [] for a in names}
    actions = {}
    for i, box in enumerate(boxes):
        agent = names[i % agents]
        agent_logic[agent].append(box)
        actions[box] = [(agent, "Topic", f"Action {i}")]
    modes = ("sys", "usr", "unv", "pos")
    links = {}
    for i, box in enumerate(boxes):
        for j in range(1 + i % 3):
            target = data[(i * 7 + j * 11) % objects]
            ops = ["R"] if j else ["U", "R"]
            links[(box, target)] = Link(box, target, [f"e{i}-{j}"], ops, modes[(i + j) % 4], [])
    used = sorted({target for _, target in links})
    content = Content(names, agent_logic, actions, boxes, {}, {}, used, list(links.values()))
    _components(content)
    return content


def test_synthetic_org_lays_out_quickly() -> None:
    timed()
    content = synthetic_org()
    assert len(set(content.component.values())) == 1
    start = time.perf_counter()
    found = layout(content, set(), {d: 2 for d in content.data})
    seconds = time.perf_counter() - start
    assert len(found["logic"]) == 200
    assert seconds < LAYOUT_SECONDS, f"30 agents, 200 logic boxes took {seconds:.1f} s"


def test_sample_scan_is_quick() -> None:
    timed()
    with tempfile.TemporaryDirectory() as out:
        start = time.perf_counter()
        scan(SAMPLE_SNAPSHOT, Path(out), SAMPLE_AS_OF)
        seconds = time.perf_counter() - start
    assert seconds < SCAN_SECONDS, f"the sample scan took {seconds:.1f} s"


def test_shared_sample_scan_keeps_its_crossings(sample: SampleScan) -> None:
    """The layout's speed-ups keep the sample's map as it was (D-039)."""
    assert sample.report()["map"]["crossings"] == 5


def test_fast_crossing_count_matches_every_segment_pair() -> None:
    rng = random.Random(7)  # noqa: S311 - seeded test data, not security
    for _ in range(50):
        lines = []
        for i in range(rng.randint(2, 12)):
            x0, y0 = rng.choice((0, 10, 20)), rng.randint(0, 9) * 10
            x1, y1 = rng.choice((30, 40, 50)), rng.randint(0, 9) * 10
            end = rng.choice((60, 70))
            points = [(x0, y0), (x1, y0), (x1, y1), (end, y1)]
            lines.append((f"g{i % 4}", [(float(x), float(y)) for x, y in points]))
        brute = sum(
            _cross(s1, s2)
            for (g1, p1), (g2, p2) in itertools.combinations(lines, 2)
            if g1 != g2
            for s1 in _segments(p1)
            for s2 in _segments(p2)
        )
        assert count_crossings(lines) == brute


def test_inversion_count_matches_every_pair() -> None:
    rng = random.Random(11)  # noqa: S311 - seeded test data, not security
    for _ in range(50):
        pairs = [(rng.randint(0, 6), rng.randint(0, 6)) for _ in range(rng.randint(0, 30))]
        brute = sum(
            (a1 - a2) * (b1 - b2) < 0 for (a1, b1), (a2, b2) in itertools.combinations(pairs, 2)
        )
        assert _inversions(pairs) == brute
