"""Shared fixtures: one frozen fabric snapshot per scenario, shared by the agent and the oracle."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")

from noc.simulator import build_snapshot  # noqa: E402


@pytest.fixture(scope="session")
def snapshot_db(tmp_path_factory):
    """Factory: snapshot_db("link_down") -> Path to a DB frozen at the final tick (built once per session)."""
    root: Path = tmp_path_factory.mktemp("fabric")
    cache: dict[str, Path] = {}

    def _get(scenario: str) -> Path:
        if scenario not in cache:
            cache[scenario] = build_snapshot(root / f"{scenario}.db", scenario)
        return cache[scenario]

    return _get
