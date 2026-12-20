"""Tests for Phase 2 agent layer: LLM clients/cache/ledger, memory stores, and runtime utils."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

from norma.core import (
    ChatMessage,
    CheckpointRecord,
    GuardrailViolationError,
    ProviderError,
    RateLimitError,
    RecallRecord,
)
from norma.llm import (
    AnthropicProvider,
    AsyncChatClient,
    AsyncEmbeddingClient,
    AsyncOpenAICompatibleProvider,
    ChatClient,
    CostEstimator,
    EmbeddingClient,
    ModelPricing,
    OpenAICompatibleProvider,
    RetryPolicy,
    SQLiteLLMCache,
    SQLiteUsageLedger,
    inspect_llm_env,
    load_llm_env,
)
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
from norma.testing.fakes import (
    FakeAsyncChatProvider,
    FakeAsyncEmbeddingProvider,
    FakeChatProvider,
    FakeEmbeddingProvider,
)


class _StructuredSummary(BaseModel):
    status: str
    score: int = Field(ge=0, le=100)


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

    def test_structured_pydantic_output_with_auto_repair_and_cost(self) -> None:
        responses = iter(['{"status": "ok", "score": 999}', '{"status": "ok", "score": 88}'])
        with SQLiteBackend(":memory:") as db:
            ledger = SQLiteUsageLedger(db)
            pricing = CostEstimator(
                {"demo-llm": ModelPricing(input_per_million=2.0, output_per_million=8.0)}
            )
            provider = FakeChatProvider(responder=lambda _msgs, _model: next(responses))
            client = ChatClient(provider, ledger=ledger, cost_estimator=pricing)
            result = client.complete_structured(
                [ChatMessage(role="user", content="grade this")],
                response_model=_StructuredSummary,
                model="demo-llm",
                validation_retries=1,
            )
            self.assertEqual(result, _StructuredSummary(status="ok", score=88))
            self.assertEqual(provider.call_count, 2)
            self.assertGreater(ledger.summary()["total_cost_usd"], 0.0)

    def test_async_chat_and_embedding_clients(self) -> None:
        async def _run() -> None:
            with SQLiteBackend(":memory:") as db:
                cache = SQLiteLLMCache(db)
                ledger = SQLiteUsageLedger(db)
                chat_provider = FakeAsyncChatProvider(
                    FakeChatProvider(responder=lambda _m, _model: '{"status": "pass", "score": 95}')
                )
                chat = AsyncChatClient(chat_provider, cache=cache, ledger=ledger)
                res = await chat.complete_structured(
                    [ChatMessage(role="user", content="check")],
                    response_model=_StructuredSummary,
                    model="async-m",
                )
                self.assertEqual(res.score, 95)

                emb_provider = FakeAsyncEmbeddingProvider(dimension=4)
                emb = AsyncEmbeddingClient(emb_provider, cache=cache, ledger=ledger)
                e1 = await emb.embed(["hello", "world"], model="emb-m")
                e2 = await emb.embed(["hello", "world"], model="emb-m")
                self.assertEqual(e1.vectors, e2.vectors)
                self.assertTrue(e2.cache_hit)
                self.assertEqual(emb_provider.call_count, 1)

        asyncio.run(_run())

    def test_httpx_openai_and_anthropic_providers_with_mock_transport(self) -> None:
        def openai_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v1/chat/completions":
                return httpx.Response(
                    200,
                    json={
                        "model": "gpt-test",
                        "choices": [{"message": {"content": "hello-openai"}}],
                        "usage": {
                            "prompt_tokens": 100,
                            "completion_tokens": 20,
                            "prompt_tokens_details": {"cached_tokens": 50},
                        },
                    },
                )
            if request.url.path == "/v1/embeddings":
                return httpx.Response(
                    200,
                    json={
                        "model": "emb-test",
                        "data": [{"index": 0, "embedding": [0.6, 0.8]}],
                        "usage": {"prompt_tokens": 8},
                    },
                )
            return httpx.Response(429, text="rate limited")

        with OpenAICompatibleProvider(
            base_url="https://mock.local/v1",
            api_key="test-placeholder",
            transport=httpx.MockTransport(openai_handler),
        ) as provider:
            chat_resp = provider.complete(
                [ChatMessage(role="user", content="hi")],
                model="gpt-test",
            )
            self.assertEqual(chat_resp.content, "hello-openai")
            self.assertEqual(chat_resp.cached_input_tokens, 50)
            emb_resp = provider.embed(["hi"], model="emb-test")
            self.assertEqual(emb_resp.vectors, ((0.6, 0.8),))

        def anthropic_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            if body.get("model") == "rate-limit":
                return httpx.Response(429, text="slow down")
            self.assertEqual(body.get("system"), "be brief")
            return httpx.Response(
                200,
                json={
                    "model": "claude-test",
                    "content": [{"type": "text", "text": "hello-anthropic"}],
                    "usage": {
                        "input_tokens": 40,
                        "output_tokens": 10,
                        "cache_read_input_tokens": 15,
                    },
                },
            )

        anth = AnthropicProvider(
            api_key="test-placeholder",
            transport=httpx.MockTransport(anthropic_handler),
        )
        try:
            resp = anth.complete(
                [
                    ChatMessage(role="system", content="be brief"),
                    ChatMessage(role="user", content="hi"),
                ],
                model="claude-test",
            )
            self.assertEqual(resp.content, "hello-anthropic")
            self.assertEqual(resp.cached_input_tokens, 15)
            with self.assertRaises(RateLimitError):
                anth.complete([ChatMessage(role="user", content="hi")], model="rate-limit")
        finally:
            anth.close()

    def test_openai_chat_serializes_tool_history_fields(self) -> None:
        captured: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "model": "gpt-test",
                    "choices": [{"message": {"content": "done"}, "finish_reason": "stop"}],
                },
            )

        with OpenAICompatibleProvider(
            base_url="https://mock.local/v1",
            api_key="test-placeholder",
            transport=httpx.MockTransport(handler),
        ) as provider:
            resp = provider.complete(
                [
                    ChatMessage(role="user", content="check weather"),
                    ChatMessage(
                        role="assistant",
                        content=None,
                        reasoning_content="step-1",
                        tool_calls=[
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {"name": "weather", "arguments": "{}"},
                            }
                        ],
                    ),
                    ChatMessage(
                        role="tool", content="sunny", name="weather", tool_call_id="call_1"
                    ),
                ],
                model="gpt-test",
            )
            self.assertEqual(resp.content, "done")
            msgs = captured[0]["messages"]
            assert isinstance(msgs, list)
            self.assertEqual(msgs[1]["tool_calls"][0]["id"], "call_1")
            self.assertEqual(msgs[1]["reasoning_content"], "step-1")
            self.assertIsNone(msgs[1]["content"])
            self.assertEqual(msgs[2]["tool_call_id"], "call_1")
            self.assertEqual(msgs[2]["name"], "weather")

    def test_llm_env_allowlist_and_secret_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "\n".join(
                    [
                        "# comment",
                        'export LLM_BASE_URL="https://example.invalid/v1"',
                        "LLM_API_KEY='synthetic-placeholder-key'",
                        "LLM_MODEL=model-primary",
                        "LLM_TIMEOUT=45",
                        "LLM_TRUST_ENV=false",
                        "LLM_MODEL_1=model-alt,https://alt.invalid/v1,alt-placeholder",
                        "UNRELATED_SECRET=do-not-expose",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            cfg = load_llm_env(env_path, base_environ={"LLM_MODEL": "env-override"})
            self.assertEqual(cfg.base_url, "https://example.invalid/v1")
            self.assertEqual(cfg.model, "env-override")
            self.assertEqual(cfg.timeout_s, 45.0)
            self.assertFalse(cfg.trust_env)
            self.assertNotIn("synthetic-placeholder-key", repr(cfg))

            alt = cfg.resolved_for_model("model-alt")
            self.assertEqual(alt.base_url, "https://alt.invalid/v1")
            self.assertEqual(alt.api_key, "alt-placeholder")

            # file_overrides_env=True must also let dotenv LLM_MODEL_* win over process env.
            cfg_file_wins = load_llm_env(
                env_path,
                base_environ={
                    "LLM_MODEL": "env-override",
                    "LLM_MODEL_1": "model-alt,https://env-alt.invalid/v1,env-key",
                },
                file_overrides_env=True,
            )
            self.assertEqual(cfg_file_wins.model, "model-primary")
            self.assertEqual(
                cfg_file_wins.resolved_for_model("model-alt").base_url,
                "https://alt.invalid/v1",
            )

            diag = inspect_llm_env(env_path, base_environ={})
            self.assertTrue(diag["env_llm_ready"])
            self.assertEqual(diag["env_llm_endpoint_scope"], "remote")
            self.assertNotIn("synthetic-placeholder-key", json.dumps(diag))

    def test_modern_openai_features_systemone_and_non_retryable_400(self) -> None:
        seen_payloads: list[dict[str, object]] = []
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if request.url.path == "/v1/models":
                return httpx.Response(200, json={"data": [{"id": "m-next"}]})
            body = json.loads(request.content.decode("utf-8"))
            seen_payloads.append(body)
            if request.url.path == "/v1/systemone":
                return httpx.Response(
                    200,
                    json={
                        "model": body["model"],
                        "request_id": "req-1",
                        "answers": {
                            "cls": {"type": "choice", "choice": "bugfix", "confidence": 0.9}
                        },
                        "usage": {"input_tokens": 42},
                        "latency_ms": 12.5,
                    },
                )
            if body.get("model") == "bad-param":
                return httpx.Response(400, json={"error": {"message": "bad param"}})
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "choices": [
                        {
                            "finish_reason": "tool_calls",
                            "message": {
                                "content": None,
                                "reasoning_content": "plan tool",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {"name": "lookup", "arguments": '{"q":"x"}'},
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 12,
                        "completion_tokens": 9,
                        "completion_tokens_details": {"reasoning_tokens": 5},
                    },
                },
            )

        with OpenAICompatibleProvider(
            base_url="https://mock.local/v1",
            api_key="",
            trust_env=False,
            transport=httpx.MockTransport(handler),
        ) as provider:
            self.assertEqual([m["id"] for m in provider.list_models()], ["m-next"])
            resp = provider.complete(
                [ChatMessage(role="user", content=[{"type": "text", "text": "find x"}])],
                model="m-next",
                temperature=None,
                tools=[{"type": "function", "function": {"name": "lookup", "parameters": {}}}],
                extra_body={"enable_thinking": True},
            )
            self.assertEqual(resp.content, "")
            self.assertEqual(resp.finish_reason, "tool_calls")
            self.assertEqual(resp.reasoning_content, "plan tool")
            self.assertEqual(resp.reasoning_tokens, 5)
            self.assertEqual(len(resp.tool_calls), 1)
            self.assertNotIn("temperature", seen_payloads[-1])
            self.assertTrue(seen_payloads[-1]["enable_thinking"])

            dec = provider.complete_systemone(
                {"text": "oom crash"},
                {
                    "cls": {
                        "type": "choice",
                        "instructions": "classify",
                        "criteria": {"bugfix": "b"},
                    }
                },
            )
            self.assertEqual(dec.answers["cls"]["choice"], "bugfix")
            self.assertEqual(dec.server_latency_ms, 12.5)

            # Non-retryable 400 must fail immediately on first attempt.
            before = calls
            client = ChatClient(provider, retry=RetryPolicy(max_attempts=3, base_delay_s=0.0))
            with self.assertRaises(ProviderError) as ctx:
                client.complete([ChatMessage(role="user", content="x")], model="bad-param")
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertFalse(ctx.exception.retryable)
            self.assertEqual(calls - before, 1)

        async def _check_async() -> None:
            async with AsyncOpenAICompatibleProvider(
                base_url="https://mock.local/v1",
                api_key="test-placeholder",
                trust_env=False,
                transport=httpx.MockTransport(handler),
            ) as async_provider:
                models = await async_provider.list_models()
                self.assertEqual([m["id"] for m in models], ["m-next"])
                dec = await async_provider.complete_systemone(
                    {"text": "oom"},
                    {"cls": {"type": "noul", "instructions": "urgent?"}},
                )
                self.assertEqual(dec.input_tokens, 42)
                async with AsyncEmbeddingClient(async_provider) as emb_client:
                    self.assertIsNotNone(emb_client)
            self.assertTrue(async_provider._client.is_closed)

        asyncio.run(_check_async())

    def test_injected_client_408_retry_malformed_and_embedded_json(self) -> None:
        from norma.llm import extract_json_object

        self.assertEqual(
            extract_json_object('Result:\n{"ok": true}\nDone.', allow_embedded=True),
            {"ok": True},
        )

        attempts = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            body = json.loads(request.content)
            if body["model"] == "malformed":
                return httpx.Response(200, json={"choices": []})
            if attempts == 1:
                return httpx.Response(408, text="timeout")
            return httpx.Response(200, json={"choices": [{"message": {"content": '{"v": 2}'}}]})

        injected = httpx.Client(
            base_url="https://mock.local/v1",
            transport=httpx.MockTransport(handler),
        )
        provider = OpenAICompatibleProvider(base_url="https://mock.local/v1", client=injected)
        client = ChatClient(provider, retry=RetryPolicy(max_attempts=2, base_delay_s=0.0))
        res = client.complete_json([ChatMessage(role="user", content="hi")], model="retry-408")
        self.assertEqual(res, {"v": 2})
        self.assertEqual(attempts, 2)

        before = attempts
        with self.assertRaises(ProviderError) as ctx:
            client.complete([ChatMessage(role="user", content="hi")], model="malformed")
        self.assertFalse(ctx.exception.retryable)
        self.assertEqual(attempts - before, 1)

        # Injected client must NOT be closed by provider.close()
        provider.close()
        self.assertFalse(injected.is_closed)
        injected.close()


if __name__ == "__main__":
    unittest.main()
