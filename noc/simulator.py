"""Deterministic telemetry simulator.

`Simulator(db_path, scenario, seed).run(ticks)` produces the same database
for the same (seed, scenario, ticks). This is what makes golden answers reproducible.
"""
from __future__ import annotations

import random
import sqlite3
from pathlib import Path

from noc import alerts, scenarios, store
from noc.topology import DEVICES, LINKS, NUM_LEAVES, SERVERS_PER_LEAF

DEFAULT_SEED = 7
DEFAULT_TICKS = 20

# Baseline ranges per role: (cpu, mem, temp)
_BASE = {
    "spine": ((20, 35), (40, 55), (42, 50)),
    "leaf": ((25, 40), (45, 60), (42, 50)),
    "server": ((30, 60), (50, 75), (50, 60)),
}
_UTIL_BASE = {"fabric": (25, 55), "access": (10, 40)}

# Each leaf advertises its loopback + one subnet per server.
_PREFIXES_PER_LEAF = 1 + SERVERS_PER_LEAF


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


class Simulator:
    def __init__(self, db_path: str | Path, scenario: str = "healthy", seed: int = DEFAULT_SEED):
        if scenario not in scenarios.SCENARIOS:
            raise ValueError(f"unknown scenario {scenario!r}; choose from {sorted(scenarios.SCENARIOS)}")
        self.db_path = Path(db_path)
        self.scenario = scenario
        self.seed = seed
        self.rng = random.Random(seed)
        self.tick = -1
        self.links = LINKS
        self.roles = {d.name: d.role for d in DEVICES}

        # Per-device baselines, then live values (mean-reverting random walk around them).
        self.baseline: dict[str, dict[str, float]] = {}
        self.devices: dict[str, dict[str, float]] = {}
        for d in DEVICES:
            (c_lo, c_hi), (m_lo, m_hi), (t_lo, t_hi) = _BASE[d.role]
            base = {
                "cpu_pct": self.rng.uniform(c_lo, c_hi),
                "mem_pct": self.rng.uniform(m_lo, m_hi),
                "temp_c": self.rng.uniform(t_lo, t_hi),
            }
            self.baseline[d.name] = base
            self.devices[d.name] = {k: round(v, 1) for k, v in base.items()}

        self.util_baseline = {l.id: self.rng.uniform(*_UTIL_BASE[l.kind]) for l in LINKS}
        self.link_util: dict[str, float] = {l.id: round(v, 1) for l, v in zip(LINKS, self.util_baseline.values())}
        self.link_status: dict[str, str] = {l.id: "up" for l in LINKS}

        self.interfaces: dict[tuple[str, str], dict] = {}
        for l in LINKS:
            for dev, ifn in ((l.a_device, l.a_interface), (l.b_device, l.b_interface)):
                self.interfaces[(dev, ifn)] = {"in_errors": 0, "crc_errors": 0}
        self.prev_crc: dict[tuple[str, str], int] = {}

        self.bgp: dict[tuple[str, str], dict] = {}
        for l in LINKS:
            if l.kind == "fabric":
                self.bgp[(l.a_device, l.b_device)] = {"state": "Established"}
                self.bgp[(l.b_device, l.a_device)] = {"state": "Established"}

        self.conn = store.connect(self.db_path)
        store.init_db(self.conn)
        store.set_meta(self.conn, "seed", seed)
        store.set_meta(self.conn, "scenario", scenario)
        store.set_meta(self.conn, "fault_tick", scenarios.FAULT_TICK)
        self.conn.commit()

    # ---- helpers used by scenarios -------------------------------------------------
    def set_bgp(self, a: str, b: str, state: str) -> None:
        self.bgp[(a, b)]["state"] = state
        self.bgp[(b, a)]["state"] = state

    # ---- simulation ------------------------------------------------------------------
    def _walk(self, current: float, base: float, sd: float, lo: float, hi: float) -> float:
        return round(_clamp(current + 0.3 * (base - current) + self.rng.gauss(0, sd), lo, hi), 1)

    def step(self) -> int:
        self.tick += 1
        self.prev_crc = {k: v["crc_errors"] for k, v in self.interfaces.items()}

        # 1. Baseline random walk.
        for name, d in self.devices.items():
            b = self.baseline[name]
            d["cpu_pct"] = self._walk(d["cpu_pct"], b["cpu_pct"], 2.0, 1, 100)
            d["mem_pct"] = self._walk(d["mem_pct"], b["mem_pct"], 0.8, 1, 100)
            d["temp_c"] = self._walk(d["temp_c"], b["temp_c"], 0.6, 20, 110)
        for l in self.links:
            self.link_util[l.id] = self._walk(self.link_util[l.id], self.util_baseline[l.id], 2.5, 0, 80)
        for sess in self.bgp.values():
            sess["state"] = "Established"
        for lid in self.link_status:
            self.link_status[lid] = "up"

        # 2. Fault injection.
        scenarios.apply(self.scenario, self, self.tick)

        # 3. Derived state: a down link carries no traffic.
        for lid, status in self.link_status.items():
            if status == "down":
                self.link_util[lid] = 0.0

        # 4. Alerts + persist.
        self._write(alerts.evaluate(self))
        return self.tick

    def run(self, ticks: int = DEFAULT_TICKS, stale_copy: str | Path | None = None) -> Path:
        """Run `ticks` ticks. If `stale_copy` is given, snapshot the DB just before the fault."""
        for _ in range(ticks):
            self.step()
            if stale_copy is not None and self.tick == scenarios.FAULT_TICK - 1:
                store.copy_db(self.conn, stale_copy)
        return self.db_path

    def close(self) -> None:
        self.conn.close()

    # ---- persistence -----------------------------------------------------------------
    def _prefixes_received(self, device: str, neighbor: str) -> int:
        if self.bgp[(device, neighbor)]["state"] != "Established":
            return 0
        if self.roles[device] == "leaf":  # from a spine: every other leaf's prefixes + spine loopback
            return (NUM_LEAVES - 1) * _PREFIXES_PER_LEAF + 1
        return _PREFIXES_PER_LEAF  # spine receives one leaf's prefixes

    def _write(self, conditions: list[alerts.Condition]) -> None:
        c: sqlite3.Connection = self.conn
        t = self.tick
        with c:
            c.execute("DELETE FROM devices")
            for d in DEVICES:
                v = self.devices[d.name]
                c.execute(
                    "INSERT INTO devices VALUES (?,?,?,?,?,?,?,?)",
                    (d.name, d.role, d.model, d.mgmt_ip, d.asn, v["cpu_pct"], v["mem_pct"], v["temp_c"]),
                )
                c.execute("INSERT INTO device_history VALUES (?,?,?,?,?)",
                          (t, d.name, v["cpu_pct"], v["mem_pct"], v["temp_c"]))

            c.execute("DELETE FROM links")
            c.execute("DELETE FROM interfaces")
            for l in self.links:
                status, util = self.link_status[l.id], self.link_util[l.id]
                c.execute("INSERT INTO links VALUES (?,?,?,?,?,?,?,?,?)",
                          (l.id, l.a_device, l.a_interface, l.b_device, l.b_interface,
                           l.speed_gbps, l.kind, status, util))
                for dev, ifn, peer, peer_if in (
                    (l.a_device, l.a_interface, l.b_device, l.b_interface),
                    (l.b_device, l.b_interface, l.a_device, l.a_interface),
                ):
                    ctr = self.interfaces[(dev, ifn)]
                    c.execute("INSERT INTO interfaces VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (dev, ifn, peer, peer_if, l.speed_gbps, l.kind, status, util,
                               ctr["in_errors"], ctr["crc_errors"]))
                    c.execute("INSERT INTO interface_history VALUES (?,?,?,?,?,?)",
                              (t, dev, ifn, status, util, ctr["crc_errors"]))

            c.execute("DELETE FROM bgp_sessions")
            for (dev, nbr), sess in self.bgp.items():
                remote_as = next(d.asn for d in DEVICES if d.name == nbr)
                c.execute("INSERT INTO bgp_sessions VALUES (?,?,?,?,?)",
                          (dev, nbr, remote_as, sess["state"], self._prefixes_received(dev, nbr)))

            active_keys = set()
            for cond in conditions:
                active_keys.add(cond.key)
                c.execute(
                    """INSERT INTO alerts(key, severity, kind, device, message, first_tick, last_tick, active)
                       VALUES (?,?,?,?,?,?,?,1)
                       ON CONFLICT(key) DO UPDATE SET severity=excluded.severity, message=excluded.message,
                         last_tick=excluded.last_tick,
                         first_tick=CASE WHEN alerts.active=1 THEN alerts.first_tick ELSE excluded.first_tick END,
                         active=1""",
                    (cond.key, cond.severity, cond.kind, cond.device, cond.message, t, t),
                )
            for (key,) in c.execute("SELECT key FROM alerts WHERE active = 1").fetchall():
                if key not in active_keys:
                    c.execute("UPDATE alerts SET active = 0 WHERE key = ?", (key,))
            store.set_meta(c, "tick", t)


def build_snapshot(
    db_path: str | Path,
    scenario: str,
    *,
    seed: int = DEFAULT_SEED,
    ticks: int = DEFAULT_TICKS,
) -> Path:
    """Build a frozen DB for (scenario, seed, ticks), plus `<name>.stale.db` from just before the fault."""
    db_path = Path(db_path)
    for p in (db_path, stale_path(db_path)):
        for suffix in ("", "-wal", "-shm"):
            Path(str(p) + suffix).unlink(missing_ok=True)
    sim = Simulator(db_path, scenario, seed)
    try:
        sim.run(ticks, stale_copy=stale_path(db_path))
    finally:
        sim.close()
    return db_path


def stale_path(db_path: str | Path) -> Path:
    p = Path(db_path)
    return p.with_name(p.stem + ".stale" + p.suffix)
