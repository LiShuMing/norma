"""Generation-aware SQLite vector backend (L0 float32 BLOB + optional L1 sqlite-vec)."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import math
import os
import sqlite3
import struct
import tempfile
import time
import uuid
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

from norma.core.capabilities import Dialect, StorageCapabilities
from norma.core.errors import (
    QueryBudgetExceededError,
    VectorDimensionError,
    VectorModelMismatchError,
    VectorValidationError,
)
from norma.core.types import (
    VectorGeneration,
    VectorHit,
    VectorMetric,
    VectorRecord,
    normalize_unit_vector,
    utc_now_iso,
)
from norma.storage.sqlite import SQLiteBackend

_GENERATIONS_TABLE = "__norma_vector_generations"
_VECTORS_TABLE = "__norma_vectors"
SNAPSHOT_FORMAT = "norma-vector-f32-v1"
_VALID_METRICS = frozenset({"cosine", "dot", "l2"})
_SQLITE_IN_CLAUSE_LIMIT = 400


def _validate_vector_values(
    values: Sequence[float],
    expected_dimension: int,
    *,
    metric: str,
    context: str = "vector",
) -> tuple[float, ...]:
    """Validate dimension and finiteness for all metrics; L2-normalize for cosine."""
    if len(values) != expected_dimension:
        raise VectorDimensionError(
            f"expected {context} dimension {expected_dimension}, got {len(values)}"
        )
    if metric == "cosine":
        return normalize_unit_vector(values)
    floats: list[float] = []
    for item in values:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise VectorValidationError(f"{context} elements must be finite real numbers")
        val = float(item)
        if not math.isfinite(val):
            raise VectorValidationError(f"{context} elements must be finite")
        floats.append(val)
    return tuple(floats)


def _validate_min_score(min_score: float) -> float:
    if isinstance(min_score, bool) or not isinstance(min_score, (int, float)):
        raise VectorValidationError("min_score must be a real number")
    val = float(min_score)
    if math.isnan(val):
        raise VectorValidationError("min_score must not be NaN")
    return val


def _validate_metric(metric: str) -> VectorMetric:
    if metric == "cosine":
        return "cosine"
    if metric == "dot":
        return "dot"
    if metric == "l2":
        return "l2"
    raise VectorValidationError(f"unsupported vector metric: {metric!r}")


def _resolve_record_namespace(record_namespace: str, generation_namespace: str) -> str:
    if record_namespace == generation_namespace:
        return generation_namespace
    if record_namespace == "default":
        return generation_namespace
    raise VectorValidationError(
        f"record namespace '{record_namespace}' does not match "
        f"generation namespace '{generation_namespace}'"
    )


def pack_f32(values: Sequence[float]) -> bytes:
    """Pack a sequence of floats into a compact little-endian float32 BLOB."""
    try:
        return struct.pack(f"<{len(values)}f", *values)
    except OverflowError as exc:
        raise VectorValidationError("vector elements exceed float32 range") from exc


def unpack_f32(blob: bytes, dimension: int) -> tuple[float, ...]:
    """Unpack a little-endian float32 BLOB after verifying exact byte length."""
    expected_bytes = dimension * 4
    if len(blob) != expected_bytes:
        raise VectorDimensionError(
            f"corrupt vector BLOB: expected {expected_bytes} bytes, got {len(blob)}"
        )
    return struct.unpack(f"<{dimension}f", blob)


def numpy_available() -> bool:
    """Return True if optional ``numpy`` SIMD vector scoring is available."""
    return importlib.util.find_spec("numpy") is not None


def sqlite_vec_available() -> bool:
    """Return True if the optional ``sqlite-vec`` Python package is importable."""
    return importlib.util.find_spec("sqlite_vec") is not None


def vec0_table_name(generation_id: str) -> str:
    """Return a deterministic, SQL-safe ``vec0`` virtual table name for ``generation_id``."""
    digest = hashlib.sha256(generation_id.encode("utf-8")).hexdigest()[:16]
    return f"__norma_vec0_{digest}"


def _try_load_sqlite_vec(conn: sqlite3.Connection) -> bool:
    """Load the ``sqlite-vec`` extension into ``conn`` if available and supported."""
    if not sqlite_vec_available() or not hasattr(conn, "enable_load_extension"):
        return False
    try:
        sqlite_vec = importlib.import_module("sqlite_vec")
        conn.enable_load_extension(True)
        try:
            sqlite_vec.load(conn)
        finally:
            with suppress(sqlite3.Error, AttributeError):
                conn.enable_load_extension(False)
        return True
    except Exception:
        return False


def _load_sqlite_vec_hook(conn: sqlite3.Connection) -> None:
    """Connection hook that loads ``sqlite-vec`` into every writer, reader, and rebuilt handle."""
    if not _try_load_sqlite_vec(conn):
        raise RuntimeError("sqlite-vec extension could not be loaded")


def _score_rows_numpy(
    rows: list[dict[str, Any]],
    qvec: tuple[float, ...],
    *,
    dimension: int,
    metric: str,
) -> list[float]:
    """Compute exact similarity scores in one vectorized float32 matrix operation."""
    np = importlib.import_module("numpy")
    expected_bytes = dimension * 4
    buf = bytearray(len(rows) * expected_bytes)
    for idx, row in enumerate(rows):
        blob = bytes(row["values_blob"])
        if len(blob) != expected_bytes:
            raise VectorDimensionError(
                f"corrupt vector BLOB: expected {expected_bytes} bytes, got {len(blob)}"
            )
        start = idx * expected_bytes
        buf[start : start + expected_bytes] = blob
    matrix = np.frombuffer(buf, dtype="<f4").reshape(len(rows), dimension)
    query_arr = np.asarray(qvec, dtype="<f4")
    if metric in ("cosine", "dot"):
        scores = matrix @ query_arr
    else:
        scores = -np.linalg.norm(matrix - query_arr, axis=1)
    return [float(s) for s in scores.tolist()]


class SQLiteVectorBackend:
    """SQLite implementation of :class:`VectorBackend` with atomic generation swaps.

    L0 uses compact IEEE-754 float32 BLOBs with zero third-party dependencies.
    When ``sqlite-vec`` is installed, callers can also inspect ``capabilities()``
    for optional ANN support.
    """

    def __init__(
        self,
        backend: SQLiteBackend,
        *,
        source_machine_id: str = "local",
        prefer_numpy: bool = True,
        prefer_sqlite_vec: bool = True,
    ) -> None:
        self._backend = backend
        self._source_machine_id = source_machine_id
        self._has_sqlite_vec = False
        if prefer_sqlite_vec and sqlite_vec_available():
            try:
                self._backend.register_connection_hook(_load_sqlite_vec_hook)
                self._has_sqlite_vec = True
            except Exception:
                self._has_sqlite_vec = False
        self._use_numpy = prefer_numpy and numpy_available()
        if not self._backend.read_only:
            self._ensure_tables()

    @property
    def acceleration_tier(self) -> str:
        """Return the active scoring path (``sqlite-vec``, ``numpy-f32``, or ``python-f32``)."""
        if self._has_sqlite_vec:
            return "sqlite-vec"
        if self._use_numpy:
            return "numpy-f32"
        return "python-f32"

    def _ensure_tables(self) -> None:
        with self._backend.transaction() as conn:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {_GENERATIONS_TABLE} (
                    generation_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    namespace TEXT NOT NULL DEFAULT 'default',
                    model_id TEXT NOT NULL,
                    dimension INTEGER NOT NULL,
                    metric TEXT NOT NULL,
                    chunker_version TEXT NOT NULL DEFAULT 'v1',
                    status TEXT NOT NULL,
                    vector_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    activated_at TEXT,
                    source_machine_id TEXT NOT NULL DEFAULT 'local'
                )
                """
            )
            conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_norma_vgen_ns_status
                ON {_GENERATIONS_TABLE}(namespace, status)
                """
            )
            conn.execute(
                f"""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_norma_vgen_one_active
                ON {_GENERATIONS_TABLE}(tenant_id, namespace)
                WHERE status = 'active'
                """
            )
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {_VECTORS_TABLE} (
                    generation_id TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    namespace TEXT NOT NULL DEFAULT 'default',
                    parent_id TEXT,
                    version TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{{}}',
                    values_blob BLOB NOT NULL,
                    PRIMARY KEY (generation_id, record_id),
                    FOREIGN KEY (generation_id)
                        REFERENCES {_GENERATIONS_TABLE}(generation_id)
                        ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_norma_vec_gen_parent
                ON {_VECTORS_TABLE}(generation_id, parent_id)
                """
            )

    def capabilities(self) -> StorageCapabilities:
        return StorageCapabilities(
            backend_name="sqlite-vector",
            dialect=Dialect.SQLITE,
            supports_transactions=True,
            supports_bulk_read_lane=self._backend.capabilities().supports_bulk_read_lane,
            supports_vector_search=True,
            supports_ann_index=self._has_sqlite_vec,
        )

    @staticmethod
    def _row_to_generation(row: dict[str, Any]) -> VectorGeneration:
        return VectorGeneration(
            generation_id=str(row["generation_id"]),
            tenant_id=str(row["tenant_id"]),
            namespace=str(row["namespace"]),
            model_id=str(row["model_id"]),
            dimension=int(row["dimension"]),
            metric=row["metric"],
            chunker_version=str(row["chunker_version"]),
            status=row["status"],
            vector_count=int(row["vector_count"]),
            created_at=str(row["created_at"]),
            activated_at=str(row["activated_at"]) if row["activated_at"] is not None else None,
            source_machine_id=str(row["source_machine_id"]),
        )

    def _get_generation(self, generation_id: str) -> VectorGeneration | None:
        rows = self._backend.query(
            f"SELECT * FROM {_GENERATIONS_TABLE} WHERE generation_id = ?",
            (generation_id,),
        )
        return self._row_to_generation(rows[0]) if rows else None

    def create_generation(
        self,
        *,
        model_id: str,
        dimension: int,
        namespace: str = "default",
        metric: VectorMetric = "cosine",
        chunker_version: str = "v1",
        generation_id: str | None = None,
    ) -> VectorGeneration:
        if not model_id.strip():
            raise VectorValidationError("model_id must be non-empty")
        if (
            isinstance(dimension, bool)
            or not isinstance(dimension, int)
            or dimension < 1
            or dimension > 16384
        ):
            raise VectorDimensionError(f"invalid dimension: {dimension}")
        validated_metric = _validate_metric(metric)
        gid = generation_id or f"gen-{uuid.uuid4().hex[:12]}"
        created_at = utc_now_iso()
        try:
            with self._backend.transaction() as conn:
                conn.execute(
                    f"""
                    INSERT INTO {_GENERATIONS_TABLE}(
                        generation_id, tenant_id, namespace, model_id, dimension,
                        metric, chunker_version, status, vector_count, created_at,
                        activated_at, source_machine_id
                    ) VALUES (?, 'default', ?, ?, ?, ?, ?, 'building', 0, ?, NULL, ?)
                    """,
                    (
                        gid,
                        namespace,
                        model_id,
                        dimension,
                        validated_metric,
                        chunker_version,
                        created_at,
                        self._source_machine_id,
                    ),
                )
                row = conn.execute(
                    f"SELECT * FROM {_GENERATIONS_TABLE} WHERE generation_id = ?",
                    (gid,),
                ).fetchone()
                if row is None:
                    raise KeyError(f"unknown generation '{gid}'")
                return self._row_to_generation(dict(row))
        except sqlite3.IntegrityError as exc:
            raise VectorValidationError(f"generation '{gid}' already exists") from exc

    def active_generation(self, *, namespace: str = "default") -> VectorGeneration | None:
        rows = self._backend.query(
            f"""
            SELECT * FROM {_GENERATIONS_TABLE}
            WHERE namespace = ? AND status = 'active'
            ORDER BY activated_at DESC, generation_id DESC
            LIMIT 1
            """,
            (namespace,),
        )
        return self._row_to_generation(rows[0]) if rows else None

    def activate_generation(self, generation_id: str) -> VectorGeneration:
        """Atomically retire any previous active generation in the same namespace and activate."""
        now = utc_now_iso()
        with self._backend.transaction() as conn:
            target_row = conn.execute(
                f"SELECT * FROM {_GENERATIONS_TABLE} WHERE generation_id = ?",
                (generation_id,),
            ).fetchone()
            if target_row is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            target_tenant = str(target_row["tenant_id"])
            target_ns = str(target_row["namespace"])
            conn.execute(
                f"""
                UPDATE {_GENERATIONS_TABLE}
                SET status = 'retired'
                WHERE tenant_id = ? AND namespace = ? AND status = 'active' AND generation_id != ?
                """,
                (target_tenant, target_ns, generation_id),
            )
            cur = conn.execute(
                f"""
                UPDATE {_GENERATIONS_TABLE}
                SET status = 'active', activated_at = ?
                WHERE generation_id = ?
                """,
                (now, generation_id),
            )
            if cur.rowcount != 1:
                raise KeyError(f"unknown generation '{generation_id}'")
            updated_row = conn.execute(
                f"SELECT * FROM {_GENERATIONS_TABLE} WHERE generation_id = ?",
                (generation_id,),
            ).fetchone()
            if updated_row is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            return self._row_to_generation(dict(updated_row))

    def retire_generation(self, generation_id: str) -> VectorGeneration:
        with self._backend.transaction() as conn:
            target_row = conn.execute(
                f"SELECT * FROM {_GENERATIONS_TABLE} WHERE generation_id = ?",
                (generation_id,),
            ).fetchone()
            if target_row is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            cur = conn.execute(
                f"UPDATE {_GENERATIONS_TABLE} SET status = 'retired' WHERE generation_id = ?",
                (generation_id,),
            )
            if cur.rowcount != 1:
                raise KeyError(f"unknown generation '{generation_id}'")
            updated_row = conn.execute(
                f"SELECT * FROM {_GENERATIONS_TABLE} WHERE generation_id = ?",
                (generation_id,),
            ).fetchone()
            if updated_row is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            return self._row_to_generation(dict(updated_row))

    def delete_generation(self, generation_id: str) -> bool:
        """Garbage-collect a retired or failed generation and all its vectors."""
        with self._backend.transaction() as conn:
            row = conn.execute(
                f"SELECT status FROM {_GENERATIONS_TABLE} WHERE generation_id = ?",
                (generation_id,),
            ).fetchone()
            if row is None:
                return False
            if str(row["status"]) == "active":
                raise VectorValidationError(
                    f"cannot delete active generation '{generation_id}'; retire it first"
                )
            cur = conn.execute(
                f"DELETE FROM {_GENERATIONS_TABLE} WHERE generation_id = ? AND status != 'active'",
                (generation_id,),
            )
            if cur.rowcount != 1:
                raise VectorValidationError(
                    f"cannot delete active generation '{generation_id}'; retire it first"
                )
            if self._has_sqlite_vec:
                conn.execute(f"DROP TABLE IF EXISTS {vec0_table_name(generation_id)}")
        return True

    def list_generations(self, *, namespace: str | None = None) -> list[VectorGeneration]:
        if namespace is None:
            rows = self._backend.query(
                f"SELECT * FROM {_GENERATIONS_TABLE} ORDER BY created_at, generation_id"
            )
        else:
            rows = self._backend.query(
                f"""
                SELECT * FROM {_GENERATIONS_TABLE}
                WHERE namespace = ?
                ORDER BY created_at, generation_id
                """,
                (namespace,),
            )
        return [self._row_to_generation(row) for row in rows]

    def upsert_vectors(
        self,
        generation_id: str,
        records: Sequence[VectorRecord],
    ) -> int:
        gen = self._get_generation(generation_id)
        if gen is None:
            raise KeyError(f"unknown generation '{generation_id}'")
        if not records:
            return 0
        payloads: list[tuple[object, ...]] = []
        for rec in records:
            vals = _validate_vector_values(
                rec.values,
                gen.dimension,
                metric=gen.metric,
                context="vector",
            )
            rec_ns = _resolve_record_namespace(rec.namespace, gen.namespace)
            payloads.append(
                (
                    generation_id,
                    rec.record_id,
                    rec_ns,
                    rec.parent_id,
                    rec.version,
                    json.dumps(rec.metadata, sort_keys=True, ensure_ascii=False),
                    pack_f32(vals),
                )
            )
        with self._backend.transaction() as conn:
            exists = conn.execute(
                f"SELECT 1 FROM {_GENERATIONS_TABLE} WHERE generation_id = ?",
                (generation_id,),
            ).fetchone()
            if exists is None:
                raise KeyError(f"unknown generation '{generation_id}'")
            conn.executemany(
                f"""
                INSERT OR REPLACE INTO {_VECTORS_TABLE}(
                    generation_id, record_id, namespace, parent_id,
                    version, metadata_json, values_blob
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                payloads,
            )
            count_row = conn.execute(
                f"SELECT COUNT(*) AS n FROM {_VECTORS_TABLE} WHERE generation_id = ?",
                (generation_id,),
            ).fetchone()
            total = int(count_row["n"]) if count_row else 0
            if self._has_sqlite_vec and gen.metric in ("cosine", "l2"):
                vtable = vec0_table_name(generation_id)
                vtable_existed = (
                    conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (vtable,),
                    ).fetchone()
                    is not None
                )
                distance_metric = "cosine" if gen.metric == "cosine" else "L2"
                conn.execute(
                    f"""
                    CREATE VIRTUAL TABLE IF NOT EXISTS {vtable} USING vec0(
                        record_id TEXT PRIMARY KEY,
                        embedding FLOAT[{gen.dimension}] distance_metric={distance_metric}
                    )
                    """
                )
                if not vtable_existed and total > len(payloads):
                    # Backfill pre-existing vectors (e.g. after atomic_rebuild without vec0 copy).
                    all_rows = conn.execute(
                        f"""
                        SELECT record_id, values_blob
                        FROM {_VECTORS_TABLE}
                        WHERE generation_id = ?
                        """,
                        (generation_id,),
                    ).fetchall()
                    for existing_row in all_rows:
                        conn.execute(
                            f"INSERT INTO {vtable}(record_id, embedding) VALUES (?, ?)",
                            (existing_row["record_id"], existing_row["values_blob"]),
                        )
                else:
                    for row_tuple in payloads:
                        rec_id = row_tuple[1]
                        blob = row_tuple[6]
                        conn.execute(f"DELETE FROM {vtable} WHERE record_id = ?", (rec_id,))
                        conn.execute(
                            f"INSERT INTO {vtable}(record_id, embedding) VALUES (?, ?)",
                            (rec_id, blob),
                        )
            conn.execute(
                f"UPDATE {_GENERATIONS_TABLE} SET vector_count = ? WHERE generation_id = ?",
                (total, generation_id),
            )
        return len(records)

    def _query_rows_with_deadline(
        self,
        sql: str,
        params: Sequence[Any],
        *,
        deadline: float | None,
    ) -> list[dict[str, Any]]:
        if deadline is not None and time.monotonic() > deadline:
            raise QueryBudgetExceededError("vector search exceeded deadline before scan")
        with self._backend.read_connection() as conn:
            if deadline is not None:

                def _check_deadline() -> int:
                    return 1 if time.monotonic() > deadline else 0

                conn.set_progress_handler(_check_deadline, 1000)
            try:
                rows = conn.execute(sql, params).fetchall()
            except sqlite3.OperationalError as exc:
                if deadline is not None and time.monotonic() > deadline:
                    raise QueryBudgetExceededError(
                        "vector search exceeded deadline during scan"
                    ) from exc
                raise
            finally:
                if deadline is not None:
                    with suppress(sqlite3.Error):
                        conn.set_progress_handler(None, 0)
        if deadline is not None and time.monotonic() > deadline:
            raise QueryBudgetExceededError("vector search exceeded deadline after scan")
        return [dict(row) for row in rows]

    def search(
        self,
        query_vector: Sequence[float],
        *,
        model_id: str,
        namespace: str = "default",
        generation_id: str | None = None,
        limit: int = 10,
        min_score: float = -1.0,
        filter_ids: set[str] | None = None,
        deadline_seconds: float | None = None,
    ) -> list[VectorHit]:
        min_score = _validate_min_score(min_score)
        if limit <= 0:
            return []
        gen = (
            self._get_generation(generation_id)
            if generation_id is not None
            else self.active_generation(namespace=namespace)
        )
        if gen is None or gen.namespace != namespace:
            return []
        if gen.model_id != model_id:
            raise VectorModelMismatchError(
                f"generation '{gen.generation_id}' uses model '{gen.model_id}', "
                f"but query requested '{model_id}'"
            )
        qvec = _validate_vector_values(
            query_vector,
            gen.dimension,
            metric=gen.metric,
            context="query",
        )
        deadline = time.monotonic() + deadline_seconds if deadline_seconds is not None else None
        if deadline is not None and time.monotonic() > deadline:
            raise QueryBudgetExceededError("vector search exceeded deadline before scan")
        if filter_ids is not None and not filter_ids:
            return []

        if self._has_sqlite_vec and filter_ids is None and gen.metric in ("cosine", "l2"):
            vec0_hits = self._search_vec0(
                gen,
                qvec,
                namespace=namespace,
                limit=limit,
                min_score=min_score,
                deadline=deadline,
            )
            if vec0_hits is not None:
                return vec0_hits
            if deadline is not None and time.monotonic() > deadline:
                raise QueryBudgetExceededError("vector search exceeded deadline before fallback")

        if filter_ids is not None:
            sorted_ids = sorted(filter_ids)
            if len(sorted_ids) <= _SQLITE_IN_CLAUSE_LIMIT:
                placeholders = ",".join("?" for _ in sorted_ids)
                rows = self._query_rows_with_deadline(
                    f"""
                    SELECT record_id, namespace, parent_id, version, metadata_json, values_blob
                    FROM {_VECTORS_TABLE}
                    WHERE generation_id = ?
                      AND namespace = ?
                      AND (record_id IN ({placeholders}) OR parent_id IN ({placeholders}))
                    """,
                    [gen.generation_id, namespace, *sorted_ids, *sorted_ids],
                    deadline=deadline,
                )
            else:
                ids_json = json.dumps(sorted_ids, ensure_ascii=False)
                rows = self._query_rows_with_deadline(
                    f"""
                    SELECT record_id, namespace, parent_id, version, metadata_json, values_blob
                    FROM {_VECTORS_TABLE}
                    WHERE generation_id = ?
                      AND namespace = ?
                      AND (
                          record_id IN (SELECT value FROM json_each(?))
                          OR parent_id IN (SELECT value FROM json_each(?))
                      )
                    """,
                    [gen.generation_id, namespace, ids_json, ids_json],
                    deadline=deadline,
                )
        else:
            rows = self._query_rows_with_deadline(
                f"""
                SELECT record_id, namespace, parent_id, version, metadata_json, values_blob
                FROM {_VECTORS_TABLE}
                WHERE generation_id = ? AND namespace = ?
                """,
                (gen.generation_id, namespace),
                deadline=deadline,
            )

        hits: list[VectorHit] = []
        if rows and self._use_numpy:
            if deadline is not None and time.monotonic() > deadline:
                raise QueryBudgetExceededError("vector search exceeded deadline before scoring")
            scores = _score_rows_numpy(
                rows,
                qvec,
                dimension=gen.dimension,
                metric=gen.metric,
            )
            for row, score in zip(rows, scores, strict=True):
                if score >= min_score:
                    hits.append(
                        VectorHit(
                            record_id=str(row["record_id"]),
                            score=score,
                            namespace=str(row["namespace"]),
                            parent_id=(
                                str(row["parent_id"]) if row["parent_id"] is not None else None
                            ),
                            version=str(row["version"]),
                            metadata=json.loads(str(row["metadata_json"])),
                        )
                    )
        else:
            for row in rows:
                if deadline is not None and time.monotonic() > deadline:
                    raise QueryBudgetExceededError("vector search exceeded deadline during scan")
                stored = unpack_f32(bytes(row["values_blob"]), gen.dimension)
                if gen.metric in ("cosine", "dot"):
                    score = sum(a * b for a, b in zip(stored, qvec, strict=True))
                else:
                    score = -math.sqrt(sum((a - b) ** 2 for a, b in zip(stored, qvec, strict=True)))
                if score >= min_score:
                    hits.append(
                        VectorHit(
                            record_id=str(row["record_id"]),
                            score=score,
                            namespace=str(row["namespace"]),
                            parent_id=(
                                str(row["parent_id"]) if row["parent_id"] is not None else None
                            ),
                            version=str(row["version"]),
                            metadata=json.loads(str(row["metadata_json"])),
                        )
                    )
        hits.sort(key=lambda h: (-h.score, h.record_id))
        return hits[:limit]

    def export_snapshot(self, generation_id: str, destination: Path) -> dict[str, object]:
        """Publish an immutable, standalone SQLite float32 snapshot via atomic hardlink.

        Fails closed if ``destination`` already exists, guaranteeing immutable versioned
        sidecar artifacts.
        """
        gen = self._get_generation(generation_id)
        if gen is None:
            raise KeyError(f"unknown generation '{generation_id}'")
        dest = Path(destination)
        if dest.exists():
            raise FileExistsError(f"snapshot destination already exists: {dest}")
        rows = self._backend.query(
            f"""
            SELECT record_id, parent_id, version, metadata_json, values_blob
            FROM {_VECTORS_TABLE}
            WHERE generation_id = ?
            ORDER BY record_id
            """,
            (generation_id,),
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".norma-vsnap-", suffix=".db", dir=dest.parent)
        os.close(fd)
        staging = Path(tmp_path)
        try:
            conn = sqlite3.connect(str(staging))
            try:
                with conn:
                    conn.execute(
                        """
                        CREATE TABLE metadata (
                            format TEXT NOT NULL,
                            generation_id TEXT NOT NULL,
                            model_id TEXT NOT NULL,
                            dimension INTEGER NOT NULL,
                            metric TEXT NOT NULL,
                            count INTEGER NOT NULL
                        )
                        """
                    )
                    conn.execute(
                        """
                        CREATE TABLE vectors (
                            record_id TEXT PRIMARY KEY,
                            parent_id TEXT,
                            version TEXT NOT NULL,
                            metadata_json TEXT NOT NULL,
                            values_blob BLOB NOT NULL
                        )
                        """
                    )
                    conn.execute(
                        "INSERT INTO metadata VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            SNAPSHOT_FORMAT,
                            gen.generation_id,
                            gen.model_id,
                            gen.dimension,
                            gen.metric,
                            len(rows),
                        ),
                    )
                    conn.executemany(
                        "INSERT INTO vectors VALUES (?, ?, ?, ?, ?)",
                        [
                            (
                                r["record_id"],
                                r["parent_id"],
                                r["version"],
                                r["metadata_json"],
                                r["values_blob"],
                            )
                            for r in rows
                        ],
                    )
            finally:
                conn.close()
            os.link(staging, dest)
        finally:
            staging.unlink(missing_ok=True)
        return {
            "format": SNAPSHOT_FORMAT,
            "generation_id": gen.generation_id,
            "model_id": gen.model_id,
            "dimension": gen.dimension,
            "metric": gen.metric,
            "count": len(rows),
        }

    def _search_vec0(
        self,
        gen: VectorGeneration,
        qvec: tuple[float, ...],
        *,
        namespace: str,
        limit: int,
        min_score: float,
        deadline: float | None = None,
    ) -> list[VectorHit] | None:
        """Query the optional ``sqlite-vec`` ``vec0`` virtual table on a WAL reader."""
        if deadline is not None and time.monotonic() > deadline:
            raise QueryBudgetExceededError("vector search exceeded deadline before vec0 scan")
        vtable = vec0_table_name(gen.generation_id)
        try:
            with self._backend.read_connection() as conn:
                if deadline is not None:

                    def _check_deadline() -> int:
                        return 1 if time.monotonic() > deadline else 0

                    conn.set_progress_handler(_check_deadline, 1000)
                try:
                    exists = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (vtable,),
                    ).fetchone()
                    if exists is None:
                        return None
                    rows = conn.execute(
                        f"""
                        SELECT
                            v.record_id,
                            v.distance,
                            m.namespace,
                            m.parent_id,
                            m.version,
                            m.metadata_json
                        FROM {vtable} AS v
                        JOIN {_VECTORS_TABLE} AS m
                          ON m.generation_id = ?
                         AND m.record_id = v.record_id
                         AND m.namespace = ?
                        WHERE v.embedding MATCH ? AND k = ?
                        ORDER BY v.distance ASC
                        """,
                        (gen.generation_id, namespace, pack_f32(qvec), limit),
                    ).fetchall()
                finally:
                    if deadline is not None:
                        with suppress(sqlite3.Error):
                            conn.set_progress_handler(None, 0)
        except sqlite3.Error as exc:
            if deadline is not None and time.monotonic() > deadline:
                raise QueryBudgetExceededError(
                    "vector search exceeded deadline during vec0 scan"
                ) from exc
            return None

        if deadline is not None and time.monotonic() > deadline:
            raise QueryBudgetExceededError("vector search exceeded deadline after vec0 scan")

        hits: list[VectorHit] = []
        for row in rows:
            dist = float(row["distance"])
            score = (1.0 - dist) if gen.metric == "cosine" else -dist
            if score >= min_score:
                hits.append(
                    VectorHit(
                        record_id=str(row["record_id"]),
                        score=score,
                        namespace=str(row["namespace"]),
                        parent_id=str(row["parent_id"]) if row["parent_id"] is not None else None,
                        version=str(row["version"]),
                        metadata=json.loads(str(row["metadata_json"])),
                    )
                )
        hits.sort(key=lambda h: (-h.score, h.record_id))
        return hits[:limit]

    def close(self) -> None:
        return None
