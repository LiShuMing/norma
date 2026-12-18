"""Markdown-aware chunking with exact source offsets and contextual excerpts."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---(?:\r?\n|\Z)", re.DOTALL)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_QUERY_TERM_RE = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]{2,}|[A-Za-z0-9_]+"
)


@dataclass(frozen=True, slots=True)
class Chunk:
    """Deterministic text chunk anchored by exact ``[start, end]`` offsets into source text."""

    chunk_id: str
    doc_id: str
    index: int
    text: str
    start: int
    end: int
    heading: str = ""
    version_sha256: str = ""
    chunker_version: str = "md-section-v1"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.start < 0 or self.end < self.start:
            raise ValueError(f"invalid chunk offsets: [{self.start}, {self.end})")
        if not self.version_sha256:
            digest = hashlib.sha256(self.text.encode("utf-8")).hexdigest()
            object.__setattr__(self, "version_sha256", digest)


def strip_frontmatter(text: str) -> str:
    """Remove a leading YAML frontmatter block if present."""
    if not text:
        return ""
    stripped = _FRONTMATTER_RE.sub("", text, count=1)
    return stripped.lstrip("\r\n")


def make_excerpt(text: str, query: str = "", *, max_chars: int = 180) -> str:
    """Return a compact single-line excerpt centered around the first query term hit."""
    if max_chars < 1:
        raise ValueError("max_chars must be >= 1")
    clean = strip_frontmatter(text)
    flat = re.sub(r"\s+", " ", clean).strip()
    if len(flat) <= max_chars:
        return flat

    best_pos: int | None = None
    if query.strip():
        lowered = flat.lower()
        for term in _QUERY_TERM_RE.findall(query):
            pos = lowered.find(term.lower())
            if pos != -1 and (best_pos is None or pos < best_pos):
                best_pos = pos

    if best_pos is None:
        return flat[: max(1, max_chars - 1)].rstrip() + "…"

    half = max_chars // 2
    start = max(0, best_pos - half)
    end = min(len(flat), start + max_chars)
    start = max(0, end - max_chars)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(flat) else ""
    budget = max(1, max_chars - len(prefix) - len(suffix))
    snippet = flat[start : start + budget].strip()
    return f"{prefix}{snippet}{suffix}"


class MarkdownSectionChunker:
    """Splits Markdown documents by headings and size bounds while preserving exact offsets.

    Guarantees ``source[chunk.start:chunk.end] == chunk.text`` for every emitted chunk and
    ignores heading-like lines inside fenced code blocks.
    """

    def __init__(
        self,
        *,
        max_chars: int = 1200,
        overlap_chars: int = 120,
        chunker_version: str = "md-section-v1",
    ) -> None:
        if max_chars < 1:
            raise ValueError("max_chars must be >= 1")
        if overlap_chars < 0 or overlap_chars >= max_chars:
            raise ValueError("overlap_chars must satisfy 0 <= overlap_chars < max_chars")
        self.max_chars = max_chars
        self.overlap_chars = overlap_chars
        self.chunker_version = chunker_version

    def _split_sections(self, text: str) -> list[tuple[int, int, str]]:
        """Return ``(start, end, heading)`` spans for top-level/nested Markdown sections."""
        sections: list[tuple[int, int, str]] = []
        in_fence = False
        fence_marker = ""
        current_start = 0
        current_heading = ""
        offset = 0

        for line in text.splitlines(keepends=True):
            fence_match = _FENCE_RE.match(line)
            if fence_match:
                marker = fence_match.group(1)
                if not in_fence:
                    in_fence = True
                    fence_marker = marker
                elif marker == fence_marker:
                    in_fence = False
                    fence_marker = ""
            elif not in_fence:
                heading_match = _HEADING_RE.match(line.rstrip("\r\n"))
                if heading_match:
                    if offset > current_start:
                        sections.append((current_start, offset, current_heading))
                    current_start = offset
                    current_heading = heading_match.group(2).strip()
            offset += len(line)

        if offset > current_start:
            sections.append((current_start, offset, current_heading))
        return sections

    def chunk(
        self,
        doc_id: str,
        text: str,
        *,
        metadata: dict[str, Any] | None = None,
    ) -> list[Chunk]:
        """Split ``text`` into deterministic chunks with exact source offsets."""
        if not text or not text.strip():
            return []
        base_meta = dict(metadata or {})
        chunks: list[Chunk] = []

        for sec_start, sec_end, heading in self._split_sections(text):
            sec_text = text[sec_start:sec_end]
            if not sec_text.strip():
                continue

            if len(sec_text) <= self.max_chars:
                self._append_trimmed_chunk(
                    chunks,
                    doc_id=doc_id,
                    source=text,
                    raw_start=sec_start,
                    raw_end=sec_end,
                    heading=heading,
                    metadata=base_meta,
                )
                continue

            step = self.max_chars - self.overlap_chars
            cursor = sec_start
            while cursor < sec_end:
                window_end = min(sec_end, cursor + self.max_chars)
                # Prefer breaking at a newline boundary inside the last 25% of the window.
                if window_end < sec_end:
                    min_break = cursor + int(self.max_chars * 0.75)
                    newline_pos = text.rfind("\n", min_break, window_end)
                    if newline_pos > cursor:
                        window_end = newline_pos + 1
                self._append_trimmed_chunk(
                    chunks,
                    doc_id=doc_id,
                    source=text,
                    raw_start=cursor,
                    raw_end=window_end,
                    heading=heading,
                    metadata=base_meta,
                )
                if window_end >= sec_end:
                    break
                next_cursor = max(cursor + 1, window_end - self.overlap_chars)
                cursor = min(next_cursor, cursor + step) if next_cursor > cursor else cursor + step

        return chunks

    def _append_trimmed_chunk(
        self,
        out: list[Chunk],
        *,
        doc_id: str,
        source: str,
        raw_start: int,
        raw_end: int,
        heading: str,
        metadata: dict[str, Any],
    ) -> None:
        segment = source[raw_start:raw_end]
        lstrip_len = len(segment) - len(segment.lstrip())
        rstrip_len = len(segment) - len(segment.rstrip())
        start = raw_start + lstrip_len
        end = raw_end - rstrip_len
        if start >= end:
            return
        idx = len(out)
        out.append(
            Chunk(
                chunk_id=f"{doc_id}#{idx}",
                doc_id=doc_id,
                index=idx,
                text=source[start:end],
                start=start,
                end=end,
                heading=heading,
                chunker_version=self.chunker_version,
                metadata=dict(metadata),
            )
        )
