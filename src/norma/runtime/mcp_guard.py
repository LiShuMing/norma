"""Fail-closed MCP tool invocation guardrails."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from norma.core.errors import GuardrailViolationError

_EXACT_PATH_KEYS = frozenset(
    {
        "path",
        "paths",
        "filepath",
        "filepaths",
        "file_path",
        "file_paths",
        "file",
        "filename",
        "file_name",
        "dir",
        "dirs",
        "directory",
        "directories",
        "folder",
        "root",
        "roots",
        "cwd",
        "workdir",
        "working_dir",
        "working_directory",
    }
)
_PATH_KEY_SUFFIXES = (
    "_path",
    "_paths",
    "_filepath",
    "_filepaths",
    "_dir",
    "_dirs",
    "_directory",
    "_directories",
    "_root",
    "_roots",
    "_file",
)
_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])")
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")


def _normalize_tool_name(tool_name: str) -> str:
    return tool_name.strip().lower()


def _tool_name_tokens(tool_name: str) -> set[str]:
    snake = _CAMEL_BOUNDARY_RE.sub(r"\1_\2", tool_name.strip()).lower()
    return {tok for tok in _TOKEN_SPLIT_RE.split(snake) if tok}


def _is_path_key(key: str) -> bool:
    normalized = _CAMEL_BOUNDARY_RE.sub(r"\1_\2", key.strip()).lower()
    if normalized in _EXACT_PATH_KEYS:
        return True
    return normalized.endswith(_PATH_KEY_SUFFIXES)


@dataclass(frozen=True, slots=True)
class MCPGuardrailPolicy:
    """Policy governing tool execution, payload sizes, and filesystem roots."""

    read_only: bool = True
    allowed_tools: frozenset[str] | None = None
    allow_unlisted_tools: bool = False
    mutating_tools: frozenset[str] = field(
        default_factory=lambda: frozenset({"write", "delete", "update", "insert", "execute"})
    )
    max_payload_bytes: int = 256 * 1024
    max_result_rows: int = 500
    allowed_roots: tuple[Path, ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.max_result_rows, bool) or self.max_result_rows < 1:
            raise ValueError(f"max_result_rows must be >= 1, got {self.max_result_rows}")
        if isinstance(self.max_payload_bytes, bool) or self.max_payload_bytes < 0:
            raise ValueError(f"max_payload_bytes must be >= 0, got {self.max_payload_bytes}")
        if self.allowed_tools is not None:
            normalized_allowed = frozenset(
                _normalize_tool_name(name) for name in self.allowed_tools if name.strip()
            )
            object.__setattr__(self, "allowed_tools", normalized_allowed)
        normalized_mutating = frozenset(
            _normalize_tool_name(name) for name in self.mutating_tools if name.strip()
        )
        object.__setattr__(self, "mutating_tools", normalized_mutating)


class MCPGuardrail:
    """Validates MCP tool invocations and results against an :class:`MCPGuardrailPolicy`."""

    def __init__(self, policy: MCPGuardrailPolicy | None = None) -> None:
        self._policy = policy or MCPGuardrailPolicy()

    def _is_mutating_tool(self, tool_name: str, normalized_name: str) -> bool:
        if normalized_name in self._policy.mutating_tools:
            return True
        return bool(_tool_name_tokens(tool_name) & self._policy.mutating_tools)

    def _validate_argument_paths(self, obj: Any, *, under_path_key: bool, seen: set[int]) -> None:
        if obj is None:
            return
        if isinstance(obj, os.PathLike):
            raw = os.fspath(obj)
            if not isinstance(raw, str):
                raise GuardrailViolationError("path target must be a str or Path")
            self.check_path_contained(raw)
            return
        if isinstance(obj, str):
            if under_path_key:
                self.check_path_contained(obj)
            return
        if isinstance(obj, Mapping):
            obj_id = id(obj)
            if obj_id in seen:
                raise GuardrailViolationError("tool arguments contain a circular reference")
            seen.add(obj_id)
            try:
                for key, value in obj.items():
                    key_is_path = isinstance(key, str) and _is_path_key(key)
                    self._validate_argument_paths(value, under_path_key=key_is_path, seen=seen)
            finally:
                seen.discard(obj_id)
            return
        if isinstance(obj, (list, tuple, set, frozenset)):
            obj_id = id(obj)
            if obj_id in seen:
                raise GuardrailViolationError("tool arguments contain a circular reference")
            seen.add(obj_id)
            try:
                for item in obj:
                    self._validate_argument_paths(item, under_path_key=under_path_key, seen=seen)
            finally:
                seen.discard(obj_id)

    def check_tool_call(
        self,
        tool_name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        is_mutating: bool = False,
        paths: Sequence[Path | str] | None = None,
    ) -> None:
        """Validate tool name, read-only policy, payload size, and optional path arguments."""
        if not isinstance(tool_name, str) or not tool_name.strip():
            raise GuardrailViolationError("tool_name must be a non-empty string")
        normalized_name = _normalize_tool_name(tool_name)

        if self._policy.allowed_tools is None:
            if not self._policy.allow_unlisted_tools:
                raise GuardrailViolationError(
                    f"tool '{tool_name}' blocked: allowed_tools is not configured"
                )
        elif normalized_name not in self._policy.allowed_tools:
            raise GuardrailViolationError(f"tool '{tool_name}' is not in allowed_tools")

        if self._policy.read_only and (
            is_mutating or self._is_mutating_tool(tool_name, normalized_name)
        ):
            raise GuardrailViolationError(
                f"mutating tool '{tool_name}' blocked under read_only guardrail"
            )

        if arguments is not None:
            try:
                encoded = json.dumps(arguments, ensure_ascii=False, allow_nan=False).encode("utf-8")
            except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
                raise GuardrailViolationError(
                    f"tool '{tool_name}' arguments failed JSON serialization: {exc}"
                ) from exc
            if len(encoded) > self._policy.max_payload_bytes:
                raise GuardrailViolationError(
                    f"tool '{tool_name}' payload {len(encoded)} bytes exceeds "
                    f"limit {self._policy.max_payload_bytes}"
                )
            self._validate_argument_paths(arguments, under_path_key=False, seen=set())

        if paths is not None:
            for target in paths:
                self.check_path_contained(target)

    def check_path_contained(self, target: Path | str) -> Path:
        """Verify ``target`` resolves inside one of ``policy.allowed_roots``."""
        try:
            raw_target = os.fspath(target)
        except TypeError as exc:
            raise GuardrailViolationError(f"invalid path target: {exc}") from exc
        if not isinstance(raw_target, str):
            raise GuardrailViolationError("path target must be a str or Path")
        if not raw_target.strip():
            raise GuardrailViolationError("path target must be non-empty")
        if "\x00" in raw_target:
            raise GuardrailViolationError("path target contains NUL byte")
        try:
            resolved = Path(raw_target).expanduser().resolve()
        except (TypeError, ValueError, OSError) as exc:
            raise GuardrailViolationError(f"failed to resolve path '{raw_target}': {exc}") from exc

        if not self._policy.allowed_roots:
            raise GuardrailViolationError("no allowed_roots configured for path access")
        for root in self._policy.allowed_roots:
            try:
                root_resolved = Path(root).expanduser().resolve()
            except (TypeError, ValueError, OSError) as exc:
                raise GuardrailViolationError(f"invalid allowed_root '{root}': {exc}") from exc
            if resolved.is_relative_to(root_resolved):
                return resolved
        raise GuardrailViolationError(f"path '{resolved}' escapes allowed_roots")

    def clamp_limit(self, requested: int) -> int:
        """Clamp a requested result limit to ``[1, policy.max_result_rows]``."""
        if isinstance(requested, bool) or requested < 1:
            raise GuardrailViolationError(f"limit must be >= 1, got {requested}")
        return min(requested, self._policy.max_result_rows)
