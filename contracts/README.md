# Cross-Language Contracts

Versioned JSON Schemas (Draft 2020-12) and canonical golden fixtures shared across
Python, Go, Rust, and TypeScript consumers.

## Schema Evolution Rules

- Schemas are additive-only within a major version (`-v1.schema.json`).
- Breaking changes require a new versioned file (`-v2.schema.json`).
- Every record reserves orthogonal multi-tenant / multi-machine identity slots
  (`tenant_id`, `namespace`, `source_machine_id`, `origin`) with single-node defaults.

## Contract Catalog

| Contract | Schema | Golden Fixtures |
| --- | --- | --- |
| `VectorGenerationV1` | [vector-generation-v1.schema.json](vector-generation-v1.schema.json) | [fixtures/vector-generation-v1.json](fixtures/vector-generation-v1.json) |
| `RecallRecordV1` | [recall-record-v1.schema.json](recall-record-v1.schema.json) | [fixtures/recall-record-v1.json](fixtures/recall-record-v1.json) |
| `LLMUsageV1` | [llm-usage-v1.schema.json](llm-usage-v1.schema.json) | [fixtures/llm-usage-v1.json](fixtures/llm-usage-v1.json) |
| `SyncWatermarkV1` | [sync-watermark-v1.schema.json](sync-watermark-v1.schema.json) | [fixtures/sync-watermark-v1.json](fixtures/sync-watermark-v1.json) |
| `EnvelopeV1` | [envelope-v1.schema.json](envelope-v1.schema.json) | [fixtures/envelope-v1.json](fixtures/envelope-v1.json) |
| Cross-Language Primitives | Behavioral parity matrix | [fixtures/primitives-v1.json](fixtures/primitives-v1.json) |

## Cross-Language Parity Verification

Every language SDK (`src/norma`, `go/`, `rust/`, `typescript/`) loads `contracts/fixtures/*.json`
in its own test suite to prove that valid records round-trip faithfully, invalid payloads
fail closed, and core primitives produce bit-identical outputs across all four implementations.
