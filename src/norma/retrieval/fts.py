"""Guarded SQLite FTS5 backend with CJK normalization and zero-work no-op detection."""

from __future__ import annotations

import hashlib
import json
import re

from norma.core.capabilities import Dialect, StorageCapabilities
from norma.core.types import FullTextDocument, FullTextHit
from norma.storage.sqlite import SQLiteBackend

_DOCS_TABLE = "__norma_fts_docs"
_FTS_TABLE = "__norma_fts_index"

_CJK_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")
_TOKEN_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+|[A-Za-z0-9_]+")


def normalize_cjk_for_fts(text: str | None, *, mode: str = "bigram") -> str:
    """Convert mixed CJK/ASCII text into ``unicode61``-indexable tokens.

    - ``bigram`` (default): ASCII runs stay intact (lowercased); CJK runs of length >= 2
      emit overlapping bigrams (plus single chars for length == 1) so multi-character
      Chinese/Japanese/Korean phrases match contiguously with accurate BM25 ranking.
    - ``unigram``: emits space-separated single CJK characters.
    """
    if not text:
        return ""
    tokens: list[str] = []
    for match in _TOKEN_RUN_RE.finditer(text):
        run = match.group(0)
        if _CJK_RUN_RE.fullmatch(run):
            if mode == "unigram" or len(run) == 1:
                tokens.extend(run)
            else:
                tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
        else:
            tokens.append(run.lower())
    return " ".join(tokens)


def build_guarded_fts_query(raw_query: str, *, mode: str = "bigram") -> str:
    """Convert arbitrary user input into a safe FTS5 MATCH expression.

    Quotes every emitted token or bigram phrase so punctuation and reserved FTS5 operators
    (``AND``, ``OR``, ``NOT``, ``NEAR``, ``*``, ``:``) can never raise syntax errors.
    """
    runs = _TOKEN_RUN_RE.findall(raw_query)
    if not runs:
        return ""
    parts: list[str] = []
    for run in runs:
        if _CJK_RUN_RE.fullmatch(run):
            if mode == "unigram" or len(run) == 1:
                for ch in run:
                    part = f'"{ch}"'
                    if part not in parts:
                        parts.append(part)
            else:
                phrase = " ".join(run[i : i + 2] for i in range(len(run) - 1))
                part = f'"{phrase}"'
                if part not in parts:
                    parts.append(part)
        else:
            part = f'"{run.lower()}"'
            if part not in parts:
                parts.append(part)
    return " AND ".join(parts)


def _indexed_content_hash(doc: FullTextDocument) -> str:
    payload = f"{doc.title}\0{doc.collection}\0{doc.body}".encode()
    return hashlib.sha256(payload).hexdigest()


class SQLiteFullTextBackend:
    """SQLite FTS5 implementation of :class:`FullTextBackend`."""

    def __init__(self, backend: SQLiteBackend) -> None:
        backend.capabilities().require(
            "supports_fts",
            detail="SQLite was built without ENABLE_FTS5",
        )
        self._backend = backend
        self.fts_mutation_count = 0
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {_DOCS_TABLE} (
                    namespace TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    collection TEXT NOT NULL,
                    body TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{{}}',
                    PRIMARY KEY (namespace, doc_id)
                )
                """
            )
            conn.execute(
                f"""
                CREATE VIRTUAL TABLE IF NOT EXISTS {_FTS_TABLE} USING fts5(
                    namespace UNINDEXED,
                    doc_id UNINDEXED,
                    collection UNINDEXED,
                    title,
                    body,
                    tokenize='unicode61'
                )
                """
            )

    def capabilities(self) -> StorageCapabilities:
        return StorageCapabilities(
            backend_name="sqlite-fts5",
            dialect=Dialect.SQLITE,
            supports_transactions=True,
            supports_bulk_read_lane=self._backend.capabilities().supports_bulk_read_lane,
            supports_fts=True,
            supports_cjk_tokenizer=True,
        )

    def upsert_document(self, doc: FullTextDocument) -> bool:
        """Upsert a document; skip FTS5 rewrite when indexed text is unchanged.

        Returns ``True`` if FTS5 index storage was actually mutated. Metadata-only
        updates refresh ``__norma_fts_docs.metadata_json`` without touching FTS5.
        """
        new_hash = _indexed_content_hash(doc)
        new_meta = json.dumps(doc.metadata, sort_keys=True, ensure_ascii=False)
        existing = self._backend.query(
            f"""
            SELECT content_hash, metadata_json
            FROM {_DOCS_TABLE}
            WHERE namespace = ? AND doc_id = ?
            """,
            (doc.namespace, doc.doc_id),
        )
        if existing:
            row = existing[0]
            if str(row["content_hash"]) == new_hash:
                if str(row["metadata_json"]) != new_meta:
                    with self._backend.transaction() as conn:
                        conn.execute(
                            f"""
                            UPDATE {_DOCS_TABLE}
                            SET metadata_json = ?
                            WHERE namespace = ? AND doc_id = ?
                            """,
                            (new_meta, doc.namespace, doc.doc_id),
                        )
                return False

        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                INSERT INTO {_DOCS_TABLE}(
                    namespace, doc_id, title, collection, body, content_hash, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(namespace, doc_id) DO UPDATE SET
                    title = excluded.title,
                    collection = excluded.collection,
                    body = excluded.body,
                    content_hash = excluded.content_hash,
                    metadata_json = excluded.metadata_json
                """,
                (
                    doc.namespace,
                    doc.doc_id,
                    doc.title,
                    doc.collection,
                    doc.body,
                    new_hash,
                    new_meta,
                ),
            )
            conn.execute(
                f"DELETE FROM {_FTS_TABLE} WHERE namespace = ? AND doc_id = ?",
                (doc.namespace, doc.doc_id),
            )
            conn.execute(
                f"""
                INSERT INTO {_FTS_TABLE}(namespace, doc_id, collection, title, body)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    doc.namespace,
                    doc.doc_id,
                    doc.collection,
                    normalize_cjk_for_fts(doc.title),
                    normalize_cjk_for_fts(doc.body),
                ),
            )
        self.fts_mutation_count += 1
        return True

    def delete_document(self, doc_id: str, *, namespace: str = "default") -> bool:
        with self._backend.transaction() as conn:
            cur = conn.execute(
                f"DELETE FROM {_DOCS_TABLE} WHERE namespace = ? AND doc_id = ?",
                (namespace, doc_id),
            )
            if cur.rowcount <= 0:
                return False
            conn.execute(
                f"DELETE FROM {_FTS_TABLE} WHERE namespace = ? AND doc_id = ?",
                (namespace, doc_id),
            )
        self.fts_mutation_count += 1
        return True

    def search(
        self,
        query: str,
        *,
        namespace: str = "default",
        collection: str | None = None,
        limit: int = 10,
    ) -> list[FullTextHit]:
        if limit <= 0:
            return []
        match_expr = build_guarded_fts_query(query)
        if not match_expr:
            return []
        params: list[object] = [match_expr, namespace]
        collection_clause = ""
        if collection is not None:
            collection_clause = "AND f.collection = ?"
            params.append(collection)
        params.append(limit)
        rows = self._backend.query(
            f"""
            SELECT
                f.doc_id,
                f.namespace,
                -bm25({_FTS_TABLE}, 0.0, 0.0, 0.0, 2.0, 1.0) AS rank_score,
                d.body,
                d.metadata_json
            FROM {_FTS_TABLE} AS f
            JOIN {_DOCS_TABLE} AS d
              ON d.namespace = f.namespace AND d.doc_id = f.doc_id
            WHERE {_FTS_TABLE} MATCH ?
              AND f.namespace = ?
              {collection_clause}
            ORDER BY rank_score DESC, f.doc_id ASC
            LIMIT ?
            """,
            params,
        )
        return [
            FullTextHit(
                doc_id=str(row["doc_id"]),
                score=float(row["rank_score"]),
                snippet=str(row["body"])[:160],
                namespace=str(row["namespace"]),
                metadata=json.loads(str(row["metadata_json"])),
            )
            for row in rows
        ]

    def document_count(self, *, namespace: str = "default") -> int:
        rows = self._backend.query(
            f"SELECT COUNT(*) AS n FROM {_DOCS_TABLE} WHERE namespace = ?",
            (namespace,),
        )
        return int(rows[0]["n"]) if rows else 0

    def close(self) -> None:
        """No-op: lifecycle of the underlying :class:`SQLiteBackend` is caller-owned."""
        return None
