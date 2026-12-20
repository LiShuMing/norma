# Norma Go (`go/`)

Zero-dependency Go 1.26.2 foundation module (`module github.com/LiShuMing/norma/go`)
providing cross-language contract types, security guardrails, URL canonicalization,
retrieval primitives, and resilience helpers.

## Packages

- `contracts`: Strict JSON models and validators for `contracts/*-v1.schema.json`.
- `blobs`: SHA-256 helpers, `ContentAddressedBlobStore`, and integrity-verified `Envelope`.
- `security`: Secret `Redactor` and `ValidatePublicHTTPURL` SSRF guard.
- `web`: Deterministic `CanonicalizeURL` with tracking-parameter stripping.
- `retrieval`: Weighted RRF `FuseChannels` and `NormalizeUnitVector`.
- `jobs`: Thread-safe three-state `CircuitBreaker` and `AtomicWriteFile`.
- `eval`: Offline IR metrics (`RecallAtK`, `PrecisionAtK`, `HitRateAtK`, `ReciprocalRank`, `NDCGAtK`) and `Percentile`.

## Verification

```bash
make -C go check
```
