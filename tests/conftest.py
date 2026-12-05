"""Test-wide setup: golden-file updates, a network guard for every test, and the
sample scanned once per session."""

from __future__ import annotations

import functools
import json
import os
import socket
import tempfile
import unittest
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

import pytest

from blast_radius.pipeline import REPORT_HTML, REPORT_JSON, scan

UPDATE_GOLDEN = "BLAST_RADIUS_UPDATE_GOLDEN"
REPOSITORY = Path(__file__).resolve().parents[1]
SAMPLE_SNAPSHOT = REPOSITORY / "samples" / "vulnerable-org" / "snapshot"
SAMPLE_CONFIG = REPOSITORY / "samples" / "vulnerable-org" / "blast-radius.config.json"
SAMPLE_AS_OF = "2026-12-01"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--update-golden",
        action="store_true",
        help="rewrite tests/golden/ from the current output; review the diff like code",
    )
    parser.addoption(
        "--fast",
        action="store_true",
        help="skip the performance tests (never in CI, where they always run)",
    )


FAST = "BLAST_RADIUS_FAST"


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("--update-golden"):
        os.environ[UPDATE_GOLDEN] = "1"
    if config.getoption("--fast"):
        os.environ[FAST] = "1"


def skip_unless_ci(reason: str) -> NoReturn:
    """Skip on a developer machine that lacks something; fail in CI, which must have it.

    GitHub Actions sets ``CI=true``. A test that can't run there is a broken check, not
    a skipped one.
    """
    if os.environ.get("CI"):
        raise AssertionError(f"{reason}; CI must be able to run this test")
    raise unittest.SkipTest(reason)


def _refuse(*_: object, **__: object) -> None:
    raise AssertionError("a test tried to use the network")


@pytest.fixture(autouse=True, scope="session")
def no_network() -> Iterator[None]:
    """No test may open a network connection or resolve a host name.

    Session-scoped, so it also covers scans run in ``setUpClass``.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", _refuse)
        patch.setattr(socket.socket, "connect_ex", _refuse)
        patch.setattr(socket, "create_connection", _refuse)
        patch.setattr(socket, "getaddrinfo", _refuse)
        yield


@dataclass(frozen=True)
class SampleScan:
    """One scan of the sample: the files it wrote, as bytes, so no test can change them."""

    report_json: bytes
    report_html: bytes
    logic_json: bytes

    def report(self) -> dict[str, Any]:
        """A fresh copy of the report, safe to change."""
        report: dict[str, Any] = json.loads(self.report_json)
        return report

    def page(self) -> str:
        """The HTML report."""
        return self.report_html.decode("utf-8")


@functools.cache
def sample_scan(with_config: bool = False) -> SampleScan:
    """The sample scanned once per test session, with or without its config.

    Tests that only read the result share it; a test that changes the inputs scans its
    own copy. ``unittest`` classes call this from ``setUpClass``, since a TestCase
    can't take fixtures as arguments; :func:`sample` is the same scan as a fixture.
    """
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder)
        scan(SAMPLE_SNAPSHOT, out, SAMPLE_AS_OF, SAMPLE_CONFIG if with_config else None)
        return SampleScan(
            (out / REPORT_JSON).read_bytes(),
            (out / REPORT_HTML).read_bytes(),
            (out / "work" / "facts" / "logic.json").read_bytes(),
        )


@pytest.fixture(scope="session")
def sample() -> SampleScan:
    """The sample's scan, shared by the whole session."""
    return sample_scan()
