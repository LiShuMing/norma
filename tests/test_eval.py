"""Tests for norma.eval IR metrics, latency percentiles, and A/B regression runner."""

from __future__ import annotations

import unittest

from norma.eval import (
    EvalCase,
    EvalRunner,
    compare_reports,
    hit_rate_at_k,
    ndcg_at_k,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)


class TestEval(unittest.TestCase):
    def test_ir_metrics_exact_values_and_dedup(self) -> None:
        ranked = ["d1", "d1", "d2", "d3"]  # duplicate d1 must not double-count
        rel = frozenset({"d1", "d3"})
        self.assertAlmostEqual(recall_at_k(ranked, rel, 2), 0.5)
        self.assertAlmostEqual(recall_at_k(ranked, rel, 3), 1.0)
        self.assertAlmostEqual(precision_at_k(ranked, rel, 2), 0.5)
        self.assertEqual(hit_rate_at_k(["x", "d3"], rel, 1), 0.0)
        self.assertEqual(hit_rate_at_k(["x", "d3"], rel, 2), 1.0)
        self.assertAlmostEqual(reciprocal_rank(["x", "d3", "d1"], rel), 0.5)

        # Graded NDCG: perfect ordering yields 1.0; inverted ordering < 1.0.
        grades = {"best": 3.0, "ok": 1.0}
        self.assertAlmostEqual(ndcg_at_k(["best", "ok"], grades, 2), 1.0)
        self.assertLess(ndcg_at_k(["ok", "best"], grades, 2), 1.0)
        self.assertAlmostEqual(percentile([10.0, 20.0, 30.0, 40.0], 50.0), 25.0)

    def test_eval_runner_and_ab_regression_gate(self) -> None:
        cases = [
            EvalCase(case_id="c1", query="wal mode", relevant_ids=frozenset({"doc-1"})),
            EvalCase(case_id="c2", query="vector gen", relevant_ids=frozenset({"doc-2"})),
        ]
        runner = EvalRunner(ks=(1, 3))
        baseline = runner.evaluate(
            "baseline",
            cases,
            lambda c: ["doc-1", "other"] if c.case_id == "c1" else ["other", "doc-2"],
        )
        improved = runner.evaluate(
            "candidate-good",
            cases,
            lambda c: ["doc-1"] if c.case_id == "c1" else ["doc-2"],
        )
        regressed = runner.evaluate(
            "candidate-bad",
            cases,
            lambda _c: ["wrong-1", "wrong-2"],
        )

        self.assertAlmostEqual(baseline.aggregate["mrr"], 0.75)
        self.assertAlmostEqual(improved.aggregate["recall@1"], 1.0)
        self.assertIn("Eval Report: `baseline`", baseline.to_markdown())
        self.assertEqual(baseline.to_dict()["case_count"], 2)

        cmp_good = compare_reports(baseline, improved, max_regression=0.01)
        self.assertTrue(cmp_good.passed)
        self.assertGreater(cmp_good.metric_deltas["mrr"], 0.0)
        self.assertIn("PASS", cmp_good.to_markdown())

        cmp_bad = compare_reports(baseline, regressed, max_regression=0.01, gate_metrics=["mrr"])
        self.assertFalse(cmp_bad.passed)
        self.assertEqual(cmp_bad.regressions, ("mrr",))
        self.assertIn("FAIL", cmp_bad.to_markdown())


if __name__ == "__main__":
    unittest.main()
