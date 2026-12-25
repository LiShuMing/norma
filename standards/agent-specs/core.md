# Norma Agent Spec: Core Engineering Contract (`core`)

Canonical baseline rules inherited by every Norma-governed repository.

## Identity & Safety

- Read the repository `RULES.md` before starting and before any commit, amend, tag, or push.
- Never commit secrets, `.env*` (except `.env.example`), private keys, runtime databases,
  or non-public enterprise material.
- Never run `git commit`, `git tag`, or `git push` without explicit human authorization.

## Engineering Discipline

- **Explicit over implicit**: validate inputs and resolve defaults at entry boundaries;
  fail closed with typed errors rather than silently degrading.
- **Reuse before hand-rolling**: prefer shared foundation primitives (`norma` packages or
  existing module helpers) unless re-implementing the mechanism is the module's explicit goal.
- **Minimal, high-cohesion diffs**: keep changes scoped to the request; avoid unrelated
  refactors or bulk reformatting. Keep comments concise (explain *why*, not *how*).
- **Zero blanket suppressions**: never add file-wide type/lint disables (`@ts-nocheck`,
  `@ts-ignore`, `biome-ignore-all`, blanket `noqa`).

## Verification Loop & Failure Circuit Breaker

- **Targeted iteration, full handoff gate**: while editing, run only checks covering touched
  files (e.g. `check-changed` or targeted test files) with bounded worker concurrency; run the
  full repository gate once right before handoff or push.
- **Two-failure circuit breaker**: if the same command or check fails twice for the same root
  cause, stop retrying, read full logs, and diagnose or report.
- **Honest status reporting**: report `passed`, `failed`, `skipped`, and `never-run` separately.
