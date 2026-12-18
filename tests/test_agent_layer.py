"""Tests for Phase 2 agent layer: LLM clients/cache/ledger, memory stores, and runtime utils."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from norma.core import (
    ChatMessage,
    CheckpointRecord,
    GuardrailViolationError,
    ProviderError,
    RecallRecord,
)
from norma.llm import ChatClient, EmbeddingClient, RetryPolicy, SQLiteLLMCache, SQLiteUsageLedger
from norma.memory import SQLiteCheckpointStore, SQLiteRecallStore
from norma.retrieval import SQLiteFullTextBackend
from norma.runtime import (
    BoundedPoller,
    InMemoryTelemetrySink,
    MCPGuardrail,
    MCPGuardrailPolicy,
    trace_span,
)
from norma.storage import SQLiteBackend
from norma.testing.fakes import FakeChatProvider, FakeEmbeddingProvider


class TestAgentLayer(unittest.TestCase):
    def test_chat_client_retry_cache_json_and_ledger(self) -> None:
        with SQLiteBackend(":memory:") as db:
            cache = SQLiteLLMCache(db)
            ledger = SQLiteUsageLedger(db)
            provider = FakeChatProvider(
                responder=lambda _msgs, _model: '```json\n{"status": "ok", "score": 42}\n```',
                fail_times=2,
            )
            sleeps: list[float] = []
            client = ChatClient(
                provider,
                retry=RetryPolicy(max_attempts=3, base_delay_s=0.1),
                cache=cache,
                ledger=ledger,
                sleep_fn=sleeps.append,
            )

            msgs = [ChatMessage(role="user", content="summarize")]
            parsed = client.complete_json(msgs, model="test-model", trace_id="tr-1")
            self.assertEqual(parsed, {"status": "ok", "score": 42})
            self.assertEqual(provider.call_count, 3)  # 2 failures + 1 success
            self.assertEqual(sleeps, [0.1, 0.2])

            # Second identical deterministic call must hit cache (0 provider calls).
            second = client.complete(msgs, model="test-model", trace_id="tr-2")
            self.assertTrue(second.cache_hit)
            self.assertEqual(provider.call_count, 3)

            summary = ledger.summary()
            self.assertEqual(summary["calls"], 2)
            self.assertEqual(summary["cache_hits"], 1)

    def test_chat_client_records_error_when_retries_exhausted(self) -> None:
        with SQLiteBackend(":memory:") as db:
            ledger = SQLiteUsageLedger(db)
            provider = FakeChatProvider(fail_times=5)
            client = ChatClient(
                provider,
                retry=RetryPolicy(max_attempts=2, base_delay_s=0.01),
                ledger=ledger,
                sleep_fn=lambda _: None,
            )
            with self.assertRaises(ProviderError):
                client.complete([ChatMessage(role="user", content="hi")], model="m")
            recent = ledger.list_recent()
            self.assertEqual(len(recent), 1)
            self.assertEqual(recent[0].status, "error")

    def test_embedding_client_caches_per_text(self) -> None:
        with SQLiteBackend(":memory:") as db:
            cache = SQLiteLLMCache(db)
            ledger = SQLiteUsageLedger(db)
            provider = FakeEmbeddingProvider(dimension=4)
            client = EmbeddingClient(provider, batch_size=2, cache=cache, ledger=ledger)

            r1 = client.embed(["alpha", "beta"], model="emb-1")
            self.assertFalse(r1.cache_hit)
            self.assertEqual(len(r1.vectors), 2)
            self.assertEqual(provider.call_count, 1)

            # Second batch has 1 cached item ("alpha") and 1 new item ("gamma").
            r2 = client.embed(["alpha", "gamma"], model="emb-1")
            self.assertFalse(r2.cache_hit)
            self.assertEqual(r2.vectors[0], r1.vectors[0])
            self.assertEqual(provider.call_count, 2)

            # Fully cached third batch makes 0 provider calls.
            r3 = client.embed(["beta", "gamma"], model="emb-1")
            self.assertTrue(r3.cache_hit)
            self.assertEqual(provider.call_count, 2)

    def test_recall_store_provenance_and_fts_sync(self) -> None:
        with SQLiteBackend(":memory:") as db:
            fts = SQLiteFullTextBackend(db)
            recall = SQLiteRecallStore(db, fts=fts, require_evidence=True)

            with self.assertRaises(GuardrailViolationError):
                recall.put(RecallRecord(record_id="bad", content="no source", evidence_refs=()))

            rec = RecallRecord(
                record_id="m1",
                content="SQLite WAL checkpoint prevents unbounded log growth",
                evidence_refs=("doc:wal-guide#L10",),
            )
            recall.put(rec)
            self.assertEqual(recall.get("m1"), rec)
            self.assertEqual([h.doc_id for h in fts.search("checkpoint")], ["m1"])

            self.assertTrue(recall.tombstone("m1"))
            self.assertIsNone(recall.get("m1"))
            self.assertEqual(fts.search("checkpoint"), [])

    def test_checkpoint_store_history_and_prune(self) -> None:
        with SQLiteBackend(":memory:") as db:
            ckpts = SQLiteCheckpointStore(db)
            for step in (1, 2, 3):
                ckpts.put(
                    CheckpointRecord(
                        checkpoint_id=f"c{step}",
                        thread_id="t1",
                        step=step,
                        state={"step": step},
                        parent_id=f"c{step - 1}" if step > 1 else None,
                    )
                )
            latest = ckpts.latest("t1")
            assert latest is not None
            self.assertEqual(latest.step, 3)
            self.assertEqual(ckpts.prune_before_step("t1", 3), 2)
            self.assertEqual([c.step for c in ckpts.history("t1")], [3])

    def test_telemetry_poller_and_mcp_guardrails(self) -> None:
        sink = InMemoryTelemetrySink()
        with trace_span("ingest.batch", sink=sink, attributes={"batch": 1}) as attrs:
            attrs["rows"] = 10
        self.assertEqual(len(sink.spans), 1)
        self.assertEqual(sink.spans[0].status, "ok")
        self.assertEqual(sink.spans[0].attributes["rows"], 10)

        calls = 0

        def flaky() -> None:
            nonlocal calls
            calls += 1
            if calls >= 2:
                raise RuntimeError("transient")

        poller = BoundedPoller(
            flaky,
            interval_s=0.0,
            max_consecutive_errors=2,
            sleep_fn=lambda _: None,
        )
        summary = poller.run(max_ticks=10)
        self.assertEqual(summary.succeeded, 1)
        self.assertEqual(summary.failed, 2)
        self.assertTrue(summary.stopped_by_error_limit)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            allowed_file = root / "notes.md"
            allowed_file.write_text("ok", encoding="utf-8")
            guard = MCPGuardrail(
                MCPGuardrailPolicy(
                    read_only=True,
                    allowed_tools=frozenset({"search", "write"}),
                    max_payload_bytes=64,
                    max_result_rows=20,
                    allowed_roots=(root,),
                )
            )
            guard.check_tool_call("search", {"q": "wal"})
            self.assertEqual(guard.clamp_limit(999), 20)
            self.assertEqual(guard.check_path_contained(allowed_file), allowed_file.resolve())

            with self.assertRaises(GuardrailViolationError):
                guard.check_tool_call("write", {"q": "x"})
            with self.assertRaises(GuardrailViolationError):
                guard.check_tool_call("search", {"q": "x" * 200})
            with self.assertRaises(GuardrailViolationError):
                guard.check_path_contained(root.parent / "outside.txt")


if __name__ == "__main__":
    unittest.main()
