# Norma · 矩尺座

A standalone, zero-business-coupling storage, retrieval, and AI agent infrastructure library
designed for local-first SQLite reliability with a clean path to PostgreSQL (`pgvector`) and
distributed backends.

## Design Pillars

- **Zero-dependency microkernel (`norma.core`)**: Python 3.11+ stdlib-only SPI `Protocol`s,
  explicit `StorageCapabilities`, `CompositeStore` domain routing, typed errors, and a
  `BackendRegistry` supporting standard `pyproject.toml` extras plus optional stdlib
  `importlib.metadata.entry_points` discovery.
- **Production SQLite core (`norma.storage`, `norma.retrieval`)**: WAL mode, single-writer
  serialization + reader pool, `BulkReadLane` read isolation, tracked `MigrationRunner`
  (`__norma_migrations`), `SyncStateStore`, atomic rebuild, Guarded FTS5 with CJK
  normalization, Generation-based vector indexes (L0 float32 BLOB / L1 `sqlite-vec`), and
  RRF `HybridRetriever`.
- **Agent runtime primitives (`norma.llm`, `norma.memory`, `norma.runtime`)**: Concurrency-
  limited Chat & Embedding clients with retries, content-hash caching, and SQLite/store-backed
  usage ledger; provenance-bound `RecallStore` & `CheckpointStore`; telemetry hooks, bounded
  `Poller`, and MCP read/write guardrails.
- **PostgreSQL & Replica Sync (`norma.storage.postgres`, `norma.storage.sync_pusher`)**:
  PostgreSQL (`tsvector` + `pgvector`) adapter contract and watermark-based
  `SQLiteToPostgresPusher` for local-first archive-to-server synchronization.
- **Cross-language contracts (`contracts/`)**: Versioned JSON Schemas for non-Python consumers.

## Installation

```bash
# Core + SQLite (zero third-party runtime dependencies)
uv pip install -e .

# With optional extras
uv pip install -e ".[sqlite-vec]"
uv pip install -e ".[postgres,pgvector,llm]"
```

## Verification

```bash
python3.12 -m unittest discover -s tests -v
ruff check src tests
ruff format --check src tests
```
