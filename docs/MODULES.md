# Implementation Modules

Build in this order. Each module has a concrete "done when" check.

## M0: Docs and environment
* `docs/DESIGN.md`, `docs/MODULES.md`, `pyproject.toml` (uv, Python 3.11).
* `brew install uv ollama`, then `ollama serve`.
* `ollama pull qwen3:8b` (agent) and `ollama pull llama3.1:8b` (judge).
* `uv sync`

**Done when** `uv run python -c "import deepeval, ollama"` succeeds.

## M1: Data plane (`noc/topology.py`, `store.py`, `simulator.py`, `scenarios.py`, `alerts.py`)
* Leaf-spine topology (2 spines, 4 leaves, 16 servers).
* SQLite schema for latest state plus history.
* Seeded simulator that runs N ticks.
* Four scenarios: healthy, link_down, overheating, crc_errors.
* Threshold alerts.

**Done when** `uv run pytest tests/` passes: the same seed and scenario produce an identical DB, and each scenario raises exactly its expected alert.

## M2: Agent (`noc/tools.py`, `agent.py`, `cli.py`)
* Seven read-only tools with JSON schemas.
* Ollama tool loop (at most 6 rounds) that returns `AgentResult(answer, tool_calls)`.
* `NOC_AGENT_BUG` modes (`skip_tools`, `stale`).
* CLI:
  * `noc simulate --scenario X` prints a summary of the state.
  * `noc chat --scenario X [--live]` runs an interactive REPL.
  * `noc ask --scenario X "question"` runs a one-shot query.

**Done when** `noc ask --scenario link_down "Are any links down?"` names leaf-02 ↔ spine-01.

## M3: Oracle and cases (`evals/oracle.py`, `evals/cases.yaml`)
* One oracle function per question type, written in raw SQL and independent of `tools.py`.
* 4 cases, one per scenario: healthy, link_down, overheating and crc_errors.

**Done when** the oracle unit tests in `tests/` pass, with no LLM needed.

## M4: DeepEval suite (`evals/judge.py`, `conftest.py`, `test_noc_agent.py`, `test_judge_sanity.py`)
* `OllamaModel` judge factory.
* GEval "NOC Answer Correctness" (threshold 0.7).
* `ToolCorrectnessMetric`.
* Snapshot fixture.
* Parametrized tests that call `assert_test`.
* Sanity tests: wrong answers must score below the threshold.

**Done when** `uv run deepeval test run evals/ -v` prints a score and reason for each case, and most or all cases pass.

## M5: Failure demo and article assets
* Run the suite with `NOC_AGENT_BUG=skip_tools` and with `NOC_AGENT_BUG=stale`.
* Save JSON results with `DEEPEVAL_RESULTS_FOLDER=results`.
* Write the README walkthrough.

**Done when** the bug modes produce failing tests with sensible judge reasons, and the results files are saved.
