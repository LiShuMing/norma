# Norma · 矩尺座

A standalone, zero-business-coupling storage, retrieval, and AI agent infrastructure library
designed for local-first SQLite reliability with a clean path to PostgreSQL (`pgvector`) and
distributed backends.

## Design Pillars

- **Core SPI & Pragmatic Ecosystem (`norma.core`)**: Clean SPI `Protocol`s, explicit
  `StorageCapabilities`, `CompositeStore` domain routing, typed errors, and a
  `BackendRegistry` supporting standard `pyproject.toml` extras plus optional stdlib
  `importlib.metadata.entry_points` discovery. Built on proven Python libraries
  (`pydantic` v2, `httpx`, `opentelemetry-api`) rather than reinventing HTTP pooling,
  structured validation, or tracing.
- **Production SQLite core (`norma.storage`, `norma.retrieval`)**: WAL mode, single-writer
  serialization + reader pool, `BulkReadLane` read isolation, tracked `MigrationRunner`
  (`__norma_migrations`), `SyncStateStore`, atomic rebuild, Guarded FTS5 with CJK bigram
  normalization, Generation-based vector indexes (L0 float32 / L0.5 `numpy` SIMD / L1
  `sqlite-vec`), and RRF `HybridRetriever`.
- **Agent runtime primitives (`norma.llm`, `norma.memory`, `norma.runtime`)**: Sync & Async
  `httpx` providers (OpenAI-compatible + Anthropic), Pydantic v2 `complete_structured` with
  auto-repair retries, content-hash cache, cost/usage ledger, provenance-bound `RecallStore`
  & `CheckpointStore`, OpenTelemetry tracing bridge, `BoundedPoller`, and MCP guardrails.
- **PostgreSQL & Replica Sync (`norma.storage.postgres`, `norma.storage.sync_pusher`)**:
  PostgreSQL (`tsvector` + `pgvector`) adapter contract and watermark-based
  `WatermarkReplicaPusher` for local-first archive-to-server synchronization.
- **Cross-language contracts (`contracts/`)**: Versioned JSON Schemas (Draft 2020-12) for
  non-Python consumers.
- **Chunking, Context Packing, Blobs & Jobs (`norma.context`, `norma.blobs`, `norma.jobs`)**:
  Offset-preserving `MarkdownSectionChunker`, budget-aware `ContextPacker`, N-channel weighted
  RRF & `GuardedReranker`, content-addressed immutable `ContentAddressedBlobStore`,
  integrity-verified `Envelope`, `SQLiteJobQueue` (leases/backoff/DLQ), inode-preserving
  `FileLock`, and `CircuitBreaker`.
- **Security, Evaluation & Web (`norma.security`, `norma.eval`, `norma.web`)**:
  `Redactor` + `RedactingLogFilter`, SSRF `validate_public_http_url`, IR metrics & A/B
  `EvalRunner`, URL `canonicalize_url`, and ETag-revalidating `CachedHttpFetcher`.

## Installation

```bash
# Core + SQLite + httpx/pydantic/opentelemetry-api
uv pip install -e .

# With optional high-performance local vector acceleration
uv pip install -e ".[all-local]"

# With PostgreSQL + pgvector
uv pip install -e ".[postgres,pgvector]"
```

## Verification

```bash
pytest -v
ruff check src tests
ruff format --check src tests
```
