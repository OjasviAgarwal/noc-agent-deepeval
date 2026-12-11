"""Threshold-based alert rules evaluated on every simulator tick."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from noc.simulator import Simulator

TEMP_WARN_C = 75.0
TEMP_CRIT_C = 85.0
UTIL_WARN_PCT = 85.0
CPU_WARN_PCT = 90.0


@dataclass(frozen=True)
class Condition:
    key: str
    severity: str
    kind: str
    device: str
    message: str


def evaluate(sim: "Simulator") -> list[Condition]:
    out: list[Condition] = []

    for name, d in sim.devices.items():
        if d["temp_c"] >= TEMP_CRIT_C:
            out.append(Condition(f"temp:{name}", "critical", "high_temperature", name,
                                 f"{name} temperature {d['temp_c']:.1f} C exceeds {TEMP_CRIT_C:.0f} C"))
        elif d["temp_c"] >= TEMP_WARN_C:
            out.append(Condition(f"temp:{name}", "warning", "high_temperature", name,
                                 f"{name} temperature {d['temp_c']:.1f} C exceeds {TEMP_WARN_C:.0f} C"))
        if d["cpu_pct"] >= CPU_WARN_PCT:
            out.append(Condition(f"cpu:{name}", "warning", "high_cpu", name,
                                 f"{name} CPU {d['cpu_pct']:.1f}% exceeds {CPU_WARN_PCT:.0f}%"))

    for link in sim.links:
        desc = f"{link.a_device} {link.a_interface} <-> {link.b_device} {link.b_interface}"
        if sim.link_status[link.id] == "down":
            out.append(Condition(f"link_down:{link.id}", "critical", "link_down", link.a_device,
                                 f"Link {desc} is down"))
        elif sim.link_util[link.id] >= UTIL_WARN_PCT:
            out.append(Condition(f"congestion:{link.id}", "warning", "congestion", link.a_device,
                                 f"Link {desc} utilization {sim.link_util[link.id]:.1f}% exceeds {UTIL_WARN_PCT:.0f}%"))

    for (dev, ifname), iface in sim.interfaces.items():
        delta = iface["crc_errors"] - sim.prev_crc.get((dev, ifname), 0)
        if delta > 0:
            out.append(Condition(f"crc:{dev}:{ifname}", "warning", "crc_errors", dev,
                                 f"{dev} {ifname} CRC errors increasing (+{delta} last tick, {iface['crc_errors']} total)"))

    # One alert per BGP peering, reported from the leaf side.
    for (dev, neighbor), sess in sim.bgp.items():
        if sim.roles[dev] == "leaf" and sess["state"] != "Established":
            out.append(Condition(f"bgp:{dev}:{neighbor}", "critical", "bgp_down", dev,
                                 f"BGP session {dev} <-> {neighbor} is {sess['state']}"))
    return out
