"""Tracked Expand-Contract SQL schema migration runner."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from norma.core.errors import MigrationError, SchemaChecksumMismatchError
from norma.core.types import MigrationSpec, utc_now_iso
from norma.storage.sqlite import SQLiteBackend

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MIGRATIONS_TABLE = "__norma_migrations"


def _validate_identifier(name: str) -> str:
    if not _IDENT_RE.match(name):
        raise MigrationError(f"invalid SQL identifier: {name!r}")
    return name


class MigrationRunner:
    """Applies ordered, checksum-verified SQL migrations idempotently."""

    def __init__(self, backend: SQLiteBackend) -> None:
        self._backend = backend
        self._ensure_table()

    def _ensure_table(self) -> None:
        self._backend.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {_MIGRATIONS_TABLE} (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                checksum TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )

    def applied(self) -> dict[int, dict[str, object]]:
        """Return applied migration metadata keyed by version."""
        rows = self._backend.query(
            f"SELECT version, name, checksum, applied_at FROM {_MIGRATIONS_TABLE} ORDER BY version"
        )
        return {int(row["version"]): row for row in rows}

    def pending(self, migrations: Sequence[MigrationSpec]) -> list[MigrationSpec]:
        """Validate already-applied checksums and return unapplied migrations in order."""
        ordered = sorted(migrations, key=lambda m: m.version)
        seen: set[int] = set()
        for spec in ordered:
            if spec.version in seen:
                raise MigrationError(f"duplicate migration version: {spec.version}")
            seen.add(spec.version)

        applied_map = self.applied()
        result: list[MigrationSpec] = []
        for spec in ordered:
            existing = applied_map.get(spec.version)
            if existing is not None:
                if str(existing["checksum"]) != spec.checksum:
                    raise SchemaChecksumMismatchError(
                        f"migration v{spec.version} ('{spec.name}') checksum mismatch: "
                        f"applied={existing['checksum']}, current={spec.checksum}"
                    )
                continue
            result.append(spec)
        return result

    def apply(self, migrations: Sequence[MigrationSpec]) -> list[MigrationSpec]:
        """Apply all pending migrations atomically and return those newly applied."""
        to_apply = self.pending(migrations)
        applied_now: list[MigrationSpec] = []
        for spec in to_apply:
            with self._backend.transaction() as conn:
                for stmt in _split_sql_statements(spec.sql):
                    conn.execute(stmt)
                conn.execute(
                    f"""
                    INSERT INTO {_MIGRATIONS_TABLE}(version, name, checksum, applied_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (spec.version, spec.name, spec.checksum, utc_now_iso()),
                )
            applied_now.append(spec)
        return applied_now


def _split_sql_statements(sql: str) -> list[str]:
    """Split a migration script into complete SQL statements using sqlite3.complete_statement."""
    import sqlite3

    statements: list[str] = []
    buffer: list[str] = []
    for line in sql.splitlines():
        buffer.append(line)
        candidate = "\n".join(buffer).strip()
        if candidate and sqlite3.complete_statement(candidate):
            statements.append(candidate)
            buffer.clear()
    remainder = "\n".join(buffer).strip()
    if remainder:
        statements.append(remainder)
    return statements


def ensure_additive_columns(
    backend: SQLiteBackend,
    table: str,
    column_defs: Mapping[str, str],
) -> list[str]:
    """Idempotently add missing columns to an existing SQLite table.

    Returns the list of column names that were actually added (empty on no-op).
    """
    safe_table = _validate_identifier(table)
    existing = {str(row["name"]) for row in backend.query(f"PRAGMA table_info({safe_table})")}
    added: list[str] = []
    with backend.transaction() as conn:
        for col_name, col_type in column_defs.items():
            safe_col = _validate_identifier(col_name)
            if safe_col in existing:
                continue
            if ";" in col_type or "--" in col_type:
                raise MigrationError(f"unsafe column definition for '{safe_col}'")
            conn.execute(f"ALTER TABLE {safe_table} ADD COLUMN {safe_col} {col_type}")
            added.append(safe_col)
    return added
