# Norma TypeScript (`typescript/`)

Zero-dependency strict TypeScript foundation package running natively on
**Node 22.18+** (built-in type stripping + `node:test` + `tsc --noEmit`) with zero
`node_modules` installation.

## Modules (`src/`)

- `contracts.ts`: Typed interfaces & strict validators for `contracts/*-v1.schema.json`.
- `blobs.ts`: SHA-256 helpers, `ContentAddressedBlobStore`, and integrity-verified `Envelope`.
- `security.ts`: Secret `Redactor` and `validatePublicHttpUrl` SSRF guard.
- `web.ts`: Deterministic `canonicalizeUrl` with tracking-parameter stripping.
- `retrieval.ts`: Weighted RRF `fuseChannels` and `normalizeUnitVector`.
- `jobs.ts`: Deterministic three-state `CircuitBreaker` and `atomicWriteFile`.
- `eval.ts`: Offline IR metrics (`recallAtK`, `precisionAtK`, `hitRateAtK`, `reciprocalRank`, `ndcgAtK`) and `percentile`.

## Verification

```bash
make -C typescript check
```
