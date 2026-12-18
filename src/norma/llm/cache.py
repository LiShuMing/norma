"""SQLite-backed content-hash cache for deterministic LLM and embedding calls."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from norma.storage.sqlite import SQLiteBackend

_CACHE_TABLE = "__norma_llm_cache"


def make_cache_key(namespace: str, payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 key from canonical JSON."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(f"{namespace}:{canonical}".encode()).hexdigest()


class SQLiteLLMCache:
    """Persistent content-addressed cache backed by ``__norma_llm_cache``."""

    def __init__(self, backend: SQLiteBackend, *, ttl_seconds: float | None = None) -> None:
        self._backend = backend
        self._ttl_seconds = ttl_seconds
        self._ensure_table()

    def _ensure_table(self) -> None:
        self._backend.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {_CACHE_TABLE} (
                cache_key TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                value_json TEXT NOT NULL,
                created_epoch REAL NOT NULL
            )
            """
        )

    def get(self, cache_key: str) -> dict[str, Any] | None:
        """Retrieve a cached JSON payload, returning ``None`` if absent or expired."""
        rows = self._backend.query(
            f"SELECT value_json, created_epoch FROM {_CACHE_TABLE} WHERE cache_key = ?",
            (cache_key,),
        )
        if not rows:
            return None
        row = rows[0]
        if self._ttl_seconds is not None:
            age = time.time() - float(row["created_epoch"])
            if age > self._ttl_seconds:
                self._backend.execute(
                    f"DELETE FROM {_CACHE_TABLE} WHERE cache_key = ?",
                    (cache_key,),
                )
                return None
        parsed: dict[str, Any] = json.loads(str(row["value_json"]))
        return parsed

    def put(self, cache_key: str, kind: str, value: dict[str, Any]) -> None:
        """Store or overwrite a cached JSON payload."""
        encoded = json.dumps(value, sort_keys=True, ensure_ascii=False)
        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                INSERT INTO {_CACHE_TABLE}(cache_key, kind, value_json, created_epoch)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    kind = excluded.kind,
                    value_json = excluded.value_json,
                    created_epoch = excluded.created_epoch
                """,
                (cache_key, kind, encoded, time.time()),
            )
