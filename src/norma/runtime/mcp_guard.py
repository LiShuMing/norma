"""Fail-closed MCP tool invocation guardrails."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from norma.core.errors import GuardrailViolationError


@dataclass(frozen=True, slots=True)
class MCPGuardrailPolicy:
    """Policy governing tool execution, payload sizes, and filesystem roots."""

    read_only: bool = True
    allowed_tools: frozenset[str] | None = None
    mutating_tools: frozenset[str] = field(
        default_factory=lambda: frozenset({"write", "delete", "update", "insert", "execute"})
    )
    max_payload_bytes: int = 256 * 1024
    max_result_rows: int = 500
    allowed_roots: tuple[Path, ...] = ()


class MCPGuardrail:
    """Validates MCP tool invocations and results against an :class:`MCPGuardrailPolicy`."""

    def __init__(self, policy: MCPGuardrailPolicy | None = None) -> None:
        self._policy = policy or MCPGuardrailPolicy()

    def check_tool_call(
        self,
        tool_name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        is_mutating: bool = False,
    ) -> None:
        """Validate tool name, read-only policy, payload size, and optional path arguments."""
        if self._policy.allowed_tools is not None and tool_name not in self._policy.allowed_tools:
            raise GuardrailViolationError(f"tool '{tool_name}' is not in allowed_tools")
        if self._policy.read_only and (is_mutating or tool_name in self._policy.mutating_tools):
            raise GuardrailViolationError(
                f"mutating tool '{tool_name}' blocked under read_only guardrail"
            )
        if arguments is not None:
            encoded = json.dumps(arguments, ensure_ascii=False).encode("utf-8")
            if len(encoded) > self._policy.max_payload_bytes:
                raise GuardrailViolationError(
                    f"tool '{tool_name}' payload {len(encoded)} bytes exceeds "
                    f"limit {self._policy.max_payload_bytes}"
                )

    def check_path_contained(self, target: Path | str) -> Path:
        """Verify ``target`` resolves inside one of ``policy.allowed_roots``."""
        resolved = Path(target).expanduser().resolve()
        if not self._policy.allowed_roots:
            raise GuardrailViolationError("no allowed_roots configured for path access")
        for root in self._policy.allowed_roots:
            root_resolved = root.expanduser().resolve()
            if resolved == root_resolved or root_resolved in resolved.parents:
                return resolved
        raise GuardrailViolationError(f"path '{resolved}' escapes allowed_roots")

    def clamp_limit(self, requested: int) -> int:
        """Clamp a requested result limit to ``[1, policy.max_result_rows]``."""
        if requested < 1:
            raise GuardrailViolationError(f"limit must be >= 1, got {requested}")
        return min(requested, self._policy.max_result_rows)
