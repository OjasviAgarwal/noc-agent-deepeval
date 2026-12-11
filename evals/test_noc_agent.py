"""End-to-end eval of the NOC agent.

For each case in cases.yaml:
  1. build the fabric in a known state (scenario)
  2. ask the agent the question                    -> actual_output, tools_called
  3. compute the golden answer from the live state -> expected_output
  4. LLM judge (GEval) + deterministic ToolCorrectness -> score + reason -> pass/fail

Run with:  deepeval test run evals/test_noc_agent.py
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from deepeval import assert_test
from deepeval.test_case import LLMTestCase, ToolCall

from evals.judge import noc_correctness, tool_correctness
from evals.oracle import ORACLES
from noc.agent import NocAgent

CASES = yaml.safe_load((Path(__file__).parent / "cases.yaml").read_text())


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_noc_agent(case: dict, snapshot_db) -> None:
    db = snapshot_db(case["scenario"])

    # 1-2. Run the agent against the live (frozen) state.
    result = NocAgent(db).ask(case["question"])

    # 3. Golden answer from the same state, computed by code, not an LLM.
    golden = ORACLES[case["oracle"]](db, **case.get("oracle_args", {}))

    # 4. Hand everything to deepeval.
    test_case = LLMTestCase(
        input=case["question"],
        actual_output=result.answer,
        expected_output=golden,
        tools_called=[
            ToolCall(name=c.name, input_parameters=c.arguments, output=c.output) for c in result.tool_calls
        ],
        expected_tools=[ToolCall(name=t) for t in case["expected_tools"]],
        name=case["id"],
        tags=[case["scenario"]],
    )
    assert_test(test_case, [noc_correctness(), tool_correctness()])
