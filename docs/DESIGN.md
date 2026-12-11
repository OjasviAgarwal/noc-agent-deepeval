# Design: Testing a NOC Agent with DeepEval

## 1. Goal

Show, end to end, how to test an LLM agent with [deepeval](https://deepeval.com/docs/introduction). The agent is a **Network Operations Center (NOC) chatbot**. It answers operator questions about a simulated data-center fabric.

Every test does the following:

1. Builds a known state of the fabric, such as "a leaf↔spine link is down".
2. Asks the agent a question about that state.
3. Computes a **golden answer from the live system state**. This is deterministic code, not an LLM.
4. Gives `input`, `actual_output` and `expected_output` to an **LLM judge** (`GEval` on a local Ollama model).
5. Gets a **score in [0, 1] and a reason**. The test passes if `score >= threshold`.

A second, **deterministic** metric (`ToolCorrectnessMetric`) checks that the agent called the right tools. It gives the article a contrast between LLM-judged and rule-based metrics.

## 2. Architecture

```
 ┌─────────────┐  tick()   ┌──────────────┐   SQL    ┌──────────────┐
 │ Simulator   │──────────▶│ SQLite store │◀─────────│ Oracle       │──▶ expected_output (golden)
 │ topology +  │           │ devices,     │          │ (raw SQL,    │
 │ scenarios   │           │ interfaces,  │          │ independent) │
 └─────────────┘           │ bgp, alerts  │          └──────────────┘
                           └──────▲───────┘
                                  │ tool functions
                           ┌──────┴───────┐  chat + tools  ┌──────────────┐
  question ───────────────▶│ NOC Agent    │◀──────────────▶│ Ollama       │
                           │ (tool loop)  │                │ qwen3:8b     │
                           └──────┬───────┘                └──────────────┘
                     answer + tool_calls
                                  ▼
                 LLMTestCase(input, actual_output, expected_output,
                             tools_called, expected_tools)
                                  ▼
       GEval "NOC Answer Correctness"  (judge: Ollama llama3.1:8b) → score + reason
       ToolCorrectnessMetric           (deterministic, no LLM)     → score + reason
                                  ▼
                   assert_test → pass/fail via `deepeval test run`
```

## 3. Components

### 3.1 Simulated fabric (`noc/`)

| File | Responsibility |
|---|---|
| `topology.py` | A leaf-spine fabric: 2 spines and 4 leaves, every leaf connected to every spine with 100G links, and 4 servers per leaf. Names are fixed (`spine-01`, `leaf-03`, `srv-03-02`). |
| `store.py` | SQLite schema plus small read/write helpers. Tables: `devices`, `interfaces`, `links`, `bgp_sessions`, `alerts`, `meta`. Each table holds the latest state, and `*_history` tables hold time series. |
| `simulator.py` | `Simulator(seed, scenario).run(ticks)`. Every tick it computes the next CPU, memory and temperature values, interface utilization and counters, and BGP state, using a seeded RNG. Then it applies the scenario and evaluates alerts. |
| `scenarios.py` | Fault injections that take effect at a given tick: `healthy`, `link_down`, `overheating`, `crc_errors`. |
| `alerts.py` | Threshold rules that turn the current state into rows in the `alerts` table. |

All randomness comes from one `random.Random(seed)`, so `(seed, scenario, ticks)` always produces the same database.

### 3.2 Agent (`noc/agent.py`, `noc/tools.py`)

* A **hand-rolled tool-calling loop** on top of the `ollama` Python SDK. It has no framework, so every step can be explained in the article:
  1. Send the system prompt, the user question and the tool schemas.
  2. If the model returns `tool_calls`, run them and append the results as `tool` messages, then repeat (at most 6 rounds).
  3. Otherwise, return the final text.
* Returns `AgentResult(answer, tool_calls)`. The agent doesn't depend on deepeval: the test converts each tool call record into a deepeval `ToolCall(name, input_parameters, output)` for `LLMTestCase.tools_called`.
* Tools (read-only): `list_devices`, `get_device_health`, `get_interfaces`, `get_link_status`, `get_bgp_sessions`, `get_active_alerts`, `get_metric_history`.
* Model: `qwen3:8b`, overridable with `AGENT_MODEL`. Thinking is disabled (`think=False`) for speed.
* **Bug modes for the article** (`NOC_AGENT_BUG`):
  * `skip_tools`: the agent is given no tools and answers from "memory". This shows hallucination being caught.
  * `stale`: the tools read state from an early tick, before the fault happened. This shows wrong data being caught.

### 3.3 Golden answers (`evals/oracle.py`)

* One oracle function per question type, such as `links_down(db) -> str`.
* The oracle uses its **own raw SQL**. It does not reuse `noc/tools.py`, so a bug in a tool fails the eval instead of being repeated in the golden answer.
* The output is a short, factual sentence, for example: `"1 fabric link is down: leaf-02 Ethernet1/49 <-> spine-01 Ethernet1/2."`.

### 3.4 Snapshot-consistent evaluation (`evals/conftest.py`)

A pytest fixture builds a fresh database per scenario, using a fixed seed and tick count, in a temporary directory. The agent and the oracle read the **same frozen snapshot**. That is what makes "golden answer from live state" sound: the golden answer always describes exactly what the agent could see. The interactive demo (`noc chat --live`) keeps ticking in real time.

### 3.5 Metrics (`evals/judge.py`)

**Judge model.** `deepeval.models.OllamaModel(model="llama3.1:8b", base_url=..., temperature=0)`. The judge is configured in code, not with `deepeval set-ollama`, so the article is self-contained. It deliberately comes from a **different model family** than the agent, to reduce self-preference bias. It is overridable with `JUDGE_MODEL`.

**GEval: "NOC Answer Correctness"** (threshold 0.7). Evaluation params: `INPUT`, `ACTUAL_OUTPUT`, `EXPECTED_OUTPUT`. Explicit `evaluation_steps` give steadier scores with small judges:

1. List the key facts in the expected output: which devices, interfaces, links or sessions are faulty or healthy, and their states and values.
2. For each key fact, check whether the actual output states the same thing, in any wording.
3. Score high if every key fact is present and nothing contradicts the expected output. Extra correct detail and formatting must not lower the score.
4. Every faulty item in the expected output must appear in the actual output. Reporting fewer counts as incomplete.
5. Score low for a missing or wrong fact, a missed fault, or an invented fault.

**ToolCorrectnessMetric.** Each case lists `expected_tools`. The metric runs without `available_tools`, so it is purely deterministic and makes no LLM call.

**Judge sanity test.** This checks the judge against human-labelled answers before its verdicts are trusted (see §5).

### 3.6 Test cases (`evals/cases.yaml`)

```yaml
- id: link_down_which
  scenario: link_down
  question: "Are any fabric links down right now? Which ones?"
  oracle: links_down
  expected_tools: [get_link_status]
```

The suite has 4 cases, one per scenario: `healthy_any_issues`, `link_down_which`, `overheating_hottest` and `crc_any_issues`. The test file is parametrized over the cases. Each case runs the agent, calls the oracle, builds an `LLMTestCase` and calls `assert_test(tc, [correctness, tool_correctness])`.

## 4. Key decisions

| Decision | Choice | Why |
|---|---|---|
| Agent runtime | Ollama with a hand-rolled loop | Fully local and free, and every step is visible. |
| Telemetry | In-process simulator writing to SQLite | Deterministic, with no Docker, and easy for the oracle to query. |
| Golden answers | Code (oracle) over a frozen snapshot | Reproducible. Tests the agent instead of a second LLM. |
| Judge | `llama3.1:8b` via `OllamaModel` | Local, and a different family from the agent. Fits beside the agent in 16 GB. |
| GEval style | `evaluation_steps` | More stable than free-form `criteria` on small judges. |
| Runner | `deepeval test run` (sequential) | The recommended runner. Sequential, because two 8B models share RAM. |

## 5. Judge calibration

An LLM judge has to be checked before its verdicts can be trusted. `evals/judge_calibration.yaml` holds 8 rows of question, golden answer and candidate answer, each labelled pass or fail by a human:
* 4 real agent outputs, all labelled pass.
* 4 hand-written edge cases: a correct paraphrase, a missed fault, the wrong device, and an invented incident.

`evals/test_judge_sanity.py` runs the same GEval metric on each row. It asserts that the judge never passes an answer a human failed, and that overall agreement is at least 85%. The current judge agrees on 8/8.

What tuning the judge showed:
1. **Explicit evaluation steps beat abstract criteria for small judges.** The first rubric penalized wording and scored a correct paraphrase 0.60. Adding "judge meaning only" and "every faulty item must appear" fixed it.
2. **GEval `Rubric` score bands made 8B judges worse.** They collapsed into the lowest band.
3. **Goldens should hold only the facts the question needs.** Incidental details (e.g. "all 8 links") become facts the judge expects to see.
4. **`qwen3:8b` doesn't work as a judge here.** deepeval leaves its thinking mode on, so calls time out. It is also the agent's own model family.
5. **The judge is weaker on numbers and omissions than on wrong devices or invented faults.** That is one reason the suite pairs it with a deterministic metric.

## 6. Risks

* **Judge flakiness.** Small judges sometimes produce malformed JSON or score noisily. Mitigations: `temperature=0`, explicit steps, `-i` (ignore errors) for demos, and `-r 2` to show variance. `qwen2.5:7b` is a fallback judge.
* **Agent nondeterminism.** Tool choice can vary between runs. `ToolCorrectnessMetric` only requires the expected tools to be present; calling extra tools is allowed.
* **Speed.** Expect about 10–30 s per case locally. The suite is kept to 4 cases.
