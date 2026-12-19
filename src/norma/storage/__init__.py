"""Storage layer exports for Norma."""

from norma.storage.migrations import MigrationRunner, ensure_additive_columns
from norma.storage.postgres import (
    PostgresBackend,
    PostgresConfig,
    PostgresSyncStateStore,
    build_pg_schema_ddl,
    open_postgres_from_uri,
)
from norma.storage.sqlite import (
    SQLiteBackend,
    SQLiteConfig,
    configure_sqlite_connection,
    open_sqlite_from_uri,
)
from norma.storage.sync_pusher import (
    PostgresReplicaSink,
    ReplicaSink,
    SQLiteReplicaSink,
    WatermarkReplicaPusher,
)
from norma.storage.sync_state import SQLiteSyncStateStore

__all__ = [
    "MigrationRunner",
    "PostgresBackend",
    "PostgresConfig",
    "PostgresReplicaSink",
    "PostgresSyncStateStore",
    "ReplicaSink",
    "SQLiteBackend",
    "SQLiteConfig",
    "SQLiteReplicaSink",
    "SQLiteSyncStateStore",
    "WatermarkReplicaPusher",
    "build_pg_schema_ddl",
    "configure_sqlite_connection",
    "ensure_additive_columns",
    "open_postgres_from_uri",
    "open_sqlite_from_uri",
]
