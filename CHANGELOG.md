# Changelog

All notable changes to `norma` are documented here. This project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-12-20

### Fixed
- `CircuitBreaker.guard()` and `aguard()` now release `half_open` probe slots on
  `BaseException` / `asyncio.CancelledError` with epoch-guarded ABA protection, preventing
  permanent half-open probe capacity exhaustion after task cancellation.
- `SQLiteBackend.query()` now tracks transaction thread ownership so concurrent WAL readers
  use the reader pool without blocking on an active writer transaction; connection and staging
  file cleanup on initialization, backup, and vector snapshot errors is now leak-free.
- `SQLiteJobQueue.lease()` now continues past expired jobs that exceed `max_attempts` after
  dead-lettering them, avoiding starvation of subsequent due jobs.
- `validate_public_http_url()` now blocks non-global IP ranges such as RFC 6598 shared
  address space (`100.64.0.0/10`) in addition to private/loopback/link-local ranges.
- `CompositeStore.close_all()` now closes all remaining distinct backends even if one raises.
- `load_llm_env()` now respects `file_overrides_env=True` when merging `LLM_MODEL_*` entries.

### Added
- Context-manager symmetry (`__aenter__`/`__aexit__` on `AsyncOpenAICompatibleProvider`,
  `AsyncAnthropicProvider`, and `AsyncEmbeddingClient`; `close`/`__enter__`/`__exit__` on
  `EmbeddingClient`; `__enter__`/`__exit__` on `PostgresBackend`) and `orca.yaml` worktree
  cache setup.

||||||| parent of e41e22f (feat(multi-lang,contracts): add Go/Rust/TS SDKs, v1 schemas/fixtures, and repository standards)
- Multi-language engineering standards baseline: `standards/versions.toml`, canonical
  config templates under `standards/templates/` (`.editorconfig`, `ruff.toml`,
  `rustfmt.toml`, `cargo-lints.toml`, `golangci.yml`, `tsconfig.base.json`,
  `.clang-format`, `.clang-tidy`, `checkstyle.xml`, `.ocamlformat`, `.shellcheckrc`,
  `CLAUDE.md`), plus root `STANDARDS.md`, `FORMATTING.md`, `ROADMAP.md`, `CLAUDE.md`,
  and unified `Makefile`.
- Three-layer version management (`VERSION`, `VERSIONING.md`, `tools/release.py`,
  `go/version.go`, `norma_core::VERSION`, `typescript/src/version.ts`, `[norma]` in
  `standards/versions.toml`, and downstream `.norma.toml` tracking stamps) with dual Git
  tag convention (`vX.Y.Z` + `go/vX.Y.Z`).
- Agent-ready drop-in entry points: root `llms.txt`, reusable `skills/norma/SKILL.md`,
  two-mode routing `AGENTS.md`, and unified zero-dependency CLI `tools/norma_cli.py`
  (`manifest`, `doctor`, `audit`, `sync`, `hygiene`, `version`, `snippet` — all `--json`).
- Zero-dependency cross-repo governance CLIs under `tools/`: `check_toolchains.py`,
  `check_standards.py` (self-audit + 9-language `--target` repo audit + docstring/erasable-TS/
  unsafe-safety/fixture invariant checks), `sync_standards.py` (dry-run-first template sync
  and governance bootstrap), `check_formatting.py`, and `check_repo_hygiene.py`, guarded by
  `tests/test_standards.py`.
- Cross-language contract schema `envelope-v1.schema.json` and shared golden fixtures
  (`contracts/fixtures/*-v1.json` + `primitives-v1.json`) verified identically across
  Python, Go, Rust, and TypeScript test suites.
- Zero-dependency primary-language foundation packages with full cross-language parity
  (`contracts`, `blobs` CAS + `Envelope`, `security`, `web`, `retrieval`, `jobs`, `eval`):
  - Go 1.26.2 module (`go/`, `module github.com/LiShuMing/norma/go`, `golangci-lint` v2, `-race`).
  - Rust Edition 2021 / MSRV 1.94 workspace (`rust/crates/norma-core`, zero external crates,
    `missing_docs` + `rustdoc -D warnings`).
  - TypeScript Node `>=22.18` native package (`typescript/`, strict `tsconfig.json`, zero `node_modules`).

### Changed
- Aligned root `pyproject.toml` Ruff rules (`PLW1510`, `PLW1641`, `S110`, `S112`, LF,
  `docstring-code-format`) and GitHub Actions CI matrix (Python `3.11`/`3.12`/`3.13` +
  Go + Rust + TypeScript + standards/hygiene checks).


## [0.2.0] - 2026-12-19

### Added
- PostgreSQL `PostgresFullTextBackend` (`tsvector`/`websearch_to_tsquery`), `PgVectorBackend`
  (`pgvector` `<=>`/`<#>`/`<->` + Generation swaps), `PostgresSyncStateStore`,
  `PostgresReplicaSink`, and live-ready `tests/tck/test_postgres_tck.py`.
- Optional `sqlite-vec` L1 `vec0` extension loader & virtual-table KNN search path with
  graceful fallback to `numpy-f32` / `python-f32`.

## [0.1.0] - 2026-12-19

### Added
- PEP 561 `py.typed` marker, `FileLock.write_pid()`/`is_locked`/`fileno()`,
  `CircuitBreaker.consecutive_failures`/`snapshot()`, and GitHub Actions Python 3.11/3.12
  + PostgreSQL `pgvector` TCK CI matrix.
- Phase 0: Repository scaffold, `RULES.md`, `AGENTS.md`, `pyproject.toml`, CI workflow,
  cross-language JSON Schemas (`contracts/`), zero-dependency microkernel (`norma.core`),
  reusable TCK contract suites & independent in-memory fakes (`norma.testing`), and
  public API surface snapshot gate (`tests/test_api_surface.py`).
- Phase 1: Production `SQLiteBackend` (WAL, serialized writer, reader pool, `BulkReadLane`,
  `atomic_rebuild`), `MigrationRunner` & `ensure_additive_columns`, `SQLiteSyncStateStore`,
  Guarded `SQLiteFullTextBackend` (+CJK normalization), Generation-aware `SQLiteVectorBackend`
  (L0 float32 BLOB, optional `sqlite-vec` detection, immutable snapshot publisher),
  `HybridRetriever` (RRF), SQLite TCK suite, and deterministic work-invariant tests.
- Phase 2: Agent interaction layer — `norma.llm` (`ChatClient`, `EmbeddingClient`,
  `OpenAICompatibleProvider`, `SQLiteLLMCache`, `SQLiteUsageLedger`), `norma.memory`
  (`SQLiteRecallStore` with provenance enforcement, `SQLiteCheckpointStore`), and
  `norma.runtime` (`trace_span`, `BoundedPoller`, `MCPGuardrail`).
- Phase 3: Optional `PostgresBackend` (`PostgresConfig`, `build_pg_schema_ddl`, lazy
  `psycopg_pool` loading, RLS tenant scoping) and watermark-based `WatermarkReplicaPusher`
  with `SQLiteReplicaSink` for zero-noop-write local-to-remote replication.
- Ecosystem & Performance Upgrade: Adopted `httpx`, `pydantic` v2, and `opentelemetry-api`
  as core dependencies; added `AsyncChatClient`, `AsyncEmbeddingClient`, `AnthropicProvider`,
  `complete_structured` with auto-repair retries, `CostEstimator`, CJK bigram FTS5 mode,
  optional `numpy` SIMD batch vector scoring, and `jsonschema` Draft 2020-12 contract tests.
- P0 Shared Foundations: Added `norma.context` (`MarkdownSectionChunker`, `make_excerpt`,
  `ContextPacker`), N-channel weighted `fuse_channels` & `GuardedReranker` SPI in
  `norma.retrieval`, `norma.blobs` (`ContentAddressedBlobStore`, atomic writers, `Envelope`),
  and `norma.jobs` (`SQLiteJobQueue` with leases/heartbeats/backoff/DLQ, inode-preserving
  POSIX `FileLock`, and `CircuitBreaker`).
- P1 Shared Foundations: Added `norma.security` (`Redactor`, `RedactingLogFilter`,
  `validate_public_http_url`), `norma.eval` (IR metrics `recall@k`/`precision@k`/`hit@k`/
  `mrr`/`ndcg@k`, `EvalRunner`, A/B `compare_reports`), and `norma.web` (`canonicalize_url`,
  SSRF-guarded conditional `CachedHttpFetcher`).
