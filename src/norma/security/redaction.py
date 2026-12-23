"""Secret redaction utilities for logs, ledgers, and structured diagnostics."""

from __future__ import annotations

import logging
import re
import traceback
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

_REDACTED = "[REDACTED]"
_PEM_BEGIN = "-----BEGIN "
_PEM_END = "-----END "
_PEM_KEY_SUFFIX = "PRIVATE KEY"
_PEM_TRAILER = "-----"
_PEM_LABEL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ")
_PEM_PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
)


def _match_pem_marker_end(text: str, start: int, prefix: str) -> int | None:
    """Return end index of a ``-----{BEGIN|END} [A-Z0-9 ]*PRIVATE KEY-----`` marker."""
    label_start = start + len(prefix)
    j = label_start
    n = len(text)
    while j < n and text[j] in _PEM_LABEL_CHARS:
        j += 1
    if text[label_start:j].endswith(_PEM_KEY_SUFFIX) and text.startswith(_PEM_TRAILER, j):
        return j + len(_PEM_TRAILER)
    return None


def _find_next_pem_footer_end(text: str, pos: int) -> int | None:
    """Return end index of the next valid ``-----END [A-Z0-9 ]*PRIVATE KEY-----`` marker."""
    search = pos
    while True:
        end_idx = text.find(_PEM_END, search)
        if end_idx == -1:
            return None
        footer_end = _match_pem_marker_end(text, end_idx, _PEM_END)
        if footer_end is not None:
            return footer_end
        search = end_idx + len(_PEM_END)


def _redact_pem_blocks(text: str, replacement: str) -> str:
    """Linear-time ``O(n)`` replacement of PEM private-key blocks without regex backtracking."""
    if _PEM_BEGIN not in text:
        return text
    out: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        begin_idx = text.find(_PEM_BEGIN, pos)
        if begin_idx == -1:
            out.append(text[pos:])
            break
        header_end = _match_pem_marker_end(text, begin_idx, _PEM_BEGIN)
        if header_end is None:
            advance = begin_idx + len(_PEM_BEGIN)
            out.append(text[pos:advance])
            pos = advance
            continue
        footer_end = _find_next_pem_footer_end(text, header_end)
        if footer_end is None:
            # No closing PRIVATE KEY footer exists anywhere in the remaining text.
            out.append(text[pos:])
            break
        out.append(text[pos:begin_idx])
        out.append(replacement)
        pos = footer_end
    return "".join(out)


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
        pattern=_PEM_PRIVATE_KEY_PATTERN,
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
            if rule.name == "pem_private_key" and rule.pattern == _PEM_PRIVATE_KEY_PATTERN:
                result = _redact_pem_blocks(result, rule.replacement)
            else:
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
    """Standard-library ``logging.Filter`` that redacts formatted messages, args, and exceptions."""

    def __init__(self, redactor: Redactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor or Redactor()

    def _sanitize_arg(self, arg: Any) -> Any:
        if isinstance(arg, Mapping):
            return self._redactor.redact_mapping(arg)
        if isinstance(arg, list):
            return [self._sanitize_arg(item) for item in arg]
        if isinstance(arg, tuple):
            return tuple(self._sanitize_arg(item) for item in arg)
        if isinstance(arg, str):
            return self._redactor.redact_text(arg)
        return arg

    def filter(self, record: logging.LogRecord) -> bool:
        sanitized_args: Any = record.args
        if isinstance(record.args, Mapping):
            sanitized_args = self._redactor.redact_mapping(record.args)
        elif isinstance(record.args, tuple):
            sanitized_args = tuple(self._sanitize_arg(a) for a in record.args)

        if not record.args and isinstance(record.msg, (Mapping, list, tuple)):
            formatted = str(self._redactor.redact_value(record.msg))
        else:
            record.args = sanitized_args
            try:
                formatted = record.getMessage()
            except Exception:
                msg_str = self._redactor.redact_text(str(record.msg))
                args_str = self._redactor.redact_text(repr(sanitized_args))
                formatted = f"{msg_str} (args={args_str})"

        record.msg = self._redactor.redact_text(formatted)
        record.args = None

        if record.exc_info:
            if not record.exc_text and isinstance(record.exc_info, tuple):
                exc_type, exc_val, exc_tb = record.exc_info
                if exc_type is not None:
                    record.exc_text = "".join(
                        traceback.format_exception(exc_type, exc_val, exc_tb)
                    ).rstrip("\n")
            if record.exc_text:
                record.exc_text = self._redactor.redact_text(record.exc_text)
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = self._redactor.redact_text(record.exc_text)

        if record.stack_info:
            record.stack_info = self._redactor.redact_text(record.stack_info)

        return True
