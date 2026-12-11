"""Fault scenarios injected into the simulator.

Each scenario mutates the simulator's in-memory state every tick once
`tick >= FAULT_TICK`. Before that tick every scenario looks like `healthy`.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from noc.simulator import Simulator

FAULT_TICK = 10


def _healthy(sim: "Simulator", tick: int) -> None:
    return None


def _link_down(sim: "Simulator", tick: int) -> None:
    # leaf-02 Ethernet1/49 <-> spine-01 Ethernet1/2 goes down; BGP over it drops.
    link_id = "leaf-02:Ethernet1/49<->spine-01:Ethernet1/2"
    sim.link_status[link_id] = "down"
    sim.set_bgp("leaf-02", "spine-01", "Idle")


def _overheating(sim: "Simulator", tick: int) -> None:
    # spine-02 temperature ramps up by 6 C per tick and plateaus at 88 C.
    base = sim.baseline["spine-02"]["temp_c"]
    sim.devices["spine-02"]["temp_c"] = min(88.0, round(base + 6.0 * (tick - FAULT_TICK + 1), 1))


def _crc_errors(sim: "Simulator", tick: int) -> None:
    # A dirty optic on leaf-01 Ethernet1/50 (towards spine-02).
    iface = sim.interfaces[("leaf-01", "Ethernet1/50")]
    burst = sim.rng.randint(40, 120)
    iface["crc_errors"] += burst
    iface["in_errors"] += burst


SCENARIOS: dict[str, tuple[str, Callable[["Simulator", int], None]]] = {
    "healthy": ("Everything nominal.", _healthy),
    "link_down": ("leaf-02 <-> spine-01 fabric link down (BGP drops with it).", _link_down),
    "overheating": ("spine-02 temperature climbs to 88 C.", _overheating),
    "crc_errors": ("CRC errors incrementing on leaf-01 Ethernet1/50.", _crc_errors),
}


def apply(name: str, sim: "Simulator", tick: int) -> None:
    if tick >= FAULT_TICK:
        SCENARIOS[name][1](sim, tick)
