"""Tests for N-channel weighted RRF fusion and GuardedReranker invariants."""

from __future__ import annotations

import math
import unittest
from collections.abc import Sequence

from norma.core import ProviderError
from norma.retrieval import (
    GuardedReranker,
    RerankCandidate,
    fuse_channels,
)


class _StubReranker:
    def __init__(self, output: Sequence[tuple[str, float]] | Exception) -> None:
        self._output = output

    def score(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
    ) -> Sequence[tuple[str, float]]:
        del query, candidates
        if isinstance(self._output, Exception):
            raise self._output
        return self._output


class TestRetrievalAdvanced(unittest.TestCase):
    def test_fuse_channels_weights_dedup_and_deterministic_ties(self) -> None:
        hits = fuse_channels(
            {
                "fts": ["b", "a", "b"],  # duplicate "b" votes once
                "vec": ["a", "c"],
                "ocr": ["c", "d"],
            },
            weights={"fts": 1.0, "vec": 2.0, "ocr": 0.5},
            rrf_k=60,
        )
        # "a": 1/62 + 2/61; "c": 2/62 + 0.5/61; "b": 1/61; "d": 0.5/62
        self.assertEqual([h.doc_id for h in hits], ["a", "c", "b", "d"])
        self.assertEqual(hits[0].channel_ranks, {"fts": 2, "vec": 1})
        self.assertEqual(hits[2].channel_ranks, {"fts": 1})

        # Equal scores break ties deterministically by doc_id.
        tied = fuse_channels({"c1": ["z"], "c2": ["a"]})
        self.assertEqual([h.doc_id for h in tied], ["a", "z"])

    def test_fuse_channels_rejects_invalid_params(self) -> None:
        with self.assertRaises(ValueError):
            fuse_channels({"a": ["1"]}, rrf_k=0)
        with self.assertRaises(ValueError):
            fuse_channels({"a": ["1"]}, weights={"a": -0.5})
        with self.assertRaises(ValueError):
            fuse_channels({"a": ["1"]}, weights={"a": math.nan})

    def test_guarded_reranker_reorders_and_preserves_unscored_tail(self) -> None:
        pool = [
            RerankCandidate(doc_id="d1", text="first", base_score=0.9),
            RerankCandidate(doc_id="d2", text="second", base_score=0.8),
            RerankCandidate(doc_id="d3", text="third", base_score=0.7),
        ]
        # Reranker scores only d2 and d1; d3 must be preserved at tail (not dropped).
        guarded = GuardedReranker(_StubReranker([("d2", 0.99), ("d1", 0.50)]), preserve_pool=True)
        outcome = guarded.rerank("query", pool)
        self.assertFalse(outcome.degraded)
        self.assertEqual([r.doc_id for r in outcome.results], ["d2", "d1", "d3"])
        self.assertEqual(outcome.results[0].base_rank, 2)
        self.assertEqual(outcome.results[0].rerank_rank, 1)

    def test_guarded_reranker_rejects_hallucinated_id_and_falls_back_cleanly(self) -> None:
        pool = [
            RerankCandidate(doc_id="d1", text="first", base_score=0.9),
            RerankCandidate(doc_id="d2", text="second", base_score=0.8),
        ]
        # Fail-open mode returns primary ranking with degraded=True.
        fail_open = GuardedReranker(
            _StubReranker([("hallucinated", 1.0)]),
            fallback_on_error=True,
        )
        outcome = fail_open.rerank("q", pool)
        self.assertTrue(outcome.degraded)
        self.assertEqual([r.doc_id for r in outcome.results], ["d1", "d2"])
        self.assertIn("ProviderError", outcome.warning or "")

        # Strict mode raises ProviderError.
        strict = GuardedReranker(
            _StubReranker([("d1", math.nan)]),
            fallback_on_error=False,
        )
        with self.assertRaises(ProviderError):
            strict.rerank("q", pool)

        # Unconfigured reranker degrades gracefully without throwing.
        unconfigured = GuardedReranker(None)
        u_outcome = unconfigured.rerank("q", pool, limit=1)
        self.assertTrue(u_outcome.degraded)
        self.assertEqual([r.doc_id for r in u_outcome.results], ["d1"])


if __name__ == "__main__":
    unittest.main()
