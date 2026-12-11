"""`noc` command line: simulate the fabric and talk to the agent.

    noc simulate --scenario link_down
    noc ask --scenario overheating "Which switch is running hottest?"
    noc chat --scenario crc_errors --live
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from noc import store
from noc.scenarios import SCENARIOS
from noc.simulator import DEFAULT_SEED, DEFAULT_TICKS, Simulator, build_snapshot

app = typer.Typer(add_completion=False, help="Simulated data-center NOC + agent.")
console = Console()
DEFAULT_DB = Path("data/noc.db")


def _check_scenario(scenario: str) -> str:
    if scenario not in SCENARIOS:
        raise typer.BadParameter(f"choose from: {', '.join(SCENARIOS)}")
    return scenario


ScenarioOpt = typer.Option("healthy", "--scenario", "-s", callback=_check_scenario,
                           help=f"One of: {', '.join(SCENARIOS)}")


def _build(db: Path, scenario: str, seed: int, ticks: int) -> Path:
    db.parent.mkdir(parents=True, exist_ok=True)
    return build_snapshot(db, scenario, seed=seed, ticks=ticks)


def _print_summary(db: Path) -> None:
    conn = store.connect(db, readonly=True)
    console.print(f"[bold]scenario[/] {store.get_meta(conn, 'scenario')}  "
                  f"[bold]tick[/] {store.get_meta(conn, 'tick')}  [bold]db[/] {db}")
    t = Table("severity", "device", "message", "since tick", title="Active alerts")
    for r in conn.execute("SELECT * FROM alerts WHERE active=1 ORDER BY severity, device"):
        t.add_row(r["severity"], r["device"], r["message"], str(r["first_tick"]))
    console.print(t if t.row_count else "[green]No active alerts.[/]")
    conn.close()


@app.command()
def simulate(scenario: str = ScenarioOpt, db: Path = DEFAULT_DB,
             seed: int = DEFAULT_SEED, ticks: int = DEFAULT_TICKS) -> None:
    """Build a snapshot of the fabric and print its alerts."""
    _print_summary(_build(db, scenario, seed, ticks))


@app.command()
def ask(question: str, scenario: str = ScenarioOpt, db: Path = DEFAULT_DB,
        model: Optional[str] = None, show_tools: bool = True) -> None:
    """Ask the agent a single question against a fresh snapshot."""
    from noc.agent import DEFAULT_MODEL, NocAgent

    _build(db, scenario, DEFAULT_SEED, DEFAULT_TICKS)
    result = NocAgent(db, model=model or DEFAULT_MODEL).ask(question)
    if show_tools:
        for c in result.tool_calls:
            console.print(f"[dim]-> {c.name}({c.arguments})[/]")
    console.print(result.answer)


@app.command()
def chat(scenario: str = ScenarioOpt, db: Path = DEFAULT_DB, live: bool = False,
         interval: float = 5.0, model: Optional[str] = None) -> None:
    """Interactive chat. With --live the simulator keeps ticking in the background."""
    from noc.agent import DEFAULT_MODEL, NocAgent

    if live:
        _build(db, scenario, DEFAULT_SEED, 0)  # wipe old files, create schema
        ready = threading.Event()

        def run() -> None:
            sim = Simulator(db, scenario, DEFAULT_SEED)
            sim.run(DEFAULT_TICKS)
            ready.set()
            while True:
                time.sleep(interval)
                sim.step()

        threading.Thread(target=run, daemon=True).start()
        ready.wait()
    else:
        _build(db, scenario, DEFAULT_SEED, DEFAULT_TICKS)

    _print_summary(db)
    agent = NocAgent(db, model=model or DEFAULT_MODEL)
    history: list = []
    console.print("[bold]NOC agent ready.[/] Type 'exit' to quit, '/alerts' to show alerts.\n")
    while True:
        try:
            q = console.input("[bold cyan]you> [/]").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q in {"exit", "quit"}:
            break
        if q == "/alerts":
            _print_summary(db)
            continue
        if not q:
            continue
        with console.status("thinking..."):
            result = agent.ask(q, history=history)
        for c in result.tool_calls:
            console.print(f"[dim]-> {c.name}({c.arguments})[/]")
        console.print(f"[bold green]noc>[/] {result.answer}\n")
        history += [{"role": "user", "content": q}, {"role": "assistant", "content": result.answer}]


if __name__ == "__main__":
    app()
