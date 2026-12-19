"""Secret redaction utilities for logs, ledgers, and structured diagnostics."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

_REDACTED = "[REDACTED]"

DEFAULT_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "access_token",
        "refresh_token",
        "secret",
        "secret_key",
        "password",
        "passwd",
        "private_key",
        "cookie",
        "set-cookie",
        "x-api-key",
    }
)


@dataclass(frozen=True, slots=True)
class RedactionRule:
    """Single regex-based secret redaction rule."""

    name: str
    pattern: re.Pattern[str]
    replacement: str = _REDACTED


DEFAULT_REDACTION_RULES: tuple[RedactionRule, ...] = (
    RedactionRule(
        name="pem_private_key",
        pattern=re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
        replacement="[REDACTED:PRIVATE_KEY]",
    ),
    RedactionRule(
        name="bearer_token",
        pattern=re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
        replacement=r"\1[REDACTED]",
    ),
    RedactionRule(
        name="basic_auth",
        pattern=re.compile(r"(?i)(Basic\s+)[A-Za-z0-9+/=]{8,}"),
        replacement=r"\1[REDACTED]",
    ),
    RedactionRule(
        name="url_userinfo",
        pattern=re.compile(r"(https?://)([^/\s:@]+):([^/\s@]+)@"),
        replacement=r"\1\2:[REDACTED]@",
    ),
    RedactionRule(
        name="openai_or_anthropic_key",
        pattern=re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}\b"),
        replacement="[REDACTED:API_KEY]",
    ),
    RedactionRule(
        name="github_token",
        pattern=re.compile(
            r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"
        ),
        replacement="[REDACTED:GH_TOKEN]",
    ),
    RedactionRule(
        name="aws_access_key",
        pattern=re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        replacement="[REDACTED:AWS_KEY]",
    ),
    RedactionRule(
        name="cloud_access_key",
        pattern=re.compile(r"\bLTAI[A-Za-z0-9]{12,}\b"),
        replacement="[REDACTED:CLOUD_KEY]",
    ),
    RedactionRule(
        name="kv_secret",
        pattern=re.compile(
            r"(?i)\b([A-Z0-9_]*(?:api[_-]?key|access[_-]?key|access[_-]?token|secret[_-]?key|secret|token|password|passwd))\b"
            r'(\s*[:=]\s*["\']?)([^\s"\',;}{]+)'
        ),
        replacement=r"\1\2[REDACTED]",
    ),
)


class Redactor:
    """Applies key-based and regex-based secret redaction without mutating inputs."""

    def __init__(
        self,
        *,
        rules: Iterable[RedactionRule] = DEFAULT_REDACTION_RULES,
        sensitive_keys: Iterable[str] = DEFAULT_SENSITIVE_KEYS,
    ) -> None:
        self._rules = tuple(rules)
        self._sensitive_keys = frozenset(k.lower() for k in sensitive_keys)

    def redact_text(
        self,
        text: str,
        *,
        extra_secrets: Iterable[str] = (),
        replacement: str = _REDACTED,
    ) -> str:
        """Return a copy of ``text`` with exact ``extra_secrets`` and regex patterns redacted."""
        result = text
        for secret in extra_secrets:
            if secret:
                result = result.replace(secret, replacement)
        for rule in self._rules:
            result = rule.pattern.sub(rule.replacement, result)
        return result

    def redact_value(self, value: Any) -> Any:
        """Recursively redact secrets inside strings, mappings, lists, and tuples."""
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, Mapping):
            return self.redact_mapping(value)
        if isinstance(value, list):
            return [self.redact_value(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.redact_value(item) for item in value)
        return value

    def redact_mapping(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Return a deep-copied dict with sensitive keys and secret-bearing values redacted."""
        cleaned: dict[str, Any] = {}
        for key, val in data.items():
            key_str = str(key)
            if key_str.lower() in self._sensitive_keys:
                cleaned[key_str] = _REDACTED
            else:
                cleaned[key_str] = self.redact_value(val)
        return cleaned


class RedactingLogFilter(logging.Filter):
    """Standard-library ``logging.Filter`` that redacts formatted messages and string args."""

    def __init__(self, redactor: Redactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor or Redactor()

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._redactor.redact_text(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                self._redactor.redact_text(a) if isinstance(a, str) else a for a in record.args
            )
        elif isinstance(record.args, Mapping):
            record.args = self._redactor.redact_mapping(record.args)
        return True
