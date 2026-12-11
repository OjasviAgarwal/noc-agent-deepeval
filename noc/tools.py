"""Read-only tools the NOC agent can call. Each returns JSON-serialisable data."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from noc import store

DEVICE_METRICS = ("cpu_pct", "mem_pct", "temp_c")


class NocTools:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    def _q(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        conn = store.connect(self.db_path, readonly=True)
        try:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()

    def _tick(self) -> int:
        return int(self._q("SELECT value FROM meta WHERE key='tick'")[0]["value"])

    # ---- tools -------------------------------------------------------------------------
    def list_devices(self, role: str | None = None) -> dict:
        sql = "SELECT name, role, model, mgmt_ip, asn FROM devices"
        rows = self._q(sql + " WHERE role = ? ORDER BY name", (role,)) if role else self._q(sql + " ORDER BY name")
        return {"tick": self._tick(), "devices": rows}

    def get_device_health(self, device: str | None = None) -> dict:
        sql = "SELECT name, role, cpu_pct, mem_pct, temp_c FROM devices"
        rows = self._q(sql + " WHERE name = ?", (device,)) if device else self._q(sql + " ORDER BY name")
        if device and not rows:
            return {"error": f"unknown device {device!r}"}
        return {"tick": self._tick(), "units": {"cpu_pct": "%", "mem_pct": "%", "temp_c": "C"}, "devices": rows}

    def get_interfaces(self, device: str) -> dict:
        rows = self._q(
            "SELECT name, peer_device, peer_interface, kind, speed_gbps, oper_status, util_pct, in_errors, crc_errors "
            "FROM interfaces WHERE device = ? ORDER BY name",
            (device,),
        )
        if not rows:
            return {"error": f"unknown device {device!r}"}
        return {"tick": self._tick(), "device": device, "interfaces": rows}

    def get_link_status(self, device: str | None = None) -> dict:
        sql = ("SELECT a_device, a_interface, b_device, b_interface, speed_gbps, status, util_pct "
               "FROM links WHERE kind = 'fabric'")
        rows = (self._q(sql + " AND (a_device = ? OR b_device = ?) ORDER BY id", (device, device))
                if device else self._q(sql + " ORDER BY id"))
        return {"tick": self._tick(), "fabric_links": rows}

    def get_bgp_sessions(self, device: str | None = None) -> dict:
        sql = "SELECT device, neighbor, remote_as, state, prefixes_received FROM bgp_sessions"
        rows = (self._q(sql + " WHERE device = ? ORDER BY neighbor", (device,))
                if device else self._q(sql + " ORDER BY device, neighbor"))
        return {"tick": self._tick(), "sessions": rows}

    def get_active_alerts(self, severity: str | None = None) -> dict:
        sql = "SELECT severity, kind, device, message, first_tick FROM alerts WHERE active = 1"
        rows = (self._q(sql + " AND severity = ? ORDER BY severity, device", (severity,))
                if severity else self._q(sql + " ORDER BY severity, device"))
        return {"tick": self._tick(), "active_alerts": rows}

    def get_metric_history(self, device: str, metric: str, last_n_ticks: int = 10) -> dict:
        if metric not in DEVICE_METRICS:
            return {"error": f"metric must be one of {list(DEVICE_METRICS)}"}
        rows = self._q(
            f"SELECT tick, {metric} AS value FROM device_history WHERE device = ? ORDER BY tick DESC LIMIT ?",
            (device, int(last_n_ticks)),
        )
        if not rows:
            return {"error": f"unknown device {device!r}"}
        return {"device": device, "metric": metric, "points": list(reversed(rows))}

    # ---- registry ----------------------------------------------------------------------
    def registry(self) -> dict[str, Callable[..., dict]]:
        return {s["function"]["name"]: getattr(self, s["function"]["name"]) for s in TOOL_SCHEMAS}


def _fn(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties or {}, "required": required or []},
        },
    }


_DEVICE = {"type": "string", "description": "Device name, e.g. 'leaf-02' or 'spine-01'."}

TOOL_SCHEMAS: list[dict] = [
    _fn("list_devices", "List devices in the data center inventory.",
        {"role": {"type": "string", "enum": ["spine", "leaf", "server"], "description": "Optional role filter."}}),
    _fn("get_device_health",
        "Current CPU %, memory % and temperature (C) for one device, or for all devices if no device is given.",
        {"device": {**_DEVICE, "description": "Optional device name. Omit to get every device."}}),
    _fn("get_interfaces",
        "All interfaces of one device with oper status, utilization %, input errors and CRC error counters.",
        {"device": _DEVICE}, ["device"]),
    _fn("get_link_status",
        "Leaf-spine fabric links with status (up/down) and utilization %. Optionally only links touching a device.",
        {"device": {**_DEVICE, "description": "Optional device name to filter links."}}),
    _fn("get_bgp_sessions",
        "BGP sessions (state, remote AS, prefixes received), for one device or for all devices.",
        {"device": {**_DEVICE, "description": "Optional device name. Omit to get every session."}}),
    _fn("get_active_alerts", "Currently active alerts from the monitoring system.",
        {"severity": {"type": "string", "enum": ["warning", "critical"], "description": "Optional severity filter."}}),
    _fn("get_metric_history", "Recent time series of a device metric (one point per tick).",
        {"device": _DEVICE,
         "metric": {"type": "string", "enum": list(DEVICE_METRICS)},
         "last_n_ticks": {"type": "integer", "description": "How many recent ticks to return (default 10)."}},
        ["device", "metric"]),
]
