# AGENTS.md — Repository Engineering Guide

Canonical instruction entry point for AI coding agents working in this repository.

## Mandatory Rules

1. Read [RULES.md](RULES.md) first (and re-read before any commit, amend, rewrite, or push).
   Strict Gmail-only commit identity (`shuming.li <ming.moriarty@gmail.com>`) and
   public-content/credential safety rules apply to every agent and subagent.
2. Follow the multi-language version pins, formatter baselines, and testing discipline
   defined by Norma (`STANDARDS.md` / `standards/versions.toml`).

## Engineering & Testing Discipline

- **Explicit over implicit**: validate inputs and resolve defaults at entry boundaries;
  fail closed with typed errors rather than silently degrading.
- **Reuse before hand-rolling**: depend on Norma foundation libraries for storage,
  retrieval, LLM clients, redaction, SSRF guards, URL canonicalization, atomic writes,
  and circuit breakers unless implementing the mechanism from scratch is the module's goal.
- **Targeted iteration, full handoff gate**: while iterating, run only the checks and tests
  covering files you touched; run the full repo gate once right before handoff/push.
  If a check fails twice for the same root cause, stop retrying and diagnose or report.
- **Anti-pattern-free deterministic tests**: prove behavioral changes against real code
  with hardcoded expectations that fail if the fix is reverted. Never write tautological
  tests (re-running production helpers as the oracle, asserting only mock calls or static
  constants), never commit `.only`, never use unguarded wall-clock/sleep timing assertions,
  and report `passed`, `failed`, `skipped`, and `never-run` separately.
- **Concise "why" comments & no blanket suppressions**: keep comments concise (why, not
  what); never add file-wide lint/type disables (`@ts-nocheck`, `noqa` blanket skips).
- **Never commit runtime state or secrets**: keep `.env*` (except `.env.example`),
  `.local/`, `.venv/`, `node_modules/`, `target/`, `build/`, and IDE state untracked.

## Local Checks

```bash
# While iterating: run targeted file/module checks first.
# Before handoff or push:
make check
```
