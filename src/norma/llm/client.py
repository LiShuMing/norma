"""Sync and async LLM/Embedding clients built on httpx and Pydantic v2."""

from __future__ import annotations

import asyncio
import inspect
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
from norma.core.types import (
    ChatMessage,
    ChatResponse,
    DecisionResponse,
    EmbeddingResponse,
    UsageRecord,
)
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


def extract_json_object(text: str, *, allow_embedded: bool = False) -> Any:
    """Parse strict JSON, fenced ```json blocks, or optionally an embedded object."""
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        match = _FENCED_JSON_RE.search(stripped)
        if match is not None:
            return json.loads(match.group(1).strip())
        if allow_embedded:
            start = stripped.find("{")
            end = stripped.rfind("}")
            if 0 <= start < end:
                return json.loads(stripped[start : end + 1])
        raise


def _raise_for_http_error(provider_name: str, resp: httpx.Response) -> None:
    if resp.status_code == 429:
        raise RateLimitError(f"HTTP 429 from {provider_name}", status_code=429, response=resp)
    if resp.status_code == 408 or resp.status_code >= 500:
        raise ProviderError(
            f"HTTP {resp.status_code} from {provider_name}: {resp.text[:200]}",
            status_code=resp.status_code,
            retryable=True,
            response=resp,
        )
    if resp.status_code >= 400:
        raise ProviderError(
            f"HTTP {resp.status_code} from {provider_name}: {resp.text[:200]}",
            status_code=resp.status_code,
            retryable=False,
            response=resp,
        )


def _should_retry_exception(exc: Exception) -> bool:
    if isinstance(exc, RateLimitError):
        return True
    if isinstance(exc, ProviderError):
        return exc.retryable
    return True


def _serialize_message_content(content: str | Sequence[Mapping[str, Any]] | None) -> Any:
    if content is None or isinstance(content, str):
        return content
    return [dict(part) for part in content]


def _serialize_openai_message(message: ChatMessage) -> dict[str, Any]:
    out: dict[str, Any] = {
        "role": message.role,
        "content": _serialize_message_content(message.content),
    }
    if message.name is not None:
        out["name"] = message.name
    if message.tool_call_id is not None:
        out["tool_call_id"] = message.tool_call_id
    if message.tool_calls is not None:
        out["tool_calls"] = [dict(tc) for tc in message.tool_calls]
    if message.reasoning_content is not None:
        out["reasoning_content"] = message.reasoning_content
    return out


def _build_openai_chat_payload(
    messages: Sequence[ChatMessage],
    *,
    model: str,
    temperature: float | None,
    max_tokens: int | None,
    seed: int | None,
    reasoning_effort: str | None,
    tools: Sequence[Mapping[str, Any]] | None,
    tool_choice: Any,
    response_format: Mapping[str, Any] | None,
    extra_body: Mapping[str, Any] | None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [_serialize_openai_message(m) for m in messages],
    }
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    if seed is not None:
        payload["seed"] = seed
    if reasoning_effort is not None:
        payload["reasoning_effort"] = reasoning_effort
    if tools is not None:
        payload["tools"] = [dict(t) for t in tools]
    if tool_choice is not None:
        payload["tool_choice"] = tool_choice
    if response_format is not None:
        payload["response_format"] = dict(response_format)
    if extra_body:
        payload.update(extra_body)
    return payload


def _parse_openai_chat(
    data: dict[str, Any],
    *,
    model: str,
    provider_name: str,
    latency_ms: float = 0.0,
) -> ChatResponse:
    try:
        choices = data["choices"]
        if not isinstance(choices, list) or not choices:
            raise KeyError("choices")
        choice = choices[0]
        if not isinstance(choice, Mapping):
            raise TypeError("choice")
        message = choice["message"]
        if not isinstance(message, Mapping):
            raise TypeError("message")
    except (KeyError, IndexError, TypeError) as exc:
        raise ProviderError(
            f"malformed response from {provider_name}: missing choices[0].message",
            retryable=False,
        ) from exc
    raw_content = message.get("content")
    content = "" if raw_content is None else str(raw_content)
    reasoning_raw = message.get("reasoning_content")
    reasoning_content = "" if reasoning_raw is None else str(reasoning_raw)
    raw_tool_calls = message.get("tool_calls") or ()
    tool_calls = tuple(dict(tc) for tc in raw_tool_calls if isinstance(tc, Mapping))
    usage = data.get("usage") or {}
    prompt_details = usage.get("prompt_tokens_details") or {}
    completion_details = usage.get("completion_tokens_details") or {}
    return ChatResponse(
        content=content,
        model=str(data.get("model", model)),
        provider=provider_name,
        input_tokens=int(usage.get("prompt_tokens", 0)),
        output_tokens=int(usage.get("completion_tokens", 0)),
        cached_input_tokens=int(prompt_details.get("cached_tokens", 0)),
        raw=data,
        finish_reason=str(choice.get("finish_reason") or ""),
        reasoning_content=reasoning_content,
        reasoning_tokens=int(completion_details.get("reasoning_tokens", 0)),
        tool_calls=tool_calls,
        latency_ms=latency_ms,
    )


def _parse_systemone(
    data: dict[str, Any],
    *,
    model: str,
    provider_name: str,
    latency_ms: float,
) -> DecisionResponse:
    usage = data.get("usage") or {}
    server_lat = data.get("latency_ms")
    return DecisionResponse(
        model=str(data.get("model", model)),
        provider=provider_name,
        answers=dict(data.get("answers") or {}),
        input_tokens=int(usage.get("input_tokens", 0)),
        latency_ms=latency_ms,
        server_latency_ms=float(server_lat) if server_lat is not None else None,
        request_id=str(data.get("request_id") or ""),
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
    temperature: float | None,
    max_tokens: int | None,
    extra_body: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    system_parts = [
        str(m.content) for m in messages if m.role == "system" and m.content is not None
    ]
    chat_msgs = [
        {
            "role": "assistant" if m.role == "assistant" else "user",
            "content": _serialize_message_content(m.content),
        }
        for m in messages
        if m.role != "system"
    ]
    payload: dict[str, Any] = {
        "model": model,
        "messages": chat_msgs,
        "max_tokens": max_tokens or 1024,
    }
    if temperature is not None:
        payload["temperature"] = temperature
    if system_parts:
        payload["system"] = "\n\n".join(system_parts)
    if extra_body:
        payload.update(extra_body)
    return payload


def _parse_anthropic_chat(
    data: dict[str, Any],
    *,
    model: str,
    provider_name: str,
    latency_ms: float = 0.0,
) -> ChatResponse:
    blocks = data.get("content", [])
    text = "".join(
        str(block.get("text", ""))
        for block in blocks
        if isinstance(block, dict) and block.get("type") == "text"
    )
    thinking = "".join(
        str(block.get("thinking", ""))
        for block in blocks
        if isinstance(block, dict) and block.get("type") == "thinking"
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
        finish_reason=str(data.get("stop_reason") or ""),
        reasoning_content=thinking,
        latency_ms=latency_ms,
    )


class OpenAICompatibleProvider:
    """Pooled sync ``httpx`` provider for OpenAI-compatible Chat, Embedding, and SystemOne APIs."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        provider_name: str = "openai-compat",
        timeout_s: float = 60.0,
        trust_env: bool = True,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._own_client = client is None
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.Client(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=timeout_s,
            trust_env=trust_env,
            transport=transport,
        )

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
        seed: int | None = None,
        reasoning_effort: str | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: Any = None,
        response_format: Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> ChatResponse:
        payload = _build_openai_chat_payload(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            reasoning_effort=reasoning_effort,
            tools=tools,
            tool_choice=tool_choice,
            response_format=response_format,
            extra_body=extra_body,
        )
        start = time.monotonic()
        try:
            resp = self._client.post("/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        latency_ms = (time.monotonic() - start) * 1000.0
        _raise_for_http_error(self.provider_name, resp)
        return _parse_openai_chat(
            resp.json(), model=model, provider_name=self.provider_name, latency_ms=latency_ms
        )

    def list_models(self) -> list[dict[str, Any]]:
        """List available model descriptors from ``GET /models``."""
        try:
            resp = self._client.get("/models")
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        _raise_for_http_error(self.provider_name, resp)
        data = resp.json().get("data")
        return [dict(item) for item in data] if isinstance(data, list) else []

    def complete_systemone(
        self,
        state: Any,
        questions: Mapping[str, Mapping[str, Any]],
        *,
        model: str = "decision-model",
        extra_body: Mapping[str, Any] | None = None,
    ) -> DecisionResponse:
        """Invoke a System-1 structured decision endpoint (``POST /systemone``)."""
        payload: dict[str, Any] = {
            "model": model,
            "state": state,
            "questions": {k: dict(v) for k, v in questions.items()},
        }
        if extra_body:
            payload.update(extra_body)
        start = time.monotonic()
        try:
            resp = self._client.post("/systemone", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        latency_ms = (time.monotonic() - start) * 1000.0
        _raise_for_http_error(self.provider_name, resp)
        return _parse_systemone(
            resp.json(), model=model, provider_name=self.provider_name, latency_ms=latency_ms
        )

    def embed(self, texts: Sequence[str], *, model: str) -> EmbeddingResponse:
        try:
            resp = self._client.post("/embeddings", json={"model": model, "input": list(texts)})
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        _raise_for_http_error(self.provider_name, resp)
        return _parse_openai_embeddings(resp.json(), model=model, provider_name=self.provider_name)

    def close(self) -> None:
        if self._own_client:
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
        api_key: str = "",
        provider_name: str = "openai-compat",
        timeout_s: float = 60.0,
        trust_env: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._own_client = client is None
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=timeout_s,
            trust_env=trust_env,
            transport=transport,
        )

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
        seed: int | None = None,
        reasoning_effort: str | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: Any = None,
        response_format: Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> ChatResponse:
        payload = _build_openai_chat_payload(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            reasoning_effort=reasoning_effort,
            tools=tools,
            tool_choice=tool_choice,
            response_format=response_format,
            extra_body=extra_body,
        )
        start = time.monotonic()
        try:
            resp = await self._client.post("/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        latency_ms = (time.monotonic() - start) * 1000.0
        _raise_for_http_error(self.provider_name, resp)
        return _parse_openai_chat(
            resp.json(), model=model, provider_name=self.provider_name, latency_ms=latency_ms
        )

    async def list_models(self) -> list[dict[str, Any]]:
        """List available model descriptors from ``GET /models``."""
        try:
            resp = await self._client.get("/models")
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        _raise_for_http_error(self.provider_name, resp)
        data = resp.json().get("data")
        return [dict(item) for item in data] if isinstance(data, list) else []

    async def complete_systemone(
        self,
        state: Any,
        questions: Mapping[str, Mapping[str, Any]],
        *,
        model: str = "decision-model",
        extra_body: Mapping[str, Any] | None = None,
    ) -> DecisionResponse:
        """Invoke a System-1 structured decision endpoint (``POST /systemone``)."""
        payload: dict[str, Any] = {
            "model": model,
            "state": state,
            "questions": {k: dict(v) for k, v in questions.items()},
        }
        if extra_body:
            payload.update(extra_body)
        start = time.monotonic()
        try:
            resp = await self._client.post("/systemone", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        latency_ms = (time.monotonic() - start) * 1000.0
        _raise_for_http_error(self.provider_name, resp)
        return _parse_systemone(
            resp.json(), model=model, provider_name=self.provider_name, latency_ms=latency_ms
        )

    async def embed(self, texts: Sequence[str], *, model: str) -> EmbeddingResponse:
        try:
            resp = await self._client.post(
                "/embeddings",
                json={"model": model, "input": list(texts)},
            )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        _raise_for_http_error(self.provider_name, resp)
        return _parse_openai_embeddings(resp.json(), model=model, provider_name=self.provider_name)

    async def aclose(self) -> None:
        if self._own_client:
            await self._client.aclose()

    async def __aenter__(self) -> AsyncOpenAICompatibleProvider:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()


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
        trust_env: bool = True,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._own_client = client is None
        self._client = client or httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"x-api-key": api_key, "anthropic-version": anthropic_version},
            timeout=timeout_s,
            trust_env=trust_env,
            transport=transport,
        )

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> ChatResponse:
        payload = _build_anthropic_payload(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )
        start = time.monotonic()
        try:
            resp = self._client.post("/v1/messages", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        latency_ms = (time.monotonic() - start) * 1000.0
        _raise_for_http_error(self.provider_name, resp)
        return _parse_anthropic_chat(
            resp.json(), model=model, provider_name=self.provider_name, latency_ms=latency_ms
        )

    def close(self) -> None:
        if self._own_client:
            self._client.close()

    def __enter__(self) -> AnthropicProvider:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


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
        trust_env: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._own_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"x-api-key": api_key, "anthropic-version": anthropic_version},
            timeout=timeout_s,
            trust_env=trust_env,
            transport=transport,
        )

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> ChatResponse:
        payload = _build_anthropic_payload(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )
        start = time.monotonic()
        try:
            resp = await self._client.post("/v1/messages", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"network error calling {self.provider_name}: {exc}", retryable=True
            ) from exc
        latency_ms = (time.monotonic() - start) * 1000.0
        _raise_for_http_error(self.provider_name, resp)
        return _parse_anthropic_chat(
            resp.json(), model=model, provider_name=self.provider_name, latency_ms=latency_ms
        )

    async def aclose(self) -> None:
        if self._own_client:
            await self._client.aclose()

    async def __aenter__(self) -> AsyncAnthropicProvider:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()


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
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
        use_cache: bool = True,
        trace_id: str | None = None,
        seed: int | None = None,
        reasoning_effort: str | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: Any = None,
        response_format: Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> ChatResponse:
        extra_kwargs: dict[str, Any] = {}
        if seed is not None:
            extra_kwargs["seed"] = seed
        if reasoning_effort is not None:
            extra_kwargs["reasoning_effort"] = reasoning_effort
        if tools is not None:
            extra_kwargs["tools"] = tools
        if tool_choice is not None:
            extra_kwargs["tool_choice"] = tool_choice
        if response_format is not None:
            extra_kwargs["response_format"] = response_format
        if extra_body is not None:
            extra_kwargs["extra_body"] = extra_body

        cache_key: str | None = None
        if use_cache and self._cache is not None and temperature in (0.0, None):
            cache_payload: dict[str, Any] = {
                "provider": self._provider.provider_name,
                "model": model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "messages": [_serialize_openai_message(m) for m in messages],
            }
            if extra_kwargs:
                cache_payload["extra"] = extra_kwargs
            cache_key = make_cache_key("chat", cache_payload)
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
                    finish_reason=str(cached.get("finish_reason", "")),
                    reasoning_content=str(cached.get("reasoning_content", "")),
                    reasoning_tokens=int(cached.get("reasoning_tokens", 0)),
                    tool_calls=tuple(cached.get("tool_calls", ())),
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
                        **extra_kwargs,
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
                            "finish_reason": resp.finish_reason,
                            "reasoning_content": resp.reasoning_content,
                            "reasoning_tokens": resp.reasoning_tokens,
                            "tool_calls": list(resp.tool_calls),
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
                if not _should_retry_exception(exc) or attempt >= self._retry.max_attempts:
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

    def close(self) -> None:
        """Close the underlying provider transport if it exposes ``close()``."""
        closer = getattr(self._provider, "close", None)
        if callable(closer):
            closer()

    def __enter__(self) -> ChatClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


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
        semaphore: asyncio.Semaphore | None = None,
    ) -> None:
        self._provider = provider
        self._semaphore = semaphore or asyncio.Semaphore(max(1, max_concurrency))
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
        temperature: float | None = 0.0,
        max_tokens: int | None = None,
        use_cache: bool = True,
        trace_id: str | None = None,
        seed: int | None = None,
        reasoning_effort: str | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: Any = None,
        response_format: Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> ChatResponse:
        extra_kwargs: dict[str, Any] = {}
        if seed is not None:
            extra_kwargs["seed"] = seed
        if reasoning_effort is not None:
            extra_kwargs["reasoning_effort"] = reasoning_effort
        if tools is not None:
            extra_kwargs["tools"] = tools
        if tool_choice is not None:
            extra_kwargs["tool_choice"] = tool_choice
        if response_format is not None:
            extra_kwargs["response_format"] = response_format
        if extra_body is not None:
            extra_kwargs["extra_body"] = extra_body

        cache_key: str | None = None
        if use_cache and self._cache is not None and temperature in (0.0, None):
            cache_payload: dict[str, Any] = {
                "provider": self._provider.provider_name,
                "model": model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "messages": [_serialize_openai_message(m) for m in messages],
            }
            if extra_kwargs:
                cache_payload["extra"] = extra_kwargs
            cache_key = make_cache_key("chat", cache_payload)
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
                    finish_reason=str(cached.get("finish_reason", "")),
                    reasoning_content=str(cached.get("reasoning_content", "")),
                    reasoning_tokens=int(cached.get("reasoning_tokens", 0)),
                    tool_calls=tuple(cached.get("tool_calls", ())),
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
                        **extra_kwargs,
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
                            "finish_reason": resp.finish_reason,
                            "reasoning_content": resp.reasoning_content,
                            "reasoning_tokens": resp.reasoning_tokens,
                            "tool_calls": list(resp.tool_calls),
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
                if not _should_retry_exception(exc) or attempt >= self._retry.max_attempts:
                    break
                delay = min(
                    self._retry.max_delay_s,
                    self._retry.base_delay_s * (2 ** (attempt - 1)),
                )
                await self._sleep(delay)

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
        raise ProviderError(f"async chat completion failed after {attempt} attempts") from last_exc

    async def complete_json(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        use_cache: bool = True,
        trace_id: str | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> Any:
        """Run an async chat completion and parse strict or fenced JSON."""
        resp = await self.complete(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            use_cache=use_cache,
            trace_id=trace_id,
            extra_body=extra_body,
        )
        try:
            return extract_json_object(resp.content)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"model '{model}' did not return valid JSON") from exc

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

    async def aclose(self) -> None:
        """Close the underlying async provider transport if it exposes ``aclose()``."""
        closer = getattr(self._provider, "aclose", None)
        if callable(closer):
            result = closer()
            if inspect.isawaitable(result):
                await result

    async def __aenter__(self) -> AsyncChatClient:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()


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

    def close(self) -> None:
        """Close the underlying provider transport if it exposes ``close()``."""
        closer = getattr(self._provider, "close", None)
        if callable(closer):
            closer()

    def __enter__(self) -> EmbeddingClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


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

    async def aclose(self) -> None:
        """Close the underlying async provider transport if it exposes ``aclose()``."""
        closer = getattr(self._provider, "aclose", None)
        if callable(closer):
            result = closer()
            if inspect.isawaitable(result):
                await result

    async def __aenter__(self) -> AsyncEmbeddingClient:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()
