# Cross-Language Contracts

Versioned JSON Schemas shared across Python, TypeScript, and Go consumers.

- Schemas are additive-only within a major version (`-v1.schema.json`).
- Breaking changes require a new versioned file (`-v2.schema.json`).
- Every record reserves orthogonal multi-tenant / multi-machine identity slots
  (`tenant_id`, `namespace`, `source_machine_id`, `origin`) with single-node defaults.
