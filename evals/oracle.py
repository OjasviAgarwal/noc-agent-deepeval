"""Golden answers computed from the live system state.

Each oracle reads the same SQLite snapshot the agent sees and returns a short,
factual sentence: the `expected_output` handed to the LLM judge.

The oracle deliberately uses its own raw SQL rather than `noc/tools.py`.
If a tool has a bug, the golden answer stays correct and the eval fails.

Golden-answer rule: include only the facts the question needs. Incidental details
such as "all 8 links" become facts the judge expects to see, so a correct answer
that leaves them out gets marked down.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Callable


def _conn(db: str | Path) -> closing[sqlite3.Connection]:
    conn = sqlite3.connect(f"file:{Path(db).resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return closing(conn)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def active_alerts(db) -> str:
    with _conn(db) as c:
        rows = c.execute(
            "SELECT severity, message FROM alerts WHERE active = 1 ORDER BY severity, device"
        ).fetchall()
    if not rows:
        return "There are no active alerts; the fabric is healthy."
    items = "; ".join(f"[{r['severity']}] {r['message']}" for r in rows)
    return f"There {'is' if len(rows) == 1 else 'are'} {_plural(len(rows), 'active alert')}: {items}."


def _fabric_leaf_side(c: sqlite3.Connection):
    return c.execute(
        "SELECT device, name, peer_device, peer_interface, oper_status, util_pct FROM interfaces "
        "WHERE kind = 'fabric' AND device LIKE 'leaf-%' ORDER BY device, name"
    ).fetchall()


def links_down(db) -> str:
    with _conn(db) as c:
        rows = _fabric_leaf_side(c)
    down = [r for r in rows if r["oper_status"] == "down"]
    if not down:
        return "No fabric links are down; all leaf-spine links are up."
    items = "; ".join(f"{r['device']} {r['name']} <-> {r['peer_device']} {r['peer_interface']}" for r in down)
    return (f"{_plural(len(down), 'fabric link')} {'is' if len(down) == 1 else 'are'} down: {items}. "
            "All other fabric links are up.")


def hottest_switch(db) -> str:
    with _conn(db) as c:
        r = c.execute(
            "SELECT name, temp_c FROM devices WHERE role IN ('spine','leaf') ORDER BY temp_c DESC LIMIT 1"
        ).fetchone()
    return f"The hottest switch is {r['name']} at {r['temp_c']:.1f} C."


ORACLES: dict[str, Callable[..., str]] = {
    f.__name__: f for f in (active_alerts, links_down, hottest_switch)
}
