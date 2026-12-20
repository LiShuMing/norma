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
- **Offline deterministic tests**: default suites must run 100% offline with loopback
  bindings, injectable clocks, and independent fakes; report `passed`, `failed`,
  `skipped`, and `never-run` separately.
- **Never commit runtime state or secrets**: keep `.env*` (except `.env.example`),
  `.local/`, `.venv/`, `node_modules/`, `target/`, `build/`, and IDE state untracked.

## Local Checks

```bash
make check
```
