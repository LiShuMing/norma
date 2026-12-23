"""Tracked Expand-Contract SQL schema migration runner."""

from __future__ import annotations

import re
import sqlite3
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
        with self._backend.transaction() as conn:
            conn.execute(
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

    @staticmethod
    def _order_and_validate(migrations: Sequence[MigrationSpec]) -> list[MigrationSpec]:
        ordered = sorted(migrations, key=lambda m: m.version)
        seen: set[int] = set()
        for spec in ordered:
            if spec.version in seen:
                raise MigrationError(f"duplicate migration version: {spec.version}")
            seen.add(spec.version)
        return ordered

    def pending(self, migrations: Sequence[MigrationSpec]) -> list[MigrationSpec]:
        """Validate already-applied checksums and return unapplied migrations in order."""
        ordered = self._order_and_validate(migrations)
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
        ordered = self._order_and_validate(migrations)
        if not ordered:
            return []
        applied_now: list[MigrationSpec] = []
        with self._backend.transaction() as conn:
            rows = conn.execute(
                f"SELECT version, checksum FROM {_MIGRATIONS_TABLE} ORDER BY version"
            ).fetchall()
            applied_checksums = {int(row["version"]): str(row["checksum"]) for row in rows}

            to_apply: list[MigrationSpec] = []
            for spec in ordered:
                existing_checksum = applied_checksums.get(spec.version)
                if existing_checksum is not None:
                    if existing_checksum != spec.checksum:
                        raise SchemaChecksumMismatchError(
                            f"migration v{spec.version} ('{spec.name}') checksum mismatch: "
                            f"applied={existing_checksum}, current={spec.checksum}"
                        )
                    continue
                to_apply.append(spec)

            for spec in to_apply:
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


def _has_executable_sql(chunk: str) -> bool:
    """Return True if ``chunk`` contains at least one non-whitespace, non-comment token."""
    i = 0
    n = len(chunk)
    while i < n:
        ch = chunk[i]
        if ch.isspace():
            i += 1
        elif ch == "-" and i + 1 < n and chunk[i + 1] == "-":
            newline = chunk.find("\n", i + 2)
            if newline == -1:
                return False
            i = newline + 1
        elif ch == "/" and i + 1 < n and chunk[i + 1] == "*":
            end = chunk.find("*/", i + 2)
            if end == -1:
                return False
            i = end + 2
        else:
            return True
    return False


def _split_sql_statements(sql: str) -> list[str]:
    """Split a migration script into complete SQL statements.

    Handles single-line multi-statement SQL, semicolons inside string/identifier quotes
    and comments, and ``BEGIN ... END;`` trigger bodies via ``sqlite3.complete_statement``.
    """
    statements: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(sql)
    in_quote: str | None = None
    in_bracket = False
    in_line_comment = False
    in_block_comment = False

    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        if in_line_comment:
            buf.append(ch)
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue

        if in_block_comment:
            buf.append(ch)
            if ch == "*" and nxt == "/":
                buf.append(nxt)
                in_block_comment = False
                i += 2
            else:
                i += 1
            continue

        if in_quote is not None:
            buf.append(ch)
            if ch == in_quote:
                if nxt == in_quote:
                    buf.append(nxt)
                    i += 2
                    continue
                in_quote = None
            i += 1
            continue

        if in_bracket:
            buf.append(ch)
            if ch == "]":
                in_bracket = False
            i += 1
            continue

        if ch == "-" and nxt == "-":
            buf.append("--")
            in_line_comment = True
            i += 2
            continue

        if ch == "/" and nxt == "*":
            buf.append("/*")
            in_block_comment = True
            i += 2
            continue

        if ch in ("'", '"', "`"):
            buf.append(ch)
            in_quote = ch
            i += 1
            continue

        if ch == "[":
            buf.append(ch)
            in_bracket = True
            i += 1
            continue

        buf.append(ch)
        if ch == ";":
            candidate = "".join(buf).strip()
            if candidate and sqlite3.complete_statement(candidate):
                if _has_executable_sql(candidate):
                    statements.append(candidate)
                buf.clear()
        i += 1

    remainder = "".join(buf).strip()
    if remainder and _has_executable_sql(remainder):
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
    validated: list[tuple[str, str]] = []
    for col_name, col_type in column_defs.items():
        safe_col = _validate_identifier(col_name)
        if ";" in col_type or "--" in col_type:
            raise MigrationError(f"unsafe column definition for '{safe_col}'")
        validated.append((safe_col, col_type))

    added: list[str] = []
    with backend.transaction() as conn:
        existing = {
            str(row["name"]).casefold()
            for row in conn.execute(f"PRAGMA table_info({safe_table})").fetchall()
        }
        for safe_col, col_type in validated:
            folded = safe_col.casefold()
            if folded in existing:
                continue
            conn.execute(f"ALTER TABLE {safe_table} ADD COLUMN {safe_col} {col_type}")
            existing.add(folded)
            added.append(safe_col)
    return added
