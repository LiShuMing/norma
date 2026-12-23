"""Production SQLite backend with WAL, writer lock, reader pool, and BulkReadLane."""

from __future__ import annotations

import os
import queue
import shutil
import sqlite3
import tempfile
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from norma.core.capabilities import Dialect, StorageCapabilities
from norma.core.errors import NormaError
from norma.core.registry import default_registry

_VALID_SYNCHRONOUS = frozenset({"OFF", "NORMAL", "FULL", "EXTRA"})


@dataclass(frozen=True, slots=True)
class SQLiteConfig:
    """Configuration for :class:`SQLiteBackend`."""

    path: Path | str
    busy_timeout_ms: int = 5000
    bulk_read_busy_timeout_ms: int = 10000
    wal_mode: bool = True
    synchronous: str = "NORMAL"
    cache_size_kb: int = 32768
    reader_pool_size: int = 4
    read_only: bool = False

    def __post_init__(self) -> None:
        if self.synchronous.upper() not in _VALID_SYNCHRONOUS:
            raise ValueError(f"unsupported SQLite synchronous mode: {self.synchronous!r}")

    def is_memory(self) -> bool:
        return str(self.path) == ":memory:"


def _detect_fts5(conn: sqlite3.Connection) -> bool:
    options = {row[0] for row in conn.execute("PRAGMA compile_options").fetchall()}
    return "ENABLE_FTS5" in options


def configure_sqlite_connection(
    conn: sqlite3.Connection,
    config: SQLiteConfig | None = None,
    *,
    query_only: bool = False,
    busy_timeout_ms: int | None = None,
    set_row_factory: bool = True,
) -> sqlite3.Connection:
    """Apply Norma's production SQLite PRAGMAs to an existing ``sqlite3.Connection``.

    Useful when incrementally migrating legacy callers that still pass raw
    ``sqlite3.Connection`` handles before adopting :class:`SQLiteBackend`.
    Pass ``set_row_factory=False`` inside SQLAlchemy DBAPI ``connect`` listeners so
    SQLAlchemy's tuple row handling remains intact.
    """
    cfg = config or SQLiteConfig(path=":memory:")
    timeout = cfg.busy_timeout_ms if busy_timeout_ms is None else busy_timeout_ms
    if set_row_factory:
        conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {int(timeout)}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA temp_store = MEMORY")
    if cfg.cache_size_kb > 0:
        conn.execute(f"PRAGMA cache_size = -{int(cfg.cache_size_kb)}")
    sync_mode = cfg.synchronous.upper()
    if sync_mode not in _VALID_SYNCHRONOUS:
        raise ValueError(f"unsupported SQLite synchronous mode: {cfg.synchronous!r}")
    if not query_only and not cfg.is_memory():
        if cfg.wal_mode:
            conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(f"PRAGMA synchronous = {sync_mode}")
    if query_only:
        conn.execute("PRAGMA query_only = ON")
    return conn


class SQLiteBackend:
    """Thread-safe local-first SQLite backend.

    Separates writes (single serialized writer lock), fast interactive reads (bounded
    reader pool), and long analytical scans (:meth:`bulk_read` lane with ``query_only=ON``)
    so heavy analytics never starve interactive queries.
    """

    def __init__(self, config: SQLiteConfig | Path | str) -> None:
        if isinstance(config, (Path, str)):
            config = SQLiteConfig(path=config)
        self._config = config
        self._closed = False
        self._writer_lock = threading.RLock()
        self._pool_cond = threading.Condition()
        self._pool_gen = 0
        self._active_readers = 0
        self._draining_readers = False
        self._tx_depth = 0
        self._tx_owner: int | None = None
        self._connection_hooks: list[Callable[[sqlite3.Connection], None]] = []
        self._reader_pool: queue.LifoQueue[sqlite3.Connection] = queue.LifoQueue(
            maxsize=max(1, config.reader_pool_size)
        )
        self._all_readers: list[sqlite3.Connection] = []

        if not config.is_memory():
            db_path = Path(config.path).expanduser().resolve()
            if not config.read_only:
                db_path.parent.mkdir(parents=True, exist_ok=True)
            self._resolved_path: Path | None = db_path
        else:
            self._resolved_path = None

        self._writer = self._open_raw_connection(
            read_only=config.read_only,
            busy_timeout_ms=config.busy_timeout_ms,
        )
        try:
            self._fts5_enabled = _detect_fts5(self._writer)
            self._sqlite_version = sqlite3.sqlite_version_info

            # Pre-warm reader pool for file-backed databases.
            if self._resolved_path is not None:
                for _ in range(max(1, config.reader_pool_size)):
                    reader = self._open_raw_connection(
                        read_only=True,
                        busy_timeout_ms=config.busy_timeout_ms,
                    )
                    self._all_readers.append(reader)
                    self._reader_pool.put(reader)
        except BaseException:
            self._close_handles()
            raise

    @property
    def path(self) -> Path | None:
        """Resolved filesystem path, or ``None`` for ``:memory:`` databases."""
        return self._resolved_path

    @property
    def config(self) -> SQLiteConfig:
        """Immutable configuration used to construct this backend."""
        return self._config

    @property
    def read_only(self) -> bool:
        """Whether this backend was opened in read-only mode."""
        return self._config.read_only

    @property
    def sqlite_version(self) -> tuple[int, int, int]:
        """Runtime SQLite library version tuple."""
        return self._sqlite_version

    def _apply_connection_hooks(self, conn: sqlite3.Connection) -> None:
        for hook in self._connection_hooks:
            hook(conn)

    def register_connection_hook(self, hook: Callable[[sqlite3.Connection], None]) -> None:
        """Register an initializer invoked on the writer, all pooled readers, and reopened handles.

        Immediately applies ``hook`` to the live writer and all pooled reader connections
        after draining in-flight reads, and automatically re-applies it on connections
        created by :meth:`bulk_read` or reopened by :meth:`atomic_rebuild`.
        """
        self._ensure_open()
        with self._writer_lock:
            self._ensure_open()
            if hook in self._connection_hooks:
                return
            with self._drain_readers():
                hook(self._writer)
                for reader in self._all_readers:
                    hook(reader)
                self._connection_hooks.append(hook)

    @contextmanager
    def _drain_readers(self) -> Iterator[None]:
        """Exclusively drain all in-flight pooled readers while blocking new checkouts.

        Caller must hold ``self._writer_lock`` (lock order: ``_writer_lock`` -> ``_pool_cond``).
        """
        with self._pool_cond:
            self._draining_readers = True
            while self._active_readers > 0:
                self._pool_cond.wait()
        try:
            yield
        finally:
            with self._pool_cond:
                self._draining_readers = False
                self._pool_cond.notify_all()

    def _open_raw_connection(
        self,
        *,
        read_only: bool,
        busy_timeout_ms: int,
        create: bool = True,
    ) -> sqlite3.Connection:
        if self._resolved_path is None:
            conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        elif read_only:
            uri = f"{self._resolved_path.as_uri()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, check_same_thread=False, isolation_level=None)
        elif not create:
            uri = f"{self._resolved_path.as_uri()}?mode=rw"
            conn = sqlite3.connect(uri, uri=True, check_same_thread=False, isolation_level=None)
        else:
            conn = sqlite3.connect(
                str(self._resolved_path),
                check_same_thread=False,
                isolation_level=None,
            )
        try:
            configure_sqlite_connection(
                conn,
                self._config,
                query_only=read_only,
                busy_timeout_ms=busy_timeout_ms,
            )
            self._apply_connection_hooks(conn)
        except BaseException:
            conn.close()
            raise
        return conn

    def capabilities(self) -> StorageCapabilities:
        """Report verified runtime SQLite capabilities."""
        return StorageCapabilities(
            backend_name="sqlite",
            dialect=Dialect.SQLITE,
            supports_transactions=True,
            supports_bulk_read_lane=self._resolved_path is not None,
            supports_fts=self._fts5_enabled,
            supports_cjk_tokenizer=self._fts5_enabled,
            supports_vector_search=True,
            supports_ann_index=False,
            supports_rls=False,
            supports_replica_push=True,
            supports_concurrent_writers=False,
        )

    def _ensure_open(self) -> None:
        if self._closed:
            raise NormaError("SQLiteBackend is already closed")

    def execute(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] = (),
    ) -> int:
        """Execute a single write statement on the serialized writer connection."""
        self._ensure_open()
        with self._writer_lock:
            cur = self._writer.execute(sql, params)
            return int(cur.rowcount)

    def executemany(
        self,
        sql: str,
        seq_of_params: Sequence[Sequence[Any] | Mapping[str, Any]],
    ) -> int:
        """Execute a batched write statement on the serialized writer connection."""
        self._ensure_open()
        with self._writer_lock:
            cur = self._writer.executemany(sql, seq_of_params)
            return int(cur.rowcount)

    def executescript(self, sql: str) -> None:
        """Execute a multi-statement SQL script under the writer lock."""
        self._ensure_open()
        with self._writer_lock:
            self._ensure_open()
            if self._tx_depth > 0 or self._writer.in_transaction:
                raise NormaError("executescript() cannot be called inside an active transaction")
            self._writer.executescript(sql)

    @contextmanager
    def read_connection(self) -> Iterator[sqlite3.Connection]:
        """Check out a pooled read-only connection (or writer for ``:memory:`` / active tx).

        Coordinates safely with :meth:`atomic_rebuild` and :meth:`close` via a
        generation-tracked drain barrier so in-flight readers never deadlock or get
        closed mid-query.
        """
        if self._resolved_path is None or self._tx_owner == threading.get_ident():
            with self._writer_lock:
                self._ensure_open()
                yield self._writer
                return

        with self._pool_cond:
            while self._draining_readers and not self._closed:
                self._pool_cond.wait()
            self._ensure_open()
            pool = self._reader_pool
            pool_gen = self._pool_gen
            self._active_readers += 1

        reader: sqlite3.Connection | None = None
        try:
            reader = pool.get()
            yield reader
        finally:
            with self._pool_cond:
                try:
                    if reader is not None:
                        if (
                            not self._closed
                            and pool_gen == self._pool_gen
                            and pool is self._reader_pool
                        ):
                            pool.put_nowait(reader)
                        else:
                            with suppress(sqlite3.Error):
                                reader.close()
                finally:
                    self._active_readers -= 1
                    if self._active_readers == 0:
                        self._pool_cond.notify_all()

    def query(
        self,
        sql: str,
        params: Sequence[Any] | Mapping[str, Any] = (),
    ) -> list[dict[str, Any]]:
        """Execute a read query on a pooled reader (or writer inside an active transaction)."""
        with self.read_connection() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run statements inside a serialized IMMEDIATE transaction (supports nesting)."""
        self._ensure_open()
        with self._writer_lock:
            self._ensure_open()
            if self._tx_depth == 0:
                self._writer.execute("BEGIN IMMEDIATE")
                self._tx_owner = threading.get_ident()
            else:
                self._writer.execute(f"SAVEPOINT norma_sp_{self._tx_depth}")
            self._tx_depth += 1
            try:
                yield self._writer
            except BaseException:
                self._tx_depth -= 1
                if self._tx_depth == 0:
                    self._tx_owner = None
                    if self._writer.in_transaction:
                        with suppress(sqlite3.Error):
                            self._writer.execute("ROLLBACK")
                else:
                    with suppress(sqlite3.Error):
                        self._writer.execute(f"ROLLBACK TO SAVEPOINT norma_sp_{self._tx_depth}")
                        self._writer.execute(f"RELEASE SAVEPOINT norma_sp_{self._tx_depth}")
                raise
            else:
                if self._tx_depth == 1:
                    try:
                        self._writer.execute("COMMIT")
                    except BaseException:
                        if self._writer.in_transaction:
                            with suppress(sqlite3.Error):
                                self._writer.execute("ROLLBACK")
                        raise
                    finally:
                        self._tx_depth = 0
                        self._tx_owner = None
                else:
                    sp_depth = self._tx_depth - 1
                    try:
                        self._writer.execute(f"RELEASE SAVEPOINT norma_sp_{sp_depth}")
                    except BaseException:
                        with suppress(sqlite3.Error):
                            self._writer.execute(f"ROLLBACK TO SAVEPOINT norma_sp_{sp_depth}")
                            self._writer.execute(f"RELEASE SAVEPOINT norma_sp_{sp_depth}")
                        raise
                    finally:
                        self._tx_depth = sp_depth

    @contextmanager
    def bulk_read(self) -> Iterator[sqlite3.Connection]:
        """Dedicated read-only analytical lane isolated from the writer and fast reader pool."""
        self._ensure_open()
        if self._resolved_path is None:
            with self._writer_lock:
                yield self._writer
            return
        conn = self._open_raw_connection(
            read_only=True,
            busy_timeout_ms=self._config.bulk_read_busy_timeout_ms,
        )
        try:
            yield conn
        finally:
            conn.close()

    def checkpoint(self, mode: str = "PASSIVE") -> tuple[int, int, int]:
        """Run a WAL checkpoint and return ``(busy, log_frames, checkpointed_frames)``."""
        self._ensure_open()
        if mode not in {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}:
            raise ValueError(f"unsupported WAL checkpoint mode: {mode!r}")
        with self._writer_lock:
            row = self._writer.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
            return (int(row[0]), int(row[1]), int(row[2])) if row else (0, 0, 0)

    def backup_to(self, dest: Path | str, *, pages: int = -1) -> Path:
        """Create a crash-safe, integrity-verified online SQLite backup at ``dest``."""
        self._ensure_open()
        target = Path(dest).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".norma-backup-", suffix=".db", dir=target.parent)
        os.close(fd)
        staging = Path(tmp_name)
        dst_conn: sqlite3.Connection | None = None
        try:
            dst_conn = sqlite3.connect(str(staging))
            with self._writer_lock:
                self._writer.backup(dst_conn, pages=pages)
            check = dst_conn.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                raise NormaError(f"backup database failed integrity_check: {check!r}")
            dst_conn.close()
            dst_conn = None
            os.replace(staging, target)
            return target
        except BaseException:
            if dst_conn is not None:
                dst_conn.close()
            staging.unlink(missing_ok=True)
            raise

    def atomic_rebuild(
        self,
        populate_fn: Callable[[sqlite3.Connection], None],
        *,
        keep_backup: bool = False,
    ) -> Path:
        """Build a fresh database in a staging file and atomically swap it into place.

        Preserves the live file until ``populate_fn`` and ``PRAGMA integrity_check`` succeed.
        """
        self._ensure_open()
        if self._resolved_path is None:
            raise NormaError("atomic_rebuild is only supported for file-backed SQLite databases")
        if self._config.read_only:
            raise NormaError("atomic_rebuild is not supported for read-only SQLite databases")
        target = self._resolved_path
        fd, tmp_name = tempfile.mkstemp(prefix=".norma-rebuild-", suffix=".db", dir=target.parent)
        os.close(fd)
        staging = Path(tmp_name)
        staging_conn = sqlite3.connect(str(staging), isolation_level=None)
        try:
            configure_sqlite_connection(
                staging_conn,
                self._config,
                query_only=False,
                busy_timeout_ms=self._config.busy_timeout_ms,
            )
            self._apply_connection_hooks(staging_conn)
            populate_fn(staging_conn)
            check = staging_conn.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                raise NormaError(f"staging database failed integrity_check: {check!r}")
            if self._config.wal_mode:
                staging_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except BaseException:
            staging_conn.close()
            staging.unlink(missing_ok=True)
            Path(f"{staging}-wal").unlink(missing_ok=True)
            Path(f"{staging}-shm").unlink(missing_ok=True)
            raise
        staging_conn.close()

        with self._writer_lock:
            self._ensure_open()
            if self._tx_depth > 0 or self._writer.in_transaction:
                staging.unlink(missing_ok=True)
                Path(f"{staging}-wal").unlink(missing_ok=True)
                Path(f"{staging}-shm").unlink(missing_ok=True)
                raise NormaError("atomic_rebuild() cannot be called inside an active transaction")

            with self._drain_readers():
                if self._config.wal_mode and not self._config.read_only:
                    with suppress(sqlite3.Error):
                        self._writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                # Close active handles after all readers have drained (keep _closed=False
                # while _draining_readers holds concurrent queries at the barrier).
                self._close_handles(mark_closed=False)
                tmp_backup: Path | None = None
                try:
                    if keep_backup and target.exists():
                        backup = target.with_suffix(target.suffix + ".bak")
                        tmp_backup = target.parent / f".norma-bak-{uuid.uuid4().hex}.db"
                        try:
                            os.link(target, tmp_backup)
                        except OSError:
                            shutil.copy2(target, tmp_backup)
                        os.replace(tmp_backup, backup)
                        tmp_backup = None
                    os.replace(staging, target)
                    # Remove stale WAL/SHM sidecars from the replaced file.
                    Path(f"{target}-wal").unlink(missing_ok=True)
                    Path(f"{target}-shm").unlink(missing_ok=True)
                    Path(f"{staging}-wal").unlink(missing_ok=True)
                    Path(f"{staging}-shm").unlink(missing_ok=True)
                except BaseException:
                    if tmp_backup is not None:
                        tmp_backup.unlink(missing_ok=True)
                    staging.unlink(missing_ok=True)
                    Path(f"{staging}-wal").unlink(missing_ok=True)
                    Path(f"{staging}-shm").unlink(missing_ok=True)
                    raise
                finally:
                    # Re-open only if the target file actually exists on disk; never fabricate
                    # an empty database file when a replace/recovery leaves target absent.
                    if target.exists():
                        reopened_writer: sqlite3.Connection | None = None
                        reopened_readers: list[sqlite3.Connection] = []
                        try:
                            reopened_writer = self._open_raw_connection(
                                read_only=self._config.read_only,
                                busy_timeout_ms=self._config.busy_timeout_ms,
                                create=False,
                            )
                            new_pool: queue.LifoQueue[sqlite3.Connection] = queue.LifoQueue(
                                maxsize=max(1, self._config.reader_pool_size)
                            )
                            for _ in range(max(1, self._config.reader_pool_size)):
                                reader = self._open_raw_connection(
                                    read_only=True,
                                    busy_timeout_ms=self._config.busy_timeout_ms,
                                )
                                reopened_readers.append(reader)
                                new_pool.put(reader)
                            with self._pool_cond:
                                self._writer = reopened_writer
                                self._all_readers = reopened_readers
                                self._reader_pool = new_pool
                                self._pool_gen += 1
                                self._closed = False
                        except BaseException:
                            for reader in reopened_readers:
                                with suppress(sqlite3.Error):
                                    reader.close()
                            if reopened_writer is not None:
                                with suppress(sqlite3.Error):
                                    reopened_writer.close()
                            with self._pool_cond:
                                self._closed = True
                            raise
                    else:
                        with self._pool_cond:
                            self._closed = True
        return target

    def _close_handles(self, *, mark_closed: bool = True) -> None:
        for reader in self._all_readers:
            with suppress(sqlite3.Error):
                reader.close()
        self._all_readers.clear()
        with suppress(sqlite3.Error):
            self._writer.close()
        with self._pool_cond:
            self._pool_gen += 1
            if mark_closed:
                self._closed = True

    def close(self) -> None:
        """Close the writer connection and all pooled reader connections."""
        if self._closed:
            return
        with self._writer_lock:
            if not self._closed:
                with self._drain_readers():
                    self._close_handles()

    def __enter__(self) -> SQLiteBackend:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def open_sqlite_from_uri(uri: str, **kwargs: Any) -> SQLiteBackend:
    """Factory registered on :data:`default_registry` for ``sqlite://`` URIs."""
    if not uri:
        raise ValueError("sqlite URI must be non-empty")
    if uri == ":memory:":
        return SQLiteBackend(SQLiteConfig(path=":memory:", **kwargs))
    if "://" not in uri:
        return SQLiteBackend(SQLiteConfig(path=Path(uri), **kwargs))

    parsed = urlparse(uri)
    if parsed.scheme != "sqlite":
        raise ValueError(f"unsupported URI scheme for SQLite backend: {uri!r}")
    netloc = unquote(parsed.netloc)
    raw_path = unquote(parsed.path)
    if netloc == ":memory:" and raw_path in ("", "/"):
        target: Path | str = ":memory:"
    elif netloc:
        raise ValueError(
            f"invalid sqlite URI {uri!r}: unexpected authority {netloc!r}; "
            "use 'sqlite:///path/to.db' or 'sqlite:///:memory:'"
        )
    elif raw_path in ("/:memory:", ":memory:"):
        target = ":memory:"
    elif raw_path in ("", "/"):
        raise ValueError(
            f"invalid sqlite URI {uri!r}: empty database path; "
            "use 'sqlite:///path/to.db' or 'sqlite:///:memory:'"
        )
    else:
        target = Path(raw_path)
    return SQLiteBackend(SQLiteConfig(path=target, **kwargs))


default_registry.register("sqlite", open_sqlite_from_uri, overwrite=True)
