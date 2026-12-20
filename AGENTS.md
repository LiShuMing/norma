# AGENTS.md — Norma Coding-Agent Guide

Canonical entry point for AI coding agents using or maintaining `norma`
(`https://github.com/LiShuMing/norma`).

## Mandatory First Read

Always read [RULES.md](RULES.md) first and re-read before any commit, amend, tag, or push.
Gmail-only commit identity (`shuming.li <ming.moriarty@gmail.com>`) and credential/public-content
safety apply across the entire repository.

## Choose Your Mode

### Mode A — Using `norma` in Another Project (Drop-In Ready)

Run one zero-dependency command to discover current version, packages, contracts, and CLI commands:

```bash
python3 tools/norma_cli.py manifest --json
```

Then follow [skills/norma/SKILL.md](skills/norma/SKILL.md) (or compact [llms.txt](llms.txt)):

```bash
python3 tools/norma_cli.py doctor --tier primary --strict --json
python3 tools/norma_cli.py audit --target /path/to/repo --json
python3 tools/norma_cli.py sync --target /path/to/repo --langs python,go --init-governance --write-stamp
python3 tools/norma_cli.py snippet --lang go --source git
python3 tools/norma_cli.py hygiene --repo /path/to/repo --json
```

### Mode B — Developing or Releasing `norma` Itself

| Task | Read / Run |
| --- | --- |
| Change language/tool pins or templates | [STANDARDS.md](STANDARDS.md), [standards/versions.toml](standards/versions.toml), `tools/check_standards.py` |
| Evolve cross-language contracts or parity fixtures | [contracts/README.md](contracts/README.md), `contracts/fixtures/`, `tests/test_api_surface.py` |
| Edit Python / Go / Rust / TypeScript libraries | `src/norma/`, `go/README.md`, `rust/README.md`, `typescript/README.md` |
| Check or bump lockstep SemVer (`vX.Y.Z` + `go/vX.Y.Z`) | [VERSIONING.md](VERSIONING.md), `python3 tools/norma_cli.py version --check` |
| Verify all standards, lints, types, and offline tests | `make check` |

## Architectural Invariants

1. **Zero business coupling**: Never import, mention, or hardcode downstream application repos,
   product names, or business schemas inside `src/`, `go/`, `rust/`, `typescript/`, `contracts/`,
   `standards/`, `tools/`, `skills/`, or `tests/`.
2. **Backward-compatible root Python packaging**: Keep `pyproject.toml` and `src/norma/` at repo
   root (`uv pip install -e .` / `git+https://...`). Python core builds on `pydantic` v2, `httpx`,
   and `opentelemetry-api` with optional extras; Go (`go/`), Rust (`rust/`), TypeScript
   (`typescript/`), and `tools/` stay 100% zero-dependency stdlib-only.
3. **Three-layer version discipline**:
   - Lockstep SemVer rooted in [VERSION](VERSION) across all 4 language packages & `standards/versions.toml` (enforced by `tools/release.py --check`); releases carry dual tags `vX.Y.Z` + `go/vX.Y.Z`.
   - Contracts (`contracts/*-v1.schema.json`) are additive-only within `v1` and verified across all 4 languages against `contracts/fixtures/`.
   - Toolchain pins live independently in `standards/versions.toml`.
4. **Explicit capabilities & fail-closed behavior**: Unknown contract fields, corrupted blobs/envelopes,
   mismatched vector model/dimension fingerprints, or unsupported capabilities fail with typed errors.
5. **Non-tautological offline verification**:
   - Storage/retrieval backends pass `norma.testing.tck`; `norma.testing.fakes` stay independent.
   - Default tests across all 4 languages run 100% offline, deterministically, and include
     work-invariant checks and golden fixture parity (`contracts/fixtures/primitives-v1.json`).
   - Root `.editorconfig`, `rustfmt.toml`, `.shellcheckrc`, and `CLAUDE.md` stay byte-identical
     to `standards/templates/` (enforced by `tools/check_standards.py`).

## Verification Gate (Run Before Every Commit)

```bash
make check
# Equivalent per-component commands:
python3 tools/norma_cli.py audit
python3 tools/norma_cli.py version --check
ruff check src tests tools && ruff format --check src tests tools && mypy src tools && pytest -v
make -C go check           # gofmt + go vet + golangci-lint v2 + go test -race
make -C rust check         # cargo fmt --check + clippy -D warnings + rustdoc -D warnings + cargo test
make -C typescript check   # tsc --noEmit + node --test (Node >= 22.18, zero node_modules)
```
