"""Can we trust the judge? Measure agreement with human labels before trusting its verdicts.

evals/judge_calibration.yaml holds (question, golden, answer, label) rows:
real agent outputs from an earlier run plus hand-written edge cases, each labelled pass or fail
by a human. We run the same GEval metric the main suite uses and compare.

An LLM judge is never perfect, so the test asserts an agreement *rate* rather than
requiring every row to match. It also prints every disagreement for inspection.

Run with:  deepeval test run evals/test_judge_sanity.py -s
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from deepeval.test_case import LLMTestCase

from evals.judge import CORRECTNESS_THRESHOLD, JUDGE_MODEL, noc_correctness

ROWS = yaml.safe_load((Path(__file__).parent / "judge_calibration.yaml").read_text())
MIN_AGREEMENT = float(os.getenv("MIN_JUDGE_AGREEMENT", "0.85"))


def test_judge_agrees_with_humans() -> None:
    metric = noc_correctness()
    agree, missed_fails = 0, []
    print(f"\njudge={JUDGE_MODEL} threshold={CORRECTNESS_THRESHOLD}")
    for row in ROWS:
        metric.measure(
            LLMTestCase(input=row["question"], actual_output=row["actual"], expected_output=row["expected"]),
            _show_indicator=False,
        )
        verdict = "pass" if metric.score >= CORRECTNESS_THRESHOLD else "fail"
        ok = verdict == row["label"]
        agree += ok
        if not ok and row["label"] == "fail":
            missed_fails.append(row["id"])
        print(f"{'  ' if ok else 'XX'} {row['id']:32s} human={row['label']:4s} judge={verdict:4s} "
              f"score={metric.score:.2f}  {'' if ok else metric.reason}")

    rate = agree / len(ROWS)
    print(f"agreement: {agree}/{len(ROWS)} = {rate:.0%}")
    # A judge that lets bad answers through is worse than one that is too strict.
    assert not missed_fails, f"judge passed answers humans labelled as failing: {missed_fails}"
    assert rate >= MIN_AGREEMENT, f"judge agreement {rate:.0%} < {MIN_AGREEMENT:.0%}"
