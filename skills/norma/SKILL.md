---
name: norma
description: >-
  Use Norma as the canonical multi-language engineering standard and zero-coupling
  foundation library across Python, Go, Rust, and TypeScript (plus C/C++, Java,
  OCaml, Lean 4, Shell standards). Trigger when bootstrapping a new repository,
  auditing or syncing formatting/lint/version baselines, choosing reusable core
  primitives instead of hand-rolling them, or updating/releasing Norma itself.
---

# Norma Agent Skill

Drop-in operational playbook for AI coding agents consuming or maintaining `norma`.
All CLI commands below use Python 3.11+ standard library only (zero installation needed)
and support `--json` with deterministic exit codes (`0` = pass, `1` = finding/violation, `2` = usage/error).

Let `<NORMA>` denote the local path to this `norma` checkout.

## Step 0: One-Command Discovery

Before scanning files manually, fetch the live machine-readable catalog:

```bash
python3 <NORMA>/tools/norma_cli.py manifest --json
```

Read `<NORMA>/RULES.md` before any Git write operation (strict Gmail commit identity and
public-content/credential safety rules).

---

## Workflow A: Bootstrap a New Repository

1. **Verify host toolchains** for the chosen languages:
   ```bash
   python3 <NORMA>/tools/norma_cli.py doctor --lang python,go --strict --json
   ```
2. **Preview templates and governance docs** (dry-run default, modifies nothing):
   ```bash
   python3 <NORMA>/tools/norma_cli.py sync \
     --target <TARGET_REPO> --langs python,go --init-governance --write-stamp --json
   ```
3. **Apply templates & managed Agent spec** once the plan matches intent (updates only the Norma managed block inside `AGENTS.md`, never overwrites repo-specific rules or existing `RULES.md`):
   ```bash
   python3 <NORMA>/tools/norma_cli.py sync \
     --target <TARGET_REPO> --langs python,go \
     --profiles core,testing,supply-chain-ci --docs-lang en \
     --init-governance --init-supply-chain --sync-agent-spec --write-stamp --apply
   ```
4. **Optionally wire Norma CI reusable workflow** into `<TARGET_REPO>/.github/workflows/ci.yml`:
   ```yaml
   norma-standards:
     uses: LiShuMing/norma/.github/workflows/norma-audit.yml@v<NORMA_VERSION>
   ```
4. **Add Norma library dependency** using the version-pinned snippet:
   ```bash
   python3 <NORMA>/tools/norma_cli.py snippet --lang python --source git
   ```
5. **Confirm compliance** after adding project manifests (`pyproject.toml`, `go.mod`, `Cargo.toml`, `package.json`):
   ```bash
   python3 <NORMA>/tools/norma_cli.py audit --target <TARGET_REPO> --json
   ```

---

## Workflow B: Audit & Align an Existing Repository

1. **Run non-destructive audit** (auto-detects languages and reads `.norma.toml` if present):
   ```bash
   python3 <NORMA>/tools/norma_cli.py audit --target <TARGET_REPO> --json
   ```
2. **Inspect findings** (`error` = must fix, `warn` = version/config drift).
3. **Sync drifted templates** via `sync --dry-run` first, then `--apply` only for approved files.
4. **Verify Git diff hygiene & credential safety** before committing:
   ```bash
   python3 <NORMA>/tools/norma_cli.py hygiene --repo <TARGET_REPO> --json
   ```

---

## Workflow C: Reuse vs Hand-Roll Decision Table

Before implementing infrastructure from scratch, check whether Norma already provides it:

| Need | Python (`src/norma`) | Go (`go/`) | Rust (`norma-core`) | TypeScript (`@norma/core`) |
| --- | --- | --- | --- | --- |
| Contract models (`VectorGeneration`, `RecallRecord`, `UsageRecord`, `SyncWatermark`) | `norma.core.types` | `contracts` | `contracts` | `contracts.ts` |
| SHA-256, CAS blob store, integrity `Envelope` | `norma.blobs` | `blobs` | `blobs` | `blobs.ts` |
| Secret redaction & SSRF URL guard | `norma.security` | `security` | `security` | `security.ts` |
| Deterministic URL canonicalization | `norma.web` | `web` | `web` | `web.ts` |
| L2 unit vector norm & weighted RRF fusion | `norma.core` / `norma.retrieval` | `retrieval` | `retrieval` | `retrieval.ts` |
| Three-state `CircuitBreaker` & atomic write | `norma.jobs` / `norma.blobs` | `jobs` | `jobs` | `jobs.ts` |
| Offline IR metrics (`recall@k`, `ndcg@k`, `mrr`, `percentile`) | `norma.eval` | `eval` | `eval` | `eval.ts` |
| SQLite WAL / migrations / Postgres / `pgvector` / Replica sync | `norma.storage` | *(Phase 2)* | *(Phase 2)* | *(Phase 3)* |
| Guarded FTS5 / vector search / `GuardedReranker` | `norma.retrieval` | *(Phase 2)* | *(Phase 2)* | *(Phase 3)* |
| Sync/Async LLM clients, Pydantic structured output, cache, ledger | `norma.llm` | *(Phase 3)* | *(Phase 3)* | *(Phase 3)* |
| Provenance `RecallStore`, `CheckpointStore`, chunking, context packing | `norma.memory` / `norma.context` | *(Phase 3)* | *(Phase 3)* | *(Phase 3)* |

Only hand-roll a primitive when building that mechanism from scratch is explicitly the module's
educational or benchmarking goal (document the exception in that module's `AGENTS.md`).

---

## Workflow D: Developing or Releasing Norma Itself

1. Read `<NORMA>/RULES.md` and `<NORMA>/AGENTS.md`.
2. Preserve **zero business coupling** (never reference downstream repo names or internal schemas).
3. Keep `contracts/` schemas additive within `v1` and update `contracts/fixtures/` whenever
   contracts or shared primitives change.
4. Run the full offline multi-language verification gate:
   ```bash
   make -C <NORMA> check
   python3 <NORMA>/tools/norma_cli.py version --check --json
   ```
5. To prepare a lockstep release (preview first; never commit/tag/push without explicit user approval):
   ```bash
   python3 <NORMA>/tools/norma_cli.py version --bump minor --json
   python3 <NORMA>/tools/norma_cli.py version --bump minor --apply
   ```
   Release commits always carry **two** annotated Git tags: `vX.Y.Z` (root/Python/Rust/standards)
   and `go/vX.Y.Z` (Go subdirectory module).

---

## Non-Negotiable Guardrails

- Never run `git commit`, `git tag`, or `git push` without explicit user authorization.
- Never print or commit secrets, tokens, private keys, or non-public enterprise material.
- Report verification outcomes honestly (`passed`, `failed`, `skipped`, `never-run` separately).
