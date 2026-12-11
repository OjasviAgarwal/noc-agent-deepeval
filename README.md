# Testing a NOC agent with DeepEval

This repo has three parts:

* A simulated leaf-spine data center.
* A local LLM agent that answers operator questions about it.
* A [deepeval](https://deepeval.com/docs/introduction) suite that grades the agent with an **LLM-as-a-judge**. The judge compares each answer against a **golden answer computed from the live system state**.

See [docs/DESIGN.md](docs/DESIGN.md) for the architecture and [docs/MODULES.md](docs/MODULES.md) for the build plan.

## Quick start

**Prerequisites**
* macOS or Linux.
* 16 GB RAM. The agent and the judge are both 8B models, about 5 GB each in memory.
* About 12 GB of free disk.
* No API keys or accounts. Everything runs locally.

**1. Install the tools.** You need [uv](https://docs.astral.sh/uv/), which manages Python 3.11 for you, and [Ollama](https://ollama.com).

```bash
# macOS
brew install uv ollama
# Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -fsSL https://ollama.com/install.sh | sh
```

**2. Clone the repo and install the Python dependencies.**

```bash
git clone https://github.com/OjasviAgarwal/noc-agent-deepeval.git && cd noc-agent-deepeval
uv sync                        # creates .venv with Python 3.11 + deepeval, ollama, ...
```

**3. Start Ollama and pull the models.** This is a one-time download of about 10 GB.

```bash
ollama serve                   # leave running in its own terminal (or: brew services start ollama)
ollama pull qwen3:8b           # the agent
ollama pull llama3.1:8b        # the judge
```

**4. Check the setup.** None of these steps need an LLM, so they finish in seconds.

```bash
uv run pytest                                  # expect: 20 passed
uv run noc simulate --scenario link_down       # expect: 2 critical alerts on leaf-02
```

**5. Talk to the agent.**

```bash
uv run noc ask --scenario link_down "Are any fabric links down?"
```

**6. Run the evals.**

```bash
uv run deepeval test run evals/test_judge_sanity.py -s  # ~30 s: judge vs human labels (expect 8/8 agree)
uv run deepeval test run evals/test_noc_agent.py        # ~1 min: 4 cases, score + reason each
```

The timings above are from an Apple Silicon Mac. A 16 GB machine will be slower. Run the evals sequentially; do not use `-n` on a 16 GB machine. Parallel workers would load extra copies of the models into memory.

### Troubleshooting

| Symptom | Fix |
|---|---|
| `Connection refused` / `Failed to connect to Ollama` | `ollama serve` isn't running. Start it, or set `OLLAMA_HOST`. |
| `model "qwen3:8b" not found` | Run step 3's `ollama pull` commands. |
| Very slow runs, or swapping | Close other apps. Keep only one model loaded at a time with `OLLAMA_MAX_LOADED_MODELS=1 ollama serve`, which is slower but uses less memory. |
| Judge errors (invalid JSON) | This happens occasionally with small judges. Re-run with `-i` to skip errored metrics, or try `JUDGE_MODEL=qwen2.5:7b`. |
| Scores vary between runs | Expected with LLMs. Use `-r 2` to repeat each case and compare. |

## Play with the agent

```bash
uv run noc simulate --scenario link_down                 # build state, show alerts
uv run noc ask --scenario overheating "Which switch is the hottest?"
uv run noc chat --scenario crc_errors --live             # REPL; simulator keeps ticking
```

The scenarios are `healthy`, `link_down`, `overheating` and `crc_errors`.

## Run the evals

```bash
uv run pytest                                            # data plane + oracle, no LLM (fast)
uv run deepeval test run evals/test_judge_sanity.py      # can we trust the judge?
uv run deepeval test run evals/test_noc_agent.py         # the real eval
```

Each case reports two metrics:

* **NOC Answer Correctness (GEval)**: a 0–1 score from the judge, with a reason. The case passes at a score of at least 0.7.
* **Tool Correctness**: deterministic. It passes only if the agent called every expected tool.

To keep result JSON files (with scores and reasons) for later analysis:

```bash
DEEPEVAL_RESULTS_FOLDER=results uv run deepeval test run evals/test_noc_agent.py
```

## What to expect

These are the results from the reference run (agent `qwen3:8b`, judge `llama3.1:8b`, temperature 0):

| Run | Result | Notes |
|---|---|---|
| `test_judge_sanity.py` | 8/8 agreement with human labels | Correct paraphrases pass. A missed fault, the wrong device and an invented incident all fail. |
| `test_noc_agent.py` | 4 pass, 0 fail | GEval scores 0.80–0.90, and Tool Correctness is 1.00 on every case. |
| `NOC_AGENT_BUG=skip_tools` | 0 pass, 4 fail | The agent can't see its tools and hallucinates. Tool Correctness is 0 on every case. |
| `NOC_AGENT_BUG=stale` | 1 pass, 3 fail | The agent calls the right tools (Tool Correctness 1.00), but they return pre-fault data, so only the LLM judge can catch it. The healthy case correctly passes, because the stale data is also healthy. |

The two bug modes complement each other. The deterministic metric catches the agent not using its tools, and the LLM judge catches the agent using its tools but reporting the wrong facts.

## See the evals catch bugs

```bash
NOC_AGENT_BUG=skip_tools uv run deepeval test run evals/test_noc_agent.py   # agent can't see tools -> hallucinates
NOC_AGENT_BUG=stale      uv run deepeval test run evals/test_noc_agent.py   # tools read pre-fault data
```

## Configuration

| env var | default | |
|---|---|---|
| `AGENT_MODEL` | `qwen3:8b` | Ollama model for the agent |
| `JUDGE_MODEL` | `llama3.1:8b` | Ollama model for the judge |
| `CORRECTNESS_THRESHOLD` | `0.7` | GEval pass threshold |
| `OLLAMA_HOST` | `http://localhost:11434` | |

## How a test works

```python
result = NocAgent(db).ask(case["question"])                       # agent answer + tool trace
golden = ORACLES[case["oracle"]](db, **case.get("oracle_args", {}))  # truth from live state
test_case = LLMTestCase(input=question, actual_output=result.answer, expected_output=golden,
                        tools_called=[...], expected_tools=[...])
assert_test(test_case, [noc_correctness(), tool_correctness()])   # judge -> score + reason -> pass/fail
```
