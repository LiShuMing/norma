"""Resilient Chat and Embedding clients with concurrency control, retries, cache, and ledger."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from norma.core.errors import ProviderError, RateLimitError
from norma.core.protocols import ChatProvider, EmbeddingProvider
from norma.core.types import ChatMessage, ChatResponse, EmbeddingResponse, UsageRecord
from norma.llm.cache import SQLiteLLMCache, make_cache_key
from norma.llm.ledger import SQLiteUsageLedger

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Exponential backoff configuration for transient provider failures."""

    max_attempts: int = 3
    base_delay_s: float = 0.25
    max_delay_s: float = 4.0


def extract_json_object(text: str) -> Any:
    """Parse strict JSON or fenced ```json blocks from LLM output."""
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        match = _FENCED_JSON_RE.search(stripped)
        if match is not None:
            return json.loads(match.group(1).strip())
        raise


class OpenAICompatibleProvider:
    """Zero-dependency HTTP provider for OpenAI-compatible ``/chat/completions`` & ``/embeddings``.

    Uses Python's standard ``urllib.request`` so basic deployments do not require ``httpx``.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        provider_name: str = "openai-compat",
        timeout_s: float = 60.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.provider_name = provider_name
        self._timeout_s = timeout_s

    def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self._base_url}{path}",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout_s) as resp:
                parsed: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
                return parsed
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise RateLimitError(f"HTTP 429 from {self.provider_name}") from exc
            raise ProviderError(f"HTTP {exc.code} from {self.provider_name}") from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"network error calling {self.provider_name}: {exc}") from exc

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> ChatResponse:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        data = self._post_json("/chat/completions", payload)
        choice = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        return ChatResponse(
            content=str(choice),
            model=str(data.get("model", model)),
            provider=self.provider_name,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            raw=data,
        )

    def embed(self, texts: Sequence[str], *, model: str) -> EmbeddingResponse:
        data = self._post_json("/embeddings", {"model": model, "input": list(texts)})
        items = sorted(data["data"], key=lambda item: int(item["index"]))
        vectors = tuple(tuple(float(x) for x in item["embedding"]) for item in items)
        usage = data.get("usage", {})
        return EmbeddingResponse(
            vectors=vectors,
            model=str(data.get("model", model)),
            provider=self.provider_name,
            input_tokens=int(usage.get("prompt_tokens", 0)),
        )


class ChatClient:
    """High-level chat client with semaphore concurrency, retries, caching, and usage ledger."""

    def __init__(
        self,
        provider: ChatProvider,
        *,
        max_concurrency: int = 4,
        retry: RetryPolicy | None = None,
        cache: SQLiteLLMCache | None = None,
        ledger: SQLiteUsageLedger | None = None,
        namespace: str = "default",
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._provider = provider
        self._semaphore = threading.Semaphore(max(1, max_concurrency))
        self._retry = retry or RetryPolicy()
        self._cache = cache
        self._ledger = ledger
        self._namespace = namespace
        self._sleep = sleep_fn

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        use_cache: bool = True,
        trace_id: str | None = None,
    ) -> ChatResponse:
        cache_key: str | None = None
        if use_cache and self._cache is not None and temperature == 0.0:
            cache_key = make_cache_key(
                "chat",
                {
                    "provider": self._provider.provider_name,
                    "model": model,
                    "max_tokens": max_tokens,
                    "messages": [{"role": m.role, "content": m.content} for m in messages],
                },
            )
            cached = self._cache.get(cache_key)
            if cached is not None:
                resp = ChatResponse(
                    content=str(cached["content"]),
                    model=str(cached["model"]),
                    provider=str(cached["provider"]),
                    input_tokens=int(cached.get("input_tokens", 0)),
                    output_tokens=int(cached.get("output_tokens", 0)),
                    cache_hit=True,
                )
                self._record_usage(resp, latency_ms=0.0, status="ok", trace_id=trace_id)
                return resp

        start = time.monotonic()
        attempt = 0
        last_exc: Exception | None = None
        while attempt < max(1, self._retry.max_attempts):
            attempt += 1
            try:
                with self._semaphore:
                    resp = self._provider.complete(
                        messages,
                        model=model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                elapsed_ms = (time.monotonic() - start) * 1000.0
                if cache_key is not None and self._cache is not None:
                    self._cache.put(
                        cache_key,
                        "chat",
                        {
                            "content": resp.content,
                            "model": resp.model,
                            "provider": resp.provider,
                            "input_tokens": resp.input_tokens,
                            "output_tokens": resp.output_tokens,
                        },
                    )
                self._record_usage(resp, latency_ms=elapsed_ms, status="ok", trace_id=trace_id)
                return resp
            except Exception as exc:
                last_exc = exc
                if attempt >= self._retry.max_attempts:
                    break
                delay = min(
                    self._retry.max_delay_s,
                    self._retry.base_delay_s * (2 ** (attempt - 1)),
                )
                self._sleep(delay)

        elapsed_ms = (time.monotonic() - start) * 1000.0
        if self._ledger is not None:
            self._ledger.record(
                UsageRecord(
                    usage_id=f"u-{uuid.uuid4().hex[:12]}",
                    namespace=self._namespace,
                    provider=self._provider.provider_name,
                    model=model,
                    operation="chat",
                    input_tokens=0,
                    output_tokens=0,
                    latency_ms=elapsed_ms,
                    status="error",
                    trace_id=trace_id,
                )
            )
        assert last_exc is not None
        if isinstance(last_exc, ProviderError):
            raise last_exc
        raise ProviderError(f"chat completion failed after {attempt} attempts: {last_exc}") from (
            last_exc
        )

    def complete_json(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        use_cache: bool = True,
        trace_id: str | None = None,
    ) -> Any:
        """Run a chat completion and parse a JSON object (including ```json code blocks)."""
        resp = self.complete(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            use_cache=use_cache,
            trace_id=trace_id,
        )
        try:
            return extract_json_object(resp.content)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"model '{model}' did not return valid JSON") from exc

    def _record_usage(
        self,
        resp: ChatResponse,
        *,
        latency_ms: float,
        status: str,
        trace_id: str | None,
    ) -> None:
        if self._ledger is None:
            return
        self._ledger.record(
            UsageRecord(
                usage_id=f"u-{uuid.uuid4().hex[:12]}",
                namespace=self._namespace,
                provider=resp.provider,
                model=resp.model,
                operation="chat",
                input_tokens=resp.input_tokens,
                output_tokens=resp.output_tokens,
                cached_input_tokens=resp.cached_input_tokens,
                latency_ms=latency_ms,
                cache_hit=resp.cache_hit,
                status=status,  # type: ignore[arg-type]
                trace_id=trace_id,
            )
        )


class EmbeddingClient:
    """Batched embedding client with per-text content-hash caching and usage accounting."""

    def __init__(
        self,
        provider: EmbeddingProvider,
        *,
        batch_size: int = 32,
        cache: SQLiteLLMCache | None = None,
        ledger: SQLiteUsageLedger | None = None,
        namespace: str = "default",
    ) -> None:
        self._provider = provider
        self._batch_size = max(1, batch_size)
        self._cache = cache
        self._ledger = ledger
        self._namespace = namespace

    def embed(
        self,
        texts: Sequence[str],
        *,
        model: str,
        use_cache: bool = True,
        trace_id: str | None = None,
    ) -> EmbeddingResponse:
        if not texts:
            return EmbeddingResponse(
                vectors=(),
                model=model,
                provider=self._provider.provider_name,
                input_tokens=0,
                cache_hit=True,
            )

        results: list[tuple[float, ...] | None] = [None] * len(texts)
        missing_indices: list[int] = []
        cache_keys: dict[int, str] = {}

        for idx, text in enumerate(texts):
            if use_cache and self._cache is not None:
                ck = make_cache_key(
                    "embed",
                    {"provider": self._provider.provider_name, "model": model, "text": text},
                )
                cache_keys[idx] = ck
                cached = self._cache.get(ck)
                if cached is not None:
                    results[idx] = tuple(float(v) for v in cached["vector"])
                    continue
            missing_indices.append(idx)

        total_tokens = 0
        start = time.monotonic()
        if missing_indices:
            for offset in range(0, len(missing_indices), self._batch_size):
                batch_idx = missing_indices[offset : offset + self._batch_size]
                batch_texts = [texts[i] for i in batch_idx]
                resp = self._provider.embed(batch_texts, model=model)
                total_tokens += resp.input_tokens
                for i, vec in zip(batch_idx, resp.vectors, strict=True):
                    results[i] = vec
                    if use_cache and self._cache is not None and i in cache_keys:
                        self._cache.put(cache_keys[i], "embed", {"vector": list(vec)})

        elapsed_ms = (time.monotonic() - start) * 1000.0
        all_cached = len(missing_indices) == 0
        final_vectors = tuple(vec for vec in results if vec is not None)
        if self._ledger is not None:
            self._ledger.record(
                UsageRecord(
                    usage_id=f"u-{uuid.uuid4().hex[:12]}",
                    namespace=self._namespace,
                    provider=self._provider.provider_name,
                    model=model,
                    operation="embedding",
                    input_tokens=total_tokens,
                    output_tokens=0,
                    latency_ms=elapsed_ms,
                    cache_hit=all_cached,
                    status="ok",
                    trace_id=trace_id,
                )
            )
        return EmbeddingResponse(
            vectors=final_vectors,
            model=model,
            provider=self._provider.provider_name,
            input_tokens=total_tokens,
            cache_hit=all_cached,
        )
