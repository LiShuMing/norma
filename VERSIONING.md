# Versioning & Release Policy (`VERSIONING.md`)

`norma` uses a **three-layer versioning model** so library releases, cross-language data
contracts, and language toolchain pins evolve predictably without hidden coupling.

---

## Layer 1 — Repository & Multi-Language Package Version (Lockstep SemVer)

Root [VERSION](VERSION) is the single source of truth for the release version (`MAJOR.MINOR.PATCH`),
kept in strict lockstep across all four primary language packages and standards metadata:

| Location | Field | Checked by |
| --- | --- | --- |
| [VERSION](VERSION) | Plain SemVer string | `tools/release.py --check`, `tools/check_standards.py` |
| [pyproject.toml](pyproject.toml) | `[project] version` | `tools/release.py --check` |
| [src/norma/\_\_init\_\_.py](src/norma/__init__.py) | `__version__` | `tools/release.py --check`, `tests/test_api_surface.py` |
| [go/version.go](go/version.go) | `const Version` | `tools/release.py --check`, `go/version_test.go` |
| [rust/Cargo.toml](rust/Cargo.toml) | `[workspace.package] version` | `tools/release.py --check`, `rust/.../tests/parity.rs` |
| [typescript/package.json](typescript/package.json) & [src/version.ts](typescript/src/version.ts) | `version` / `VERSION` | `tools/release.py --check`, `typescript/tests/norma.test.ts` |
| [standards/versions.toml](standards/versions.toml) | `[norma] version` | `tools/release.py --check` |

### Semantic Versioning Guarantees

- **PATCH (`0.2.x` / `1.0.x`)**: Bug fixes, doc updates, non-breaking test/tool improvements.
- **MINOR (`0.x.0` / `1.x.0`)**: Additive APIs, new language modules, new additive optional fields
  in `-v1` contracts, new standard templates, or non-breaking toolchain pin refreshes.
- **MAJOR (`x.0.0`)**: Breaking public API removals (after a deprecation cycle) or incompatible
  behavior changes.

### Dual Git Tag Convention (Polyglot Consumers)

Because Go modules residing in a subdirectory (`go/go.mod`) require a `<subdir>/vX.Y.Z` Git tag,
every release tags **the same release commit** with two annotated tags:

1. `vX.Y.Z` — Root tag consumed by Python (`git+https://github.com/LiShuMing/norma.git@vX.Y.Z`),
   Rust (`git = "https://github.com/LiShuMing/norma", tag = "vX.Y.Z"`), TypeScript, and standards pins.
2. `go/vX.Y.Z` — Submodule tag consumed by Go (`require github.com/LiShuMing/norma/go vX.Y.Z`).

---

## Layer 2 — Cross-Language Contract Schemas (Expand-Contract)

- JSON Schemas live under [contracts/](contracts/) named `<contract>-v<N>.schema.json` with
  `"schema_version": { "const": N }`.
- Within `v1`, changes are **strictly additive** (optional fields with explicit defaults).
- Breaking changes MUST introduce `<contract>-v2.schema.json` + matching golden fixtures under
  `contracts/fixtures/` while keeping `v1` active for a deprecation cycle.
- Protected mechanically by `tests/test_api_surface.py` and four-language fixture parity tests.

---

## Layer 3 — Language Toolchain Pins & Downstream `.norma.toml` Tracking

- Compiler, runtime, and linter pins live in [standards/versions.toml](standards/versions.toml)
  (`schema_version = 1`), decoupled from library SemVer.
- Downstream repositories syncing templates with `tools/norma_cli.py sync --write-stamp --apply`
  record a declarative `.norma.toml`:

  ```toml
  schema_version = 1
  norma_version = "0.2.0"
  langs = ["python", "go"]
  ```

- Running `tools/norma_cli.py audit --target <repo>` automatically reads `.norma.toml`, checks
  all listed languages, and emits a warning whenever the repo's `norma_version` trails the
  current Norma release.

---

## Release Workflow (Dry-Run First, Human-Authorized Git Writes)

```bash
# 1. Verify current lockstep parity and full multi-language check suite
make check
python3 tools/norma_cli.py version --check

# 2. Preview lockstep version bump (read-only dry-run)
python3 tools/norma_cli.py version --bump minor

# 3. Apply lockstep update across all 7 versioned files, update CHANGELOG.md, re-run make check
python3 tools/norma_cli.py version --bump minor --apply
make check

# 4. After explicit human approval, commit per RULES.md (Gmail identity + AI_COMMIT=1)
#    and create both annotated tags on the release commit:
#      git tag -a vX.Y.Z -m "Release vX.Y.Z"
#      git tag -a go/vX.Y.Z -m "Release go/vX.Y.Z"
```
