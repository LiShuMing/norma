"""Provenance-bound long-term recall store with optional FTS synchronization."""

from __future__ import annotations

import json

from norma.core.errors import GuardrailViolationError
from norma.core.protocols import FullTextBackend
from norma.core.types import FullTextDocument, RecallRecord, utc_now_iso
from norma.storage.sqlite import SQLiteBackend

_RECALL_TABLE = "__norma_recall_records"


class SQLiteRecallStore:
    """Stores provenance-bound :class:`RecallRecord` items in ``__norma_recall_records``."""

    def __init__(
        self,
        backend: SQLiteBackend,
        *,
        fts: FullTextBackend | None = None,
        require_evidence: bool = True,
    ) -> None:
        self._backend = backend
        self._fts = fts
        self._require_evidence = require_evidence
        self._ensure_table()

    def _ensure_table(self) -> None:
        self._backend.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {_RECALL_TABLE} (
                tenant_id TEXT NOT NULL,
                namespace TEXT NOT NULL,
                record_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                content TEXT NOT NULL,
                evidence_refs_json TEXT NOT NULL,
                confidence REAL NOT NULL,
                metadata_json TEXT NOT NULL,
                tombstone INTEGER NOT NULL DEFAULT 0,
                origin TEXT NOT NULL,
                source_machine_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (tenant_id, namespace, record_id)
            )
            """
        )

    def put(self, record: RecallRecord) -> None:
        """Upsert a recall record, enforcing non-empty evidence references when required."""
        if self._require_evidence and not record.evidence_refs:
            raise GuardrailViolationError(
                f"RecallRecord '{record.record_id}' must carry at least one evidence_ref"
            )
        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                INSERT INTO {_RECALL_TABLE}(
                    tenant_id, namespace, record_id, kind, content, evidence_refs_json,
                    confidence, metadata_json, tombstone, origin, source_machine_id,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, namespace, record_id) DO UPDATE SET
                    kind = excluded.kind,
                    content = excluded.content,
                    evidence_refs_json = excluded.evidence_refs_json,
                    confidence = excluded.confidence,
                    metadata_json = excluded.metadata_json,
                    tombstone = excluded.tombstone,
                    origin = excluded.origin,
                    source_machine_id = excluded.source_machine_id,
                    updated_at = excluded.updated_at
                """,
                (
                    record.tenant_id,
                    record.namespace,
                    record.record_id,
                    record.kind,
                    record.content,
                    json.dumps(list(record.evidence_refs), ensure_ascii=False),
                    record.confidence,
                    json.dumps(record.metadata, sort_keys=True, ensure_ascii=False),
                    1 if record.tombstone else 0,
                    record.origin,
                    record.source_machine_id,
                    record.created_at,
                    record.updated_at,
                ),
            )
        if self._fts is not None:
            if record.tombstone:
                self._fts.delete_document(record.record_id, namespace=record.namespace)
            else:
                self._fts.upsert_document(
                    FullTextDocument(
                        doc_id=record.record_id,
                        title=record.kind,
                        body=record.content,
                        collection="recall",
                        namespace=record.namespace,
                        metadata=record.metadata,
                    )
                )

    def get(
        self,
        record_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
        include_tombstoned: bool = False,
    ) -> RecallRecord | None:
        rows = self._backend.query(
            f"""
            SELECT * FROM {_RECALL_TABLE}
            WHERE tenant_id = ? AND namespace = ? AND record_id = ?
            """,
            (tenant_id, namespace, record_id),
        )
        if not rows:
            return None
        rec = self._row_to_record(rows[0])
        if rec.tombstone and not include_tombstoned:
            return None
        return rec

    def tombstone(
        self,
        record_id: str,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
    ) -> bool:
        """Soft-delete a recall record and prune it from the optional FTS index."""
        with self._backend.transaction() as conn:
            cur = conn.execute(
                f"""
                UPDATE {_RECALL_TABLE}
                SET tombstone = 1, updated_at = ?
                WHERE tenant_id = ? AND namespace = ? AND record_id = ? AND tombstone = 0
                """,
                (utc_now_iso(), tenant_id, namespace, record_id),
            )
            changed = cur.rowcount > 0
        if changed and self._fts is not None:
            self._fts.delete_document(record_id, namespace=namespace)
        return changed

    def list_active(
        self,
        *,
        namespace: str = "default",
        tenant_id: str = "default",
        kind: str | None = None,
        limit: int = 100,
    ) -> list[RecallRecord]:
        params: list[object] = [tenant_id, namespace]
        kind_clause = ""
        if kind is not None:
            kind_clause = "AND kind = ?"
            params.append(kind)
        params.append(limit)
        rows = self._backend.query(
            f"""
            SELECT * FROM {_RECALL_TABLE}
            WHERE tenant_id = ? AND namespace = ? AND tombstone = 0 {kind_clause}
            ORDER BY updated_at DESC, record_id ASC
            LIMIT ?
            """,
            params,
        )
        return [self._row_to_record(row) for row in rows]

    @staticmethod
    def _row_to_record(row: dict[str, object]) -> RecallRecord:
        return RecallRecord(
            record_id=str(row["record_id"]),
            tenant_id=str(row["tenant_id"]),
            namespace=str(row["namespace"]),
            kind=str(row["kind"]),
            content=str(row["content"]),
            evidence_refs=tuple(json.loads(str(row["evidence_refs_json"]))),
            confidence=float(row["confidence"]),  # type: ignore[arg-type]
            metadata=json.loads(str(row["metadata_json"])),
            tombstone=bool(row["tombstone"]),
            origin=str(row["origin"]),
            source_machine_id=str(row["source_machine_id"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )
