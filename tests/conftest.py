"""Test-wide setup: golden-file updates and a network guard for every test."""

from __future__ import annotations

import os
import socket
import unittest
from collections.abc import Iterator
from typing import NoReturn

import pytest

UPDATE_GOLDEN = "BLAST_RADIUS_UPDATE_GOLDEN"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--update-golden",
        action="store_true",
        help="rewrite tests/golden/ from the current output; review the diff like code",
    )


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("--update-golden"):
        os.environ[UPDATE_GOLDEN] = "1"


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
