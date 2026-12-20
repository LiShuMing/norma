# Norma Rust (`rust/`)

Zero-dependency Rust Cargo workspace (Edition 2021, MSRV 1.94) providing `norma-core`
with cross-language contracts, security guardrails, URL canonicalization, retrieval
primitives, and resilience helpers.

## Modules (`norma-core`)

- `contracts`: Strict models & JSON round-trip validators for `contracts/*-v1.schema.json`.
- `blobs`: Zero-dep SHA-256, `ContentAddressedBlobStore`, and integrity-verified `Envelope`.
- `security`: Secret `Redactor` and `validate_public_http_url` SSRF guard.
- `web`: Deterministic `canonicalize_url` with tracking-parameter stripping.
- `retrieval`: Weighted RRF `fuse_channels` and `normalize_unit_vector`.
- `jobs`: Thread-safe three-state `CircuitBreaker` and `atomic_write_bytes` / `atomic_write_text`.
- `eval`: Offline IR metrics (`recall_at_k`, `precision_at_k`, `hit_rate_at_k`, `reciprocal_rank`, `ndcg_at_k`) and `percentile`.

## Verification

```bash
make -C rust check
```
