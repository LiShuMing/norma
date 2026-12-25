# Norma Agent Spec: Local-First SQLite Persistence Contract (`persistence-sqlite`)

Engineering invariants for SQLite-backed runtimes and local-first engines.

## Connection & Concurrency Discipline

- Configure `WAL`, `synchronous=NORMAL`, `foreign_keys=ON`, `temp_store=MEMORY`, and explicit
  `busy_timeout` on every file-backed SQLite connection.
- Serialize writes through a single writer lock/worker; isolate heavy analytical reads
  (traces, full-text search, pagination) onto dedicated read-only WAL connections or workers.
- Offload WAL checkpoints to non-blocking background passes (using `PRAGMA wal_checkpoint(NOOP)`
  probe where SQLite >= 3.51) and run `PRAGMA optimize` / `TRUNCATE` cleanly on shutdown.

## Durability, Recovery & Schema Hygiene

- Never perform non-transactional filesystem mutations inside an open SQLite transaction;
  commit authoritative SQLite state first, or use CAS atomic file publication with cleanup.
- Separate rebuildable derived indexes (FTS5, parsed caches) into versioned cache databases
  that unlink/rebuild cleanly on schema bump or `SQLITE_CORRUPT` instead of risking authority DBs.
- Use idempotent command receipts `(operation_id, caller_key, fingerprint)` for side-effecting
  operations; surface indeterminate crash outcomes explicitly rather than blindly replaying.
- Prefer generated virtual columns (`GENERATED ALWAYS AS (json_extract(...)) VIRTUAL`) + B-Tree
  indexes over repeated unindexed JSON scans on hot tables.
