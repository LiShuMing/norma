"""Sync and async LLM/Embedding clients built on httpx and Pydantic v2."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from norma.core.errors import ProviderError, RateLimitError
from norma.core.protocols import (
    AsyncChatProvider,
    AsyncEmbeddingProvider,
    ChatProvider,
    EmbeddingProvider,
)
from norma.core.types import ChatMessage, ChatResponse, EmbeddingResponse, UsageRecord
from norma.llm.cache import SQLiteLLMCache, make_cache_key
from norma.llm.ledger import SQLiteUsageLedger

TModel = TypeVar("TModel", bound=BaseModel)

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Exponential backoff configuration for transient provider failures."""

    max_attempts: int = 3
    base_delay_s: float = 0.25
    max_delay_s: float = 4.0


@dataclass(frozen=True, slots=True)
class ModelPricing:
    """Per-million-token pricing for accurate USD cost accounting."""

    input_per_million: float = 0.0
    cached_input_per_million: float = 0.0
    output_per_million: float = 0.0

    def estimate(
        self,
        *,
        input_tokens: int,
        output_tokens: int,
        cached_input_tokens: int = 0,
    ) -> float:
        uncached = max(0, input_tokens - cached_input_tokens)
        return (
            (uncached * self.input_per_million)
            + (cached_input_tokens * self.cached_input_per_million)
            + (output_tokens * self.output_per_million)
        ) / 1_000_000.0


class CostEstimator:
    """Maps model names to :class:`ModelPricing` rates."""

    def __init__(self, pricing: Mapping[str, ModelPricing] | None = None) -> None:
        self._pricing: dict[str, ModelPricing] = dict(pricing or {})

    def estimate(
        self,
        model: str,
        *,
        input_tokens: int,
        output_tokens: int,
        cached_input_tokens: int = 0,
    ) -> float:
        rate = self._pricing.get(model)
        if rate is None:
            return 0.0
        return rate.estimate(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_input_tokens=cached_input_tokens,
        )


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


def _raise_for_http_error(provider_name: str, resp: httpx.Response) -> None:
    if resp.status_code == 429:
        raise RateLimitError(f"HTTP 429 from {provider_name}")
    if resp.status_code >= 400:
        raise ProviderError(f"HTTP {resp.status_code} from {provider_name}: {resp.text[:200]}")


def _parse_openai_chat(data: dict[str, Any], *, model: str, provider_name: str) -> ChatResponse:
    choice = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})
    prompt_details = usage.get("prompt_tokens_details") or {}
    return ChatResponse(
        content=str(choice),
        model=str(data.get("model", model)),
        provider=provider_name,
        input_tokens=int(usage.get("prompt_tokens", 0)),
        output_tokens=int(usage.get("completion_tokens", 0)),
        cached_input_tokens=int(prompt_details.get("cached_tokens", 0)),
        raw=data,
    )


def _parse_openai_embeddings(
    data: dict[str, Any], *, model: str, provider_name: str
) -> EmbeddingResponse:
    items = sorted(data["data"], key=lambda item: int(item["index"]))
    vectors = tuple(tuple(float(x) for x in item["embedding"]) for item in items)
    usage = data.get("usage", {})
    return EmbeddingResponse(
        vectors=vectors,
        model=str(data.get("model", model)),
        provider=provider_name,
        input_tokens=int(usage.get("prompt_tokens", 0)),
    )


def _build_anthropic_payload(
    messages: Sequence[ChatMessage],
    *,
    model: str,
    temperature: float,
    max_tokens: int | None,
) -> dict[str, Any]:
    system_parts = [m.content for m in messages if m.role == "system"]
    chat_msgs = [
        {"role": "assistant" if m.role == "assistant" else "user", "content": m.content}
        for m in messages
        if m.role != "system"
    ]
    payload: dict[str, Any] = {
        "model": model,
        "messages": chat_msgs,
        "max_tokens": max_tokens or 1024,
        "temperature": temperature,
    }
    if system_parts:
        payload["system"] = "\n\n".join(system_parts)
    return payload


def _parse_anthropic_chat(data: dict[str, Any], *, model: str, provider_name: str) -> ChatResponse:
    blocks = data.get("content", [])
    text = "".join(
        str(block.get("text", ""))
        for block in blocks
        if isinstance(block, dict) and block.get("type") == "text"
    )
    usage = data.get("usage", {})
    return ChatResponse(
        content=text,
        model=str(data.get("model", model)),
        provider=provider_name,
        input_tokens=int(usage.get("input_tokens", 0)),
        output_tokens=int(usage.get("output_tokens", 0)),
        cached_input_tokens=int(usage.get("cache_read_input_tokens", 0)),
        raw=data,
    )


class OpenAICompatibleProvider:
    """Pooled sync ``httpx`` provider for OpenAI-compatible Chat and Embedding APIs."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        provider_name: str = "openai-compat",
        timeout_s: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_s,
            transport=transport,
        )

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
        try:
            resp = self._client.post("/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(f"network error calling {self.provider_name}: {exc}") from exc
        _raise_for_http_error(self.provider_name, resp)
        return _parse_openai_chat(resp.json(), model=model, provider_name=self.provider_name)

    def embed(self, texts: Sequence[str], *, model: str) -> EmbeddingResponse:
        try:
            resp = self._client.post("/embeddings", json={"model": model, "input": list(texts)})
        except httpx.HTTPError as exc:
            raise ProviderError(f"network error calling {self.provider_name}: {exc}") from exc
        _raise_for_http_error(self.provider_name, resp)
        return _parse_openai_embeddings(resp.json(), model=model, provider_name=self.provider_name)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> OpenAICompatibleProvider:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class AsyncOpenAICompatibleProvider:
    """Pooled async ``httpx.AsyncClient`` provider for OpenAI-compatible APIs."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        provider_name: str = "openai-compat",
        timeout_s: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_s,
            transport=transport,
        )

    async def complete(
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
        try:
            resp = await self._client.post("/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(f"network error calling {self.provider_name}: {exc}") from exc
        _raise_for_http_error(self.provider_name, resp)
        return _parse_openai_chat(resp.json(), model=model, provider_name=self.provider_name)

    async def embed(self, texts: Sequence[str], *, model: str) -> EmbeddingResponse:
        try:
            resp = await self._client.post(
                "/embeddings",
                json={"model": model, "input": list(texts)},
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"network error calling {self.provider_name}: {exc}") from exc
        _raise_for_http_error(self.provider_name, resp)
        return _parse_openai_embeddings(resp.json(), model=model, provider_name=self.provider_name)

    async def aclose(self) -> None:
        await self._client.aclose()


class AnthropicProvider:
    """Pooled sync ``httpx`` provider for Anthropic Messages API (``/v1/messages``)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.anthropic.com",
        anthropic_version: str = "2023-06-01",
        provider_name: str = "anthropic",
        timeout_s: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"x-api-key": api_key, "anthropic-version": anthropic_version},
            timeout=timeout_s,
            transport=transport,
        )

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> ChatResponse:
        payload = _build_anthropic_payload(
            messages, model=model, temperature=temperature, max_tokens=max_tokens
        )
        try:
            resp = self._client.post("/v1/messages", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(f"network error calling {self.provider_name}: {exc}") from exc
        _raise_for_http_error(self.provider_name, resp)
        return _parse_anthropic_chat(resp.json(), model=model, provider_name=self.provider_name)

    def close(self) -> None:
        self._client.close()


class AsyncAnthropicProvider:
    """Pooled async ``httpx.AsyncClient`` provider for Anthropic Messages API."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.anthropic.com",
        anthropic_version: str = "2023-06-01",
        provider_name: str = "anthropic",
        timeout_s: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"x-api-key": api_key, "anthropic-version": anthropic_version},
            timeout=timeout_s,
            transport=transport,
        )

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> ChatResponse:
        payload = _build_anthropic_payload(
            messages, model=model, temperature=temperature, max_tokens=max_tokens
        )
        try:
            resp = await self._client.post("/v1/messages", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(f"network error calling {self.provider_name}: {exc}") from exc
        _raise_for_http_error(self.provider_name, resp)
        return _parse_anthropic_chat(resp.json(), model=model, provider_name=self.provider_name)

    async def aclose(self) -> None:
        await self._client.aclose()


def _record_chat_usage(
    ledger: SQLiteUsageLedger | None,
    cost_estimator: CostEstimator | None,
    *,
    namespace: str,
    resp: ChatResponse,
    latency_ms: float,
    status: str,
    trace_id: str | None,
) -> None:
    if ledger is None:
        return
    cost_usd = 0.0
    if cost_estimator is not None and not resp.cache_hit:
        cost_usd = cost_estimator.estimate(
            resp.model,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cached_input_tokens=resp.cached_input_tokens,
        )
    ledger.record(
        UsageRecord(
            usage_id=f"u-{uuid.uuid4().hex[:12]}",
            namespace=namespace,
            provider=resp.provider,
            model=resp.model,
            operation="chat",
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cached_input_tokens=resp.cached_input_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            cache_hit=resp.cache_hit,
            status=status,  # type: ignore[arg-type]
            trace_id=trace_id,
        )
    )


class ChatClient:
    """Sync chat client with concurrency limit, retries, cache, ledger, and Pydantic outputs."""

    def __init__(
        self,
        provider: ChatProvider,
        *,
        max_concurrency: int = 4,
        retry: RetryPolicy | None = None,
        cache: SQLiteLLMCache | None = None,
        ledger: SQLiteUsageLedger | None = None,
        cost_estimator: CostEstimator | None = None,
        namespace: str = "default",
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._provider = provider
        self._semaphore = threading.Semaphore(max(1, max_concurrency))
        self._retry = retry or RetryPolicy()
        self._cache = cache
        self._ledger = ledger
        self._cost_estimator = cost_estimator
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
                    cached_input_tokens=int(cached.get("cached_input_tokens", 0)),
                    cache_hit=True,
                )
                _record_chat_usage(
                    self._ledger,
                    self._cost_estimator,
                    namespace=self._namespace,
                    resp=resp,
                    latency_ms=0.0,
                    status="ok",
                    trace_id=trace_id,
                )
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
                            "cached_input_tokens": resp.cached_input_tokens,
                        },
                    )
                _record_chat_usage(
                    self._ledger,
                    self._cost_estimator,
                    namespace=self._namespace,
                    resp=resp,
                    latency_ms=elapsed_ms,
                    status="ok",
                    trace_id=trace_id,
                )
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
        """Run a chat completion and parse a JSON value (including ```json code blocks)."""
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

    def complete_structured(
        self,
        messages: Sequence[ChatMessage],
        *,
        response_model: type[TModel],
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        validation_retries: int = 1,
        use_cache: bool = True,
        trace_id: str | None = None,
    ) -> TModel:
        """Validate LLM JSON output into a Pydantic v2 model with automatic repair retries."""
        conversation = list(messages)
        last_error: Exception | None = None
        for attempt in range(max(0, validation_retries) + 1):
            resp = self.complete(
                conversation,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                use_cache=use_cache and attempt == 0,
                trace_id=trace_id,
            )
            try:
                parsed = extract_json_object(resp.content)
                return response_model.model_validate(parsed)
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = exc
                if attempt >= validation_retries:
                    break
                conversation.append(ChatMessage(role="assistant", content=resp.content))
                conversation.append(
                    ChatMessage(
                        role="user",
                        content=(
                            f"Your response failed schema validation ({exc}). "
                            "Return ONLY valid JSON matching the required schema."
                        ),
                    )
                )
        raise ProviderError(
            f"structured output validation failed for {response_model.__name__}: {last_error}"
        ) from last_error


class AsyncChatClient:
    """Async chat client for FastAPI/asyncio services with cache, ledger, and Pydantic outputs."""

    def __init__(
        self,
        provider: AsyncChatProvider,
        *,
        max_concurrency: int = 8,
        retry: RetryPolicy | None = None,
        cache: SQLiteLLMCache | None = None,
        ledger: SQLiteUsageLedger | None = None,
        cost_estimator: CostEstimator | None = None,
        namespace: str = "default",
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._provider = provider
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._retry = retry or RetryPolicy()
        self._cache = cache
        self._ledger = ledger
        self._cost_estimator = cost_estimator
        self._namespace = namespace
        self._sleep = sleep_fn

    async def complete(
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
                    cached_input_tokens=int(cached.get("cached_input_tokens", 0)),
                    cache_hit=True,
                )
                _record_chat_usage(
                    self._ledger,
                    self._cost_estimator,
                    namespace=self._namespace,
                    resp=resp,
                    latency_ms=0.0,
                    status="ok",
                    trace_id=trace_id,
                )
                return resp

        start = time.monotonic()
        attempt = 0
        last_exc: Exception | None = None
        while attempt < max(1, self._retry.max_attempts):
            attempt += 1
            try:
                async with self._semaphore:
                    resp = await self._provider.complete(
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
                            "cached_input_tokens": resp.cached_input_tokens,
                        },
                    )
                _record_chat_usage(
                    self._ledger,
                    self._cost_estimator,
                    namespace=self._namespace,
                    resp=resp,
                    latency_ms=elapsed_ms,
                    status="ok",
                    trace_id=trace_id,
                )
                return resp
            except Exception as exc:
                last_exc = exc
                if attempt >= self._retry.max_attempts:
                    break
                delay = min(
                    self._retry.max_delay_s,
                    self._retry.base_delay_s * (2 ** (attempt - 1)),
                )
                await self._sleep(delay)

        assert last_exc is not None
        if isinstance(last_exc, ProviderError):
            raise last_exc
        raise ProviderError(f"async chat completion failed after {attempt} attempts") from last_exc

    async def complete_structured(
        self,
        messages: Sequence[ChatMessage],
        *,
        response_model: type[TModel],
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        validation_retries: int = 1,
        use_cache: bool = True,
        trace_id: str | None = None,
    ) -> TModel:
        """Async Pydantic v2 structured output with automatic repair retries."""
        conversation = list(messages)
        last_error: Exception | None = None
        for attempt in range(max(0, validation_retries) + 1):
            resp = await self.complete(
                conversation,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                use_cache=use_cache and attempt == 0,
                trace_id=trace_id,
            )
            try:
                parsed = extract_json_object(resp.content)
                return response_model.model_validate(parsed)
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = exc
                if attempt >= validation_retries:
                    break
                conversation.append(ChatMessage(role="assistant", content=resp.content))
                conversation.append(
                    ChatMessage(
                        role="user",
                        content=(
                            f"Your response failed schema validation ({exc}). "
                            "Return ONLY valid JSON matching the required schema."
                        ),
                    )
                )
        raise ProviderError(
            f"structured output validation failed for {response_model.__name__}: {last_error}"
        ) from last_error


class EmbeddingClient:
    """Batched sync embedding client with per-text content-hash caching and usage accounting."""

    def __init__(
        self,
        provider: EmbeddingProvider,
        *,
        batch_size: int = 32,
        cache: SQLiteLLMCache | None = None,
        ledger: SQLiteUsageLedger | None = None,
        cost_estimator: CostEstimator | None = None,
        namespace: str = "default",
    ) -> None:
        self._provider = provider
        self._batch_size = max(1, batch_size)
        self._cache = cache
        self._ledger = ledger
        self._cost_estimator = cost_estimator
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
            cost_usd = (
                self._cost_estimator.estimate(model, input_tokens=total_tokens, output_tokens=0)
                if self._cost_estimator is not None and not all_cached
                else 0.0
            )
            self._ledger.record(
                UsageRecord(
                    usage_id=f"u-{uuid.uuid4().hex[:12]}",
                    namespace=self._namespace,
                    provider=self._provider.provider_name,
                    model=model,
                    operation="embedding",
                    input_tokens=total_tokens,
                    output_tokens=0,
                    cost_usd=cost_usd,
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


class AsyncEmbeddingClient:
    """Batched async embedding client with per-text content-hash caching."""

    def __init__(
        self,
        provider: AsyncEmbeddingProvider,
        *,
        batch_size: int = 32,
        cache: SQLiteLLMCache | None = None,
        ledger: SQLiteUsageLedger | None = None,
        cost_estimator: CostEstimator | None = None,
        namespace: str = "default",
    ) -> None:
        self._provider = provider
        self._batch_size = max(1, batch_size)
        self._cache = cache
        self._ledger = ledger
        self._cost_estimator = cost_estimator
        self._namespace = namespace

    async def embed(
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
                resp = await self._provider.embed(batch_texts, model=model)
                total_tokens += resp.input_tokens
                for i, vec in zip(batch_idx, resp.vectors, strict=True):
                    results[i] = vec
                    if use_cache and self._cache is not None and i in cache_keys:
                        self._cache.put(cache_keys[i], "embed", {"vector": list(vec)})

        elapsed_ms = (time.monotonic() - start) * 1000.0
        all_cached = len(missing_indices) == 0
        final_vectors = tuple(vec for vec in results if vec is not None)
        if self._ledger is not None:
            cost_usd = (
                self._cost_estimator.estimate(model, input_tokens=total_tokens, output_tokens=0)
                if self._cost_estimator is not None and not all_cached
                else 0.0
            )
            self._ledger.record(
                UsageRecord(
                    usage_id=f"u-{uuid.uuid4().hex[:12]}",
                    namespace=self._namespace,
                    provider=self._provider.provider_name,
                    model=model,
                    operation="embedding",
                    input_tokens=total_tokens,
                    output_tokens=0,
                    cost_usd=cost_usd,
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
