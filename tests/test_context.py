"""Thorough tests for MarkdownSectionChunker, excerpts, and ContextPacker."""

from __future__ import annotations

import unittest

from norma.context import (
    ContextItem,
    ContextPacker,
    MarkdownSectionChunker,
    estimate_tokens,
    make_excerpt,
    strip_frontmatter,
)


class TestContextChunkingAndPacking(unittest.TestCase):
    def test_frontmatter_and_query_centered_excerpt(self) -> None:
        raw = (
            "---\ntitle: demo\n---\n\nAlpha beta gamma. " + ("padding " * 30) + "增量刷新机制说明。"
        )
        self.assertFalse(strip_frontmatter(raw).startswith("---"))
        excerpt = make_excerpt(raw, "增量刷新", max_chars=48)
        self.assertLessEqual(len(excerpt), 48)
        self.assertIn("增量刷新", excerpt)

    def test_markdown_chunker_preserves_exact_offsets_and_ignores_fenced_headings(self) -> None:
        doc = (
            "# Overview\n"
            "Intro paragraph.\n\n"
            "```python\n"
            "# Not a Markdown heading\n"
            "print('ok')\n"
            "```\n\n"
            "## Storage\n" + ("WAL checkpoints prevent unbounded log growth.\n" * 12)
        )
        chunker = MarkdownSectionChunker(max_chars=180, overlap_chars=30)
        chunks = chunker.chunk("doc-1", doc, metadata={"source": "notes"})
        self.assertGreaterEqual(len(chunks), 3)
        # First section must stay intact including the fenced code comment.
        self.assertEqual(chunks[0].heading, "Overview")
        self.assertIn("# Not a Markdown heading", chunks[0].text)
        # Every emitted chunk must slice back identically to the source text.
        for chunk in chunks:
            self.assertEqual(doc[chunk.start : chunk.end], chunk.text)
            self.assertEqual(len(chunk.version_sha256), 64)
            self.assertEqual(chunk.metadata, {"source": "notes"})

        # Deterministic version hashes across repeated runs.
        chunks_again = chunker.chunk("doc-1", doc)
        self.assertEqual(
            [c.version_sha256 for c in chunks],
            [c.version_sha256 for c in chunks_again],
        )

    def test_chunker_validation_and_empty_inputs(self) -> None:
        with self.assertRaises(ValueError):
            MarkdownSectionChunker(max_chars=0)
        with self.assertRaises(ValueError):
            MarkdownSectionChunker(max_chars=100, overlap_chars=100)
        chunker = MarkdownSectionChunker()
        self.assertEqual(chunker.chunk("empty", "   \n\t "), [])

    def test_context_packer_enforces_hard_budgets_dedup_and_truncation(self) -> None:
        items = [
            ContextItem(item_id="a", text="High priority short note.", score=0.9, dedup_key="k1"),
            ContextItem(item_id="a-dup", text="Duplicate key item.", score=0.85, dedup_key="k1"),
            ContextItem(
                item_id="b",
                text="增量物化视图支持高效增量刷新。" * 25,
                score=0.8,
                provenance={"source": "doc-b"},
            ),
            ContextItem(item_id="c", text="Low priority overflow item.", score=0.1),
        ]
        packer = ContextPacker(
            budget_tokens=120,
            max_chars=240,
            allow_item_truncation=True,
            min_truncated_chars=20,
        )
        packed = packer.pack(items)
        self.assertLessEqual(packed.char_count, 240)
        self.assertLessEqual(packed.token_estimate, 120)
        self.assertEqual(packed.items[0].item_id, "a")
        self.assertIn("a-dup", packed.dropped_ids)
        self.assertTrue(packed.truncated)
        self.assertEqual(packed.items[1].item_id, "b")
        self.assertEqual(packed.items[1].provenance, {"source": "doc-b"})
        self.assertTrue(packed.items[1].text.endswith("…"))

    def test_estimate_tokens_handles_mixed_cjk_and_ascii(self) -> None:
        self.assertEqual(estimate_tokens(""), 0)
        self.assertGreater(estimate_tokens("增量刷新 WAL"), estimate_tokens("WAL"))


if __name__ == "__main__":
    unittest.main()
