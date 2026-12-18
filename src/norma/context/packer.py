"""Deterministic budget-aware context packing with provenance and deduplication."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def estimate_tokens(text: str) -> int:
    """Deterministic lightweight token estimate supporting mixed CJK and ASCII text.

    This is a conservative local budgeting heuristic (1 token per CJK ideograph,
    ~4 chars per non-CJK token), not a provider billing tokenizer.
    """
    if not text:
        return 0
    cjk_count = len(_CJK_CHAR_RE.findall(text))
    non_cjk_chars = len(text) - cjk_count
    return cjk_count + math.ceil(non_cjk_chars / 4)


@dataclass(frozen=True, slots=True)
class ContextItem:
    """Candidate context item eligible for budget-constrained packing."""

    item_id: str
    text: str
    score: float = 0.0
    title: str = ""
    source_uri: str | None = None
    dedup_key: str | None = None
    provenance: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PackedContext:
    """Result returned by :meth:`ContextPacker.pack`."""

    items: tuple[ContextItem, ...]
    dropped_ids: tuple[str, ...]
    char_count: int
    token_estimate: int
    truncated: bool


class ContextPacker:
    """Packs ranked context items within hard character and token-estimate budgets."""

    def __init__(
        self,
        *,
        budget_tokens: int = 2000,
        max_chars: int = 12000,
        allow_item_truncation: bool = True,
        min_truncated_chars: int = 64,
    ) -> None:
        if budget_tokens < 1:
            raise ValueError("budget_tokens must be >= 1")
        if max_chars < 1:
            raise ValueError("max_chars must be >= 1")
        self.budget_tokens = budget_tokens
        self.max_chars = max_chars
        self.allow_item_truncation = allow_item_truncation
        self.min_truncated_chars = max(1, min_truncated_chars)

    def pack(
        self,
        candidates: Sequence[ContextItem],
        *,
        sort_by_score: bool = True,
    ) -> PackedContext:
        """Select deduplicated items fitting strictly within token and char budgets."""
        ordered = (
            sorted(candidates, key=lambda item: (-item.score, item.item_id))
            if sort_by_score
            else list(candidates)
        )
        seen_keys: set[str] = set()
        selected: list[ContextItem] = []
        dropped: list[str] = []
        total_chars = 0
        total_tokens = 0
        any_truncated = False

        for item in ordered:
            key = item.dedup_key or item.item_id
            if key in seen_keys:
                dropped.append(item.item_id)
                continue

            item_chars = len(item.text)
            item_tokens = estimate_tokens(item.text)
            rem_chars = self.max_chars - total_chars
            rem_tokens = self.budget_tokens - total_tokens

            if item_chars <= rem_chars and item_tokens <= rem_tokens:
                seen_keys.add(key)
                selected.append(item)
                total_chars += item_chars
                total_tokens += item_tokens
                continue

            if (
                self.allow_item_truncation
                and rem_chars >= self.min_truncated_chars
                and rem_tokens >= 1
            ):
                clipped = _truncate_to_budget(item.text, max_chars=rem_chars, max_tokens=rem_tokens)
                if clipped and len(clipped) >= self.min_truncated_chars:
                    seen_keys.add(key)
                    selected.append(replace(item, text=clipped))
                    total_chars += len(clipped)
                    total_tokens += estimate_tokens(clipped)
                    any_truncated = True
                    continue

            dropped.append(item.item_id)

        return PackedContext(
            items=tuple(selected),
            dropped_ids=tuple(dropped),
            char_count=total_chars,
            token_estimate=total_tokens,
            truncated=any_truncated,
        )


def _truncate_to_budget(text: str, *, max_chars: int, max_tokens: int) -> str:
    """Binary-search the longest prefix whose char and token counts fit within budget."""
    limit = min(len(text), max_chars)
    if limit <= 1:
        return ""
    lo, hi = 1, limit
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = text[: max(1, mid - 1)].rstrip() + "…"
        if len(candidate) <= max_chars and estimate_tokens(candidate) <= max_tokens:
            best = candidate
            lo = mid + 1
        else:
            hi = mid - 1
    return best
