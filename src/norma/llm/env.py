"""Allowlist-only loader for ``LLM_*`` environment settings and provider factories.

Reads only explicitly allowlisted ``LLM_*`` keys from process environment and an
optional dotenv file, never leaking unrelated credentials or printing secret values.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from norma.llm.client import (
    AnthropicProvider,
    AsyncAnthropicProvider,
    AsyncOpenAICompatibleProvider,
    OpenAICompatibleProvider,
)

LLM_ENV_ALLOWLIST: tuple[str, ...] = (
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
    "LLM_TIMEOUT",
    "LLM_PROVIDER",
    "LLM_MAX_CONCURRENT",
    "LLM_MAX_TOKENS",
    "LLM_TRUST_ENV",
)

LLM_REQUIRED_KEYS: tuple[str, ...] = (
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
)

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


def _parse_bool(raw: str | None, *, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    lowered = raw.strip().lower()
    if lowered in _TRUE_VALUES:
        return True
    if lowered in _FALSE_VALUES:
        return False
    return default


def _parse_allowlisted_dotenv(
    env_file: Path,
    allowlist: tuple[str, ...] = LLM_ENV_ALLOWLIST,
) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """Parse allowlisted ``LLM_*`` keys and optional ``LLM_MODEL_<N>`` entries."""
    if not env_file.is_file():
        return {}, {}
    allowed = set(allowlist)
    parsed: dict[str, str] = {}
    extra_models: dict[str, tuple[str, str]] = {}
    for raw_line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, raw_val = line.split("=", 1)
        key = key.strip()
        value = raw_val.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if not value:
            continue
        if key in allowed:
            parsed[key] = value
        elif key.startswith("LLM_MODEL_") and key != "LLM_MODEL":
            parts = [part.strip() for part in value.split(",")]
            if len(parts) >= 2 and parts[0] and parts[1]:
                extra_models[parts[0]] = (parts[1], parts[2] if len(parts) > 2 else "")
    return parsed, extra_models


@dataclass(frozen=True, slots=True)
class LLMEnvConfig:
    """Resolved, non-leaking LLM provider settings loaded from env/dotenv."""

    base_url: str = "https://api.openai.com/v1"
    api_key: str = field(default="", repr=False)
    model: str = ""
    provider: Literal["openai", "anthropic"] = "openai"
    timeout_s: float = 120.0
    max_concurrent: int = 4
    max_tokens: int = 4096
    trust_env: bool = True
    extra_models: dict[str, tuple[str, str]] = field(default_factory=dict, repr=False)

    def resolved_for_model(self, model_name: str | None = None) -> LLMEnvConfig:
        """Return a config targeting ``model_name``, reusing extra_models if registered."""
        if not model_name or model_name == self.model:
            return self
        if model_name in self.extra_models:
            m_url, m_key = self.extra_models[model_name]
            return LLMEnvConfig(
                base_url=m_url,
                api_key=m_key or self.api_key,
                model=model_name,
                provider=self.provider,
                timeout_s=self.timeout_s,
                max_concurrent=self.max_concurrent,
                max_tokens=self.max_tokens,
                trust_env=self.trust_env,
                extra_models=self.extra_models,
            )
        return LLMEnvConfig(
            base_url=self.base_url,
            api_key=self.api_key,
            model=model_name,
            provider=self.provider,
            timeout_s=self.timeout_s,
            max_concurrent=self.max_concurrent,
            max_tokens=self.max_tokens,
            trust_env=self.trust_env,
            extra_models=self.extra_models,
        )


def load_llm_env(
    env_file: Path | str | None = None,
    *,
    base_environ: Mapping[str, str] | None = None,
    read_file: bool = True,
    file_overrides_env: bool = False,
) -> LLMEnvConfig:
    """Load allowlisted ``LLM_*`` settings from environment and optional dotenv file.

    By default, process environment variables take precedence over ``env_file`` (which
    defaults to ``~/.env`` when ``read_file=True``). Set ``file_overrides_env=True``
    when an explicitly selected env file should override process variables.
    """
    source_env = os.environ if base_environ is None else base_environ
    from_file: dict[str, str] = {}
    file_extra_models: dict[str, tuple[str, str]] = {}
    if read_file:
        path = Path(env_file).expanduser() if env_file is not None else (Path.home() / ".env")
        from_file, file_extra_models = _parse_allowlisted_dotenv(path)

    # Pick up LLM_MODEL_* from process environment and merge respecting file_overrides_env.
    env_extra_models: dict[str, tuple[str, str]] = {}
    for key, raw_val in sorted(source_env.items()):
        if key.startswith("LLM_MODEL_") and key != "LLM_MODEL" and raw_val.strip():
            parts = [part.strip() for part in raw_val.split(",")]
            if len(parts) >= 2 and parts[0] and parts[1]:
                env_extra_models[parts[0]] = (parts[1], parts[2] if len(parts) > 2 else "")

    extra_models: dict[str, tuple[str, str]] = (
        {**env_extra_models, **file_extra_models}
        if file_overrides_env
        else {**file_extra_models, **env_extra_models}
    )

    def _get(key: str) -> str | None:
        env_val = source_env.get(key)
        file_val = from_file.get(key)
        if file_overrides_env:
            if file_val:
                return file_val
            return env_val if env_val is not None and env_val.strip() else None
        if env_val is not None and env_val.strip():
            return env_val.strip()
        return file_val

    provider_raw = (_get("LLM_PROVIDER") or "openai").strip().lower()
    provider: Literal["openai", "anthropic"] = (
        "anthropic" if provider_raw == "anthropic" else "openai"
    )
    return LLMEnvConfig(
        base_url=(_get("LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/"),
        api_key=_get("LLM_API_KEY") or "",
        model=_get("LLM_MODEL") or "",
        provider=provider,
        timeout_s=float(_get("LLM_TIMEOUT") or "120"),
        max_concurrent=max(1, int(_get("LLM_MAX_CONCURRENT") or "4")),
        max_tokens=max(1, int(_get("LLM_MAX_TOKENS") or "4096")),
        trust_env=_parse_bool(_get("LLM_TRUST_ENV"), default=True),
        extra_models=extra_models,
    )


def inspect_llm_env(
    env_file: Path | str | None = None,
    *,
    base_environ: Mapping[str, str] | None = None,
    read_file: bool = True,
) -> dict[str, Any]:
    """Return non-secret diagnostics describing ``LLM_*`` availability."""
    path = Path(env_file).expanduser() if env_file is not None else (Path.home() / ".env")
    cfg = load_llm_env(path, base_environ=base_environ, read_file=read_file)
    present: list[str] = []
    if cfg.base_url:
        present.append("LLM_BASE_URL")
    if cfg.api_key:
        present.append("LLM_API_KEY")
    if cfg.model:
        present.append("LLM_MODEL")
    missing = [k for k in LLM_REQUIRED_KEYS if k not in present]
    lower = cfg.base_url.lower()
    if not lower:
        scope = "unset"
    elif lower.startswith(("http://127.0.0.1", "http://localhost", "https://127.0.0.1")):
        scope = "loopback"
    else:
        scope = "remote"
    return {
        "env_file_exists": path.is_file(),
        "env_llm_keys_present": present,
        "env_llm_missing_required": missing,
        "env_llm_ready": not missing,
        "env_llm_provider": cfg.provider,
        "env_llm_endpoint_scope": scope,
        "env_llm_trust_env": cfg.trust_env,
        "env_llm_extra_model_count": len(cfg.extra_models),
    }


def create_chat_provider(
    config: LLMEnvConfig,
    *,
    provider: Literal["openai", "anthropic"] | None = None,
    base_url: str | None = None,
    trust_env: bool | None = None,
    timeout_s: float | None = None,
) -> OpenAICompatibleProvider | AnthropicProvider:
    """Build a sync Norma chat provider from :class:`LLMEnvConfig`."""
    kind = provider or config.provider
    eff_trust_env = config.trust_env if trust_env is None else trust_env
    eff_timeout = config.timeout_s if timeout_s is None else timeout_s
    if kind == "anthropic":
        return AnthropicProvider(
            api_key=config.api_key,
            base_url=(base_url or config.base_url).rstrip("/"),
            timeout_s=eff_timeout,
            trust_env=eff_trust_env,
        )
    return OpenAICompatibleProvider(
        base_url=(base_url or config.base_url).rstrip("/"),
        api_key=config.api_key,
        timeout_s=eff_timeout,
        trust_env=eff_trust_env,
    )


def create_async_chat_provider(
    config: LLMEnvConfig,
    *,
    provider: Literal["openai", "anthropic"] | None = None,
    base_url: str | None = None,
    trust_env: bool | None = None,
    timeout_s: float | None = None,
) -> AsyncOpenAICompatibleProvider | AsyncAnthropicProvider:
    """Build an async Norma chat provider from :class:`LLMEnvConfig`."""
    kind = provider or config.provider
    eff_trust_env = config.trust_env if trust_env is None else trust_env
    eff_timeout = config.timeout_s if timeout_s is None else timeout_s
    if kind == "anthropic":
        return AsyncAnthropicProvider(
            api_key=config.api_key,
            base_url=(base_url or config.base_url).rstrip("/"),
            timeout_s=eff_timeout,
            trust_env=eff_trust_env,
        )
    return AsyncOpenAICompatibleProvider(
        base_url=(base_url or config.base_url).rstrip("/"),
        api_key=config.api_key,
        timeout_s=eff_timeout,
        trust_env=eff_trust_env,
    )
