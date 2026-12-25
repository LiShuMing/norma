# Norma Agent Spec: Deterministic Testing Contract (`testing`)

Standards for keeping test suites fast, offline, non-tautological, and flake-free.

## Core Invariants

- **Offline & deterministic by default**: bind loopback (`127.0.0.1:0`), inject clocks, and
  use independent fakes (never wrap production backends in circular assertions).
- **Hardcoded expectations on real entry points**: a regression test must call the real
  entry point with minimal mocks and fail if the corresponding fix is reverted.
- **Work-invariant coverage**: test zero-work no-op paths (e.g. unchanged sync = 0 writes)
  and cross-language golden fixtures where applicable.

## Forbidden Test Anti-Patterns

- Re-running production logic as the test oracle (`expect(out).toBe(buildX(input))`).
- Asserting only mock call counts, mock-supplied values, or static constant inventories.
- Adding `*ForTests()` backdoors or reaching into private state in production code.
- Committing focused tests (`.only` / `{ only: true }`) that silently skip sibling cases.
- Using unguarded wall-clock timing or `setTimeout` / `sleep` polling for correctness
  (use event waiters, fake clocks, or exact operation counters in dedicated perf tests).
