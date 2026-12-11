"""Static leaf-spine topology for the simulated data center.

2 spines, 4 leaves, 4 servers per leaf.
  * leaf-L Ethernet1/49 -> spine-01 Ethernet1/L
  * leaf-L Ethernet1/50 -> spine-02 Ethernet1/L
  * leaf-L Ethernet1/N  -> srv-LL-NN eth0   (N = 1..4)
"""
from __future__ import annotations

from dataclasses import dataclass

NUM_SPINES = 2
NUM_LEAVES = 4
SERVERS_PER_LEAF = 4

SPINE_ASN = 65000
LEAF_ASN_BASE = 65100  # leaf-L gets 65100 + L


@dataclass(frozen=True)
class Device:
    name: str
    role: str  # spine | leaf | server
    model: str
    mgmt_ip: str
    asn: int | None = None


@dataclass(frozen=True)
class Link:
    a_device: str
    a_interface: str
    b_device: str
    b_interface: str
    speed_gbps: int
    kind: str  # fabric | access

    @property
    def id(self) -> str:
        return f"{self.a_device}:{self.a_interface}<->{self.b_device}:{self.b_interface}"


def spine_name(s: int) -> str:
    return f"spine-{s:02d}"


def leaf_name(leaf: int) -> str:
    return f"leaf-{leaf:02d}"


def server_name(leaf: int, n: int) -> str:
    return f"srv-{leaf:02d}-{n:02d}"


def build_devices() -> list[Device]:
    devices: list[Device] = []
    for s in range(1, NUM_SPINES + 1):
        devices.append(Device(spine_name(s), "spine", "Arista 7800R3", f"10.0.0.{s}", SPINE_ASN))
    for leaf in range(1, NUM_LEAVES + 1):
        devices.append(
            Device(leaf_name(leaf), "leaf", "Arista 7050X3", f"10.0.1.{leaf}", LEAF_ASN_BASE + leaf)
        )
        for n in range(1, SERVERS_PER_LEAF + 1):
            devices.append(
                Device(server_name(leaf, n), "server", "Dell R750", f"10.1.{leaf}.{n}")
            )
    return devices


def build_links() -> list[Link]:
    links: list[Link] = []
    for leaf in range(1, NUM_LEAVES + 1):
        for s in range(1, NUM_SPINES + 1):
            links.append(
                Link(leaf_name(leaf), f"Ethernet1/{48 + s}", spine_name(s), f"Ethernet1/{leaf}", 100, "fabric")
            )
        for n in range(1, SERVERS_PER_LEAF + 1):
            links.append(Link(leaf_name(leaf), f"Ethernet1/{n}", server_name(leaf, n), "eth0", 25, "access"))
    return links


DEVICES = build_devices()
LINKS = build_links()
DEVICE_BY_NAME = {d.name: d for d in DEVICES}
