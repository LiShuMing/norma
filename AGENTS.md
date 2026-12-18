# AGENTS.md — Norma Engineering Guide

Canonical instruction entry point for AI coding agents working in `norma`.

## Mandatory Rules

Before starting any task, read [RULES.md](RULES.md). Its Gmail-only commit identity
(`shuming.li <ming.moriarty@gmail.com>`) and credential/content safety rules apply to every
commit, amend, and push. Re-read [RULES.md](RULES.md) before any Git write operation.

## Architectural Invariants

1. **Zero business coupling**: `norma` is a standalone, domain-agnostic storage and agent
   infrastructure library. Never import, mention, or hardcode downstream application repos,
   product names, or business schemas inside `src/`, `contracts/`, or `tests/`.
2. **Pragmatic, high-leverage dependencies**: Build on proven, lightweight Python ecosystem
   libraries (`pydantic` v2, `httpx`, `opentelemetry-api`) rather than reimplementing HTTP
   pooling, structured validation, or tracing from scratch. Heavy or deployment-specific
   drivers (`numpy`, `sqlite-vec`, `psycopg`, `pgvector`, `mcp`) live behind optional
   `pyproject.toml` extras and lazy imports so single-node consumers stay lean.
3. **Explicit capabilities & fail-closed behavior**: Backends declare `StorageCapabilities`.
   Unsupported operations or mismatched vector model/dimension fingerprints must raise typed
   errors (`NormaError` subclasses) instead of silently degrading or returning corrupt data.
4. **Expand-Contract evolution**:
   - System metadata tables use the `__norma_*` prefix.
   - Public exports in `norma.__all__` and `contracts/*.schema.json` are guarded by
     `tests/test_api_surface.py`. Breaking removals require a deprecation cycle.
5. **Non-tautological verification**:
   - All storage/retrieval backends must pass the shared contract suites in `norma.testing.tck`.
   - Test fakes in `norma.testing.fakes` must remain independent implementations (never wrapping
     the production SQLite backend).
   - Include deterministic work-invariant tests (e.g., 0 writes on no-op sync, 0 FTS rebuilds
     on metadata-only updates).

## Local Checks (Run Before Every Commit)

```bash
# Use Python 3.12+ (with modern SQLite >= 3.35 and FTS5 enabled)
python3.12 -m unittest discover -s tests -v
ruff check src tests
ruff format --check src tests
```
