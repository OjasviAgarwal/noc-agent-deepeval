"""LLM-as-a-judge setup: a local Ollama model + the metrics used by the eval suite."""
from __future__ import annotations

import os
from functools import lru_cache

from deepeval.metrics import GEval, ToolCorrectnessMetric
from deepeval.models import OllamaModel
from deepeval.test_case import SingleTurnParams

JUDGE_MODEL = os.getenv("JUDGE_MODEL", "llama3.1:8b")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
CORRECTNESS_THRESHOLD = float(os.getenv("CORRECTNESS_THRESHOLD", "0.7"))


@lru_cache(maxsize=1)
def judge() -> OllamaModel:
    """The judge model. Deliberately a different model family than the agent (qwen3)."""
    return OllamaModel(model=JUDGE_MODEL, base_url=OLLAMA_HOST, temperature=0)


def noc_correctness(threshold: float = CORRECTNESS_THRESHOLD) -> GEval:
    """Is the agent's answer factually consistent with the golden answer from live state?"""
    return GEval(
        name="NOC Answer Correctness",
        # Calibrated against hand-labelled agent outputs (evals/judge_calibration.yaml).
        # Small judges are sensitive to wording here: re-run test_judge_sanity.py after any edit.
        evaluation_steps=[
            "List the key facts in 'expected output': which devices, interfaces, links or sessions are faulty or "
            "healthy, and their states and numeric values. 'No active alerts' means the network is healthy.",
            "For each key fact, check whether 'actual output' states the same thing, in any wording.",
            "Give a high score if every key fact is present and 'actual output' says nothing that contradicts "
            "'expected output'. Extra correct details, explanations, markdown and formatting are fine and must "
            "not lower the score.",
            "Every faulty item listed in 'expected output' must appear in 'actual output'. If 'expected output' "
            "lists several faulty items (e.g. 2 active alerts) and 'actual output' reports fewer, the answer is "
            "incomplete: give a low score.",
            "Give a low score if a key fact is missing or wrong, if a fault in 'expected output' is not reported, "
            "or if 'actual output' reports a fault that 'expected output' does not contain.",
        ],
        evaluation_params=[
            SingleTurnParams.INPUT,
            SingleTurnParams.ACTUAL_OUTPUT,
            SingleTurnParams.EXPECTED_OUTPUT,
        ],
        threshold=threshold,
        model=judge(),
    )


def tool_correctness() -> ToolCorrectnessMetric:
    """Deterministic: score = fraction of expected tools the agent actually called (extra calls are fine).

    No `available_tools` is passed, so no LLM is involved. `model` is set only so deepeval
    never tries to build its default (OpenAI) model.
    """
    return ToolCorrectnessMetric(threshold=1.0, model=judge())
