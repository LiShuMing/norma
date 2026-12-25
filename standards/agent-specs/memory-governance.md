# Norma Agent Spec: Tiered Memory Governance Contract (`memory-governance`)

Invariants for durable agent memory systems that prevent silent data loss and prompt-injection drift.

## Tiered Storage & Provenance

- Separate memory by temperature and authority:
  - **Hot index**: bounded high-signal facts/rules injected into context.
  - **Warm topics**: sharded topic/domain records retrieved on demand (FTS5/hybrid).
  - **Cold archive**: retired or superseded records (soft-delete via `tombstone`, never hard-delete).
  - **Deterministic journal**: code-generated ledger of completed work/decisions (never LLM-authored).
- Stamp provenance (`evidence_refs`, `source`, `actor_kind`) in the runtime harness, not via
  unverified model claims; distinguish `owner_locked` / `pinned` rules from `agent` inferences.

## Safe Mutation & Consolidation

- Replace full-file overwrites with versioned, line/record-level patches and optimistic revisions.
- Keep tamper-proof mutation history outside the agent's writable workspace to support `Undo`.
- Run consolidation/tidy-up as **tool-less constrained operations** (`merge`, `retire`, `demote`)
  against content-hashed snapshots (`L<n>#<hash4>`), enforcing in code:
  1. Zero fabrication or rewording of existing facts;
  2. Hard exemption of `owner_locked` / `pinned` rules;
  3. Bounded per-run loss budget (e.g. `<= 25%` merged/retired);
  4. Secret redaction before persistence and **archive-first write ordering**;
  5. Stale-rewrite re-add guard so concurrent/compacted sessions cannot resurrect retired items.
