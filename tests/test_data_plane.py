"""Deterministic checks for the simulator, tools and oracle. No LLM involved."""
from __future__ import annotations

import sqlite3

import pytest

from evals.oracle import ORACLES
from noc.scenarios import SCENARIOS
from noc.simulator import build_snapshot, stale_path
from noc.tools import NocTools

EXPECTED_ALERT_KINDS = {
    "healthy": set(),
    "link_down": {"link_down", "bgp_down"},  # BGP drops with the link
    "overheating": {"high_temperature"},
    "crc_errors": {"crc_errors"},
}


def _dump(db) -> list:
    conn = sqlite3.connect(db)
    rows = []
    for table in ("devices", "interfaces", "links", "bgp_sessions", "alerts", "device_history"):
        rows += conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
    conn.close()
    return rows


def test_every_scenario_has_expected_alerts():
    assert set(SCENARIOS) == set(EXPECTED_ALERT_KINDS)


@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_same_seed_same_state(tmp_path, scenario):
    a = build_snapshot(tmp_path / "a.db", scenario)
    b = build_snapshot(tmp_path / "b.db", scenario)
    assert _dump(a) == _dump(b)


@pytest.mark.parametrize("scenario,kinds", EXPECTED_ALERT_KINDS.items())
def test_scenario_raises_expected_alerts(tmp_path, scenario, kinds):
    db = build_snapshot(tmp_path / "s.db", scenario)
    active = NocTools(db).get_active_alerts()["active_alerts"]
    assert {a["kind"] for a in active} == kinds


@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_stale_snapshot_is_pre_fault(tmp_path, scenario):
    db = build_snapshot(tmp_path / "s.db", scenario)
    assert NocTools(stale_path(db)).get_active_alerts()["active_alerts"] == []


def test_oracles(tmp_path):
    healthy = build_snapshot(tmp_path / "ok.db", "healthy")
    assert ORACLES["active_alerts"](healthy) == "There are no active alerts; the fabric is healthy."
    assert ORACLES["links_down"](healthy).startswith("No fabric links are down")

    link_down = build_snapshot(tmp_path / "ld.db", "link_down")
    assert "leaf-02 Ethernet1/49 <-> spine-01 Ethernet1/2" in ORACLES["links_down"](link_down)

    hot = build_snapshot(tmp_path / "hot.db", "overheating")
    assert ORACLES["hottest_switch"](hot) == "The hottest switch is spine-02 at 88.0 C."

    crc = build_snapshot(tmp_path / "crc.db", "crc_errors")
    assert "leaf-01 Ethernet1/50 CRC errors increasing" in ORACLES["active_alerts"](crc)


def test_oracle_matches_tools(tmp_path):
    """The oracle (raw SQL) and the agent's tools must agree on the facts."""
    db = build_snapshot(tmp_path / "hot.db", "overheating")
    devices = NocTools(db).get_device_health()["devices"]
    hottest = max((d for d in devices if d["role"] != "server"), key=lambda d: d["temp_c"])
    assert ORACLES["hottest_switch"](db) == f"The hottest switch is {hottest['name']} at {hottest['temp_c']:.1f} C."
