# Confirmed bugs — norma

Specular confirmed 41 bugs (26 Critical, 13 High, 2 Medium) in this revision.

| Bug | What happens | Reproduction | Severity | Why it matters |
|---|---|---|---|---|
| [Bug 1](#bug-1-circuitbreaker-unfenced-stale-epoch-completion-corrupts-newer-state) | Late concurrent circuit-breaker completions corrupt state across Python, Go, Rust, and TypeScript | Public API (`repro/test_bugMC-1_breaker_stale_epoch.py`) | High | Concurrent `CircuitBreaker` calls across Python, Go, Rust, and TypeScript finishing after `reset()` or state transitions spuriously reject fresh requests, bypass open cooldowns, or abort recovery. Harm is substantial for shared callers but bounded until the next threshold, cooldown, or reset. |
| [Bug 2](#bug-2-go-and-rust-circuitbreaker-panic-leaks-half-open-probe-slot) | Panicking half-open probes permanently wedge Go and Rust circuit breakers | Public API (`repro/test_bugMC-2_breaker_panic_leak.sh`) | Critical | A recovered panic inside a half-open probe callback in Go or Rust `CircuitBreaker` permanently leaks a probe slot, wedging single-probe breakers in `half_open` forever. All subsequent healthy traffic fails indefinitely until manual reset or process restart. |
| [Bug 3](#bug-3-cachedhttpfetcher-records-breaker-success-on-http-5xx-responses) | Python HTTP fetcher with a circuit breaker counts server errors as successes | Public API (`repro/test_bugMC-3_http5xx_breaker.py`) | High | `CachedHttpFetcher.fetch()` invokes the attached `CircuitBreaker` only around transport errors, recording HTTP 5xx responses as successes. Upstream 5xx outages never trip the breaker and prematurely close half-open probes, causing substantial but bounded loss of fail-fast protection while callers still receive errors. |
| [Bug 4](#bug-4-sqlitejobqueue-accepts-heartbeat-ack-and-nack-after-lease-expiry) | SQLite job queue accepts heartbeats, acknowledgments, and retries after lease expiry | Public API (`repro/test_bugMC-4_expired_lease_ops.py`) | Critical | `SQLiteJobQueue.heartbeat()`, `ack()`, and `nack()` accept operations past `lease_until` without fencing tokens, letting stalled workers resurrect expired leases, mark reclaimed active jobs done or dead, or trigger concurrent execution. This permanently corrupts durable queue state and breaks lease exclusivity. |
| [Bug 5](#bug-5-sqlitejobqueue-deduplication-returns-expired-dead-eligible-job) | SQLite job queue drops deduplicated submissions behind expired exhausted leases | Public API (`repro/test_bugMC-5_queue_dedup_expired_dead.py`) | Critical | `SQLiteJobQueue.enqueue()` with a `dedup_key` matches expired retry-exhausted leased rows and returns them without inserting new work, which the next `lease()` immediately dead-letters. Acknowledged job submissions are permanently and silently lost unless externally re-enqueued. |
| [Bug 6](#bug-6-watermarkreplicapusher-commits-partial-sink-batches-before-syncconflicterror) | Watermark replica pusher commits partial batches before rejecting regressed streams | Public API (`repro/test_bugMC-6_partial_sink_commit.py`) | Critical | `WatermarkReplicaPusher.push_stream()` durably commits earlier sink batches before raising `SyncConflictError` on a later regressed cursor. Previously synced rows can be permanently overwritten ahead of an unchanged watermark with unrecoverable `rows_synced` drift and no sink rollback path. |
| [Bug 7](#bug-7-watermarkreplicapusher-emptyequalnumeric-cursor-filtering-causes-infinite-re-push-and-silent-row-loss) | Watermark replica pusher infinitely re-pushes empty cursors and mishandles null fields | Public API (`repro/test_bugMC-7_empty_cursor_repush.py`) | Critical | `WatermarkReplicaPusher.push_stream()` coerces `None` cursors and keys to `"None"`, silently dropping all subsequent valid rows and overwriting distinct rows, while empty-string cursors cause infinite redundant writes and permanently inflated `rows_synced`. Silent permanent replication data loss warrants Critical. |
| [Bug 8](#bug-8-syncstatestore-read-outside-transaction-allows-concurrent-watermark-regression-and-breaks-zero-write-idempotency) | Concurrent watermark updates duplicate durable writes and regress stored cursors | Public API (`repro/test_bugMC-8_sync_watermark_toctou.py`) | High | Concurrent `SQLiteSyncStateStore` and `PostgresSyncStateStore` `set_watermark()` or `push_stream()` calls check outside transactions and execute unconditional upserts, causing duplicate durable writes and regressing watermarks backwards. Harm is substantial via spurious re-pushes and count drift but does not lose committed sink rows. |
| [Bug 9](#bug-9-contentaddressedblobstore-fast-path-and-publication-violate-integrity-and-crash-durability) | Blob store writes report success despite corrupted files or obstructions across all implementations | State injection (`repro/test_bugMC-9_blob_integrity.py`) | Critical | `ContentAddressedBlobStore.put()` across Python, Go, Rust, and TypeScript silently succeeds when a corrupted file, directory, or dangling symlink occupies the digest path. Corrupted or missing blobs remain permanently unhealed with no public repair API, violating core storage integrity. |
| [Bug 10](#bug-10-rust-and-typescript-deterministic-temp-filenames-collide-with-eexist) | Rust and TypeScript temporary filenames collide under shared process IDs or restarts | Public API (`repro/test_bugMC-10_temp_collision.sh`) | High | Deterministic staging filenames in Rust and TypeScript `ContentAddressedBlobStore.put()` and `atomicWriteFile()` collide with `EEXIST` under shared PIDs or post-crash PID-1 reuse, failing distinct writes and blocking first shard writes on restart until orphan cleanup. Failures surface explicitly and stay bounded to affected writers. |
| [Bug 11](#bug-11-filelock-re-entrant-acquire-unlocks-prematurely-on-inner-release) | Nested re-entrant file-lock exit releases the lock while outer work continues | Public API (`repro/test_bugMC-11_filelock_reentrant_unlock.py`) | Critical | Nested `with lock:` or `acquire()`/`release()` on `FileLock` drops the OS advisory lock when the inner scope exits while the outer critical section still runs. Competing processes enter concurrently, causing silent, permanent lost-update corruption on lock-protected files. |
| [Bug 12](#bug-12-sqlitebackend-transaction-commit-failure-permanently-wedges-writer-connection) | Failed SQLite commit permanently wedges the writer connection; scripts break transaction atomicity | Public API (`repro/test_bugMC-12_sqlite_commit_wedge.py`) | Critical | A failed `COMMIT` in `SQLiteBackend.transaction()` leaves the writer inside an open transaction while resetting depth to zero, permanently breaking every subsequent transaction across all subsystems until reopened; `executescript()` inside a transaction also implicitly commits writes, breaking rollback atomicity. |
| [Bug 13](#bug-13-sqlitebackend-atomic_rebuild-replace-failure-re-opens-empty-database) | Failed SQLite backup-preserving rebuild silently replaces the live database with an empty one | State injection (`repro/test_bugMC-13_atomic_rebuild_empty_db.py`) | Critical | When `os.replace(staging, target)` fails during `SQLiteBackend.atomic_rebuild(keep_backup=True)`, the original database stays stranded in `.bak` while `finally` silently creates and serves a fresh empty database. All live tables and committed records vanish permanently across restarts. |
| [Bug 14](#bug-14-concurrent-migrationrunnerapply-fails-due-to-outside-transaction-pending-check) | Concurrent SQLite schema migrations and column additions crash losing startup callers | Public API (`repro/test_bugMC-14_concurrent_migrations.py`) | High | Concurrent threads or processes invoking `MigrationRunner.apply()` or `ensure_additive_columns()` check schema state outside transactions, crashing losing callers with duplicate DDL or primary-key errors. Startup fails for losing workers, but the winning migration commits cleanly and retries succeed. |
| [Bug 15](#bug-15-guarded-fulltextbackendupsert_document-clobbers-newer-contents-metadata) | Concurrent full-text document updates overwrite newer content's metadata with stale values | Public API (`repro/test_bugMC-15_fts_metadata_clobber.py`) | Critical | Concurrent `FullTextBackend.upsert_document()` calls on the same document read outside transactions and run unguarded metadata updates, permanently persisting newer content paired with stale metadata and silently losing committed metadata updates across restarts in FTS and hybrid search. |
| [Bug 16](#bug-16-vectorbackend-outside-transaction-checks-allow-deleting-active-generation-and-dual-active-races) | Concurrent SQLite vector activation and deletion erase the active generation permanently | Public API (`repro/test_bugMC-16_vector_generation_toctou.py`) | Critical | Concurrent `SQLiteVectorBackend.activate_generation()` and `delete_generation()` bypass active-generation guards outside transactions, cascade-deleting the newly active generation and all its vectors while retiring the old one. Search permanently returns empty across restarts with unrecoverable vector data loss. |
| [Bug 17](#bug-17-boundedpollerrun-discards-run_once-false-return-and-miscounts-contention-as-success) | Background poller counts contended skipped ticks as successes and resets error streaks | Public API (`repro/test_bugMC-17_poller_contention_miscount.py`) | High | `BoundedPoller.run()` discards `False` returns from contended `run_once()` calls, inflating `PollSummary.succeeded`, exhausting `max_ticks` without executing callbacks, and resetting `consecutive_errors` to bypass error-limit halting. Harm is substantial for monitoring and fault-stopping but bounded to contended polling loops. |
| [Bug 18](#bug-18-go-and-rust-circuitbreaker-permanently-wedges-in-half_open-after-probe-panic-liveness) | Go and Rust circuit breakers stop recovering permanently after a half-open probe panic | Public API (`repro/test_bugMC-18_breaker_half_open_wedge.sh`) | Critical | A panicking half-open probe in Go or Rust `CircuitBreaker` permanently leaks probe capacity and wedges the breaker in `half_open` across arbitrarily many cooldown windows. All subsequent healthy requests fail indefinitely until manual reset or process restart. |
| [Bug 19](#bug-19-sqlitebackend-concurrent-query-thread-deadlocks-permanently-after-atomic_rebuild-liveness) | Concurrent SQLite queries deadlock permanently and poison the reader pool after rebuilds | Public API (`repro/test_bugMC-19_sqlite_reader_pool_deadlock.py`) | Critical | Concurrent `SQLiteBackend.query()` threads finishing after `atomic_rebuild()` deadlock permanently on the replacement reader pool even after `close()`, transfer the deadlock to later readers, poison the pool with closed handles, and risk native crashes. This causes permanent service-wide availability loss. |
| [Bug 20](#bug-20-boundedpollerstop-cannot-interrupt-uninterruptible-sleep-interval-liveness) | Stopping the background poller blocks until the full sleep interval expires | Public API (`repro/test_bugMC-20_poller_uninterruptible_sleep.py`) | Medium | `BoundedPoller.stop()` cannot interrupt inter-tick `time.sleep()`, blocking worker shutdown for the full remaining polling interval and risking join timeouts. Impact is limited to delayed graceful shutdown because the loop exits cleanly once the interval elapses. |
| [Bug 21](#bug-21-watermarkreplicapusher-silently-drops-equal-cursor-rows-across-runs-and-masks-regressions--last_cursor) | Watermark replica pusher drops equal-cursor rows across runs and ignores deep regressions | Public API (`repro/test_bugCR-D-6_watermark_cursor.py`) | Critical | `WatermarkReplicaPusher.push_stream()` permanently drops distinct rows sharing a cursor across runs and silently suppresses `SyncConflictError` when streams regress at or below `last_cursor`, advancing the durable watermark past unvalidated rows. Permanent silent replication data loss warrants Critical. |
| [Bug 22](#bug-22-watermarkreplicapusher-lexicographic-string-comparison-corrupts-unpadded-numeric-cursors) | Watermark replica pusher breaks on unpadded numeric cursors across digit boundaries | Public API (`repro/test_bugCR-D-7_numeric_cursor_lexicographic.py`) | Critical | `WatermarkReplicaPusher.push_stream()` compares cursors lexicographically, either halting monotonic integer streams with false `SyncConflictError` at digit-width boundaries or permanently and silently dropping ranges like `10..89` across incremental pushes. Silent bulk data loss on common numeric cursors warrants Critical. |
| [Bug 23](#bug-23-pgvectorbackend-concurrent-activate_generation-creates-two-active-generations-under-read-committed) | Concurrent PostgreSQL vector activations leave two active generations under default isolation | Reproduced (`repro/test_bugCR-D-18_pg_concurrent_activate.py`) | Critical | Concurrent `PgVectorBackend.activate_generation()` calls under PostgreSQL `READ COMMITTED` permanently commit two active generations in one namespace, causing nondeterministic generation flips, `VectorModelMismatchError` in search, and lingering active rows after retirement across restarts. Conflicting durable state warrants Critical. |
| [Bug 24](#bug-24-python-envelopefrom_dict-and-__post_init__-allow-integrity-bypass-and-fail-open-deserialization) | Python envelope loader bypasses integrity checks on empty hashes and accepts invalid schemas | Public API (`repro/test_bugCR-D-22_envelope_integrity_and_validation.py`) | Critical | Python `Envelope.load()` and `Envelope.from_dict()` accept tampered payloads whenever `payload_sha256` is empty, silently forging a valid digest, while accepting schema-invalid envelopes and leaking raw exceptions. Complete bypass of cryptographic integrity verification warrants Critical. |
| [Bug 25](#bug-25-typescript-blobstore-and-atomicwritefile-ignore-short-writes-leak-fds-and-double-close-fds) | TypeScript blob and atomic writes publish truncated files, leak descriptors, and double-close live handles | Reproduced (`repro/test_bugCR-D-23_ts_write_fd_lifecycle.mjs`) | Critical | TypeScript `ContentAddressedBlobStore.put()` and `atomicWriteFile()` ignore short `writeSync` counts to publish truncated data (permanently corrupting CAS blobs), leak file descriptors to `EMFILE` on errors, and double-close reused descriptors belonging to concurrent worker threads. Permanent data corruption and cross-thread FD hijacking warrant Critical. |
| [Bug 26](#bug-26-cross-language-envelope-and-canonicaljson-serializationvalidation-parity-breakage) | Cross-language envelope canonicalization breaks round-trips, float and integer verification, and Go validation | Public API (`repro/test_bugCR-D-24_envelope_parity.sh`) | High | Cross-language `Envelope` and canonical-JSON bugs break Go struct and TypeScript `Date`/sparse-array self-roundtrips, fail cross-language verification on Python floats and 64-bit integers, persist corrupted mutated or `NaN` Python envelopes, and weaken Go decoding. Harm is substantial across SDKs but bounded and fails closed on load. |
| [Bug 27](#bug-27-non-monotonic-breaker-clocks-in-rustts-and-naninfinityoverflow-timing-bugs-in-python-jobs) | Non-finite durations wedge SQLite jobs, high retries overflow, and wall-clock jumps disrupt breakers | Public API (`repro/test_bugCR-D-25_timing_and_clocks.sh`) | High | `NaN` durations permanently wedge `SQLiteJobQueue` leases and deduplication keys, `nack()` overflows at 1025+ attempts, `inf` timeouts wedge Python breakers, and wall-clock jumps disrupt Rust/TypeScript breaker cooldowns. Harm is substantial but requires invalid float inputs, extreme retry counts, or clock steps. |
| [Bug 28](#bug-28-typescript-validatepublichttpurl-ipv4-mapped-ipv6-ssrf-bypass-and-short-hextet-false-blocks) | TypeScript SSRF guard allows non-public IPv4-mapped IPv6 targets and blocks short-hextet IPv6 | Public API (`repro/test_bugCR-D-26_ssrf_ipv6.ts`) | Critical | TypeScript `validatePublicHttpUrl()` allows all non-public IPv4-mapped IPv6 URLs—including loopback, RFC 1918, and cloud metadata endpoints—to reach outbound `fetch()` calls, and falsely blocks short-hextet IPv6 literals. Complete bypass of an SSRF security boundary warrants Critical. |
| [Bug 29](#bug-29-cross-language-ssrf-guard-bypasses-via-alternative-ipv4-literals-dns-rebinding-and-url-edge-cases) | SSRF guards across all languages allow internal targets via alternate IPs and DNS rebinding | Public API (`repro/test_bugCR-D-27_ssrf_bypasses.py`) | Critical | Python `CachedHttpFetcher` (`guard_ssrf=True`) and SSRF URL guards across Python, Go, Rust, and TypeScript allow loopback and internal connections via alternative IPv4 literals, missing post-DNS IP checks, and parser gaps, directly returning internal responses. End-to-end SSRF bypass warrants Critical. |
| [Bug 30](#bug-30-rust-redactor-utf-8-byte-slice-panic-and-pemurlkv-secret-leaks) | Rust redactor panics on multi-byte UTF-8 text and leaks private keys and credentials | Reproduced (`repro/test_bugCR-D-28_rust_redactor.sh`) | Critical | Rust `Redactor::redact_text()` and `redact_string_map()` deterministically panic on ordinary multi-byte UTF-8 text and leak PEM private keys, nested URL passwords, and camelCase secrets in cleartext. Process-crashing DoS on normal text plus credential disclosure through a security redactor warrants Critical. |
| [Bug 31](#bug-31-redactinglogfilter-format-crashsecret-leak-and-cross-language-pem-regex-quadratic-redos) | Python log filter crashes or leaks secrets; unclosed PEM headers cause quadratic stalls | Public API (`repro/test_bugCR-D-29_redaction_and_pem_redos.py`) | Critical | Python `RedactingLogFilter` crashes on printf-formatted secrets—dropping logs and dumping raw credentials to stderr—and leaks cross-boundary, non-string, and exception secrets, while unclosed PEM headers trigger quadratic ReDoS across Python, TypeScript, and Rust. Plaintext secret disclosure and CPU exhaustion warrant Critical. |
| [Bug 32](#bug-32-cachedhttpfetcher-buffers-unbounded-bodies-before-max_bytes-check-and-caches-unsolicited-3043xx) | Python HTTP fetcher buffers oversized bodies, caches redirects, and mishandles whitespace-padded URLs | Public API (`repro/test_bugCR-D-30_cached_http_fetcher.py`) | High | `CachedHttpFetcher.fetch()` downloads entire oversized bodies before enforcing `max_bytes` (risking OOM), caches unsolicited `304` and location-less `3xx` redirects, and discards trimmed URLs causing crashes or trailing-space cache poisoning. Harm is substantial but bounded to HTTP fetch memory and cache TTL windows. |
| [Bug 33](#bug-33-postgresbackend-omits-rls-tenant-context-ignores-roletimeout-config-and-has-timestamptztext-ddl-drift) | PostgreSQL backend leaks cross-tenant data under row-level security, ignores roles and timeouts, and drifts timestamps | Public API (`repro/test_bugCR-D-31_postgres_rls_roles_timeout_ddl.py`) | Critical | Configuring `PostgresBackend` with `enable_rls=True`, `runtime_role`, or `build_pg_schema_ddl()` omits RLS policies, fails open on missing `tenant_id`, and ignores `runtime_role`, directly leaking cross-tenant rows (while breaking store writes under manual RLS and ignoring timeouts). Cross-tenant data exposure warrants Critical. |
| [Bug 34](#bug-34-mcpguard-never-enforces-allowed_roots-fails-open-on-tool-allowlist-and-misses-mutating-tool-variants) | MCP tool guardrail ignores allowed roots, permits unlisted or mutating tools, and mishandles limits | Public API (`repro/test_bugCR-D-32_mcp_guard.py`) | Critical | `MCPGuardrail.check_tool_call()` never enforces `allowed_roots` on path arguments, fails open on unlisted tools and mutating variants under `read_only=True`, allows negative `clamp_limit` outputs, and leaks raw exceptions. Complete bypass of filesystem and read-only security guardrails warrants Critical. |
| [Bug 35](#bug-35-rust-hand-rolled-json-parser-rejects-valid-surrogates-suffers-on2-string-rescan-rounds-large-ints-and-overflows-stack) | Rust JSON parser aborts on deep nesting, rescans quadratically, rejects surrogates, and corrupts integers | Public API (`repro/test_bugCR-D-33_json_parser.sh`) | Critical | Rust `JsonValue::parse()` overflows the stack (`SIGABRT`) on deep nesting, rescans strings in quadratic time, rejects valid UTF-16 surrogates, and silently rounds or saturates integers above `2^53`—breaking `Envelope` verification and `SyncWatermark`. Uncatchable process crash plus silent integer corruption warrants Critical. |
| [Bug 36](#bug-36-cross-language-contract-deserialization-fail-open-validation-in-pythongo-and-schema-parity-drift-in-rustts) | Contract deserializers fail open in Python and Go, corrupting records, while Rust and TypeScript drift | Public API (`repro/test_bugCR-D-34_contract_parity.py`) | High | Python and Go contract deserializers fail open on invalid schemas, allowing malformed inputs to soft-delete `SQLiteRecallStore` rows or corrupt `SQLiteUsageLedger` aggregates and silently zeroing omitted Go `RecallRecord` confidence, while Rust/TypeScript drift on schema and large integers. Harm is substantial but bounded to contract parsing. |
| [Bug 37](#bug-37-retrieval-rrf-guardedreranker-vector-filtering-and-cross-language-fuse_channels-edge-case-bugs) | Retrieval pipelines leak cross-namespace vectors, drop filtered chunks, break reranker fallbacks, and crash on edges | Public API (`repro/test_bugCR-D-35_retrieval.py`) | High | Vector `search()` leaks cross-namespace records when given another namespace's `generation_id` and accepts `NaN`/`Inf` vectors, `HybridRetriever` `filter_ids` drops chunk vectors and starves FTS, `GuardedReranker` breaks on input mutation, and RRF/TypeScript `fuseChannels` crash on edge inputs. Harm is substantial across retrieval callers. |
| [Bug 38](#bug-38-sqlite-sqlite-vec-read-write-lockrebuild-breakage-and-pgvector-hnsw-indexconcurrently-failures) | Accelerated SQLite vector search breaks after rebuilds, takes write locks, and PostgreSQL HNSW queries fail | Public API (`repro/test_bugCR-D-36_sqlite_vec_and_pgvector.py`) | High | With `sqlite-vec` enabled, `atomic_rebuild()` permanently breaks `SQLiteVectorBackend.upsert_vectors()`, read-only `search()` takes write locks and overruns deadlines, and `PgVectorBackend` breaks `CONCURRENTLY` HNSW creation and index scans. Harm is substantial but bounded to accelerated vector configurations and recoverable by reopening. |
| [Bug 39](#bug-39-blobstore-list_hashes-accepts-trailing-newline-uppercase-hex-and-misplaced-shards-breaking-verify_all) | Stray misplaced or non-canonical files in blob stores abort store-wide verification across languages | Public API (`repro/test_bugCR-D-37_blobstore_list_hashes.py`) | Medium | Stray misplaced-shard, trailing-newline, or uppercase hex files under `ContentAddressedBlobStore` `objects/` abort `verify_all()` with not-found errors or falsely flag healthy blobs across SDKs until manually removed. Impact is limited to audit failures without corrupting stored blob payloads. |
| [Bug 40](#bug-40-sqlite-uri-silent-memory-fallback-non-wal-synchronous-ignored-migration-splitting-and-fts-normalization-bugs) | Two-slash SQLite URIs silently lose data in memory; migrations, sync failover, and multilingual search break | Public API (`repro/test_bugCR-D-38_sqlite_migrations_sync_fts.py`) | Critical | Opening a two-slash relative URI like `sqlite://mydb.db` silently falls back to `:memory:`, permanently losing all committed data on close; non-WAL `synchronous` settings are ignored, multi-statement/case-differing migrations crash, and FTS drops NUL-colliding updates and non-ASCII/non-CJK scripts. Silent total data loss warrants Critical. |
| [Bug 41](#bug-41-cross-language-canonicalize_url-divergences-on-2f-paths-query-encoding-trailing-dots-userinfo-and-ports) | URL canonicalization diverges across languages, corrupting Go paths, colliding Python caches, and accepting invalid ports | Public API (`repro/test_bugCR-D-39_canonicalize_url_parity.py`) | High | Cross-language `canonicalize_url` corrupts `%2F` path segments in Go, drops password-only userinfo in Python (serving cached authenticated responses to unauthenticated `guard_ssrf=False` callers), splits cross-language cache keys, and accepts invalid ports in Rust/Go. Harm is substantial but bounded to affected URL forms. |

## Bug 1: CircuitBreaker Unfenced Stale-Epoch Completion Corrupts Newer State

**Location**: `src/norma/jobs/breaker.py:114-127`, `src/norma/jobs/breaker.py:174-176`, `go/jobs/breaker.go:128-130`, `go/jobs/breaker.go:155-174`, `rust/crates/norma-core/src/jobs.rs:207-229`, `typescript/src/jobs.ts:114-128`, `typescript/src/jobs.ts:154-156`

### Impact

Any caller sharing a `CircuitBreaker` concurrently across threads, goroutines, or async tasks—including `src/norma/web/fetcher.py:168` in Python and direct `CircuitBreaker` callers in Python, Go, Rust, and TypeScript—can observe broken circuit-breaker protection whenever an older in-flight call finishes after a `reset()` or state transition:

- **Spurious rejection after `reset()`**: A call admitted before `reset()` that fails afterwards increments the new epoch's `consecutive_failures` (with `failure_threshold=1` it immediately trips the breaker back to `open`; with `failure_threshold=N`, it trips after `N-1` fresh failures), causing fresh post-reset callers to fail with `CircuitOpenError` / `ErrCircuitOpen` / `CallError::CircuitOpen`.
- **Bypassed fail-fast cooldown (no `reset()` needed)**: A slow call admitted while `closed` that succeeds after sibling failures have tripped the breaker to `open` unconditionally forces the breaker back to `closed` (`opened_at = None`), allowing subsequent callers to hammer the failing upstream during the recovery cooldown window.
- **Extended outage or aborted half-open recovery**: A slow call from an earlier `closed` epoch that fails while `open` overwrites `opened_at` with the current clock (stretching the cooldown window), or if it lands after the breaker enters `half_open`, immediately trips `half_open` back to `open` with zero fresh probes failing. Likewise, with `half_open_max_calls >= 2`, a slow probe from an earlier `half_open` epoch can close or re-open a newer `half_open` epoch.

No downstream safeguard masks or corrects these transitions; the corrupted state immediately governs admission of subsequent calls until another full threshold, cooldown, or `reset()` occurs.

### Trigger scenario

Prerequisites: default `CircuitBreaker` in Python, Go, Rust, or TypeScript shared across concurrent calls (or concurrent with `reset()`).

**Sequence A (post-`reset()` failure corruption, `failure_threshold=1` or `2`):**
1. Breaker starts `closed` (`consecutive_failures = 0`).
2. Caller 1 enters `call`/`acall`/`Call`/`callAsync` and is admitted while `closed`; the wrapped operation is still in flight.
3. Caller or operator invokes `reset()`, restoring a clean `closed` epoch (`consecutive_failures = 0`).
4. Caller 1's stale pre-reset operation fails and executes `_record_failure()` / `recordFailure()` / `record_failure()` / `#recordFailure()`.
5. `consecutive_failures` becomes `1` in the post-reset epoch. With `failure_threshold=1`, `state` flips to `open`, and fresh Caller 2 is immediately rejected with `CircuitOpenError` (`ErrCircuitOpen` in Go, `CallError::CircuitOpen` in Rust).

**Sequence B (premature close of an `open` breaker without `reset()`, `failure_threshold=2`, `recovery_timeout=30s`):**
1. Breaker starts `closed` at `t = 0`.
2. Callers 1, 2, and 3 are concurrently admitted while `closed`.
3. Callers 2 and 3 fail fast at `t = 0`, opening the breaker (`state = open`, `opened_at = 0`). Caller 4 is properly rejected with `CircuitOpenError`.
4. Slow Caller 1 completes successfully at `t = 0` and invokes `_record_success()`.
5. Breaker transitions unconditionally to `closed` (`opened_at = None`); Caller 5 at `t = 0` is admitted instead of failing fast during the 30s cooldown.

### Root cause

None of the four implementations associate admitted calls with a monotonic state-transition epoch token (line numbers below refer to uninstrumented `HEAD` `94abe9e`):

- **Python** (`src/norma/jobs/breaker.py`, `L174-176`): `_before_call()` only returns `_half_open_epoch` for `half_open` calls (and `None` for `closed`), and only `_release_half_open_probe()` checks it on `BaseException`. `_record_success()` (`L114-119`) and `_record_failure()` (`L121-127`) take no epoch argument and unconditionally mutate `_state`, `_consecutive_failures`, `_opened_at`, and `_half_open_in_flight`. `reset()` (`L174-176`) simply calls `_record_success()` without advancing any epoch.
- **Go** (`go/jobs/breaker.go`, `L155-174`): `CircuitBreaker` has no epoch field; `beforeCall()` returns only `error`, `Reset()` delegates to `recordSuccess()`, and both `recordSuccess()` and `recordFailure()` unconditionally overwrite breaker state.
- **Rust** (`rust/crates/norma-core/src/jobs.rs`): `InnerState` has no epoch field; `call()` releases the mutex while `op()` runs and then calls `record_success()` / `record_failure()` unconditionally; `reset()` delegates to `record_success()`.
- **TypeScript** (`typescript/src/jobs.ts`, `L154-156`): `#beforeCall()` returns `void`; `callAsync()` awaits `fn()` across event-loop turns and then calls `#recordSuccess()` / `#recordFailure()` unconditionally; `reset()` delegates to `#recordSuccess()`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugMC-1_breaker_stale_epoch.py` (`repro/test_bugMC-1_breaker_stale_epoch.py`) (Level 0 — pure Public API, zero source modifications, zero writes into the read-only checkout; exercises Python, TypeScript, Go with `-race`, and Rust with `--offline`).
- **Exact command**:
  ```bash
  timeout -k 10s 5m env PYTHONDONTWRITEBYTECODE=1 python3 repro/test_bugMC-1_breaker_stale_epoch.py < /dev/null 2>&1 | tee repro/MC-1.log
  ```
- **Decisive verbatim output** (exit code `0`, saved in `repro/MC-1.log` (`repro/MC-1.log`)):
  ```text
  PYTHON_BATCH_PUBLIC_API: 5/5 trials triggered all 5 scenarios
  PY_CASE1_EXACT_CE_TRIGGERED: post-reset state=open, consecutive_failures=1 (expected state=closed, failures=0), fresh_caller_rejected_with_CircuitOpenError=True
  PY_CASE1B_SYNC_THREADS_TRIGGERED: failures_after_stale=1 (expected 0), state_after_1_fresh_failure_with_threshold_2=open (expected closed), subsequent_caller_rejected=True
  PY_CASE2_STALE_SUCCESS_CLOSES_OPEN_TRIGGERED: before=open (rejected=True), after_stale_success_at_t=0s=closed (expected open for 30s), cooldown_bypassed_by_fresh_caller=True
  PY_CASE3_STALE_FAILURE_COOLDOWN_AND_HALF_OPEN_TRIGGERED: 3a_state_at_t=10s=open (expected half_open, rejected=True); 3b_half_open_tripped_by_stale_call=half_open->open (probe_rejected=True)
  PY_CASE4_STALE_HALF_OPEN_PROBE_TRIGGERED: epoch2_state=half_open->closed (expected half_open; epoch-1 probe prematurely closed epoch 2)
  TS_CASE1_EXACT_CE_TRIGGERED: state=open, failures=1, fresh_rejected=true
  TS_CASE2_STALE_SUCCESS_CLOSES_OPEN_TRIGGERED: state_at_t=0ms=closed, bypassed=bypassed-cooldown
  GO_CASE1_EXACT_CE_TRIGGERED: state=open, failures=1, fresh_rejected=true
  GO_CASE2_STALE_SUCCESS_CLOSES_OPEN_TRIGGERED: state_at_t=0s=closed, cooldown_bypassed=true
  RUST_CASE1_EXACT_CE_TRIGGERED: state=Open, failures=1, fresh_rejected=true
  RUST_CASE2_STALE_SUCCESS_CLOSES_OPEN_TRIGGERED: state_at_t=0s=Closed, cooldown_bypassed=true
  ALL_FOUR_LANGUAGES_REPRODUCED: Python, TypeScript, Go (-race), Rust (--offline)
  ```
- **Observed vs. expected**:
  - After `reset()`, a pre-reset failure flipped `state` to `open` (`consecutive_failures=1`) and caused the next fresh caller to fail with `CircuitOpenError` across all four languages; expected `state=closed`, `consecutive_failures=0`, and fresh caller admitted.
  - While `open` at `t=0` with a 30s cooldown, a stale `closed`-epoch success flipped `state` to `closed` and allowed a fresh caller to bypass the cooldown across all four languages; expected `state=open` and fresh caller rejected until cooldown expires.
  - In Python, a stale `closed`-epoch failure at `t=9s` stretched the 10s cooldown past `t=10s`, a stale `closed`-epoch failure at `t=10s` re-opened `half_open`, and a stale `half_open` epoch-1 probe closed `half_open` epoch 2; expected all stale-epoch completions to be ignored.
- **Uninstrumented `HEAD` (`94abe9e`) check**: Extracting clean `HEAD` via `git archive HEAD` into a temporary directory and running the exact same command with `NORMA_REPO="$TMP"` produced byte-identical output and exit code `0`, confirming the reproduction is independent of the trace instrumentation present in `shared-worktree`.

### Suggested fix

Add a monotonic `uint64`/integer `epoch` (generation) counter to `CircuitBreaker` in all four implementations (`src/norma/jobs/breaker.py`, `go/jobs/breaker.go`, `rust/crates/norma-core/src/jobs.rs`, `typescript/src/jobs.ts`):

1. Capture and return the current `epoch` (and admitted state if needed) under the lock in `_before_call()` / `beforeCall()` / `call()` / `#beforeCall()`.
2. Increment `epoch` on every state transition (`closed -> open`, `open -> half_open`, `half_open -> closed`, `half_open -> open`) **and** inside `reset()`.
3. Pass the captured `admitted_epoch` into `_record_success(admitted_epoch)`, `_record_failure(admitted_epoch)`, and `_release_half_open_probe(admitted_epoch)`. Under the lock, ignore the completion immediately (`return`) if `admitted_epoch != current_epoch`.
4. Implement `reset()` directly under the lock (resetting state/counters and incrementing `epoch`) rather than delegating to `_record_success()`.

This fix has **not** been applied or tested against the repository.

## Bug 2: Go and Rust CircuitBreaker Panic Leaks Half-Open Probe Slot

**Conditions** · Requires a caller or server boundary that recovers from callback panics

**Location**: `go/jobs/breaker.go:115-125`, `go/jobs/breaker.go:146-151`, `rust/crates/norma-core/src/jobs.rs:167-204`

### Impact

When a user callback invoked inside a `half_open` probe panics and the caller recovers from the panic (for example, Go's `net/http.Server` per-request recovery, a worker goroutine using `defer recover()`, a Rust `std::thread::spawn` worker sharing `Arc<CircuitBreaker>`, or `std::panic::catch_unwind`), the `CircuitBreaker` permanently leaks the acquired half-open probe slot.

- **With `halfOpenMaxCalls == 1` / `half_open_max_calls == 1` (the standard single-probe default)**: A single panicking probe permanently exhausts probe capacity. The breaker stays in `half_open` forever and rejects **every** subsequent call — including healthy calls after arbitrary elapsed time — with `ErrCircuitOpen` / `CallError::CircuitOpen` (`half-open probe capacity exhausted`). It does not auto-recover as time advances; only an out-of-band manual `Reset()` / `reset()` escapes the wedged state.
- **With `halfOpenMaxCalls == k > 1` / `half_open_max_calls == k > 1`**: Each panicking half-open probe permanently leaks one slot until a concurrent probe completes normally, and `k` panicking probes permanently exhaust capacity with the same unrecoverable rejection loop.
- **Affected components**: Both Go (`github.com/LiShuMing/norma/go/jobs.CircuitBreaker`) and Rust (`norma_core::jobs::CircuitBreaker`). Python (`src/norma/jobs/breaker.py`) already releases half-open slots on `BaseException` / `asyncio.CancelledError`, and TypeScript catches all thrown values in `try/catch`.

### Trigger scenario

Prerequisites: Go `jobs.CircuitBreaker` or Rust `norma_core::jobs::CircuitBreaker` configured with any `failureThreshold >= 1`, `recoveryTimeout >= 0`, and `halfOpenMaxCalls = 1` (or `k >= 1`), called from a panic-recovering boundary (such as `net/http.Server` or `defer recover()` in Go; `std::thread::spawn` or `std::panic::catch_unwind` in Rust).

1. Execute `failureThreshold` failing calls so the breaker transitions from `closed` to `open`.
2. Advance time by at least `recoveryTimeout` so the next call transitions the breaker from `open` to `half_open`.
3. Execute a half-open probe via `cb.Call(fn)` (Go) or `cb.call(op)` (Rust) where the callback panics, and let the enclosing server, thread boundary, or caller recover from the panic.
4. Issue subsequent healthy calls to `cb.Call(...)` / `cb.call(...)` immediately and after advancing the clock well beyond `recoveryTimeout` (e.g., `+1h`).
5. Every subsequent healthy call fails with `half-open probe capacity exhausted` while the breaker remains permanently stuck in `half_open`.

### Root cause

In both implementations, `half_open_in_flight` is incremented before invoking the user callback, but releasing/resetting it only happens on normal return paths (`recordSuccess` / `recordFailure`), with no unwind/panic cleanup guard:

- **Go (`go/jobs/breaker.go:115-125`, `go/jobs/breaker.go:146-151` at `HEAD` `94abe9e`)**:
  - `beforeCall()` (`go/jobs/breaker.go:146-151`) checks `if b.halfOpenInFlight >= b.halfOpenMaxCalls` and increments `b.halfOpenInFlight++` under `b.mu`.
  - `Call(fn func() error) error` (`go/jobs/breaker.go:115-125`) calls `fn()` directly without a `defer` cleanup handler. If `fn()` panics, neither `b.recordFailure()` nor `b.recordSuccess()` executes, leaving `b.state == StateHalfOpen` and `b.halfOpenInFlight` permanently incremented.
  - `maybeTransitionToHalfOpenLocked()` (`go/jobs/breaker.go:132-137`) only resets `b.halfOpenInFlight = 0` when `b.state == StateOpen`, so advancing the clock never clears a leaked slot once in `StateHalfOpen`.
- **Rust (`rust/crates/norma-core/src/jobs.rs:167-204` at `HEAD` `94abe9e`)**:
  - `CircuitBreaker::call` (`rust/crates/norma-core/src/jobs.rs:171-192`) locks `self.inner`, transitions to `BreakerState::HalfOpen` if cooldown elapsed, verifies `guard.half_open_in_flight < self.half_open_max_calls`, increments `guard.half_open_in_flight += 1` (`rust/crates/norma-core/src/jobs.rs:188`), and drops the `MutexGuard`.
  - `op()` is invoked at `rust/crates/norma-core/src/jobs.rs:194` without an RAII `Drop` guard. When `op()` unwinds on panic, the mutex is not poisoned (already unlocked), `record_success()` / `record_failure()` never run, and `guard.half_open_in_flight` stays incremented permanently.
  - `maybe_transition_to_half_open()` (`rust/crates/norma-core/src/jobs.rs:125-135` at `HEAD`) only acts when `guard.state == BreakerState::Open`, so elapsed time never recovers the breaker.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |

- **Test path**: `repro/test_bugMC-2_breaker_panic_leak.sh`
- **Method**: Level 0 (`Public API`). No source modifications were made; the script exports clean unmodified `HEAD` (`94abe9ee16049803dce99f2dda3b54722493f3c4`) via `git archive` and runs external Go (`go test -v -race`) and Rust (`cargo test --offline`) tests against only exported public APIs. Across the measured batches, the defect triggered 5/5 times in Go and 5/5 times in Rust (10/10 total), plus 1/1 each for Go `net/http.Server` panic recovery, Rust `std::thread::spawn` shared `Arc<CircuitBreaker>` worker panic, and `half_open_max_calls = 2` cumulative exhaustion in both languages.
- **Exact command**:
  ```bash
  timeout -k 10s 5m bash repro/test_bugMC-2_breaker_panic_leak.sh < /dev/null 2>&1 | tee confirmation/MC-2/repro.log
  ```
- **Decisive verbatim output lines**:
  ```text
  === RUN   TestGoMC2HalfOpenPanicLeaksSlot
      main_test.go:82: [GO BUG REPRODUCED] state=half_open immediate_err="circuit breaker is open: circuit breaker \"upstream\" half-open probe capacity exhausted" after_1h_err="circuit breaker is open: circuit breaker \"upstream\" half-open probe capacity exhausted"
      main_test.go:90: [GO SUMMARY] HalfOpenMaxCalls=1 panic-leak triggered: 5/5
  --- PASS: TestGoMC2HalfOpenPanicLeaksSlot (0.00s)
  === RUN   TestGoMC2MultiSlotCumulativeLeak
      main_test.go:115: [GO MULTI-SLOT REPRODUCED] halfOpenMaxCalls=2 exhausted after 2 panics: state=half_open err="circuit breaker is open: circuit breaker \"multi\" half-open probe capacity exhausted"
  --- PASS: TestGoMC2MultiSlotCumulativeLeak (0.00s)
  === RUN   TestGoMC2NetHTTPRealConsumer
  2026/12/22 20:33:06 http: panic serving 127.0.0.1:57346: nil pointer dereference in handler
  ...
      main_test.go:174: [GO HTTP CONSUMER REPRODUCED] healthy request after net/http panic recovery got HTTP 503 (breaker state=half_open)
  --- PASS: TestGoMC2NetHTTPRealConsumer (0.01s)
  ```
  ```text
  [RUST BUG REPRODUCED] state=HalfOpen immediate_err="circuit open: circuit breaker 'upstream' half-open probe capacity exhausted" after_1h_err="circuit open: circuit breaker 'upstream' half-open probe capacity exhausted"
  [RUST MULTI-SLOT REPRODUCED] half_open_max_calls=2 exhausted after 2 panics: state=HalfOpen err="circuit open: circuit breaker 'multi' half-open probe capacity exhausted"
  [RUST SUMMARY] half_open_max_calls=1 panic-leak triggered: 5/5
  [RUST THREAD CONSUMER REPRODUCED] worker 2 permanently rejected after worker 1 panic: state=HalfOpen err="circuit open: circuit breaker 'worker-pool' half-open probe capacity exhausted"
  ```
- **Observed vs expected**:
  - *Observed*: After a recovered panic in a `half_open` probe, both Go and Rust breakers stay permanently in `half_open` and reject all subsequent healthy calls (including 1 hour later, 3600× `recoveryTimeout`) with `half-open probe capacity exhausted`.
  - *Expected*: Consistent with Python's `CircuitBreaker` (`src/norma/jobs/breaker.py:150-170, 203-236`), abnormal unwinding must release the acquired half-open probe slot (guarded by a half-open epoch counter to avoid ABA underflow across epochs) — or re-open the breaker via `recordFailure()` — while preserving panic propagation, so subsequent healthy probes can execute and close the breaker.
- **Negative controls**: Both `TestGoMC2ControlNormalErrorRecovers` and `rust_mc2_control_normal_error_recovers` passed in the same run (`[GO CONTROL PASSED] normal error in half_open re-opened and later recovered to closed`; `[RUST CONTROL PASSED] normal error in HalfOpen re-opened and later recovered to Closed`), confirming that normal error returns recover cleanly and the permanent wedge is specific to panicking callbacks.

### Suggested fix

Add an epoch-guarded unwind cleanup matching the existing Python design (`src/norma/jobs/breaker.py:47, 120, 150-170`):

1. **Go (`go/jobs/breaker.go`)**:
   - Add a `halfOpenEpoch uint64` field incremented in `maybeTransitionToHalfOpenLocked()`.
   - Have `beforeCall()` return `(isHalfOpen bool, probeEpoch uint64, err error)`.
   - In `Call(fn)`, track `completed := false`, set `completed = true` once `fn()` returns normally, and install a `defer` that runs when `!completed && isHalfOpen` to lock `b.mu` and decrement `b.halfOpenInFlight` (clamped at 0) iff `b.state == StateHalfOpen && b.halfOpenEpoch == probeEpoch` (or record failure, depending on desired panic accounting policy), without swallowing the panic.
2. **Rust (`rust/crates/norma-core/src/jobs.rs`)**:
   - Add `half_open_epoch: u64` to `InnerState`, incremented in `maybe_transition_to_half_open()`.
   - Return an RAII `HalfOpenProbeGuard<'a, F>` from the admission block carrying `Option<u64>` epoch and a `completed: bool` flag (defused via `guard.disarm()` once `op()` returns normally before calling `record_success()` / `record_failure()`).
   - Implement `Drop` for `HalfOpenProbeGuard` to acquire `self.inner`, check `state == BreakerState::HalfOpen && half_open_epoch == epoch`, and decrement `half_open_in_flight = half_open_in_flight.saturating_sub(1)` on unwind.
3. Add Go (`go/jobs/jobs_test.go`) and Rust (`rust/crates/norma-core/tests/parity.rs`) regression tests mirroring `tests/test_jobs.py:166-339`.

*(Fix status: not applied or tested in this confirmation pass.)*

## Bug 3: CachedHttpFetcher Records Breaker Success on HTTP 5xx Responses

**Location**: `src/norma/web/fetcher.py`:164-170,203-204

### Impact

Callers using `CachedHttpFetcher` with a `CircuitBreaker` receive no circuit-breaker protection against upstream HTTP 5xx outages (500, 502, 503, 504):

- **Observed harm — breaker never opens on HTTP 5xx outages**: Even after `failure_threshold` or more consecutive HTTP 5xx responses, `breaker.state` remains `"closed"` and `breaker.consecutive_failures` remains `0`. Subsequent `CachedHttpFetcher.fetch()` calls are never fast-failed with `CircuitOpenError`; every request continues hitting the failing upstream and paying full network latency before raising `ProviderError`.
- **Observed harm — HTTP 5xx erases prior transport failure counts**: If a prior transport error (such as `httpx.ConnectError` or `httpx.ReadTimeout`) incremented `consecutive_failures` to `1`, a subsequent HTTP 503 response invokes `CircuitBreaker._record_success()` and resets `consecutive_failures` back to `0`.
- **Observed harm — HTTP 5xx during a `half_open` probe falsely closes the breaker**: When a breaker that opened due to transport failures transitions to `"half_open"` after `recovery_timeout_s`, a probe `fetch()` receiving HTTP 500 transitions the breaker from `"half_open"` to `"closed"`, immediately re-admitting full traffic to a still-failing server.
- **Recovery**: The defect does not self-heal under HTTP 5xx outages because error responses (`>= 400`) are not cached and every 5xx response actively resets the failure counter to `0`. Only a consecutive burst of non-HTTP transport exceptions (`httpx.HTTPError`) without any intervening HTTP response can trip the breaker.

### Trigger scenario

Required configuration: `CachedHttpFetcher` constructed with a `CircuitBreaker` (for example, `failure_threshold=2, recovery_timeout_s=30.0`), issuing uncached HTTP requests (no cache backend, cache miss, or `force_refresh=True`) to an upstream HTTP server returning 5xx responses.

1. Instantiate `breaker = CircuitBreaker("upstream-http", failure_threshold=2, recovery_timeout_s=30.0)` and `fetcher = CachedHttpFetcher(breaker=breaker, ...)`.
2. Issue call 1 via `fetcher.fetch(url)` (or issue calls 1 and 2 concurrently while `breaker.state == "closed"`). The upstream server responds with HTTP 500. `fetch()` raises `ProviderError("HTTP 500 ...")`, while `breaker.state` stays `"closed"` and `breaker.consecutive_failures` stays `0`.
3. Issue call 2 via `fetcher.fetch(url)`. The upstream server again responds with HTTP 500 (meeting `failure_threshold=2`). `fetch()` raises `ProviderError("HTTP 500 ...")`, while `breaker.state` remains `"closed"` and `breaker.consecutive_failures` remains `0`.
4. Issue call 3 via `fetcher.fetch(url)`. Instead of being rejected immediately with `CircuitOpenError`, the request is admitted to the failing upstream server (3rd upstream hit) and fails again with `ProviderError`.

*(Variant — half-open probe)*: After a transport error opens a `failure_threshold=1` breaker and `recovery_timeout_s` elapses (`breaker.state == "half_open"`), a probe `fetcher.fetch(url)` receives HTTP 500; `breaker.state` transitions to `"closed"` instead of `"open"`, and the next `fetch()` hits the upstream server.

### Root cause

In `src/norma/web/fetcher.py` (uninstrumented commit `94abe9e`), `CachedHttpFetcher.__init__` (lines 68–73) creates a standard `httpx.Client` without status-raising hooks, and `CachedHttpFetcher.fetch()` (lines 164–170) wraps only `self._client.get()` inside `self._breaker.call(_do_request)`:

```python
        def _do_request() -> httpx.Response:
            return self._client.get(url, headers=req_headers)

        try:
            resp = self._breaker.call(_do_request) if self._breaker is not None else _do_request()
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP fetch failed for '{canonical}': {exc}") from exc
```

By `httpx` contract, `httpx.Client.get()` returns an `httpx.Response` normally for all HTTP status codes, including 4xx and 5xx; it raises `httpx.HTTPError` only on transport/protocol failures unless `resp.raise_for_status()` is called.

Because `CircuitBreaker.call()` delegates to `CircuitBreaker.guard()` (`src/norma/jobs/breaker.py`:129–147), any normal return from `_do_request()` executes the `else:` branch (`self._record_success()` at line 142), which unconditionally sets `self._state = "closed"`, `self._consecutive_failures = 0`, `self._opened_at = None`, and `self._half_open_in_flight = 0` (lines 114–119).

The HTTP status check in `CachedHttpFetcher.fetch()` occurs only afterwards at lines 203–204:

```python
        if resp.status_code >= 400:
            raise ProviderError(f"HTTP {resp.status_code} fetching '{canonical}'")
```

As a result, raising `ProviderError` happens outside `self._breaker.call()`, so the circuit breaker interprets every HTTP 5xx (and 4xx) response as a successful upstream call rather than a failure.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugMC-3_http5xx_breaker.py`
- **Method**: Level 0 (`Public API`) — real `CachedHttpFetcher` and `CircuitBreaker` against a real local `http.server.ThreadingHTTPServer` returning HTTP 500/503 over TCP loopback (plus an additional default-`guard_ssrf=True` HTTPS check using the public `transport=httpx.MockTransport(...)` parameter).
- **Source modification**: None.
- **Exact command**:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src timeout -k 10s 60s .venv/bin/python repro/test_bugMC-3_http5xx_breaker.py < /dev/null 2>&1 | tee repro/MC-3.log
```

- **Decisive verbatim output** (full log at Bug 3.log (`repro/MC-3.log`)):

```text
=== Level 0 (Public API) Reproduction: CachedHttpFetcher HTTP 5xx vs CircuitBreaker ===
[Trial 1] after 2x HTTP 500: state='closed', consecutive_failures=0, upstream_hits=2; 3rd call -> "ProviderError(HTTP 500 fetching 'http://127.0.0.1:46581/resource')", state='closed', consecutive_failures=0, upstream_hits=3 -> BUG REPRODUCED
[Trial 2] after 2x HTTP 500: state='closed', consecutive_failures=0, upstream_hits=2; 3rd call -> "ProviderError(HTTP 500 fetching 'http://127.0.0.1:46665/resource')", state='closed', consecutive_failures=0, upstream_hits=3 -> BUG REPRODUCED
[Trial 3] after 2x HTTP 500: state='closed', consecutive_failures=0, upstream_hits=2; 3rd call -> "ProviderError(HTTP 500 fetching 'http://127.0.0.1:43263/resource')", state='closed', consecutive_failures=0, upstream_hits=3 -> BUG REPRODUCED
[Trial 4] after 2x HTTP 500: state='closed', consecutive_failures=0, upstream_hits=2; 3rd call -> "ProviderError(HTTP 500 fetching 'http://127.0.0.1:40861/resource')", state='closed', consecutive_failures=0, upstream_hits=3 -> BUG REPRODUCED
[Trial 5] after 2x HTTP 500: state='closed', consecutive_failures=0, upstream_hits=2; 3rd call -> "ProviderError(HTTP 500 fetching 'http://127.0.0.1:37333/resource')", state='closed', consecutive_failures=0, upstream_hits=3 -> BUG REPRODUCED
Summary (Public API real HTTP/1.1 500 batch): 5/5 reproduced
[HTTPS default SSRF guard] outcomes=['ProviderError(HTTP 503)', 'ProviderError(HTTP 503)', 'ProviderError(HTTP 503)'], upstream_hits=3, state='closed', consecutive_failures=0 -> BUG REPRODUCED
[Mixed transport + HTTP 503] after ConnectError: consecutive_failures=1; after HTTP 503: consecutive_failures=0, state='closed' -> BUG REPRODUCED
[Half-open HTTP 500 probe] opened='open' -> half_open='half_open' -> after HTTP 500 probe: state='closed', consecutive_failures=0; follow-up call -> "ProviderError(HTTP 500 fetching 'http://127.0.0.1:43803/resource')", upstream_hits=2 -> BUG REPRODUCED
```

- **Observed vs. expected behavior**:
  - **Observed**: After 2 HTTP 500 responses (`failure_threshold=2`), `state == 'closed'`, `consecutive_failures == 0`, and the 3rd request hits the upstream server (`upstream_hits == 3`) and raises `ProviderError`. After a transport `ConnectError` (`consecutive_failures == 1`), an HTTP 503 resets `consecutive_failures` to `0`. After an open breaker enters `half_open`, an HTTP 500 probe transitions `state` to `'closed'` and admits the next call to the failing server (`upstream_hits == 2`).
  - **Expected**: After 2 HTTP 500 responses, `state == 'open'`, `consecutive_failures == 2`, and the 3rd request raises `CircuitOpenError` with `upstream_hits == 2`. An HTTP 503 after a transport error increments `consecutive_failures` to `2` and opens the breaker. An HTTP 500 probe in `half_open` re-opens the breaker (`state == 'open'`) and rejects the follow-up call with `CircuitOpenError`.
- **Negative control (transport error)**:

```text
[Control: transport ConnectError] after 2 errors: state='open', consecutive_failures=2, 3rd call blocked with CircuitOpenError=True -> CONTROL PASSED
```

  Two transport `httpx.ConnectError` failures through the same `CachedHttpFetcher` + `CircuitBreaker` wiring properly open the breaker and fast-fail the 3rd call with `CircuitOpenError`, isolating the defect to HTTP status error handling outside `self._breaker.call()`.

### Suggested fix

Check for upstream HTTP failure status codes (at minimum `resp.status_code >= 500`, and optionally `408`/`429` consistent with `_raise_for_http_error` in `src/norma/llm/client.py`:114–123) **inside** `_do_request()` before returning to `self._breaker.call(_do_request)`, so `CircuitBreaker.guard()` records a failure and trips the breaker:

```python
        def _do_request() -> httpx.Response:
            response = self._client.get(url, headers=req_headers)
            if response.status_code >= 500:
                raise ProviderError(
                    f"HTTP {response.status_code} fetching '{canonical}'",
                    status_code=response.status_code,
                    retryable=True,
                )
            return response
```

Keep 4xx client errors (`400 <= status_code < 500`, other than optional `408`/`429`) handled outside the breaker (or raise a distinct non-tripping path) if 404/400 responses should not trip a shared upstream circuit breaker, while ensuring 5xx responses always trip the breaker and never execute `_record_success()`. Add regression tests in `tests/test_web.py` covering consecutive HTTP 5xx, mixed transport + 5xx, and `half_open` HTTP 500 probes.

*Status of suggested fix*: **Not tested** (reproduction ran against the read-only checkout without modifying source files).

## Bug 4: SQLiteJobQueue Accepts Heartbeat, Ack, and Nack After Lease Expiry

**Conditions** · Cross-attempt hijacking additionally requires the same worker identifier to reclaim the job

**Location**: `src/norma/jobs/queue.py:242-250, 256-264, 278-286`

### Impact

Callers of `SQLiteJobQueue` (`src/norma/jobs/queue.py`) experience permanent, unrecovered lease-safety violations whenever a worker stalls past `lease_seconds`:

1. **Expired-lease resurrection and dead-letter bypass (observed)**: A worker whose lease has already reached or passed `lease_until` (`now >= lease_until`) can still succeed on `heartbeat()` (`True`), `ack()` (`True`), or `nack()` (returns a mutated `JobRecord` instead of raising `KeyError`). Calling `heartbeat()` extends `lease_until` into the future, preventing other workers calling `lease()` from reclaiming the expired job or dead-lettering it even when `attempts == max_attempts` (`max_attempts=1`). Calling `ack()` permanently marks the expired job `done`.
2. **Cross-attempt hijacking and broken lease mutual exclusion under reused `worker_id` (observed)**: When a restarted worker or another thread/task in a single-node worker pool reuses the same `worker_id` and reclaims the expired lease as Attempt 2 (`attempts=2`), the stalled Attempt 1 can still mutate Attempt 2's active lease:
   - Stale `ack()` permanently marks Attempt 2's in-flight job `done`; the active owner's subsequent `heartbeat()` and `ack()` return `False`.
   - Stale `nack()` at `attempts == max_attempts` immediately transitions Attempt 2's active job to terminal `dead`; at `attempts < max_attempts` it resets the job to `pending`, allowing a third worker (`w2`) to lease Attempt 3 and execute the job concurrently with Attempt 2.
   - Stale `heartbeat()` returns `True` (falsely confirming lease ownership to both executions) and overwrites Attempt 2's `lease_until` with `now + extend_seconds`, which can actively shorten Attempt 2's valid lease.

These state changes are committed directly to SQLite table `__norma_jobs`. No downstream recovery or caller guard in `norma` undoes them.

### Trigger scenario

Requires only default `SQLiteJobQueue` configuration (no special flags or topology).

#### Scenario A — Expired lease resurrected/completed before reclamation
1. Producer calls `q.enqueue("ingest", {"doc": 1}, max_attempts=2)` at `t = 0.0`.
2. Worker `w1` calls `q.lease("ingest", worker_id="w1", lease_seconds=2.0)` → receives `attempts=1, lease_until=2.0`.
3. Time advances to `t = 2.0` (`now == lease_until`; lease is expired under `lease()`'s `lease_until <= now` predicate).
4. Stale `w1` calls `q.heartbeat(job_id, worker_id="w1", extend_seconds=2.0)` (or `q.ack(...)` / `q.nack(...)`).
5. `heartbeat()` returns `True` and updates `lease_until = 4.0`; worker `w2` polling `q.lease("ingest", worker_id="w2", lease_seconds=2.0)` at `t = 2.0` receives `None`.

#### Scenario B — Reclaimed lease corrupted by stale execution reusing `worker_id`
1. Producer calls `q.enqueue("real-q", {"task": "billing"}, max_attempts=2)`.
2. Thread 1 (`worker_id="worker-node-1"`) calls `q.lease("real-q", worker_id="worker-node-1", lease_seconds=0.05)` → receives `attempts=1`.
3. Thread 1 stalls (e.g., slow I/O or GC pause) past `0.05s`.
4. At `0.08s`, Thread 2 (same `worker_id="worker-node-1"`) calls `q.lease("real-q", worker_id="worker-node-1", lease_seconds=10.0)` → reclaims the expired job with `attempts=2`.
5. While Thread 2 is still executing, Thread 1 wakes up and calls `q.ack(job_id, worker_id="worker-node-1")` (or `nack()` / `heartbeat()`).
6. Thread 1's stale `ack()` returns `True` and permanently sets `status='done'`; Thread 2's own `ack()` later returns `False`.

### Root cause

`SQLiteJobQueue.lease()` (`src/norma/jobs/queue.py:212-224`, clean `HEAD:178-190`) defines lease expiration as:

```sql
(status = 'leased' AND lease_until IS NOT NULL AND lease_until <= ?)
```

However, all three lease-holder operations omit both the freshness predicate (`AND lease_until IS NOT NULL AND lease_until > ?`) and any monotonic lease fencing token (such as a `lease_token` or `attempts` check):

- `heartbeat()` (`HEAD` `src/norma/jobs/queue.py:242-250`, instrumented worktree `src/norma/jobs/queue.py:294-302`):
  `UPDATE __norma_jobs SET lease_until = ?, updated_at = ? WHERE job_id = ? AND status = 'leased' AND worker_id = ?`
- `ack()` (`HEAD` `src/norma/jobs/queue.py:256-264`, instrumented worktree `src/norma/jobs/queue.py:318-326`):
  `UPDATE __norma_jobs SET status = 'done', lease_until = NULL, updated_at = ? WHERE job_id = ? AND status = 'leased' AND worker_id = ?`
- `nack()` (`HEAD` `src/norma/jobs/queue.py:278-286`, instrumented worktree `src/norma/jobs/queue.py:352-358`):
  `SELECT * FROM __norma_jobs WHERE job_id = ? AND status = 'leased' AND worker_id = ?`

Because `__norma_jobs` (`HEAD` `src/norma/jobs/queue.py:58-72`) stores no lease token and `heartbeat()`/`ack()`/`nack()` match only `(job_id, status='leased', worker_id)`:
1. Any expired-but-unreclaimed row still satisfies the `WHERE` clause, so stale operations succeed after `now >= lease_until`.
2. Any reclaimed row leased by the same `worker_id` still satisfies both `status = 'leased' AND worker_id = ?` and `lease_until > now`, so even adding a freshness check without a fencing token cannot distinguish Attempt 1 from Attempt 2.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 40/40 |

- **Test file**: `repro/test_bugMC-4_expired_lease_ops.py`
- **Method**: Level 0 (`Public API`) — pure public `SQLiteJobQueue` and `SQLiteBackend` calls, tested both with the public `clock` parameter (exact `now == lease_until` boundary) and with the default real wall clock (`time.time`) over an on-disk SQLite file with two worker threads.
- **Source modifications**: None.
- **Exact commands**:
  ```bash
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src timeout -k 10s 60s .venv/bin/pytest -o cache_dir=confirmation/MC-4/.pytest_cache -v --tb=short repro/test_bugMC-4_expired_lease_ops.py < /dev/null
  ```
  ```bash
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src timeout -k 10s 60s .venv/bin/python repro/test_bugMC-4_expired_lease_ops.py < /dev/null
  ```
- **Decisive verbatim output (`pytest`, 5 bug-reproducing tests failed as expected, 1 control passed)**:
  ```text
  E   AssertionError: BUG REPRODUCED [expired heartbeat]: heartbeat() returned True at now=2.0 == lease_until=2.0, resurrecting lease_until to 4.0 and blocking worker w2 reclaim (w2 got None)
  E   AssertionError: BUG REPRODUCED [max_attempts=1 resurrection]: heartbeat() returned True 100s after lease_until=2.0; status stayed 'leased' with lease_until=130.0 instead of dead-lettering
  E   AssertionError: BUG REPRODUCED [expired ack/nack]: ack() returned True (status='done'); nack() raised KeyError=False (returned status='pending', last_error='late failure')
  E   AssertionError: BUG REPRODUCED [missing fencing token / reused worker_id]: (A) stale ack returned True (status='done'), causing active Attempt 2 heartbeat=False; (B) stale nack transitioned active Attempt 2 directly to status='dead' (active Attempt 2 ack=False); (C) stale nack requeued active Attempt 2 to status='pending', letting w2 lease attempts=3 concurrently with Attempt 2; (D) stale heartbeat returned True and overwrote Attempt 2 lease_until from 35.0 down to 21.0
  E   AssertionError: BUG REPRODUCED [real wall-clock + threads]: stale Attempt 1 ack() returned True, hijacking active Attempt 2 whose own ack() then returned False
  ========================= 5 failed, 1 passed in 0.34s ==========================
  ```
- **Decisive verbatim output (10-trial batch runner across 4 sub-batches = 40/40)**:
  ```text
  Public API (deterministic clock, MC trace): 10/10 triggered | BUG REPRODUCED [expired heartbeat]: heartbeat() returned True at now=2.0 == lease_until=2.0, resurrecting lease_until to 4.0 and blocking worker w2 reclaim (w2 got None)
  Public API (expired ack/nack): 10/10 triggered | BUG REPRODUCED [expired ack/nack]: ack() returned True (status='done'); nack() raised KeyError=False (returned status='pending', last_error='late failure')
  Public API (reused worker_id fencing): 10/10 triggered | BUG REPRODUCED [missing fencing token / reused worker_id]: (A) stale ack returned True (status='done'), causing active Attempt 2 heartbeat=False; (B) stale nack transitioned active Attempt 2 directly to status='dead' (active Attempt 2 ack=False); (C) stale nack requeued active Attempt 2 to status='pending', letting w2 lease attempts=3 concurrently with Attempt 2; (D) stale heartbeat returned True and overwrote Attempt 2 lease_until from 35.0 down to 21.0
  Public API (real wall-clock + threads): 10/10 triggered | BUG REPRODUCED [real wall-clock + threads]: stale Attempt 1 ack() returned True, hijacking active Attempt 2 whose own ack() then returned False
  Negative control (fresh owner & distinct reclaimer): PASSED
  ```
- **Observed vs. expected**:
  - Expected: Once `now >= lease_until`, `heartbeat()` and `ack()` return `False`, `nack()` raises `KeyError`, and `lease()` can reclaim or dead-letter the job. After a lease is reclaimed into a new attempt, any operation from the prior attempt is rejected even when `worker_id` is reused.
  - Observed: `heartbeat()` returns `True` and resurrects the lease (blocking reclaim and dead-lettering), `ack()` marks the expired job `done`, `nack()` mutates the expired job without raising `KeyError`, and stale Attempt 1 operations under a reused `worker_id` hijack, dead-letter, shorten, or requeue Attempt 2's active lease.
- **Negative control**: `test_control_fresh_owner_succeeds_and_distinct_reclaimer_fences_old_worker` **PASSED**, confirming that before expiry (`now < lease_until`) the owner succeeds and a non-owner fails, and after reclamation by a *distinct* `worker_id` (`w2 != w1`), `w1`'s stale `heartbeat`/`ack`/`nack` are rejected.

### Suggested fix

1. **Enforce lease freshness in all three methods** (`src/norma/jobs/queue.py` `heartbeat()`, `ack()`, `nack()`):
   - Add `AND lease_until IS NOT NULL AND lease_until > ?` (binding `now`) to the `WHERE` clauses of `heartbeat()`, `ack()`, and `nack()` so they are strictly consistent with `lease()`'s expiry condition `lease_until <= ?`.
   - In `heartbeat()`, also avoid shrinking an existing lease (`SET lease_until = MAX(lease_until, ?)` or require a fencing token).
2. **Add a monotonic lease fencing token** (e.g., `lease_token` column incremented or UUID-generated on every `lease()`, or enforce `attempts = ?` passed as a required/optional fencing argument such as `lease_token: str | None = None` / `attempt: int | None = None` exposed on `JobRecord`):
   - Return the lease token (or `attempts`) on `JobRecord` from `lease()` and validate it in `heartbeat()`, `ack()`, and `nack()`'s `WHERE` clause so a stale execution sharing the same `worker_id` can never affect a newer attempt.
3. **Verification status**: Suggested fix was **not tested** in-tree because the workspace is a read-only checkout.

## Bug 5: SQLiteJobQueue Deduplication Returns Expired Dead-Eligible Job

**Conditions** · Occurs when a new job is submitted before any worker sweeps the expired lease

**Location**: `src/norma/jobs/queue.py:134-144`, `src/norma/jobs/queue.py:196-209`

### Impact

When a previously leased job with a `dedup_key` has exhausted its `max_attempts` and its lease has expired without `ack()` or `nack()`, a subsequent `SQLiteJobQueue.enqueue(..., dedup_key=...)` call returns that expired, dead-eligible job (`status='leased'`, `attempts == max_attempts`, `lease_until <= now`) instead of inserting a new `pending` job. No new job row is created and no error is raised.

The work loss is permanent and unrecovered: when a worker next polls `SQLiteJobQueue.lease()`, `lease()` immediately transitions the expired exhausted row to `status='dead'` and returns `None`. The newly submitted job (including any updated payload) never runs unless an external caller independently detects the condition and re-enqueues after a `lease()` sweep has already occurred. While no worker calls `lease()`, repeated `enqueue(..., dedup_key=...)` calls continue returning the same expired exhausted row indefinitely.

### Trigger scenario

Prerequisites: Any `SQLiteJobQueue` instance (in-memory or file-backed SQLite, default `time.time` clock or injected `clock=`), a queue name, and a `dedup_key` (for example `max_attempts=2`, or `max_attempts=1` in a single-attempt variant).

1. Producer calls `q.enqueue("default", {"doc": "k1", "rev": 1}, job_id="j1", max_attempts=2, dedup_key="k1")` at `t = 0`. Job `j1` is inserted with `status='pending'`, `attempts=0`.
2. Worker `w1` calls `q.lease("default", worker_id="w1", lease_seconds=2.0)` at `t = 0`. Job `j1` becomes `status='leased'`, `attempts=1`, `lease_until=2.0`.
3. Worker `w1` fails the first attempt and calls `q.nack("j1", worker_id="w1", error="transient failure", base_backoff_s=1.0)`. Job `j1` returns to `status='pending'`, `attempts=1`, `available_at=1.0`.
4. Clock advances to `t = 1.0`; worker `w1` leases `j1` again via `q.lease("default", worker_id="w1", lease_seconds=2.0)`. Job `j1` becomes `status='leased'`, `attempts=2` (`== max_attempts`), `lease_until=3.0`.
5. Worker `w1` crashes or stalls without calling `ack()` or `nack()`, and time reaches `t = 3.0` (`now >= lease_until`). Job `j1` is now expired and dead-eligible (`attempts + 1 > max_attempts`), but remains `status='leased'` in `__norma_jobs`.
6. Before any worker calls `lease()`, a producer submits new work for the same key: `q.enqueue("default", {"doc": "k1", "rev": 2}, job_id="j2", max_attempts=2, dedup_key="k1")`.
7. `enqueue()` returns expired `j1` (`status='leased'`, `attempts=2/2`, `lease_until=3.0`, `payload={'doc': 'k1', 'rev': 1}`) and never inserts `j2`.
8. Worker `w2` polls `q.lease("default", worker_id="w2", lease_seconds=10.0)`: `lease()` transitions `j1` to `status='dead'` and returns `None`. The `rev=2` job is permanently lost.

(With `max_attempts=1`, steps 3–4 are omitted: a single lease expiry leaves `j1` at `attempts=1 == max_attempts`, and step 6 immediately triggers the same failure.)

### Root cause

`SQLiteJobQueue.enqueue()` promises to deduplicate only against an *active* job (`"""Enqueue a job; if an active job shares ``dedup_key``, return it unchanged."""` at `src/norma/jobs/queue.py`, clean `HEAD` line 124 / instrumented line 137), but its lookup query at clean `HEAD` lines 134–144 (instrumented lines 148–167) matches any row with `status IN ('pending', 'leased')`:

```sql
SELECT * FROM __norma_jobs
WHERE queue = ? AND dedup_key = ? AND status IN ('pending', 'leased')
LIMIT 1
```

Meanwhile, expired leases whose retry budget is exhausted (`status = 'leased'`, `lease_until IS NOT NULL`, `lease_until <= now`, and `attempts + 1 > max_attempts`) are dead-lettered only lazily inside `SQLiteJobQueue.lease()` (clean `HEAD` lines 178–209 / instrumented lines 212–244). There is no background sweeper, and `enqueue()` neither excludes nor sweeps expired dead-eligible leased rows before evaluating deduplication. Consequently, between lease expiration and the next `lease()` call, a dead-eligible row still has `status = 'leased'` and suppresses any new `enqueue()` for the same `(queue, dedup_key)`.

Note on `idx_norma_jobs_dedup` (clean `HEAD` lines 81–86): the index on `(queue, dedup_key)` is intentionally non-unique because `done` and `dead` rows may coexist with new active rows, and `SQLiteBackend.transaction()` (`src/norma/storage/sqlite.py`) uses `BEGIN IMMEDIATE` under `self._writer_lock`, which serializes concurrent `enqueue()` calls through `SQLiteJobQueue`. The observed failure does not require concurrency; it occurs deterministically in a single-threaded sequence.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |

- **Test file**: `repro/test_bugMC-5_queue_dedup_expired_dead.py`
- **Method**: Level 0 (`Public API`) — unmodified source, pure public APIs (`SQLiteBackend`, `SQLiteJobQueue.enqueue`, `lease`, `nack`, `get`, `stats`), covering 5/5 trials of the exact 2-attempt sequence with the public `clock=` parameter (alternating `:memory:` and file-backed SQLite databases) and 5/5 trials with the default system `time.time` clock, `job_id=None`, and file-backed SQLite databases.
- **Source modifications**: None.
- **Exact command**:
```bash
PYTHONPATH="confirmation/shared-worktree/src" \
  timeout -k 10s 60s .venv/bin/python \
  repro/test_bugMC-5_queue_dedup_expired_dead.py \
  < /dev/null 2>&1 | tee repro/MC-5.log
```
- **Decisive verbatim output** (from Bug 5.log (`repro/MC-5.log`)):
```text
[CE Trial 1 (memory)] enqueue(j2, rev=2, dedup_key='k1') at clock=3.0 returned: job_id='j1', status='leased', attempts=2/2, lease_until=3.0, payload={'doc': 'k1', 'rev': 1}
[CE Trial 1] q.get('j2')=None
[CE Trial 1] Subsequent lease(w2) returned=None; j1 after lease: status='dead', last_error='transient failure'; stats={'pending': 0, 'leased': 0, 'done': 0, 'dead': 1}
[Wall-Clock Trial 1] enqueue(rev=2, dedup_key='doc:1') after real 0.08s expiry returned: job_id='job-ce37f7e3f12c' (same as j1='job-ce37f7e3f12c'), status='leased', attempts=1/1, expired_by=0.030s, payload={'doc': 1, 'rev': 1}
[Wall-Clock Trial 1] Subsequent lease(w2) returned=None; j1 after lease: status='dead', last_error='lease expired past max_attempts'; stats={'pending': 0, 'leased': 0, 'done': 0, 'dead': 1}
SUMMARY: Public API (MC trace, clock=): 5/5 triggered
SUMMARY: Public API (default real time.time, file DB): 5/5 triggered
RESULT: BUG REPRODUCED (Level 0 — Public API)
```
- **Observed vs. expected**:
  - **Observed**: `enqueue(..., dedup_key='k1')` returns expired exhausted `j1` (`status='leased'`, `attempts=2/2`, `lease_until=3.0`), `q.get('j2')` is `None`, and the next `lease()` transitions `j1` to `'dead'` and returns `None` (`stats={'pending': 0, 'leased': 0, 'done': 0, 'dead': 1}`).
  - **Expected**: `enqueue()` treats expired rows with `attempts >= max_attempts` as dead-lettered (not active), inserts a fresh `pending` job (`j2`, `attempts=0`, `payload={'doc': 'k1', 'rev': 2}`), and the next `lease()` claims and executes `j2`.
- **Controls** (reported separately from the table above):
  - **Control A (`lease()` before `enqueue()`)**: Calling `lease()` first sweeps expired `j1` to `'dead'`; `enqueue()` then creates `j2` (`status='pending'`, `payload={'doc': 'k1', 'rev': 2}`), and the next `lease()` claims `j2` (`attempts=1`, `stats={'pending': 0, 'leased': 1, 'done': 0, 'dead': 1}`).
  - **Control B (expired lease with remaining attempts, `1/2`)**: When `j1` expires with `attempts=1 < max_attempts=2`, `enqueue()` returns `j1` and the next `lease()` reclaims `j1` (`attempts=2`, `worker='w2'`), confirming that only expired *exhausted* leases (`attempts >= max_attempts`) are dead-eligible.

### Suggested fix

Inside `SQLiteJobQueue.enqueue()`'s `BEGIN IMMEDIATE` transaction (before the deduplication `SELECT` at clean `HEAD` `src/norma/jobs/queue.py:134-144`), eagerly dead-letter any matching expired exhausted leased rows for `(queue, dedup_key)`:

```sql
UPDATE __norma_jobs
SET status = 'dead',
    lease_until = NULL,
    worker_id = NULL,
    last_error = COALESCE(last_error, 'lease expired past max_attempts'),
    updated_at = ?
WHERE queue = ?
  AND dedup_key = ?
  AND status = 'leased'
  AND lease_until IS NOT NULL
  AND lease_until <= ?
  AND attempts >= max_attempts
```

Then run the existing `SELECT ... WHERE queue = ? AND dedup_key = ? AND status IN ('pending', 'leased') LIMIT 1`. This preserves deduplication against genuinely active jobs (`pending`, unexpired `leased`, and expired-but-reclaimable `leased` with `attempts < max_attempts`) while ensuring expired exhausted rows transition cleanly to `'dead'` and never block a new `enqueue()`. (This fix was not tested, as confirmation ran against the read-only checkout.)

## Bug 6: WatermarkReplicaPusher Commits Partial Sink Batches Before SyncConflictError

**Conditions** · Requires a multi-batch stream where cursor regression occurs after at least one batch flush

**Location**: `src/norma/storage/sync_pusher.py:230-244,275`

### Impact

When `WatermarkReplicaPusher.push_stream()` rejects a multi-batch stream with `SyncConflictError` (or aborts mid-stream after at least one batch flush), every full batch already flushed to `ReplicaSink` (`SQLiteReplicaSink` or `PostgresReplicaSink`) remains **durably committed** in `__norma_replica_rows`, while `SyncStateStore` retains the unchanged pre-call watermark (`None` or the prior cursor, `rows_synced`, and `content_hash`).

Observed permanent harms for real callers (`SQLiteReplicaSink.row_count()`, `SQLiteBackend.query()` on `__norma_replica_rows`, and `SQLiteSyncStateStore.get_watermark()`):
1. **Orphaned unvalidated rows and permanent `rows_synced` drift**: After a caller aborts/discards the conflicted stream, the committed batch-1 rows survive database reopen permanently (no rollback or delete path exists on `ReplicaSink`). When a later valid stream pushes new rows, `watermark.rows_synced` permanently undercounts `sink.row_count()` (e.g., `rows_synced=1` vs `row_count=3`).
2. **Silent, unrecoverable overwrite of previously synced rows**: Because `SQLiteReplicaSink.upsert_batch()` executes `INSERT OR REPLACE` (and `PostgresReplicaSink.upsert_batch()` executes `ON CONFLICT ... DO UPDATE`), if batch 1 of a conflicted stream updates previously synced keys before a later row raises `SyncConflictError`, those valid rows are permanently overwritten in `__norma_replica_rows` while the watermark still reports the old cursor and old `content_hash`. Re-pushing the clean rows at the old cursors performs 0 sink writes (`cursor_val <= last_cursor`) and cannot restore the corrupted rows.
3. **Mid-stream exception/crash inconsistency**: The same eager per-batch commit leaves earlier batches visible in `__norma_replica_rows` ahead of an unchanged watermark if the source iterator or a subsequent batch write fails mid-stream (only if the exact same valid monotonic stream is later replayed to completion do idempotent upserts reconcile the gap).

### Trigger scenario

Configuration: `SQLiteSyncStateStore` + `SQLiteReplicaSink` (file-backed or in-memory SQLite; identical pattern on `PostgresReplicaSink`) wrapped by `WatermarkReplicaPusher(state, sink, batch_size=2)`.

1. Start from an empty watermark (`None`) and empty sink (`row_count == 0`), or from an already-synced watermark (`cursor="0002"`, `rows_synced=2`).
2. Call `pusher.push_stream("s1", iter(rows), cursor_field="cursor")` with 3 rows:
   - Row 1: `{"id": "r1", "cursor": "2"}` (buffered in `pending_batch`; `batch_max_cursor = "2"`).
   - Row 2: `{"id": "r2", "cursor": "2"}` (`len(pending_batch) == 2 >= batch_size` → immediately calls `sink.upsert_batch(...)`, committing `r1` and `r2` in a standalone transaction, and clears `pending_batch`).
   - Row 3: `{"id": "r3", "cursor": ""}` (or any cursor `< batch_max_cursor`, such as `"0003" < "0005"`).
3. Row 3 trips `cursor_val < batch_max_cursor` and raises `SyncConflictError`.
4. Close and reopen the database files: `r1` and `r2` remain durably stored in `__norma_replica_rows` (`sink.row_count("s1") == 2`), while `state.get_watermark("s1")` is still `None` (`state.write_count == 0`).

### Root cause

In `src/norma/storage/sync_pusher.py` (line numbers from uninstrumented `HEAD` `94abe9e`):

- `WatermarkReplicaPusher.push_stream()` (`src/norma/storage/sync_pusher.py:226-244`) validates cursor monotonicity one row at a time (`if batch_max_cursor and cursor_val < batch_max_cursor: raise SyncConflictError(...)` at lines `230-233`), but eagerly flushes each full batch inside the loop (`if len(pending_batch) >= self._batch_size: pushed_now += self._sink.upsert_batch(...)` at lines `237-244`) **before** reading and validating the remaining rows in the iterator.
- `SQLiteReplicaSink.upsert_batch()` (`src/norma/storage/sync_pusher.py:53-85`) and `PostgresReplicaSink.upsert_batch()` (`src/norma/storage/sync_pusher.py:134-166`) each wrap a single batch in an immediate `with self._backend.transaction() as conn:` commit (`INSERT OR REPLACE` / `ON CONFLICT ... DO UPDATE`). The `ReplicaSink` protocol (`src/norma/storage/sync_pusher.py:18-29`) exposes no staging, cross-batch transaction, rollback, or delete capability.
- `WatermarkReplicaPusher.push_stream()` persists the watermark via `self._state.set_watermark(updated)` only once after the entire stream finishes (`src/norma/storage/sync_pusher.py:275`). Consequently, any `SyncConflictError` (or mid-stream failure) raised after the first batch flush aborts before `set_watermark()`, leaving earlier batches permanently committed ahead of an unchanged watermark.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |

- **Test file**: `repro/test_bugMC-6_partial_sink_commit.py`
- **Method**: Level 0 (`Public API`) — uses only public `SQLiteBackend`, `SQLiteSyncStateStore`, `SQLiteReplicaSink`, and `WatermarkReplicaPusher.push_stream()` on file-backed SQLite databases with zero timing hacks, state injection, or source modifications.
- **Source modification**: None (read-only shared checkout; `_tla_trace` is disabled by default so runtime logic matches uninstrumented `HEAD` `94abe9e`).
- **Command**:

```bash
timeout -k 10s 60s env PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH=confirmation/shared-worktree/src \
  .venv/bin/python \
  repro/test_bugMC-6_partial_sink_commit.py < /dev/null
```

- **Decisive verbatim output**:

```text
[CE trial 0] raised SyncConflictError: stream 's1' cursor regressed: '' < '2'
[CE trial 0] before reopen: sink.batch_writes=1, state.write_count=0
[CE trial 0] after reopen: durable_wm=None, sink.row_count=2, durable_keys=['r1', 'r2']
[RESULT: CE Public API] partial commit on SyncConflictError: 10/10 trials
[CONSEQUENCE 1: permanent drift] watermark.cursor='3', watermark.rows_synced=1, sink.row_count=3, sink_keys=['r1', 'r2', 'r4']
[CONSEQUENCE 2: silent overwrite] raised SyncConflictError: stream 'docs' cursor regressed: '0003' < '0005'
[CONSEQUENCE 2: watermark unchanged] cursor='0002', rows_synced=2, hash_unchanged=True
[CONSEQUENCE 2: sink mutated] row 1 text='CORRUPTED-BY-REJECTED-STREAM', row 2 text='CORRUPTED-BY-REJECTED-STREAM'
[CONSEQUENCE 2: repush clean rows] extra_sink_writes=0, row 1 still='CORRUPTED-BY-REJECTED-STREAM'
[MID-STREAM CRASH] raised RuntimeError('simulated mid-stream read crash'): sink.row_count=2, watermark=None
[CONTROL: within first batch] sink.row_count=0, sink.batch_writes=0, watermark=None
ALL MC-6 REPRODUCTION CHECKS PASSED
```

- **Observed vs. expected**:
  - *Observed*: When `push_stream()` raises `SyncConflictError` on row 3 (after batch 1 of size 2 flushed), `sink.row_count` increases by 2 and rows `r1`, `r2` are durably persisted on disk across reopen (`durable_wm=None`, `durable_keys=['r1', 'r2']`). A subsequent valid push leaves `watermark.rows_synced=1` vs `sink.row_count=3`. When batch 1 targets existing keys, `row 1` and `row 2` are permanently overwritten with `'CORRUPTED-BY-REJECTED-STREAM'` while the watermark stays unchanged (`cursor='0002'`, `hash_unchanged=True`) and re-pushing clean rows performs `extra_sink_writes=0`.
  - *Expected*: Rejecting a stream with `SyncConflictError` must be conflict-safe (0 rows from the rejected stream committed to the replica sink, and no previously synced rows overwritten), or each committed batch must be scoped atomically with a transaction/rollback boundary before exposing rows to sink readers.
- **Negative control**: When cursor regression occurs before the first batch flush (`[CONTROL: within first batch]`, 2 rows with `batch_size=2`, matching `tests/test_postgres_and_sync.py:83-88`), `SyncConflictError` is raised with `sink.row_count=0`, `sink.batch_writes=0`, and `watermark=None`.

### Suggested fix

Not tested (read-only shared worktree). Two complementary options depending on stream size constraints:

1. **Stream-level atomic transaction on `ReplicaSink` (preferred for bounded-memory streaming)**: Extend `ReplicaSink` with an optional transactional/staged push context (e.g., `begin_stream()` / single `self._backend.transaction()` spanning all `upsert_batch()` calls in `push_stream()`), committing the sink transaction only after the entire input stream has been consumed and validated without raising `SyncConflictError` (or rolling back automatically on exception).
2. **Validate-before-flush / staged buffering**: For bounded streams (or when a sink cannot span batches in one transaction), validate cursor monotonicity across all candidate rows (or stage them in a temporary table/buffer) before committing any batch to `__norma_replica_rows`. If chunked checkpointing is desired for very large monotonic streams, advance the watermark per committed batch only *after* confirming the batch itself is valid, and document non-atomic cross-batch semantics explicitly rather than leaving unrecorded committed batches behind an unchanged watermark.

## Bug 7: WatermarkReplicaPusher Empty/Equal/Numeric Cursor Filtering Causes Infinite Re-Push and Silent Row Loss

**Location**: `src/norma/storage/sync_pusher.py:218,227-235` (also `src/norma/storage/sync_pusher.py:68,159`)

### Impact

Callers of `WatermarkReplicaPusher.push_stream()` (`src/norma/storage/sync_pusher.py:205-276`), `SyncStateStore.get_watermark()` / `list_watermarks()`, and `SQLiteReplicaSink` / `PostgresReplicaSink` suffer permanent replication accounting corruption, unbounded redundant writes, or permanent silent data loss:

1. **Empty-string cursor (`""`) — infinite re-push and permanent `rows_synced` corruption (observed)**:
   - Re-pushing an unchanged stream containing a row whose cursor is `""` re-writes that row to the sink on **every** invocation (`sink.batch_writes` grows `1 -> 2 -> 3 -> ... -> N`), breaking the documented zero-noop-write contract (`src/norma/storage/sync_pusher.py:187`: *"Guarantees 0 sink writes and 0 watermark writes when no rows exceed the stored cursor."*).
   - Because each re-push increments `updated.rows_synced = total_synced + pushed_now`, the watermark store's own no-op guard (`SQLiteSyncStateStore.set_watermark()`, `PostgresSyncStateStore.set_watermark()`, `InMemorySyncStateStore.set_watermark()`) treats the watermark as modified and executes a durable write on every call (`state.write_count` grows `1 -> 2 -> 3 -> ... -> N`).
   - The persisted `SyncWatermark.rows_synced` counter is permanently inflated (e.g., reporting `5` rows synced for a 1-row stream, or permanently reporting `3` rows synced for a 2-row stream even after a later row advances the cursor to `"0001"`). It never recovers on its own.
2. **Unchecked `str(None) -> "None"` coercion on cursor and key fields (observed)**:
   - Pushing a row with `row[cursor_field] = None` persists `watermark.cursor = "None"` without error. On every subsequent run, any valid new row with a numeric or ISO-8601 timestamp cursor (e.g., `"0001"`, `"2026-12-22T00:00:00Z"`) satisfies `cursor_val <= "None"` lexicographically (`'0'` / `'2'` < `'N'`) and is **permanently and silently skipped** (`sink.row_count()` stays `1`, no error raised).
   - Pushing rows with `row[key_field] = None` into `SQLiteReplicaSink` (`src/norma/storage/sync_pusher.py:68`) or `PostgresReplicaSink` (`src/norma/storage/sync_pusher.py:159`) coerces every `None` key to the literal string `"None"`, causing `INSERT OR REPLACE` / `ON CONFLICT DO UPDATE` to permanently overwrite earlier rows while `SyncWatermark.rows_synced` still counts every overwritten row.

### Trigger scenario

No special configuration, fault injection, or concurrency is required (the bug also triggers under concurrent pushers, as in the 10-state trace).

**Scenario A — Empty-string cursor infinite re-push:**
1. Construct `SQLiteSyncStateStore`, `SQLiteReplicaSink(..., key_field="id")`, and `WatermarkReplicaPusher(state, sink, batch_size=2)` on clean `norma` `v0.3.0` (commit `94abe9ee`).
2. Call `pusher.push_stream("s1", iter([{"id": "r1", "cursor": "", "payload": "alpha"}]), cursor_field="cursor")`.
   - Run 1 writes `r1` to the sink (`sink.batch_writes == 1`) and persists `SyncWatermark(stream_id="s1", cursor="", rows_synced=1)` (`state.write_count == 1`).
3. Call `pusher.push_stream("s1", iter([{"id": "r1", "cursor": "", "payload": "alpha"}]), cursor_field="cursor")` repeatedly with the exact same unchanged stream.
   - Run 2..N read `existing` (`cursor == ""`), treat `last_cursor = ""` as falsy, fail to skip `r1`, re-write `r1` to the sink, increment `rows_synced` (`2, 3, ..., N`), and write the watermark store again on every call.

**Scenario B — `None` cursor / key coercion:**
1. Call `pusher.push_stream("s_none_cursor", iter([{"id": "r1", "cursor": None, "payload": "null-cursor-row"}]), cursor_field="cursor")`; watermark persists `cursor = "None"`.
2. Call `pusher.push_stream("s_none_cursor", iter([{"id": "r1", "cursor": None, ...}, {"id": "r2", "cursor": "0001", ...}, {"id": "r3", "cursor": "2026-12-22T00:00:00Z", ...}]), cursor_field="cursor")`; both `"r2"` and `"r3"` are silently skipped and never reach the sink.
3. Call `pusher.push_stream("s_none_key", iter([{"id": None, "cursor": "0001", "payload": "first"}, {"id": None, "cursor": "0002", "payload": "second"}]), cursor_field="cursor")`; both rows collide on `row_key = "None"`, leaving only 1 row in the sink while `rows_synced == 2`.

### Root cause

In `src/norma/storage/sync_pusher.py` (clean `HEAD` `94abe9ee`):

1. **Sentinel conflation between "no stored watermark" and stored `cursor == ""` (`lines 218, 228-234`)**:
   - Line 218 encodes the absence of a watermark using the empty string `""`:
     ```python
     last_cursor = existing.cursor if existing is not None else ""
     ```
   - `contracts/sync-watermark-v1.schema.json:19` permits `"cursor": ""` (`"type": "string"`, no `minLength`) and `SyncWatermark` / `SyncStateStore` store and retrieve `cursor=""` without error.
   - Line 228 guards cursor filtering with truthiness (`if last_cursor`) instead of watermark existence (`if existing is not None`):
     ```python
     cursor_val = str(row[cursor_field])
     if last_cursor and cursor_val <= last_cursor:
         continue
     if batch_max_cursor and cursor_val < batch_max_cursor:
         raise SyncConflictError(...)
     ```
   - Whenever `existing is not None` and `existing.cursor == ""`, `bool(last_cursor)` is `False`, so the skip condition is bypassed completely. Every `""`-cursor row is pushed again, `pushed_now > 0`, and line 273 computes `rows_synced = total_synced + pushed_now`, which also defeats `SQLiteSyncStateStore.set_watermark()`'s no-op check (`src/norma/storage/sync_state.py:78-85`).
2. **Unchecked `str(...)` coercion on `None` (`lines 68, 159, 227`)**:
   - `cursor_val = str(row[cursor_field])` (line 227) and `str(row[self._key_field])` (`SQLiteReplicaSink.upsert_batch` line 68; `PostgresReplicaSink.upsert_batch` line 159) never check `is None` (or reject empty/null values), silently converting `None` into the literal string `"None"`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |

- **Test path**: `repro/test_bugMC-7_empty_cursor_repush.py`
- **Source modifications**: None (pure Level 0 public API against unmodified logic in `shared-worktree/src`).
- **Exact command**:
  ```bash
  timeout -k 10s 60s env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src .venv/bin/python repro/test_bugMC-7_empty_cursor_repush.py < /dev/null 2>&1 | tee repro/MC-7.log
  ```
- **Decisive verbatim output**:
  ```text
  [MC-7 trial 1/10] triggered=True final_cursor='' final_rows_synced=5 sink_batch_writes=5 state_write_count=5 sink_row_count=1
  [MC-7 summary] Public API empty-cursor re-push reproduced: 10/10
  [MC-7 empty-cursor advance] wm1=(cursor='', rows_synced=1) wm2=(cursor='0001', rows_synced=3) persisted_rows_synced=3 sink.row_count=2 sink.batch_writes=2
  [MC-7 empty-cursor run 1] cursor='' rows_synced=1 sink.batch_writes=1 state.write_count=1 sink.row_count=1
  [MC-7 empty-cursor run 2] cursor='' rows_synced=2 sink.batch_writes=2 state.write_count=2 sink.row_count=1
  [MC-7 empty-cursor run 3] cursor='' rows_synced=3 sink.batch_writes=3 state.write_count=3 sink.row_count=1
  [MC-7 empty-cursor run 4] cursor='' rows_synced=4 sink.batch_writes=4 state.write_count=4 sink.row_count=1
  [MC-7 empty-cursor run 5] cursor='' rows_synced=5 sink.batch_writes=5 state.write_count=5 sink.row_count=1
  [MC-7 in-memory store] cursor='' rows_synced=3 sink.batch_writes=3 state.write_count=3
  [MC-7 None cursor] wm1=(cursor='None', rows_synced=1) wm2=(cursor='None', rows_synced=1) sink.row_count=1 sink.batch_writes=1
  [MC-7 None key] rows_synced=2 sink.row_count=1 stored_keys=['None']
  ```
- **Observed vs. expected**:
  - **Empty cursor (5 identical calls on 1 row)**: Observed `sink.batch_writes=5`, `state.write_count=5`, `rows_synced=5`. Expected `sink.batch_writes=1`, `state.write_count=1`, `rows_synced=1` (0 sink writes and 0 watermark writes on calls 2–5).
  - **Empty cursor followed by `"0001"` (2 distinct rows)**: Observed `persisted_rows_synced=3` while `sink.row_count=2`. Expected `persisted_rows_synced=2`.
  - **`cursor=None` followed by `"0001"` and `"2026-12-22T00:00:00Z"`**: Observed `wm2.cursor='None'`, `wm2.rows_synced=1`, `sink.row_count=1` (both valid rows silently lost). Expected fail-closed validation error on `None` cursor rather than persisting `"None"`.
  - **`id=None` on two distinct rows**: Observed `wm.rows_synced=2`, `sink.row_count=1`, `stored_keys=['None']` (first row silently overwritten). Expected fail-closed validation error on `None` key.
- **Negative control** (`test_control_nonempty_cursor_is_idempotent`, not counted in the table above):
  ```text
  [MC-7 control non-empty cursor] cursor='0001' rows_synced=1 sink.batch_writes=1 state.write_count=1 sink.row_count=1
  ```
  With a non-empty string cursor `"0001"`, 5 identical calls perform exactly 1 sink write and 1 watermark write, confirming the defect is specifically caused by the falsy `""` sentinel check and unchecked coercion.

### Suggested fix

Not yet tested (shared worktree is read-only):

1. In `WatermarkReplicaPusher.push_stream()` (`src/norma/storage/sync_pusher.py:218-235`), separate watermark presence from empty string using `str | None` instead of `""` as the absent sentinel:
   - `last_cursor: str | None = existing.cursor if existing is not None else None`
   - `batch_max_cursor: str | None = last_cursor`
   - Filter with `if last_cursor is not None and cursor_val <= last_cursor: continue` and check monotonicity with `if batch_max_cursor is not None and cursor_val < batch_max_cursor: raise SyncConflictError(...)`.
   - Validate `raw_cursor = row[cursor_field]`: reject `None` (raising `ValueError`) rather than silently coercing `str(None)` to `"None"` (and if empty-string cursors are meant to be disallowed for streams, reject `cursor_val == ""` explicitly rather than accepting and endlessly re-pushing them).
2. In `SQLiteReplicaSink.upsert_batch()` (`src/norma/storage/sync_pusher.py:68`) and `PostgresReplicaSink.upsert_batch()` (`src/norma/storage/sync_pusher.py:159`), validate that `row[self._key_field]` is not `None` (and non-empty if required by key semantics) before calling `str(...)`, failing closed with `ValueError`.

## Bug 8: SyncStateStore Read-Outside-Transaction Allows Concurrent Watermark Regression and Breaks Zero-Write Idempotency

**Location**: `src/norma/storage/sync_state.py:70-108`, `src/norma/storage/postgres.py:285-327`

### Impact

When two threads or processes concurrently update the same `(tenant_id, namespace, stream_id)` watermark through `SQLiteSyncStateStore.set_watermark()`, `PostgresSyncStateStore.set_watermark()`, or `WatermarkReplicaPusher.push_stream()`:

1. **Observed live harm — broken zero-write no-op idempotency**: Concurrent calls writing the exact same logical watermark both return `True` ("stored state changed") and execute two durable database write transactions (`write_count == 2` instead of `1`), violating the zero-write no-op idempotency contract.
2. **Observed live harm — permanent durable watermark regression and spurious re-pushes**: When a slower pusher finishes after a newer watermark was already durably committed, its stale `set_watermark()` call unconditionally overwrites the durable watermark backwards (for example, `cursor="0009", rows_synced=2` overwritten to `cursor="0002", rows_synced=1`, persisting across database reopen). Any direct `get_watermark()` consumer observes the regressed watermark permanently, and any subsequent `WatermarkReplicaPusher.push_stream()` call on the unchanged stream observes `last_cursor="0002"`, re-pushes already-synced rows to `ReplicaSink.upsert_batch()` (`extra_sink_writes=1`), and performs an extra watermark write (`extra_wm_writes=1`).
3. **Conditional consequence**: If a subsequent push only delivers incremental delta rows after `"0009"`, `rows_synced` is computed from the regressed `total_synced` value and remains permanently under-counted; in PostgreSQL (`PostgresSyncStateStore`), where `PostgresBackend.capabilities()` explicitly declares `supports_concurrent_writers=True`, the identical read-outside-transaction pattern and unguarded `ON CONFLICT ... DO UPDATE` affect concurrent writers across pooled connections.

No downstream mechanism masks or rolls back these writes or the regressed watermark.

### Trigger scenario

Prerequisites: A shared file-backed WAL `SQLiteBackend` (default configuration) with `SQLiteSyncStateStore` (or `PostgresBackend` with `PostgresSyncStateStore`) accessed concurrently by two threads or processes for the same `(tenant_id, namespace, stream_id)`.

#### Path A — Duplicate durable watermark write on identical logical state

| Step | Pusher / Thread 1 | Pusher / Thread 2 | Durable `__norma_sync_state` |
|---|---|---|---|
| 1 | Calls `push_stream("s1", [{"id": "r1", "seq": "2"}])` (or `set_watermark(wm)`) | Calls `push_stream("s1", [{"id": "r1", "seq": "2"}])` (or `set_watermark(wm)`) | absent |
| 2 | Calls `get_watermark("s1")` outside transaction → `None` | — | absent |
| 3 | — | Calls `get_watermark("s1")` outside transaction → `None` | absent |
| 4 | Enters `transaction()`, executes `INSERT OR REPLACE` (`cursor="2", rows_synced=1`), commits, `write_count = 1`, returns `True` | — | `("2", 1)`, `write_count = 1` |
| 5 | — | Enters `transaction()`, unconditionally executes `INSERT OR REPLACE` (`cursor="2", rows_synced=1`), commits, `write_count = 2`, returns `True` | `("2", 1)`, `write_count = 2` |

#### Path B — Concurrent watermark regression and downstream re-push

| Step | Pusher 1 (older snapshot) | Pusher 2 (newer snapshot) | Durable `__norma_sync_state` |
|---|---|---|---|
| 1 | Calls `push_stream("docs", [r1("0002")])`; reads `last_cursor=""` | Calls `push_stream("docs", [r1("0002"), r2("0009")])`; reads `last_cursor=""` | absent |
| 2 | — | Flushes `[r1, r2]` to sink; commits watermark `cursor="0009", rows_synced=2` | `("0009", 2)` |
| 3 | Flushes `[r1]` to sink; calls `set_watermark(cursor="0002", rows_synced=1)` | — | `("0009", 2)` |
| 4 | `get_watermark()` returns `("0009", 2)` != `("0002", 1)` → executes unconditional `INSERT OR REPLACE` | — | **regressed to `("0002", 1)`** |
| 5 | Subsequent `push_stream("docs", [r1("0002"), r2("0009")])` reads `last_cursor="0002"` and re-pushes already-synced `r2` (`extra_sink_writes=1`, `extra_wm_writes=1`) | — | `("0009", 2)` (after redundant sink + watermark writes) |

### Root cause

Both `SQLiteSyncStateStore.set_watermark()` (`src/norma/storage/sync_state.py:70-108` in `HEAD`, lines `87-142` in the trace-instrumented checkout) and `PostgresSyncStateStore.set_watermark()` (`src/norma/storage/postgres.py:285-327`) have two interacting defects:

1. **Check-then-write outside the write transaction (TOCTOU)**:
   - In `SQLiteSyncStateStore.set_watermark()`, lines 73–77 invoke `self.get_watermark(...)`, which calls `self._backend.query(...)` (`src/norma/storage/sqlite.py:216-232`) **before** entering `with self._backend.transaction() as conn:` (line 87). For file-backed SQLite databases, `query()` checks out a read-only connection from `_reader_pool` without acquiring `_writer_lock`; even for `:memory:`, `_writer_lock` is released when `query()` returns. Thus two concurrent callers can both observe the same stale row before either acquires `BEGIN IMMEDIATE`.
   - In `PostgresSyncStateStore.set_watermark()`, lines 287–291 call `self.get_watermark(...)` (`self._backend.query(...)` on one pooled connection) and lines 300–325 call `self._backend.execute(...)` on a separate pooled connection without wrapping the read-check-write in a transaction or row lock.
2. **Equality-only guard and unconditional upsert**:
   - Lines 78–85 (`sync_state.py`) and lines 292–299 (`postgres.py`) skip the write only when `(cursor, content_hash, rows_synced, metadata_json)` are strictly equal; they never reject a regressed cursor (`watermark.cursor < existing.cursor`).
   - Lines 88–106 (`sync_state.py`) execute an unconditional `INSERT OR REPLACE INTO __norma_sync_state(...)`, and lines 300–325 (`postgres.py`) execute an unconditional `INSERT INTO ... ON CONFLICT(tenant_id, namespace, stream_id) DO UPDATE SET ...` with no `WHERE` clause. Any concurrent or out-of-order writer that passed the outside-transaction check unconditionally overwrites the row and increments `self.write_count`.
3. **No cross-call serialization in `WatermarkReplicaPusher.push_stream()`**:
   - `src/norma/storage/sync_pusher.py:205-276` snapshots `existing` at line 213, checks monotonicity only within its own input iterator (lines 230–233), and writes `updated` at line 275 without coordinating concurrent pushers.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/20 |
| Public API | 18/20 |
| Public API | 18/20 |
| Controlled timing | 5/5 |

*(Rows correspond respectively to: Level 0A concurrent identical `WatermarkReplicaPusher.push_stream`, Level 0B concurrent identical `SQLiteSyncStateStore.set_watermark`, Level 0C concurrent `WatermarkReplicaPusher.push_stream` regression, and Level 1A deterministic slow-iterator concurrent regression + downstream re-push.)*

- **Test path**: `repro/test_bugMC-8_sync_watermark_toctou.py`
- **Source modifications**: None (runs unmodified public APIs without enabling `_tla_trace` hooks).
- **Command**:

```bash
timeout -k 10s 2m .venv/bin/python repro/test_bugMC-8_sync_watermark_toctou.py < /dev/null | tee repro/MC-8.log
```

- **Decisive verbatim output** (from Bug 8.log (`repro/MC-8.log`)):

```text
=== LEVEL 0A (Public API): Concurrent Identical WatermarkReplicaPusher (20 trials) ===
LEVEL 0A RESULT: triggered 3/20 trials
  Sample violation: trial=1: durable_cursor='2', durable_rows_synced=1, store.write_count=2 (expected 1), sink.batch_writes=2

=== LEVEL 0B (Public API): Concurrent Identical SQLiteSyncStateStore.set_watermark (20 trials) ===
LEVEL 0B RESULT: triggered 18/20 trials
  Sample violation: trial=2: set_watermark returns=[True, True] (expected one True, one False), store.write_count=2 (expected 1)

=== LEVEL 0C (Public API): Concurrent Watermark Regression (20 trials) ===
LEVEL 0C RESULT: triggered 18/20 trials
  Sample violation: trial=1: durable watermark regressed to cursor='0002', rows_synced=1 (expected '0009', rows_synced=2); subsequent push_stream re-pushed already-synced rows: sink_delta=1, wm_write_delta=1, recovered_cursor='0009'

=== LEVEL 1A (Controlled timing): Concurrent Watermark Regression & Downstream Re-Push (5 trials) ===
LEVEL 1A RESULT: triggered 5/5 trials
  Sample violation: trial=1: P2 committed cursor='0009' (rows_synced=2); P1 overwrote durable watermark backwards to cursor='0002' (rows_synced=1), confirmed after DB reopen (cursor='0002'); subsequent push_stream on unchanged stream performed extra_sink_writes=1, extra_wm_writes=1 (expected 0/0), final_cursor='0009'
```

- **Observed vs. expected**:
  - *Observed*: Concurrent identical `set_watermark()` / `push_stream()` calls both return `True` and record `store.write_count == 2` (2 durable write transactions); concurrent out-of-order `push_stream()` calls permanently regress the durable watermark from `('0009', 2)` to `('0002', 1)`, causing a subsequent `push_stream()` on the unchanged stream to re-push already-synced row `r2` (`extra_sink_writes=1, extra_wm_writes=1`).
  - *Expected*: At most one caller writes an unchanged watermark (`returns=[True, False]`, `store.write_count == 1`), a stale cursor never overwrites a newer durable watermark (either no-op returning `False` or raising `SyncConflictError`), and a subsequent `push_stream()` on unchanged rows performs `0` sink writes and `0` watermark writes.
- **Negative control (sequential public API)**:

```text
=== NEGATIVE CONTROL (Sequential Public API) ===
CONTROL PASS: sequential push_stream x2 + set_watermark(same) -> cursor='0009', rows_synced=2, sink.batch_writes=1, store.write_count=1, dup_direct=False
```

### Suggested fix

1. **`SQLiteSyncStateStore.set_watermark()`** (`src/norma/storage/sync_state.py:70-108`):
   - Move the read-check-write inside `with self._backend.transaction() as conn:` (which acquires `_writer_lock` and `BEGIN IMMEDIATE`), OR replace the two-step read + `INSERT OR REPLACE` with a single atomic conditional upsert inside the transaction:
     - Query the existing row using `conn.execute("SELECT ... FROM __norma_sync_state WHERE tenant_id = ? AND namespace = ? AND stream_id = ?", ...)` **inside** `with self._backend.transaction() as conn:`.
     - If `existing` is unchanged, return `False` without executing any write.
     - If `existing.cursor` is strictly ahead of `watermark.cursor` (regression), either reject with `SyncConflictError` (or treat as stale no-op returning `False`, matching the intended monotonicity policy — note `SyncConflictError`'s docstring explicitly covers a "conflicting or regressed watermark").
     - Perform `self.write_count += 1` inside the serialized transaction block only when a write actually committed.
2. **`PostgresSyncStateStore.set_watermark()`** (`src/norma/storage/postgres.py:285-327`):
   - Execute a single atomic `INSERT INTO ... ON CONFLICT(tenant_id, namespace, stream_id) DO UPDATE SET ... WHERE ...` (using `IS DISTINCT FROM` for zero-write idempotency and `EXCLUDED.cursor >= {table}.cursor` — or `SELECT ... FOR UPDATE` inside `self._backend.transaction()` if raising `SyncConflictError` on regression), and check `rowcount > 0` before incrementing `self.write_count` and returning `True`.

*(Not tested: the shared confirmation checkout is read-only.)*

## Bug 9: ContentAddressedBlobStore Fast-Path and Publication Violate Integrity and Crash Durability

**Conditions** · Requires pre-existing on-disk corruption, a directory, or a dangling symlink at the blob path

**Location**: `src/norma/blobs/store.py:121-147`, `go/blobs/store.go:132-174`, `rust/crates/norma-core/src/blobs.rs:313-353`, `typescript/src/blobs.ts:103,110-149,186-190`

### Impact

Across all four `norma` language implementations (Python, Go, Rust, and TypeScript), `ContentAddressedBlobStore.put(data)` silently reports success (`BlobMeta` with `created=False` and `size_bytes=len(data)`) whenever the destination path `objects/<sha[:2]>/<sha>` is already occupied by a corrupted file, a directory, or a dangling symlink:

1. **Corrupted existing blob left permanently unhealed**: Immediately after `put(data)` succeeds, `get(digest, verify=True)` raises `BlobCorruptionError` / `ErrBlobCorruption` / `NormaError::BlobCorruption`, `get(digest, verify=False)` silently returns the corrupted bytes (with mismatched content and length), and `verify_all()` continues reporting the digest as corrupted. Because `ContentAddressedBlobStore` has no `delete()` or repair API in any language, callers cannot recover a corrupted digest slot through the public store interface—even when re-ingesting the known-good payload.
2. **Silent write drop on non-file `EEXIST` obstructions**: When a directory or dangling symlink occupies `objects/<sha[:2]>/<sha>`, `put(data)` writes and fsyncs a staging file, swallows `EEXIST` from `link()`, deletes the staging file, and returns success (`created=False`). Immediately afterwards, `exists(digest)` returns `false` and `get(digest, verify=True|False)` fails with `FileNotFoundError` / `IsADirectoryError` / `ENOENT` / `EISDIR`.
3. **Uncaught `ENOENT` crash in TypeScript enumeration**: In TypeScript, a dangling symlink inside a shard directory causes `listHashes()` and `verifyAll()` to crash with an unhandled `ENOENT` from `statSync()`, and `exists()`/`put()` have a `existsSync()` -> `statSync()` TOCTOU window that throws `ENOENT` on concurrent deletion.

*(Note: Omitted parent/shard directory `fsync` after `link`/`rename` and Go `AtomicWriteFile` calling `tmp.Chmod(perm)` after `tmp.Sync()` at `src/norma/blobs/store.py:47-49` and `go/jobs/atomic.go:32-47` are conditional power-loss durability issues outside what the runtime test below directly exercises.)*

### Trigger scenario

#### Scenario A — Corrupted on-disk blob (fast path)
1. Initialize `ContentAddressedBlobStore(root, fsync=True)` in Python, Go, Rust, or TypeScript and store `payload = b"immutable norma evidence payload"` (`digest = bfe7bc5e...9c2`).
2. On-disk storage corruption (bit rot, partial copy/restore, or external modification) alters the bytes at `objects/bf/bfe7bc5e...9c2` to `b"CORRUPTED"`.
3. A caller invokes `store.put(payload)` (either idempotent re-ingestion or attempted repair after `verify_all()` / `BlobCorruptionError`).
4. `put()` sees `dest` exists as a regular file, returns `Ok(BlobMeta{sha256: digest, size_bytes: 32, created: false})` without verifying its SHA-256 digest, and leaves `b"CORRUPTED"` on disk.
5. Subsequent `store.get(digest, verify=True)` fails with corruption error; `store.get(digest, verify=False)` returns `b"CORRUPTED"`; `store.verify_all()` still reports `[digest]`.

#### Scenario B — Directory or dangling symlink obstruction (`EEXIST` swallow)
1. A directory or dangling symlink exists at `objects/bf/bfe7bc5e...9c2`.
2. A caller invokes `store.put(payload)`.
3. The fast-path `is_file()` / `!info.IsDir()` check returns `false`; the slow path stages `payload` to a temp file, calls `link(staging, dest)`, receives `EEXIST`, swallows `EEXIST`, unlinks the staging file, and returns `Ok(BlobMeta{sha256: digest, size_bytes: 32, created: false})`.
4. Subsequent `store.exists(digest)` returns `false`, `store.get(digest, ...)` fails with `ENOENT`/`EISDIR`, and in TypeScript `store.listHashes()` / `store.verifyAll()` crashes with `ENOENT` on the dangling symlink.

### Root cause

All four implementations share the same two defects in `ContentAddressedBlobStore.put()` (line numbers reference uninstrumented `HEAD` `94abe9e`):

1. **Unverified fast path**:
   - Python `src/norma/blobs/store.py`: `if dest.is_file(): return BlobMeta(...)` checks only existence as a regular file, never verifying `sha256_file(dest) == digest`.
   - Go `go/blobs/store.go`: `if info, statErr := os.Stat(dest); statErr == nil && !info.IsDir() { return BlobMeta{...}, nil }`.
   - Rust `rust/crates/norma-core/src/blobs.rs`: `if dest.is_file() { return Ok(BlobMeta { ... }); }`.
   - TypeScript `typescript/src/blobs.ts`: `if (existsSync(dest) && statSync(dest).isFile()) { return { ... }; }`.
2. **Blind `EEXIST` swallowing on `hard_link`**:
   - Python `src/norma/blobs/store.py:141-145`: `except FileExistsError: created = False`
   - Go `go/blobs/store.go:169-173`: `else if !errors.Is(linkErr, os.ErrExist) { return BlobMeta{}, linkErr }`
   - Rust `rust/crates/norma-core/src/blobs.rs:345-352`: `Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => false`
   - TypeScript `typescript/src/blobs.ts:134-142`: `if (code !== "EEXIST") { throw err; } created = false;`
   Because `link()` fails with `EEXIST` whenever `dest` already exists as *any* directory entry—including a directory, a dangling symlink (since `link` does not follow the target), or a concurrently placed corrupted file—swallowing `EEXIST` without verifying `dest` turns an obstruction or corruption into a silent success.
3. **TypeScript unguarded `statSync`**:
   - `typescript/src/blobs.ts:103,110,186,190` calls `statSync()` without catching `ENOENT`; on a dangling symlink (or concurrently removed entry), `statSync()` throws instead of treating the entry as non-regular/absent.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/20 |
| Controlled timing | 0/5 |
| State injection | 20/20 |

- **Test file**: `repro/test_bugMC-9_blob_integrity.py`
- **Source modifications**: None (ran read-only against `confirmation/shared-worktree`).
- **Command**:
```bash
timeout -k 10s 5m env PYTHONDONTWRITEBYTECODE=1 python3 repro/test_bugMC-9_blob_integrity.py < /dev/null 2>&1 | tee confirmation/MC-9/repro.log
```
- **Decisive verbatim output**:
```text
Level 0 (Public API, Python): 0/20 triggered
Level 1 (Controlled timing, Python): 0/5 triggered
Level 2 (State injection, Python): 5/5 triggered
[Python] Case 2a (corrupt_file fast-path): put() returned Ok(created=False, size_bytes=32); get(verify=True) raised BlobCorruptionError(blob 'bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2' failed integrity check (actual sha256=a7f0f1d4185f5309ceec602e0291542d157382e0c5e42ac305cc3dc933b89639)); get(verify=False) returned b'CORRUPTED' (len=9); verify_all()=['bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2']; permanent_after_2nd_put=True
[Python] Case 2b (dir EEXIST swallow): put() returned Ok(created=False); exists()=False; get(verify=True) raised FileNotFoundError: blob not found: bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2
[Python] Case 2c (dangling symlink EEXIST swallow): put() returned Ok(created=False); exists()=False; get(verify=True) raised FileNotFoundError: blob not found: bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2
Level 2 (State injection, Go): 5/5 triggered
[Go] Case 2a (corrupt_file fast-path): Put() returned Ok(Created=false, SizeBytes=32); Get(true) err=blob integrity verification failed: blob "bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2" actual sha256=a7f0f1d4185f5309ceec602e0291542d157382e0c5e42ac305cc3dc933b89639; Get(false)="CORRUPTED"; VerifyAll=[bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2]
[Go] Case 2b (dir EEXIST swallow): Put() returned Ok(Created=false); Exists=false; Get(true) err=read .../cas_dir/objects/bf/bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2: is a directory
[Go] Case 2c (dangling symlink EEXIST swallow): Put() returned Ok(Created=false); Exists=false; Get(true) err=open .../cas_symlink/objects/bf/bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2: no such file or directory
Level 2 (State injection, Rust): 5/5 triggered
[Rust] Case 2a (corrupt_file fast-path): put() returned Ok(created=false, size_bytes=32); get(true) Err(BlobCorruption(blob 'bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2' failed integrity check (actual sha256=a7f0f1d4185f5309ceec602e0291542d157382e0c5e42ac305cc3dc933b89639))); get(false)="CORRUPTED"; verify_all=["bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2"]
[Rust] Case 2b (dir EEXIST swallow): put() returned Ok(created=false); exists=false; get(true) Err=io error: Is a directory (os error 21)
[Rust] Case 2c (dangling symlink EEXIST swallow): put() returned Ok(created=false); exists=false; get(true) Err=io error: No such file or directory (os error 2)
Level 2 (State injection, TypeScript): 5/5 triggered
[TypeScript] Case 2a (corrupt_file fast-path): put() returned Ok(created=false, sizeBytes=32); get(true) threw BlobCorruptionError(blob 'bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2' failed integrity check (actual sha256=a7f0f1d4185f5309ceec602e0291542d157382e0c5e42ac305cc3dc933b89639)); get(false)="CORRUPTED"; verifyAll=["bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2"]
[TypeScript] Case 2b (dir EEXIST swallow): put() returned Ok(created=false); exists=false; get(true) threw Error: EISDIR: illegal operation on a directory, read
[TypeScript] Case 2c (dangling symlink EEXIST swallow + listHashes ENOENT): put() returned Ok(created=false); exists=false; get(true) threw Error: ENOENT: no such file or directory, open '.../cas_symlink/objects/bf/bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2'; listHashes() threw Error: ENOENT: no such file or directory, stat '.../cas_symlink/objects/bf/bfe7bc5e4114771275ca20f4d7ae740ec3310b7edccba5e222b862d8c996d9c2'
SUMMARY: Level 2 State injection = 20/20 across Python/Go/Rust/TypeScript
```
- **Observed vs expected**: Expected `put()` to fail closed with `BlobCorruptionError` / I/O error (or atomically heal corrupted regular files via verified `replace`), so that a successful `put(payload)` guarantees `exists(digest) == True` and `get(digest)` returns `payload`. Observed `put()` returning `Ok(created=false, size_bytes=32)` in all four languages while `get(verify=True)` fails, `get(verify=False)` returns `b"CORRUPTED"`, `exists()` returns `false` for non-file obstructions, and TypeScript `listHashes()` throws `ENOENT`.
- **Negative control**: On an uncorrupted blob (`[Control] Valid blob duplicate put(): created=(True -> False), get(verify=True)==PAYLOAD, get(verify=False)==PAYLOAD, verify_all()==[]`), duplicate `put()` succeeds cleanly and reads back exact bytes.

### Suggested fix

Across Python (`src/norma/blobs/store.py`), Go (`go/blobs/store.go`), Rust (`rust/crates/norma-core/src/blobs.rs`), and TypeScript (`typescript/src/blobs.ts`):

1. **Verify existing files on the fast path** (or fail closed / atomically self-heal): check `lstat` (do not silently accept symlinks as regular stored objects) and verify `sha256_file(dest) == digest` before returning `created=False`; if the digest mismatches, either raise `BlobCorruptionError` (strict fail-closed) or atomically replace `dest` with the fsynced staging file via `os.replace` / `os.Rename` / `fs::rename` / `renameSync`.
2. **Validate `dest` on `link()` `EEXIST`**: when `hard_link(staging, dest)` fails with `EEXIST`, inspect `lstat(dest)` and verify it is a regular file whose SHA-256 equals `digest`; otherwise fail with an explicit corruption or I/O error (or heal corrupted regular files via atomic rename).
3. **Guard `statSync` in TypeScript**: wrap `statSync` / use `lstatSync` in `exists()`, `put()`, and `listHashes()` catching `ENOENT` so dangling symlinks or concurrent removals do not crash enumeration.

*(Not tested.)*

## Bug 10: Rust and TypeScript Deterministic Temp Filenames Collide With EEXIST

**Conditions** · Rust atomic file writes mask collisions until thirty-three concurrent same-ID writers exhaust retries

**Location**: `rust/crates/norma-core/src/blobs.rs:17,325-330`; `typescript/src/blobs.ts:28,123-125`; `typescript/src/jobs.ts:159,165-167`; `rust/crates/norma-core/src/jobs.rs:12,247-263`

### Impact

Legitimate concurrent callers of TypeScript `ContentAddressedBlobStore.put()`, TypeScript `atomicWriteFile()` / `dumpEnvelope()`, and Rust `ContentAddressedBlobStore::put()` fail with `EEXIST` / `AlreadyExists` when writers share a PID (Node.js `worker_threads` within one process, or multiple containers running as PID 1 on a shared volume) or when a restarted process reuses a PID after a crash left an orphan staging file on disk.

- **Observed harm (immediate write loss)**: When two concurrent writers publish distinct payloads in the same 2-hex SHA-256 shard (`put()`) or write distinct target files in the same directory (`atomicWriteFile()` / `dumpEnvelope()`), the losing call throws/returns `EEXIST` / `AlreadyExists` and its blob or target file is never created on disk (`exists=false` / `failedTargetExists=false`). No internal retry or recovery mechanism resolves the failure.
- **Observed harm (persistent post-crash restart failure)**: After a `SIGKILL` crash leaves an uncleaned `.blob-1-0` staging file, every subsequent container restart running as PID 1 deterministically hits `AlreadyExists` on its first `put()` into that shard (observed across consecutive restarts), creating a crash loop if unhandled at startup until the hidden staging file is manually removed.
- **Bounded-retry variant**: Rust `atomic_write_bytes()` (and its callers `atomic_write_text()` / `Envelope::dump()`) includes a 32-retry loop that masks a 2-writer shared-PID collision (`0/5`), but still fails with `AlreadyExists` once 33+ concurrent same-PID writers (observed at 36 writers: `5/5`) or 33 diagonal orphan files exhaust `attempt < 32`.

### Trigger scenario

1. **TypeScript `node:worker_threads` (same process, shared `process.pid`)**:
   1. Two `worker_threads` workers start in the same Node.js process (both observe the same `process.pid`, while each isolate initializes module-local `blobTmpSeq = 0` and `tempCounter = 0`).
   2. Both workers concurrently call `store.put(payloadA)` and `store.put(payloadB)` for the same payload or for two distinct payloads sharing a 2-hex SHA-256 shard prefix (or call `atomicWriteFile()` / `dumpEnvelope()` for two distinct target paths in the same directory).
   3. Worker 1 increments its counter to `1` and creates `.blob-<pid>-1` (or `.norma-tmp-<pid>-1`) via `openSync(..., "wx", 0o644)`.
   4. Worker 2 increments its independent counter to `1`, attempts `openSync(..., "wx", 0o644)` on the exact same path, and throws `EEXIST`.
2. **Rust multi-container shared PID (`unshare -Urpf`, PID 1) or post-crash PID reuse**:
   1. Two Rust processes in separate PID namespaces (both `std::process::id() == 1`, each starting with `BLOB_TMP_SEQ = 0`) mount the same blob store directory and concurrently call `ContentAddressedBlobStore::put()` for payloads in the same 2-hex shard.
   2. Process 1 creates `.blob-1-0` via `OpenOptions::new().write(true).create_new(true).open(&staging)`.
   3. Process 2 computes `.blob-1-0`, fails with `AlreadyExists`, and returns `Err(NormaError::Io(...))` without retrying.
   4. Equivalently, if a PID-1 process is killed with `SIGKILL` after creating `.blob-1-0` and before unlinking it, every subsequent PID-1 restart fails on `.blob-1-0` with `AlreadyExists`.

### Root cause

In HEAD (`94abe9e`), Rust and TypeScript hand-roll deterministic temp filenames from `(pid, process/isolate-local sequence counter)` with `O_CREAT | O_EXCL` (`create_new(true)` / `"wx"`), unlike the Python (`tempfile.mkstemp`) and Go (`os.CreateTemp`) implementations in the same repository:

- `rust/crates/norma-core/src/blobs.rs:17-18` and `put()` (`HEAD` lines `325-330`; instrumented worktree lines `350-381`): `BLOB_TMP_SEQ` starts at `0`, formats `.blob-{pid}-{seq}`, and opens with `.create_new(true)` with no entropy and no `AlreadyExists` retry loop.
- `typescript/src/blobs.ts:34` (`HEAD` lines `28, 123-125`; worktree lines `34, 143-157`): `let blobTmpSeq = 0` is per-V8-isolate (not shared across `node:worker_threads`), formats `.blob-${process.pid}-${blobTmpSeq}`, and calls `openSync(staging, "wx", 0o644)` with no `threadId`, no randomness (even though `node:crypto` is already imported), and no `EEXIST` retry loop.
- `typescript/src/jobs.ts:202-210` (`HEAD` lines `159, 165-167`; worktree lines `202, 208-210`): `let tempCounter = 0` has the exact same per-isolate deterministic `.norma-tmp-${process.pid}-${tempCounter}` + `"wx"` defect, which also breaks `dumpEnvelope()` (`typescript/src/blobs.ts:358-361`, `HEAD` lines `308-311`).
- `rust/crates/norma-core/src/jobs.rs:309-325` (`HEAD` lines `12, 247-263`; worktree lines `13, 309-325`): `atomic_write_bytes()` retries `AlreadyExists` while `attempt < 32`, but still uses a deterministic `(pid, seq, attempt)` tuple without entropy, so concurrent same-PID writers walk the identical diagonal `.norma-tmp-{pid}-0-0`, `-1-1`, ..., `-32-32` and fail once 33 writers collide simultaneously.

The fast-path destination existence check (`dest.is_file()` / `existsSync(dest)`) and `hard_link`/`linkSync` `EEXIST` handling do not prevent temp-file collisions because writers pass the fast-path check concurrently (or write distinct digests/files) and fail at `open`/`openSync` before publication.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |
| Public API | 10/10 |
| Public API | 10/10 |
| Public API | 9/10 |
| Public API | 6/10 |
| Public API | 5/5 |
| Public API | 0/5 |
| Public API | 5/5 |

Row order above corresponds to Batches 1, 2, 3-atomic, 3-envelope, 4, 5, 6a, and 6b below (all Level 0 pure public API with zero source modifications, zero failpoints, and `NORMA_TLA_TRACE` unset).

- **Test file**: `repro/test_bugMC-10_temp_collision.sh`
- **Full captured log**: `confirmation/MC-10/repro.log`
- **Exact command**:
  ```bash
  timeout -k 10s 5m repro/test_bugMC-10_temp_collision.sh < /dev/null 2>&1 | tee confirmation/MC-10/repro.log
  ```
- **Decisive verbatim output**:
  ```text
  [Batch 1] TS ContentAddressedBlobStore.put (worker_threads, same payload): 10/10 EEXIST
    Sample: w1={"ok":false,"slot":1,"pid":127552,"code":"EEXIST","message":"EEXIST: file already exists, open '<local-path>'"}
            w2={"ok":true,"slot":2,"pid":127552,"sha256":"8b354c12a57880500d2aba635fb22e87aeee0bc3e743b425d427af27222bd308","created":true}
  [Batch 2] TS ContentAddressedBlobStore.put (worker_threads, distinct same-shard blobs): 10/10 EEXIST (10/10 failed blobs permanently absent)
    Sample (shard=13): w1={"ok":true,"slot":1,"pid":127552,"sha256":"134f29e17ed1b000595c6e8ed2279cbb81c5efec32cc84f1a38acf3ab44b767d","created":true}
            w2={"ok":false,"slot":2,"pid":127552,"code":"EEXIST","message":"EEXIST: file already exists, open '<local-path>'"}
            failedSha=13102a0a59fed6071d6faf233bf6cbe2d9bd73b25046d22ac5d3beb465e34f33 exists=false
  [Batch 3-atomic] TS atomicWriteFile (worker_threads, distinct targets same dir): 10/10 EEXIST (10/10 target files never created)
    Sample: w1={"ok":false,"slot":1,"pid":127552,"targetPath":"<local-path>","code":"EEXIST","message":"EEXIST: file already exists, open '<local-path>'"}
            w2={"ok":true,"slot":2,"pid":127552,"targetPath":"<local-path>"}
            failedTargetExists=false
  [Batch 3-envelope] TS dumpEnvelope -> atomicWriteFile (worker_threads, distinct targets same dir): 9/10 EEXIST (9/9 target files never created)
    Sample: w1={"ok":true,"slot":1,"pid":127552,"targetPath":"<local-path>"}
            w2={"ok":false,"slot":2,"pid":127552,"targetPath":"<local-path>","code":"EEXIST","message":"EEXIST: file already exists, open '<local-path>'"}
            failedTargetExists=false
  [Batch 4] Rust ContentAddressedBlobStore::put (2x unshare -Urpf PID 1, distinct same-shard blobs): 6/10 AlreadyExists (6/6 failed blobs permanently absent)
    Sample: shard=8a | proc1(rc=0): OK pid=1 sha=8a76b0ae038f6a8cf2b0ed8180a819705a1ac073a7694c66ce802ae5b7be58e4 created=true | proc2(rc=42): ERR pid=1 err=Io(Os { code: 17, kind: AlreadyExists, message: "File exists" }) | failed_sha=8a2bd424779da006cb1357c033d04984fad14607f347a759a48e9c3013e327c3 exists=false
  [Batch 5] Rust ContentAddressedBlobStore::put (real SIGKILL orphan + PID-1 restart loop): 5/5 persistent AlreadyExists across consecutive restarts
    Sample: orphan=.blob-1-0 | restart1(rc=42): ERR pid=1 err=Io(Os { code: 17, kind: AlreadyExists, message: "File exists" }) | restart2(rc=42): ERR pid=1 err=Io(Os { code: 17, kind: AlreadyExists, message: "File exists" })
  [Batch 6a] Rust atomic_write_bytes (2x unshare -Urpf PID 1 — 32-retry safeguard): 0/5 AlreadyExists
  [Batch 6b] Rust atomic_write_bytes (36x unshare -Urpf PID 1 — exhausts attempt < 32): 5/5 AlreadyExists
    Sample: failed_writers=3/36 | first_err: ERR pid=1 target=<local-path> err=Io(Os { code: 17, kind: AlreadyExists, message: "File exists" })
  ```
- **Observed vs expected**: Concurrent writers and post-crash restarts fail with `EEXIST` / `AlreadyExists` leaving distinct blobs and target files absent, whereas expected cross-language CAS and atomic-write behavior (matching Python and Go) is collision-free temporary file creation where all concurrent writers succeed and distinct writes are persisted.
- **Negative control**: Under the identical 2-process `unshare -Urpf` PID-1 distinct-blob same-shard harness, Python `ContentAddressedBlobStore.put()` (`src/norma/blobs/store.py:155`, `tempfile.mkstemp`) reported `0/10 errors`.

### Suggested fix

Not tested (read-only shared worktree). Keep zero external dependencies across both languages:

1. **TypeScript** (`typescript/src/blobs.ts` and `typescript/src/jobs.ts`): Generate staging filenames using `randomBytes(8).toString("hex")` (from stdlib `node:crypto`, already imported in `blobs.ts`) or `randomUUID()`, combined with an `EEXIST` retry loop (e.g., up to 64 attempts) around `openSync(staging, "wx", 0o644)`.
2. **Rust** (`rust/crates/norma-core/src/blobs.rs` and `rust/crates/norma-core/src/jobs.rs`): Extract a shared stdlib-only helper `create_unique_temp(parent, prefix)` that mixes per-call entropy into the filename (e.g., `std::collections::hash_map::RandomState` / `Hasher` seeded per attempt + timestamp nanos + PID + atomic counter) and retries `ErrorKind::AlreadyExists` in a bounded loop (e.g., 64 attempts) instead of walking a deterministic `(pid, seq, attempt)` diagonal.

## Bug 11: FileLock Re-Entrant Acquire Unlocks Prematurely on Inner Release

**Location**: `src/norma/jobs/lock.py:59-62,93-102`

### Impact

Any caller that reuses a `norma.jobs.FileLock` instance across an outer critical section and a nested helper (`with lock:` or nested `acquire()`/`release()`) loses mutual exclusion as soon as the inner block exits, while the outer critical section continues executing under the assumption that it still holds the exclusive POSIX `flock`.

- **Observed harm**:
  - A competing OS process calling `FileLock(lock_path, timeout=0.0)` immediately acquires the exclusive `flock` without blocking or raising `LockAcquisitionError` and enters its critical section concurrently with the outer holder, producing permanent lost updates on lock-protected state (e.g., two exclusive increments of a counter file yield `1` instead of `2`).
  - Inside the still-active outer `with lock:` block, `lock.is_locked` drops to `False`, and `lock.write_pid()` / `lock.fileno()` raise `ValueError("FileLock is not currently held")`.
  - When the outer `with lock:` eventually exits, `release()` returns silently without error, so the breach does not self-heal and goes undetected by the caller.

### Trigger scenario

Prerequisite: two processes (or two `FileLock` instances) coordinate access to a shared resource via `norma.jobs.FileLock` on the same `lock_path`.

1. Process A creates `lock = FileLock(lock_path, timeout=0.0)` and enters an outer critical section (`with lock:`), opening the lockfile and obtaining `fcntl.flock(fd, LOCK_EX | LOCK_NB)`. Process A reads the shared state (`counter = 0`).
2. Inside the outer `with lock:` block, Process A calls a helper that enters an inner `with lock:` on the same `FileLock` instance (`acquire()` sees `self._fd is not None` and returns silently).
3. The inner `with lock:` exits and invokes `release()`, which unconditionally calls `fcntl.flock(fd, LOCK_UN)`, closes `fd`, and sets `self._fd = None`.
4. While Process A is still inside its outer `with lock:` block, Process B runs `with FileLock(lock_path, timeout=0.0):`, acquires the now-unlocked OS `flock` immediately, reads `0`, writes `1`, and releases.
5. Process A completes its outer critical section and writes `1`, permanently clobbering Process B's update.

### Root cause

In `src/norma/jobs/lock.py` (uninstrumented HEAD `94abe9e`), `FileLock` stores only `self._fd: int | None = None` (`src/norma/jobs/lock.py:34`) with no acquisition depth counter:

- `FileLock.acquire()` (`src/norma/jobs/lock.py:59-62`) treats an already-open descriptor as a silent success without incrementing a nesting counter:
  ```python
  if self._fd is not None:
      return
  ```
- `FileLock.release()` (`src/norma/jobs/lock.py:93-102`) unconditionally releases the kernel `flock` and closes the descriptor on the first release call:
  ```python
  if self._fd is None:
      return
  fd = self._fd
  self._fd = None
  try:
      fcntl.flock(fd, fcntl.LOCK_UN)
  finally:
      os.close(fd)
  ```

Because `acquire()` silently accepts re-entry while `release()` performs an uncounted unlock, the first inner exit breaks the mutual-exclusion guarantee of every enclosing `with lock:` scope, and the outer exit's `release()` silently becomes a no-op (`if self._fd is None: return`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test path**: `repro/test_bugMC-11_filelock_reentrant_unlock.py`
- **Method**: Level 0 (`Public API`) — no source modifications, no timing hacks, no state injection; uses only `norma.jobs.FileLock` and a separate OS subprocess.
- **Command**:
  ```bash
  timeout -k 10s 2m env PYTHONPATH=confirmation/shared-worktree/src .venv/bin/pytest -p no:cacheprovider -s -v repro/test_bugMC-11_filelock_reentrant_unlock.py < /dev/null 2>&1 | tee repro/MC-11.log
  ```
- **Decisive verbatim output** (full log in Bug 11.log (`repro/MC-11.log`)):
  ```text
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-11_filelock_reentrant_unlock.py::test_mc11_reentrant_nested_context_breaks_cross_process_mutual_exclusion [trial 1/5] outer_is_locked=False write_pid_error='ValueError: FileLock is not currently held' peer_rc=0 peer_out='PEER_ACQUIRED pid=131828 fd=4 counter=0->1' final_counter=1 (expected=2)
  [trial 2/5] outer_is_locked=False write_pid_error='ValueError: FileLock is not currently held' peer_rc=0 peer_out='PEER_ACQUIRED pid=131829 fd=4 counter=0->1' final_counter=1 (expected=2)
  [trial 3/5] outer_is_locked=False write_pid_error='ValueError: FileLock is not currently held' peer_rc=0 peer_out='PEER_ACQUIRED pid=131830 fd=4 counter=0->1' final_counter=1 (expected=2)
  [trial 4/5] outer_is_locked=False write_pid_error='ValueError: FileLock is not currently held' peer_rc=0 peer_out='PEER_ACQUIRED pid=131831 fd=4 counter=0->1' final_counter=1 (expected=2)
  [trial 5/5] outer_is_locked=False write_pid_error='ValueError: FileLock is not currently held' peer_rc=0 peer_out='PEER_ACQUIRED pid=131832 fd=4 counter=0->1' final_counter=1 (expected=2)
  [summary] Public API: 5/5 triggered
  PASSED
  ```
- **Observed vs. expected**:
  - **Observed**: After the inner `with lock:` exits while the outer `with lock:` is still active, `outer_is_locked=False`, `lock.write_pid()` raises `ValueError: FileLock is not currently held`, the competing OS process acquires the lock (`peer_rc=0`, `PEER_ACQUIRED pid=... counter=0->1`), and the outer write clobbers it (`final_counter=1`).
  - **Expected**: Either re-entrant acquisition increments a depth counter so the OS `flock` stays held until the outermost `release()` (keeping `outer_is_locked=True`, blocking the competing process with `LockAcquisitionError`, and preserving `final_counter=2`), or re-entrant acquisition on an already-held non-reentrant `FileLock` fails fast with an explicit error instead of silently succeeding and later unlocking prematurely.
- **Control (non-nested `with lock:`)**:
  ```text
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-11_filelock_reentrant_unlock.py::test_mc11_control_non_nested_preserves_cross_process_mutual_exclusion [control] peer_during_rc=42 peer_during_out="PEER_BLOCKED pid=131834 LockAcquisitionError: failed to acquire lock '<local-path>' within 0.0s" peer_after_rc=0 final_counter=2
  PASSED
  ```
  Without nested re-entry, the competing process is blocked (`LockAcquisitionError`, exit code `42`) while the outer critical section runs, and increments `1 -> 2` cleanly after release.

### Suggested fix

Track a re-entrancy depth counter (`self._depth = 0`) guarded by an internal `threading.RLock` (or thread-owner check if re-entrancy is restricted to the owning thread):

1. On `acquire()`: when the lock is already held by the current owner (`self._fd is not None`), increment `self._depth += 1` and return; on initial OS `flock` acquisition, set `self._fd = fd` and `self._depth = 1`.
2. On `release()`: if `self._depth == 0` / `self._fd is None`, return; decrement `self._depth -= 1`; only execute `fcntl.flock(fd, fcntl.LOCK_UN)`, `os.close(fd)`, and `self._fd = None` when `self._depth == 0`.
3. Add a unit test in `tests/test_jobs.py` asserting that nested `with lock:` keeps the OS lock held against a second `FileLock` instance until the outermost block exits.

This fix was not applied or tested in the read-only shared worktree.

## Bug 12: SQLiteBackend Transaction COMMIT Failure Permanently Wedges Writer Connection

**Conditions** · Triggered by commit-time failures such as deferred foreign-key errors or running scripts inside transactions

**Location**: src/norma/storage/sqlite.py:254-260, src/norma/storage/sqlite.py:207-211

### Impact

When `SQLiteBackend.transaction()` fails during `COMMIT` (for example, on a deferred foreign-key `sqlite3.IntegrityError`), the writer connection is left with an active SQLite transaction open while `SQLiteBackend` resets its internal transaction depth to `0` and clears `_tx_owner` to `None`. The backend **does not recover** on its own:

- **Permanent transaction outage (observed)**: Every subsequent `with db.transaction():` call—whether invoked directly or through any higher-level Norma subsystem sharing that `SQLiteBackend` (`SQLiteJobQueue.enqueue()` / `lease()` / `ack()` / `nack()`, `MigrationRunner.apply()`, `SQLiteSyncStateStore`, `WatermarkReplicaPusher`, `SQLiteFullTextBackend`, `SQLiteVectorBackend`, `LLMCache`, `LLMLedger`, `WebFetcher`)—permanently fails with `sqlite3.OperationalError: cannot start a transaction within a transaction` until the backend is closed and reopened.
- **Silent uncommitted writes and reader visibility divergence (observed)**: Subsequent standalone `db.execute(...)` writes execute inside the orphaned open transaction instead of auto-committing; on file-backed databases, pooled readers via `db.query(...)` cannot see those writes.
- **Dirty uncommitted reads on `:memory:` databases (observed)**: On `:memory:` backends, `db.query(...)` uses the writer connection and returns uncommitted rows from the failed transaction.
- **Related `executescript()` transaction corruption (observed)**: Calling `db.executescript(...)` inside an active `with db.transaction():` implicitly commits the outer transaction mid-block (breaking rollback atomicity if a later error occurs) and causes normal block exit to fail with `sqlite3.OperationalError: cannot commit - no transaction is active`.

### Trigger scenario

Requires default `SQLiteBackend` configuration (which unconditionally enables `PRAGMA foreign_keys = ON` and opens SQLite connections with `isolation_level=None`).

1. Open a `SQLiteBackend` (file-backed or `:memory:`) and create tables with a deferred foreign key (`REFERENCES parents(id) DEFERRABLE INITIALLY DEFERRED`), or execute `PRAGMA defer_foreign_keys = ON` inside a migration/transaction (a standard SQLite schema-migration pattern).
2. Enter `with db.transaction() as conn:` (or call `MigrationRunner(db).apply([...])`). `SQLiteBackend` executes `BEGIN IMMEDIATE`, sets `_tx_owner` to the current thread ID, and increments `_tx_depth` to `1`.
3. Insert a child row referencing a non-existent parent. Because foreign-key validation is deferred until commit, the `INSERT` succeeds and the `with` block exits normally.
4. `SQLiteBackend.transaction()` enters its `else:` branch, decrements `_tx_depth` to `0`, clears `_tx_owner` to `None`, and executes `COMMIT`.
5. SQLite raises `sqlite3.IntegrityError: FOREIGN KEY constraint failed` and leaves the transaction open (`conn.in_transaction == True`). Because no rollback runs, the writer connection remains permanently wedged.
6. Any subsequent `with db.transaction():`, `SQLiteJobQueue.enqueue()`, or `MigrationRunner.apply()` executes `BEGIN IMMEDIATE` and permanently fails with `sqlite3.OperationalError: cannot start a transaction within a transaction`.

For the related `executescript()` path: enter `with db.transaction() as conn:`, execute an `INSERT`, and call `db.executescript(...)`. Because `_writer_lock` is a reentrant `threading.RLock` and `executescript()` does not check `_tx_depth > 0`, Python's `sqlite3.Connection.executescript()` implicitly commits the active transaction before running the script, breaking rollback atomicity and causing block exit to fail on `COMMIT`.

### Root cause

In `src/norma/storage/sqlite.py` (`configure_sqlite_connection`, lines 65, 146–155), `SQLiteBackend` unconditionally enables `PRAGMA foreign_keys = ON` and opens connections with `isolation_level=None` so it manages `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` manually.

In `SQLiteBackend.transaction()` (`src/norma/storage/sqlite.py:231-260` in uninstrumented `HEAD`; lines `309-380` in the working tree):

- The `except BaseException:` handler (lines `244-253`) only catches exceptions raised while yielding to the caller body, where it explicitly checks `if self._writer.in_transaction: self._writer.execute("ROLLBACK")`.
- On normal block exit, the `else:` branch (lines `254-260`) decrements `self._tx_depth` to `0`, sets `self._tx_owner = None`, and then executes `self._writer.execute("COMMIT")` with no rollback handler on failure.
- In SQLite, a `COMMIT` failure from a deferred foreign-key violation (or `SQLITE_BUSY` / I/O error) does **not** automatically roll back the transaction; `self._writer.in_transaction` stays `True`.
- Consequently, `SQLiteBackend` exits with `_tx_depth == 0`, `_tx_owner is None`, and `_writer.in_transaction == True`. Every future `transaction()` call sees `_tx_depth == 0`, runs `BEGIN IMMEDIATE`, and fails immediately because SQLite is still in a transaction.

Separately, in `SQLiteBackend.executescript()` (`src/norma/storage/sqlite.py:207-211` in `HEAD`; lines `232-243` in the working tree), `self._writer.executescript(sql)` is invoked under the reentrant `self._writer_lock` without checking `if self._tx_depth > 0`. Python's `sqlite3.Connection.executescript()` always issues an implicit `COMMIT` before executing the script, destroying the active outer transaction's atomicity and desynchronizing `_tx_depth` from `_writer.in_transaction`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |

- **Test file**: `repro/test_bugMC-12_sqlite_commit_wedge.py`
- **Method**: Level 0 (`Public API` only; no mocks, failpoints, state injection, or source modifications).
- **Exact command**:
  ```bash
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src timeout -k 10s 2m .venv/bin/pytest -v -s -p no:cacheprovider repro/test_bugMC-12_sqlite_commit_wedge.py < /dev/null 2>&1 | tee repro/MC-12.log; exit ${PIPESTATUS[0]}
  ```
- **Decisive verbatim output** (from Bug 12.log (`repro/MC-12.log`)):
  ```text
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-12_sqlite_commit_wedge.py::test_commit_failure_permanently_wedges_writer_and_consumers [REPRO MC-12 trial 0] COMMIT raised: IntegrityError: FOREIGN KEY constraint failed
  [REPRO MC-12 trial 0] Post-failure state: _tx_depth=0, _tx_owner=None, _writer.in_transaction=True
  [REPRO MC-12 trial 0] 5/5 subsequent db.transaction() failed: OperationalError: cannot start a transaction within a transaction
  [REPRO MC-12 trial 0] SQLiteJobQueue.enqueue() failed: OperationalError: cannot start a transaction within a transaction
  [REPRO MC-12 trial 0] MigrationRunner.apply() failed: OperationalError: cannot start a transaction within a transaction
  [REPRO MC-12 trial 0] Standalone db.execute() invisible to pooled reader: query('SELECT id FROM parents') == []
  [REPRO MC-12 SUMMARY] Public API batch: 10/10 trials permanently wedged.
  PASSED
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-12_sqlite_commit_wedge.py::test_migration_runner_defer_foreign_keys_wedges_backend [REPRO MC-12 MigrationRunner] Failed deferred-FK migration wedged backend; next MigrationRunner.apply() raised: OperationalError: cannot start a transaction within a transaction
  PASSED
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-12_sqlite_commit_wedge.py::test_in_memory_dirty_read_leak_and_wedge [REPRO MC-12 :memory:] Leaked uncommitted row after COMMIT failure: [{'id': 1, 'parent_id': 999}]; subsequent transaction() wedged.
  PASSED
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-12_sqlite_commit_wedge.py::test_executescript_inside_transaction_breaks_atomicity_and_commit [REPRO D-16 executescript rollback] Pre-script INSERT survived transaction abort: rows=[{'id': 1}]
  [REPRO D-16 executescript normal exit] Exiting transaction() raised: OperationalError: cannot commit - no transaction is active
  PASSED
  ```
- **Observed vs. expected behavior**:
  - *Observed*: After `COMMIT` fails with `IntegrityError`, `_writer.in_transaction` stays `True` while `_tx_depth == 0`, causing 10/10 trials (and 5/5 retries per trial, plus `SQLiteJobQueue.enqueue()` and `MigrationRunner.apply()`) to permanently fail with `OperationalError: cannot start a transaction within a transaction`, standalone `db.execute()` writes to disappear from pooled readers, and `:memory:` `db.query()` to leak uncommitted rows. Calling `db.executescript()` inside `transaction()` prematurely commits earlier writes and fails on block exit.
  - *Expected*: A failed `COMMIT` must roll back the open transaction (`if self._writer.in_transaction: self._writer.execute("ROLLBACK")`) before propagating the `IntegrityError`, leaving the writer connection clean (`in_transaction == False`) so subsequent `transaction()`, `SQLiteJobQueue`, and `MigrationRunner` operations succeed and no uncommitted rows leak. `executescript()` should reject invocation inside an active transaction (`self._tx_depth > 0`) with a clear `NormaError`.
- **Negative control** (`test_control_body_exception_recovers_cleanly`):
  ```text
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-12_sqlite_commit_wedge.py::test_control_body_exception_recovers_cleanly [CONTROL PASS] Body exception rolled back cleanly; subsequent transaction() and SQLiteJobQueue.enqueue() succeeded (job_id=job-747ca1500d9c).
  PASSED
  ```

### Suggested fix

1. In `SQLiteBackend.transaction()` (`src/norma/storage/sqlite.py:254-260`), wrap the outermost `COMMIT` so that any failure rolls back an still-active SQLite transaction before re-raising, and ensure `_tx_depth` / `_tx_owner` stay synchronized:
   ```python
   else:
       if self._tx_depth == 1:
           try:
               self._writer.execute("COMMIT")
           except BaseException:
               if self._writer.in_transaction:
                   with suppress(sqlite3.Error):
                       self._writer.execute("ROLLBACK")
               raise
           finally:
               self._tx_depth = 0
               self._tx_owner = None
       else:
           sp_depth = self._tx_depth - 1
           try:
               self._writer.execute(f"RELEASE SAVEPOINT norma_sp_{sp_depth}")
           except BaseException:
               with suppress(sqlite3.Error):
                   self._writer.execute(f"ROLLBACK TO SAVEPOINT norma_sp_{sp_depth}")
                   self._writer.execute(f"RELEASE SAVEPOINT norma_sp_{sp_depth}")
               raise
           finally:
               self._tx_depth = sp_depth
   ```
2. In `SQLiteBackend.executescript()` (`src/norma/storage/sqlite.py:207-211`), fail closed when called inside an active transaction:
   ```python
   def executescript(self, sql: str) -> None:
       """Execute a multi-statement SQL script under the writer lock."""
       self._ensure_open()
       with self._writer_lock:
           if self._tx_depth > 0:
               raise NormaError("executescript() cannot be called inside an active transaction")
           self._writer.executescript(sql)
   ```

**Testing status of fix**: Not tested against the repository (the confirmation worktree is read-only).

## Bug 13: SQLiteBackend atomic_rebuild Replace Failure Re-Opens Empty Database

**Conditions** · Requires the staging-to-target replace step to fail after moving the live database aside

**Location**: src/norma/storage/sqlite.py:356-381

### Impact

When `SQLiteBackend.atomic_rebuild(..., keep_backup=True)` fails on the `os.replace(staging, target)` swap after moving the live database to `<target>.bak`, the database is **not** restored. Instead, `atomic_rebuild` reopens the writer and reader pool against the missing `target` path, silently creating a brand-new empty 0-table SQLite database file on disk and leaving the `SQLiteBackend` instance open (`_closed == False`).

- **Observed harm on live callers**:
  - Subsequent reads through `SQLiteBackend.query()` on the still-open backend fail with `sqlite3.OperationalError: no such table: ...`, while `sqlite_master` reports `[]` (0 tables).
  - Higher-level consumers backed by the same `SQLiteBackend` (such as `SQLiteSyncStateStore.get_watermark()`) immediately fail with `no such table: __norma_sync_state`.
  - **Permanent across restarts**: Closing the backend and reopening `SQLiteBackend(db_path)` still opens the newly created empty database. Any consumer that runs `CREATE TABLE IF NOT EXISTS` on startup (such as `SQLiteSyncStateStore.__init__`) silently initializes fresh empty tables and returns `None` for previously committed records, permanently diverging from the original database.
  - The original database remains stranded in `<target>.bak`; nothing in `norma` reads `.bak` files or automatically recovers it. If `os.replace(staging, target)` fails with an I/O or permission error rather than `ENOENT`, the `.norma-rebuild-*.db` staging file is also leaked on disk.
- **Conditional scope**: Applies to file-backed writable `SQLiteBackend` instances (`read_only=False`, the default) when `keep_backup=True`. When `keep_backup=False`, `target` is never moved out of the way and remains intact.

### Trigger scenario

Precondition: a populated file-backed writable `SQLiteBackend` (e.g., `app.db` containing table `docs` with row `'v1'` and a `SQLiteSyncStateStore` watermark `'cursor-100'`).

1. Caller invokes `db.atomic_rebuild(populate_fn, keep_backup=True)`.
2. `atomic_rebuild` creates a staging file `.norma-rebuild-*.db` in `target.parent` and executes `populate_fn(staging_conn)`, `PRAGMA integrity_check`, optional `PRAGMA wal_checkpoint(TRUNCATE)`, and `staging_conn.close()` outside `self._writer_lock`.
   - In a real POSIX race (no mocks required), an external temp-file cleaner or maintenance sweep unlinks `.norma-rebuild-*.db` while `staging_conn` holds the file descriptor open. POSIX allows `populate_fn`, `integrity_check`, `wal_checkpoint`, and `close()` to succeed on the unlinked inode, leaving `staging` absent on disk. (Equivalently, any OS `OSError` such as `EIO`/`EACCES`/`ESTALE` or `KeyboardInterrupt` can occur on the second `os.replace` call.)
3. `atomic_rebuild` acquires `self._writer_lock` and closes all open reader and writer handles (`self._close_handles()`).
4. Because `keep_backup=True` and `target.exists()`, `os.replace(target, backup)` moves `app.db` to `app.db.bak`. `app.db` no longer exists on disk.
5. `os.replace(staging, target)` raises `FileNotFoundError` (or `OSError`).
6. No `except` handler restores `app.db.bak` to `app.db`. Execution enters `finally:`, which sets `self._closed = False`, opens `self._writer` in read-write mode (creating a fresh empty SQLite file at `app.db` and writing WAL headers), and fills `self._reader_pool` with read-only handles to that empty file.
7. `atomic_rebuild` propagates the exception, leaving `db` open and serving the empty `app.db` permanently.

### Root cause

In `src/norma/storage/sqlite.py` (`HEAD` `94abe9e`, lines 356–381; instrumented checkout lines 487–534), `keep_backup=True` splits the swap into two non-atomic `os.replace` calls inside a `try ... finally` with no rollback handler:

- Lines 357–359 execute `os.replace(target, backup)`, removing `target` from its live path.
- Line 360 executes `os.replace(staging, target)`. If this raises any exception (`FileNotFoundError`, `OSError`, `BaseException`), control jumps directly to `finally:` without moving `backup` back to `target` or cleaning up `staging`.
- Lines 368–381 in `finally:` unconditionally set `self._closed = False` and call `self._open_raw_connection(read_only=self._config.read_only, ...)` (`HEAD` line 136 / instrumented line 139). Because `self._config.read_only` defaults to `False`, `sqlite3.connect(str(self._resolved_path), ...)` silently creates a new empty database file at the missing `target` path, `configure_sqlite_connection` initializes WAL mode on it, and lines 375–381 open the entire reader pool against the newly created empty database.

The expected protection fails because `atomic_rebuild`'s docstring (`HEAD` lines 320–322) and test suite (`tests/test_sqlite_engine.py:85`) assume the live database is preserved when a rebuild fails, but the `keep_backup=True` path mutates `target` before verifying or completing the replacement and then unconditionally recreates `target` in `finally:`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/5 |
| Controlled timing | 0/5 |
| State injection | 5/5 |
| State injection | 5/5 |

- **Test file**: `repro/test_bugMC-13_atomic_rebuild_empty_db.py`
- **Source modification**: None (`shared-worktree` unmodified; run with `-B` so no bytecode is written into the checkout).
- **Exact command**:
  ```bash
  timeout -k 10s 2m .venv/bin/python -B repro/test_bugMC-13_atomic_rebuild_empty_db.py < /dev/null 2>&1 | tee confirmation/MC-13/repro.log
  ```
- **Method details**:
  - `State injection` batch 1 (5/5): real POSIX staging-file unlink during `populate_fn` (zero mocks, zero source patches), causing real kernel `FileNotFoundError` at `os.replace(staging, target)`.
  - `State injection` batch 2 (5/5): `unittest.mock.patch` on `norma.storage.sqlite.os.replace` raising `OSError(EIO)` only on the 2nd replace call (`staging -> target`), also observing leaked `.norma-rebuild-*.db` staging files.
- **Decisive verbatim output**:
  ```text
  Level 0 (Public API, no fault): 0/5 triggered empty DB
  Level 1 (Controlled timing, concurrent rebuilds, no fault): 0/5 triggered empty DB
  Level 2A (State injection: real POSIX staging unlink during populate_fn, zero mocks):
    [Level2A-POSIX-unlink] atomic_rebuild raised: FileNotFoundError: [Errno 2] No such file or directory: '<local-path>' -> '<local-path>'
    [Level2A-POSIX-unlink] post-failure target exists=True size=12288B tables=[]
    [Level2A-POSIX-unlink] SQLiteBackend.query('SELECT id FROM docs') -> OperationalError: no such table: docs
    [Level2A-POSIX-unlink] SQLiteSyncStateStore.get_watermark('events') -> OperationalError: no such table: __norma_sync_state
    [Level2A-POSIX-unlink] after restart: restarted_tables=[], restarted_store.get_watermark('events')=None
    [Level2A-POSIX-unlink] stranded backup app.db.bak: docs=[('v1', 'original-production-data')], sync_state=[('events', 'cursor-100')]
  Level 2A result: 5/5 triggered empty DB
  Level 2B (State injection: os.replace OSError(EIO) on staging->target):
    [Level2B-EIO] leftover staging files not cleaned up: ['.norma-rebuild-48nhkq2q.db']
    [Level2B-EIO] atomic_rebuild raised: OSError: [Errno 5] Input/output error replacing <local-path> -> <local-path>
    [Level2B-EIO] post-failure target exists=True size=12288B tables=[]
    [Level2B-EIO] SQLiteBackend.query('SELECT id FROM docs') -> OperationalError: no such table: docs
    [Level2B-EIO] SQLiteSyncStateStore.get_watermark('events') -> OperationalError: no such table: __norma_sync_state
    [Level2B-EIO] after restart: restarted_tables=[], restarted_store.get_watermark('events')=None
    [Level2B-EIO] stranded backup app.db.bak: docs=[('v1', 'original-production-data')], sync_state=[('events', 'cursor-100')]
  Level 2B result: 5/5 triggered empty DB
  ```
- **Observed vs. expected**:
  - Observed: `app.db` becomes an empty 12288-byte SQLite database with `tables=[]`, live queries fail with `no such table`, restarted `SQLiteSyncStateStore.get_watermark('events')` silently returns `None`, and original data is stranded in `app.db.bak`.
  - Expected: On `os.replace(staging, target)` failure, the original live database at `app.db` remains intact (`docs == [{'id': 'v1', 'body': 'original-production-data'}]`, watermark `'cursor-100'`), or if restoration itself fails, the backend fails closed (`_closed = True`) rather than creating an empty database.
- **Negative control (`keep_backup=False`)**: Under the exact same two faults with `keep_backup=False`, the live database remained intact in `5/5` POSIX staging-unlink trials and `5/5` `OSError(EIO)` trials (`Negative Control (keep_backup=False): live DB preserved in 5/5 (POSIX unlink) and 5/5 (OSError EIO)`).

### Suggested fix

1. When `keep_backup=True`, create the backup **without removing `target`** first (e.g., via hard link `os.link(target, tmp_backup)` + `os.replace(tmp_backup, backup)`, or file copy into a temp backup file + `os.replace`), and then perform a single atomic `os.replace(staging, target)`. Because `target` is never unlinked/moved prior to `os.replace(staging, target)`, any failure leaves the live database file untouched.
2. If moving `target` to `backup` is kept for filesystems without hard links, add an `except BaseException:` block that restores `os.replace(backup, target)` before re-raising and cleans up `staging` (and its `-wal`/`-shm` sidecars).
3. In `finally:`, only reopen `_writer` and `_reader_pool` if `target.exists()` (or open with `?mode=rw` URI instead of `rwc` so SQLite never silently fabricates a new empty file); if `target` is missing after a failed rollback, keep `self._closed = True` and fail closed.

*Not tested* (read-only shared checkout; fix was not applied).

## Bug 14: Concurrent MigrationRunner.apply Fails Due to Outside-Transaction Pending Check

**Location**: migrations.py:71-87 (`src/norma/storage/migrations.py#L71-L87`), migrations.py:108-129 (`src/norma/storage/migrations.py#L108-L129`) (instrumented checkout: `src/norma/storage/migrations.py:72-120`, `src/norma/storage/migrations.py:141-162`)

### Impact

When two or more threads sharing a `SQLiteBackend` or two or more processes opening the same SQLite database file run schema initialization concurrently, `MigrationRunner.apply()` and `ensure_additive_columns()` violate their documented idempotency guarantees and crash the losing callers with uncaught `sqlite3.OperationalError` (`table ... already exists`, `duplicate column name: ...`) or `sqlite3.IntegrityError` (`UNIQUE constraint failed: __norma_migrations.version`). Even when a user writes idempotent migration SQL using `CREATE TABLE IF NOT EXISTS`, the subsequent `INSERT INTO __norma_migrations` still raises `sqlite3.IntegrityError` and aborts the losing worker's startup. Because the error is raised directly to the caller with no retry or guard in `MigrationRunner`, `ensure_additive_columns`, or `SQLiteBackend`, the failing startup path does not self-recover.

### Trigger scenario

Required configuration: default file-backed `SQLiteBackend` (WAL mode enabled by default, `reader_pool_size >= 1`) shared across threads or opened from multiple processes against the same SQLite database file, with at least one unapplied `MigrationSpec` (for `MigrationRunner.apply`) or at least one missing column (for `ensure_additive_columns`).

1. Worker 1 and Worker 2 concurrently call `runner.apply([m1, ...])` (or `ensure_additive_columns(db, "items", {"collection": "TEXT"})`).
2. Worker 1 calls `self.pending(migrations)` (or `backend.query("PRAGMA table_info(items)")`) outside `backend.transaction()`. On a file-backed database, `SQLiteBackend.query()` executes on a pooled WAL reader connection without acquiring `_writer_lock` or `BEGIN IMMEDIATE`. Worker 1 observes version `1` as pending (or column `collection` as absent).
3. Worker 2 executes the same outside-transaction read before Worker 1 commits—including while Worker 1 is already inside `BEGIN IMMEDIATE`, because WAL reader connections see the pre-commit snapshot—and also observes version `1` as pending (or `collection` as absent).
4. Worker 1 acquires `BEGIN IMMEDIATE`, executes the DDL and inserts `version = 1` into `__norma_migrations` (or runs `ALTER TABLE items ADD COLUMN collection TEXT`), and commits.
5. Worker 2 acquires `BEGIN IMMEDIATE` and re-executes the same migration or `ALTER TABLE` without re-checking `__norma_migrations` / `PRAGMA table_info` inside the transaction. SQLite aborts Worker 2's transaction with `sqlite3.OperationalError` (`table items already exists` / `duplicate column name: collection`) or, if the user DDL used `IF NOT EXISTS`, `sqlite3.IntegrityError` (`UNIQUE constraint failed: __norma_migrations.version`).

### Root cause

In `src/norma/storage/migrations.py#L71-L87`, `MigrationRunner.apply()` evaluates `to_apply = self.pending(migrations)` at line 73 (instrumented checkout line 75) outside `self._backend.transaction()`, and then loops over `to_apply` entering a separate `with self._backend.transaction() as conn:` block at line 76 (instrumented checkout line 90) without re-querying `__norma_migrations` inside that transaction to skip migrations already committed by a concurrent starter (or re-verify checksums).

The identical time-of-check-to-time-of-use (TOCTOU) bug occurs in `ensure_additive_columns()` at `src/norma/storage/migrations.py#L108-L129` (instrumented checkout lines 141–162): line 118 queries `PRAGMA table_info({safe_table})` outside `with backend.transaction() as conn:` (line 120) and then unconditionally issues `ALTER TABLE ... ADD COLUMN` inside the transaction based on the stale pre-transaction column set.

`SQLiteBackend.transaction()` (`src/norma/storage/sqlite.py:309-380`) properly serializes writers using `self._writer_lock` and `BEGIN IMMEDIATE`, and `SQLiteBackend.query()` (`src/norma/storage/sqlite.py:245-257`) routes outside-transaction reads to pooled WAL reader connections so readers do not block on writers. Because neither `apply()` nor `ensure_additive_columns()` performs its existence/pending check inside `transaction()`, WAL snapshot isolation allows concurrent starters to read stale pre-commit schema state even while another starter is mid-migration, and then collide once serialized at `BEGIN IMMEDIATE`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 20/20 |
| Public API | 20/20 |
| Public API | 20/20 |
| Public API | 10/10 |

*(The four measured `Public API` batches correspond to: concurrent 4-thread `MigrationRunner.apply()` with standard DDL, concurrent 4-thread `MigrationRunner.apply()` with `CREATE TABLE IF NOT EXISTS` DDL, concurrent 4-thread `ensure_additive_columns()`, and concurrent 2-process `MigrationRunner.apply()` against the same SQLite file.)*

- **Test path**: `repro/test_bugMC-14_concurrent_migrations.py`
- **Source modifications**: None (pure Level 0 `Public API`; `_tla_trace` disabled; no hooks, mocks, monkey-patches, or artificial sleeps inside the library).
- **Exact command**:
```bash
timeout -k 10s 2m env PYTHONPATH=confirmation/shared-worktree/src .venv/bin/pytest -v -s repro/test_bugMC-14_concurrent_migrations.py < /dev/null
```
- **Decisive verbatim output**:
```text
runs/p1-norma/norma/.specular-output/repro/test_bugMC-14_concurrent_migrations.py::test_control_sequential_idempotency PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-14_concurrent_migrations.py::test_bug_mc14_concurrent_migration_apply_standard_ddl [MC-14 apply standard DDL] triggered=20/20 sample=OperationalError: table items already exists
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-14_concurrent_migration_apply_idempotent_ddl_still_fails_pk [MC-14 apply idempotent DDL] triggered=20/20 sample=IntegrityError: UNIQUE constraint failed: __norma_migrations.version
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-14_concurrent_migrations.py::test_bug_mc14_concurrent_ensure_additive_columns [MC-14 ensure_additive_columns] triggered=20/20 sample=OperationalError: duplicate column name: collection
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-14_concurrent_migrations.py::test_bug_mc14_multiprocess_migration_apply [MC-14 multiprocess apply] triggered=10/10 sample=('IntegrityError', 'UNIQUE constraint failed: __norma_migrations.version')
PASSED
============================== 5 passed in 2.98s ===============================
```
- **Observed vs. expected behavior**: Under concurrent calls, losing callers crash with `sqlite3.OperationalError: table items already exists`, `sqlite3.IntegrityError: UNIQUE constraint failed: __norma_migrations.version`, or `sqlite3.OperationalError: duplicate column name: collection`. Expected behavior (per docstrings on `MigrationRunner`, `apply()`, and `ensure_additive_columns()`) is idempotent execution where the winner applies the migration/column and concurrent callers observe it as already applied and return `[]` without error.
- **Negative control**: `test_control_sequential_idempotency` (included in the same run above, excluded from the table) executes `runner.apply([m1])` twice sequentially and `ensure_additive_columns(db, "items", {"collection": "TEXT"})` twice sequentially; both second calls return `[]` with zero errors. The exact same 5/5 test run (70/70 concurrent triggers + passing control) was also verified against the uninstrumented upstream checkout (`PYTHONPATH=src`).

### Suggested fix

Perform the pending/applied and `PRAGMA table_info` checks **inside** `backend.transaction()` (which holds `self._writer_lock` and SQLite's `BEGIN IMMEDIATE` write lock across both threads and processes):

1. In `MigrationRunner.apply()`, either wrap the entire `pending(migrations)` + migration execution loop in `with self._backend.transaction() as conn:` (or re-query `__norma_migrations` for `spec.version` using `conn` inside each per-migration `transaction()`, verifying checksum compatibility and skipping if already recorded). Inside `transaction()`, `self._tx_owner == threading.get_ident()`, so `self.pending()`/`self.applied()` reads directly from the serialized writer connection under `BEGIN IMMEDIATE`.
2. In `ensure_additive_columns()`, move `PRAGMA table_info({safe_table})` inside `with backend.transaction() as conn:` and execute it on `conn` before computing missing columns and issuing `ALTER TABLE ... ADD COLUMN`.

*(Not tested in this read-only confirmation pass.)*

## Bug 15: Guarded FullTextBackend.upsert_document Clobbers Newer Content's Metadata

**Conditions** · Requires concurrent content and metadata-only updates targeting the same document key

**Location**: src/norma/retrieval/fts.py:136-157, src/norma/retrieval/pg.py:100-125

### Impact

When two writers concurrently call `upsert_document()` for the same `(namespace, doc_id)` — one updating the document's indexed content (and optionally its metadata) and the other updating only metadata against the prior content — the backend permanently persists a torn document that pairs the newer body/FTS index with the stale writer's metadata. If the content-updating writer also updated metadata, its metadata update is silently lost.

- **Observed harm (SQLite)**: Real callers of `SQLiteFullTextBackend.search()` (`src/norma/retrieval/fts.py`) and `HybridRetriever.search()` (`src/norma/retrieval/hybrid.py:153-205`) directly receive a `FullTextHit` / `HybridHit` whose `snippet` reflects the new content (`c2`) while its `metadata` contains the stale writer's metadata (`m2`). Because `reciprocal_rank_fusion()` applies `merged_meta.update(fts_entry[1].metadata)` at `src/norma/retrieval/hybrid.py:119-120`, the clobbered FTS metadata also overrides vector metadata in hybrid search results. The corrupted row does **not** self-heal: it remains permanently on disk across database close and reopen.
- **Conditional consequence (PostgreSQL)**: `PostgresFullTextBackend.upsert_document()` (`src/norma/retrieval/pg.py:96-157`) implements the identical unguarded read-then-update SQL pattern across separate pooled connections while explicitly declaring `supports_concurrent_writers=True` (`src/norma/retrieval/pg.py:93`). Live PostgreSQL execution was not possible in this environment (`postgres`/`psycopg` unavailable), so PostgreSQL impact is established by code parity with the reproduced SQLite failure.

### Trigger scenario

**Configuration**: File-backed WAL `SQLiteBackend` (default configuration: `wal_mode=True`, `reader_pool_size=4`) with `SQLiteFullTextBackend`, accessed concurrently by two threads on the same `SQLiteBackend` instance or by two independent `SQLiteBackend` handles on the same database file (the same interleaving also occurs on `:memory:` SQLite and in `PostgresFullTextBackend` over its connection pool).

**Initial state**: Document `(namespace="default", doc_id="d1")` is stored with `(body=c1, content_hash=H(c1), metadata=m1)`.

| Step | Writer 1 (`upsert_document(c2, m1 or m3)`) | Writer 2 (`upsert_document(c1, m2)`) | Persisted row `(body, metadata)` |
|---|---|---|---|
| 1 | `SELECT content_hash, metadata_json` outside transaction → reads `(H(c1), m1)`; sees `H(c2) != H(c1)` and selects full-upsert path. | — | `(c1, m1)` |
| 2 | — | `SELECT content_hash, metadata_json` outside transaction (on pooled WAL reader) → reads `(H(c1), m1)`; sees `H(c1) == H(c1)` and `m2 != m1`, selects metadata-only `UPDATE` path. | `(c1, m1)` |
| 3 | Enters `with self._backend.transaction()`, upserts `(c2, H(c2), m1/m3)` into `__norma_fts_docs` and re-indexes `c2` in `__norma_fts_index`, commits. | Waiting to enter write transaction. | `(c2, m1/m3)` |
| 4 | Returns `True`. | Enters `with self._backend.transaction()`, runs `UPDATE __norma_fts_docs SET metadata_json = m2 WHERE namespace = ? AND doc_id = ?` without checking `content_hash`, commits, returns `False`. | **`(c2, m2)` (torn / non-linearizable)** |

### Root cause

Both full-text backends perform a check-then-act read outside any write transaction and then execute an unguarded metadata-only `UPDATE`:

1. **`SQLiteFullTextBackend.upsert_document()`** (`src/norma/retrieval/fts.py:136-157` in `HEAD` `94abe9e`; worktree `src/norma/retrieval/fts.py:155-191`):
   - Reads `(content_hash, metadata_json)` via `self._backend.query(...)` before entering `with self._backend.transaction()`.
   - In `SQLiteBackend.query()` (`src/norma/storage/sqlite.py:245-307`), file-backed queries outside an active transaction run on a pooled read-only WAL connection without acquiring `self._writer_lock` (and even `:memory:` queries release `self._writer_lock` immediately after `fetchall()`). Thus Writer 2 can read the pre-commit snapshot `(H(c1), m1)` even while Writer 1 is actively holding `_writer_lock` inside its FTS5 rewrite transaction.
   - When `str(row["content_hash"]) == new_hash` and `metadata_json` differs, the metadata-only branch opens a separate `BEGIN IMMEDIATE` transaction and runs:
     ```sql
     UPDATE __norma_fts_docs
     SET metadata_json = ?
     WHERE namespace = ? AND doc_id = ?
     ```
     Because the `UPDATE` neither re-reads `content_hash` inside the transaction nor predicates on `AND content_hash = ?`, it unconditionally overwrites `metadata_json` on whatever newer content Writer 1 committed in the meantime.
2. **`PostgresFullTextBackend.upsert_document()`** (`src/norma/retrieval/pg.py:100-125`):
   - Performs `self._backend.query("SELECT content_hash, metadata_json ...")` on one pooled connection and `self._backend.execute("UPDATE ... SET metadata_json = %s::jsonb WHERE namespace = %s AND doc_id = %s", ...)` in a second autocommit transaction with no `SELECT ... FOR UPDATE`, no enclosing transaction, and no `AND content_hash = %s` guard.
3. As a secondary concurrency issue in the same methods, `self.fts_mutation_count += 1` (`src/norma/retrieval/fts.py:199,214` `HEAD`; `confirmation/shared-worktree/src/norma/retrieval/pg.py#L156,L165`) executes outside any lock.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 34/50 |
| Public API | 43/50 |
| Public API | 24/50 |

- **Test file**: `repro/test_bugMC-15_fts_metadata_clobber.py`
- **Method**: Level 0 (`Public API`) — pure public API calls with real multi-threading (`threading.Barrier(2)`), zero source modifications, zero sleep/timing hooks, zero tracing hooks (asserted `_tla_trace.is_enabled("retrieval") is False`).
- **Command**:
  ```bash
  timeout -k 10s 2m env PYTHONPATH=confirmation/shared-worktree/src .venv/bin/pytest -v -s repro/test_bugMC-15_fts_metadata_clobber.py < /dev/null
  ```
- **Decisive verbatim output**:
  ```text
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-15_fts_metadata_clobber.py::test_level0_public_api_fts_metadata_clobber [MC-15 Level 0 Public API] Exact CE batch (rw1=(c2,m1), rw2=(c1,m2)): 34/50 clobbered
  [MC-15 Level 0 Public API] Lost-update batch (rw1=(c2,m3), rw2=(c1,m2)): 43/50 clobbered
  [MC-15 Consumer: HybridRetriever.search] doc_id=ce-doc-2 snippet='beta_c2_token_ce-doc-2 updated_paddi' metadata={'tag': 'm2'} (expected metadata={'tag': 'm1'} for c2, or snippet=alpha_c1 for m2)
  [MC-15 Consumer: HybridRetriever.search (lost rw1 meta)] doc_id=lost-meta-doc-0 snippet='beta_c2_token_lost-meta-doc-0 updated_padd' metadata={'tag': 'm2'} (rw1's metadata {'tag': 'm3'} permanently clobbered by rw2's {'tag': 'm2'})
  [MC-15 Permanence after reopen] doc_id=ce-doc-2 snippet='beta_c2_token_ce-doc-2 updated_paddi' metadata={'tag': 'm2'}
  PASSED
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-15_fts_metadata_clobber.py::test_level0_two_handles_fts_metadata_clobber [MC-15 Level 0 Public API (two WAL handles)] 24/50 clobbered
  PASSED
  runs/p1-norma/norma/.specular-output/repro/test_bugMC-15_fts_metadata_clobber.py::test_control_sequential_orders_never_clobber PASSED

  ============================== 3 passed in 0.49s ===============================
  ```
- **Observed vs expected**:
  - **Observed**: In 34/50 trials (exact `(c2, m1)` vs `(c1, m2)` batch), 43/50 trials (`(c2, m3)` vs `(c1, m2)` lost-metadata batch), and 24/50 trials (two independent WAL handles), `SQLiteFullTextBackend.search()` and `HybridRetriever.search()` returned `snippet='beta_c2_token_...'` paired with `metadata={'tag': 'm2'}` — a state neither writer submitted — and this state persisted unchanged after closing and reopening the SQLite database.
  - **Expected**: Any serializable execution of `rw1` and `rw2` must yield either `(c2, m1)` (resp. `(c2, m3)`) or `(c1, m2)`, never `(c2, m2)`.
- **Negative control**: `test_control_sequential_orders_never_clobber` (PASSED) verified both sequential orders (`rw1` then `rw2` → `(c1, m2)`; `rw2` then `rw1` → `(c2, m3)`) never produce `(c2, m2)`.

### Suggested fix

1. **`SQLiteFullTextBackend.upsert_document()`** (`src/norma/retrieval/fts.py`):
   - Perform the `SELECT content_hash, metadata_json` check **inside** the same `with self._backend.transaction() as conn:` (`BEGIN IMMEDIATE`, holding `self._writer_lock`) as the conditional metadata-only `UPDATE` or full upsert + FTS5 update.
   - If the fast-path no-op check is still desired before writing, either accept taking `BEGIN IMMEDIATE` directly (since `upsert_document` is a write API) or guard the metadata-only `UPDATE` with `AND content_hash = ?` inside the transaction and re-evaluate / execute the full upsert when `cur.rowcount == 0`.
   - Move `self.fts_mutation_count += 1` inside the `_writer_lock`-protected transaction completion path (or guard with a lock) in both `upsert_document()` and `delete_document()`.
2. **`PostgresFullTextBackend.upsert_document()`** (`src/norma/retrieval/pg.py:96-157`):
   - Wrap the `SELECT content_hash, metadata_json FROM {self._table} WHERE namespace = %s AND doc_id = %s FOR UPDATE` and the subsequent metadata-only `UPDATE` (with `AND content_hash = %s`) or `INSERT ... ON CONFLICT DO UPDATE` inside a single `with self._backend.transaction() as conn:` block, and guard `self.fts_mutation_count` with a lock.
3. **Fix test status**: Not tested (confirmation ran against a read-only shared worktree).

## Bug 16: VectorBackend Outside-Transaction Checks Allow Deleting Active Generation and Dual-Active Races

**Location**: `src/norma/retrieval/vector.py:291-347`, `src/norma/retrieval/pg.py:377-401`

### Impact

When `SQLiteVectorBackend.activate_generation(g1)` and `SQLiteVectorBackend.delete_generation(g1)` run concurrently on a non-active (`building` or `retired`) generation `g1` while another generation `g0` is active:

- **Live active generation deleted with full vector data loss (observed)**: `activate_generation("g1")` retires `g0`, promotes `g1` to `'active'`, and returns `VectorGeneration(status='active')`, while `delete_generation("g1")` bypasses its `VectorValidationError` guard, deletes the now-active `g1` row, cascade-deletes every vector belonging to `g1` via `ON DELETE CASCADE`, and returns `True`.
- **Old active generation retired + `AssertionError` crash (observed)**: In the symmetric interleaving (or when `delete_generation("g1")` commits before `activate_generation("g1")`'s post-commit read), `activate_generation("g1")` retires `g0`, executes an unchecked `UPDATE ... WHERE generation_id = 'g1'` affecting 0 rows, commits the retirement of `g0`, and crashes with `AssertionError` (`assert updated is not None`).
- **Permanent retrieval outage for real callers (observed)**: In both outcomes the database is durably left with `g0` in `'retired'` state, `g1` and all its vectors permanently deleted, and zero active generations. After closing and reopening `SQLiteBackend`, `SQLiteVectorBackend.active_generation()` returns `None`, and both `SQLiteVectorBackend.search()` and `HybridRetriever.search()` permanently return `[]` until an operator manually activates another generation (and `g1`'s vectors are unrecoverably lost).
- **Conditional PostgreSQL counterpart**: `PgVectorBackend.activate_generation()` (`src/norma/retrieval/pg.py:377-401`) uses the same outside-transaction read, unchecked `UPDATE`, and post-commit `assert updated is not None` (and lacks a partial unique index enforcing a single active generation per namespace), although `PgVectorBackend` does not implement `delete_generation()`.

### Trigger scenario

Required configuration: default file-backed `SQLiteBackend(db_path)` (WAL mode with serialized writer transactions and pooled WAL readers) wrapped by `SQLiteVectorBackend`.

1. Setup: `g0` is active (serving vectors); `g1` exists in `'building'` state (new index build) or `'retired'` state (rollback target) with vectors upserted.
2. **Thread 1** calls `vec.activate_generation("g1")`: reads `g1` via `_get_generation("g1")` outside `transaction()`, then enters `transaction()` and updates `g0` to `'retired'`.
3. **Thread 2** calls `vec.delete_generation("g1")`: executes `_get_generation("g1")` outside `transaction()` on a pooled WAL reader connection, observes `g1.status != "active"` (still `'building'`/`'retired'` in the committed WAL snapshot), passes the `VectorValidationError` check, and waits on `_writer_lock`.
4. **Thread 1** updates `g1` to `'active'`, commits, and reads `updated = self._get_generation("g1")`, returning `VectorGeneration(generation_id="g1", status="active")`.
5. **Thread 2** acquires `_writer_lock`, executes `DELETE FROM __norma_vector_generations WHERE generation_id = 'g1'` (with `ON DELETE CASCADE` wiping `__norma_vectors` for `g1`), commits, and returns `True`.
6. Subsequent calls to `vec.active_generation()`, `vec.search(...)`, and `HybridRetriever(vector=vec).search(...)` — including on a freshly reopened `SQLiteBackend` — observe `None` / `[]`.

*(Symmetric ordering: Thread 1 reads `g1` outside `transaction()`; Thread 2 deletes `g1` and commits; Thread 1 enters `transaction()`, retires `g0`, updates 0 rows for `g1`, commits, and raises `AssertionError` at `assert updated is not None`, leaving the same permanent zero-active-generation state.)*

### Root cause

In `SQLiteVectorBackend` (uninstrumented `HEAD` `94abe9e` line numbers; instrumented checkout lines in parentheses):

1. **Outside-transaction status check and unguarded `DELETE`** — `src/norma/retrieval/vector.py:355-388`: `delete_generation()` fetches `target = self._get_generation(generation_id)` via `self._backend.query(...)` **outside** `with self._backend.transaction() as conn:`. Because `SQLiteBackend.query()` (`src/norma/storage/sqlite.py:245-307`) runs on a pooled read-only WAL connection without `_writer_lock` (and even in `:memory:` mode releases `_writer_lock` before `transaction()`), the `if target.status == "active": raise VectorValidationError(...)` guard checks stale state. Inside `transaction()`, the statement `DELETE FROM __norma_vector_generations WHERE generation_id = ?` lacks `AND status != 'active'` and performs no in-transaction re-check, allowing deletion of a newly activated generation and cascading deletion of its vectors (`FOREIGN KEY (generation_id) REFERENCES __norma_vector_generations(generation_id) ON DELETE CASCADE`, `vector.py:190-192`).
2. **Outside-transaction existence check, unchecked `UPDATE`, and post-commit read** — `src/norma/retrieval/vector.py:292-340` (and `src/norma/retrieval/pg.py:377-401`): `activate_generation()` reads `target` outside `transaction()`, retires the previously active generation inside `transaction()`, then executes `UPDATE __norma_vector_generations SET status = 'active', activated_at = ? WHERE generation_id = ?` without checking `rowcount == 1`. If `generation_id` was concurrently deleted before the transaction began, the retirement of the prior active generation still commits and the post-commit `self._get_generation(generation_id)` triggers `assert updated is not None` (`AssertionError`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 48/50 |
| Public API | 46/50 |
| Public API | 50/50 |

- **Test path**: `repro/test_bugMC-16_vector_generation_toctou.py`
- **Source modification**: None (read-only shared worktree; tracing explicitly asserted disabled via `assert not _tla_trace.is_enabled("retrieval")`).
- **Exact command**:
  ```bash
  timeout -k 10s 2m .venv/bin/python repro/test_bugMC-16_vector_generation_toctou.py < /dev/null 2>&1 | tee confirmation/MC-16/repro.log
  ```
- **Batches**: Three Level 0 (`Public API`, zero sleeps/hooks/patches) concurrent batches of 50 trials each:
  1. `natural_building` (`t1.start(); t2.start()`, `g1` in `'building'` state, 500 vectors): **48/50** triggered active-generation deletion where both `activate_generation('g1')` returned `status='active'` and `delete_generation('g1')` returned `True`.
  2. `natural_retired_rollback` (`t1.start(); t2.start()`, `g1` in `'retired'` state, 500 vectors): **46/50** triggered the same active-generation deletion during rollback vs GC.
  3. `barrier_building` (`threading.Barrier(2)`, `g1` in `'building'` state, 500 vectors): **50/50** triggered `delete_generation('g1') -> True` + `activate_generation('g1')` retiring `g0`, committing, and raising `AssertionError`.
- **Control (sequential)**: Both serialized orders passed — `activate('g1')` then `delete('g1')` raised `VectorValidationError` leaving `g1` active and searchable; `delete('g1')` then `activate('g1')` raised `KeyError` leaving `g0` active and searchable.
- **Decisive verbatim output** (full log in `confirmation/MC-16/repro.log`):
  ```text
  [CONTROL] Sequential controls passed: active generation preserved in both orders.
  [LEVEL 0 - Public API (natural_building)] trials=50, total_zero_active_corrupted=48/50 (race_a_active_deleted_both_succeeded=48, race_b_or_postcommit_assertion_error=0, clean_activate_first=2, clean_delete_first=0, other=0)
  [LEVEL 0 - natural_building SAMPLE RACE A (MC-16 CE)] trial=0: activate_generation('g1') returned status='active', delete_generation('g1') returned True (expected VectorValidationError); after reopen: active_generation()=None, gens={'g0': 'retired'}, vector_counts={'g0': 1} (500 vectors in g1 cascade-deleted), vec.search()=[], HybridRetriever.search()=[]
  [LEVEL 0 - Public API (natural_retired_rollback)] trials=50, total_zero_active_corrupted=46/50 (race_a_active_deleted_both_succeeded=46, race_b_or_postcommit_assertion_error=0, clean_activate_first=4, clean_delete_first=0, other=0)
  [LEVEL 0 - natural_retired_rollback SAMPLE RACE A (MC-16 CE)] trial=0: activate_generation('g1') returned status='active', delete_generation('g1') returned True (expected VectorValidationError); after reopen: active_generation()=None, gens={'g0': 'retired'}, vector_counts={'g0': 1} (500 vectors in g1 cascade-deleted), vec.search()=[], HybridRetriever.search()=[]
  [LEVEL 0 - Public API (barrier_building)] trials=50, total_zero_active_corrupted=50/50 (race_a_active_deleted_both_succeeded=0, race_b_or_postcommit_assertion_error=50, clean_activate_first=0, clean_delete_first=0, other=0)
  [LEVEL 0 - barrier_building SAMPLE RACE B (AssertionError + retired g0)] trial=0: activate_generation('g1') raised AssertionError, delete_generation('g1') returned True; after reopen: active_generation()=None, gens={'g0': 'retired'}, vector_counts={'g0': 1}, vec.search()=[], HybridRetriever.search()=[]
  BUG REPRODUCED AT LEVEL 0 (Public API): live active generation deleted and old active generation retired, permanently leaving zero active generations.
  ```
- **Observed vs expected**: Expected serialized fail-closed semantics — either `g1` activates and `delete_generation('g1')` raises `VectorValidationError`, or `g1` is deleted and `activate_generation('g1')` raises `KeyError` without retiring `g0`. Observed: live active `g1` and its 500 vectors are deleted while `g0` is retired, permanently leaving `active_generation() is None` and empty search results.

### Suggested fix

Move all precondition reads, mutations, and post-update fetches inside the same `with self._backend.transaction() as conn:` block (not yet tested in this read-only worktree):

1. In `SQLiteVectorBackend.delete_generation()` (`src/norma/retrieval/vector.py`):
   - Perform `SELECT status FROM __norma_vector_generations WHERE generation_id = ?` inside `with self._backend.transaction() as conn:`.
   - Return `False` if missing; raise `VectorValidationError` if `status == "active"`.
   - Defense in depth: execute `DELETE FROM __norma_vector_generations WHERE generation_id = ? AND status != 'active'` and verify `cur.rowcount == 1`.
2. In `SQLiteVectorBackend.activate_generation()` (`src/norma/retrieval/vector.py`) and `PgVectorBackend.activate_generation()` (`src/norma/retrieval/pg.py`):
   - Perform the target lookup (`SELECT * FROM ... WHERE generation_id = ?` — with `FOR UPDATE` on PostgreSQL plus a partial unique index `CREATE UNIQUE INDEX ... ON __norma_vector_generations(namespace) WHERE status = 'active'`) **inside** `with self._backend.transaction() as conn:`, raising `KeyError` before retiring any existing active generation.
   - Verify the target `UPDATE` affects 1 row before committing, and read the updated row from the same `conn` before leaving the transaction (eliminating the post-commit `AssertionError`).

## Bug 17: BoundedPoller.run Discards run_once False Return and Miscounts Contention as Success

**Location**: src/norma/runtime/poller.py:43-51,64-68

### Impact

Any caller of `BoundedPoller.run()` experiences three permanent, directly observable correctness failures whenever a tick contends on the single-flight lock:

1. **Inflated `PollSummary.succeeded`**: `BoundedPoller.run()` returns a frozen `PollSummary` whose `succeeded` count includes skipped ticks in which the callback never ran. With an always-failing callback, callers observe `succeeded > 0` while actual callback successes remain `0`.
2. **Premature `max_ticks` exhaustion**: Each contended tick increments `ticks` before attempting the lock, consuming the `max_ticks` budget without executing the callback. A `run(max_ticks=N)` call can finish after `0` actual callback executions while reporting `ticks=N, succeeded=N`.
3. **Bypassed consecutive error limit**: Because a contended tick unconditionally executes `consecutive_errors = 0`, a single contended tick between failing callback executions resets the streak and prevents `stopped_by_error_limit=True` from halting the poller even when 100% of callback executions raise exceptions.

None of these effects recover or are corrected downstream: `PollSummary` is returned directly to the caller, consumed `max_ticks` are never restored, and reset `consecutive_errors` permanently masks prior failures.

### Trigger scenario

Preconditions: A single `BoundedPoller` instance (`norma.runtime.BoundedPoller`, exported in `src/norma/runtime/__init__.py:4-17`) configured with any `callback` (for example, one that raises on every invocation) and `max_consecutive_errors >= 2`.

1. **Thread A** invokes the public method `poller.run_once()` (e.g., an on-demand sync trigger, webhook, or a second concurrent `poller.run()` loop). `run_once()` acquires `self._lock` and begins executing `self._callback()`.
2. While Thread A still holds `self._lock`, **Thread B** executes a tick inside `poller.run(max_ticks=...)`:
   - `ticks` is incremented (`ticks += 1`).
   - `self.run_once()` attempts `self._lock.acquire(blocking=False)`, fails, and returns `False` without calling `self._callback()`.
   - `run()` discards the `False` return value, increments `succeeded += 1`, and resets `consecutive_errors = 0`.
3. **Thread B** returns `PollSummary(ticks=1, succeeded=1, failed=0, stopped_by_error_limit=False)` (for `max_ticks=1`) despite `0` callback successes; or, if Tick 1 had already failed (`consecutive_errors=1`) and Tick 3 fails again, `run(max_ticks=3)` with `max_consecutive_errors=2` finishes with `PollSummary(ticks=3, succeeded=1, failed=2, stopped_by_error_limit=False)` instead of halting with `stopped_by_error_limit=True`.

### Root cause

In `src/norma/runtime/poller.py` (clean snapshot `HEAD` `94abe9e`, lines 43–51 and 64–68; identical logic in the instrumented checkout at lines 70–95 and 128–133):

- `BoundedPoller.run_once()` (`poller.py:43-51`) uses non-blocking single-flight locking (`self._lock.acquire(blocking=False)`) and returns `False` without executing `self._callback()` when another tick is already in flight, versus `True` when the callback actually executes and succeeds.
- `BoundedPoller.run()` (`poller.py:64-68`) increments `ticks += 1` unconditionally, calls `self.run_once()` without capturing or checking its boolean return value, and then unconditionally runs `succeeded += 1` and `consecutive_errors = 0`:

```python
            ticks += 1
            try:
                self.run_once()
                succeeded += 1
                consecutive_errors = 0
            except Exception:
```

Because `run_once()` returning `False` does not raise an exception, the loop treats lock contention identically to a successful callback invocation.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 20/20 |
| Controlled timing | 5/5 |

- **Test file**: `repro/test_bugMC-17_poller_contention_miscount.py`
- **Full captured log**: Bug 17.log (`repro/MC-17.log`)
- **Source modification**: None (reproduced at Level 0 and Level 1 on unmodified `BoundedPoller` logic, with tracing disabled by default and verified against clean `HEAD` `94abe9e`).
- **Exact command**:

```bash
timeout -k 10s 2m .venv/bin/pytest -v -s repro/test_bugMC-17_poller_contention_miscount.py < /dev/null 2>&1 | tee repro/MC-17.log
```

- **Decisive verbatim output lines**:

```text
runs/p1-norma/norma/.specular-output/repro/test_bugMC-17_poller_contention_miscount.py::TestBugMC17PollerContentionMiscount::test_clean_head_uninstrumented_parity [MC-17][Clean HEAD 94abe9e parity] exact_mc_trace=True summary_a=PollSummary(ticks=1, succeeded=1, failed=0, stopped_by_error_limit=False) (actual_successes=0, entries=1); error_masking=True summary_b=PollSummary(ticks=3, succeeded=1, failed=2, stopped_by_error_limit=False) (actual_successes=0, entries=3)
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-17_poller_contention_miscount.py::TestBugMC17PollerContentionMiscount::test_level0_public_api_batch [MC-17][Level 0 Public API] triggered=20/20 sample_summary=PollSummary(ticks=3, succeeded=3, failed=0, stopped_by_error_limit=False) actual_successes=0 actual_callback_calls=1
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-17_poller_contention_miscount.py::TestBugMC17PollerContentionMiscount::test_level1_controlled_timing_batch [MC-17][Level 1 Controlled timing - Exact MC trace] triggered=5/5 summary=PollSummary(ticks=1, succeeded=1, failed=0, stopped_by_error_limit=False) actual_successes=0
[MC-17][Level 1 Controlled timing - Error-limit masking] triggered=5/5 summary=PollSummary(ticks=3, succeeded=1, failed=2, stopped_by_error_limit=False) actual_successes=0
[MC-17][Level 1 Controlled timing - Concurrent run()] triggered=5/5 summary=PollSummary(ticks=1, succeeded=1, failed=0, stopped_by_error_limit=False) actual_successes=0
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-17_poller_contention_miscount.py::TestBugMC17PollerContentionMiscount::test_negative_control_uncontended [MC-17][Negative control - Uncontended] summary=PollSummary(ticks=2, succeeded=0, failed=2, stopped_by_error_limit=True)
PASSED
```

- **Observed vs. expected behavior**:
  - **Level 0 (`Public API`, uncoordinated concurrent `run_once()` + `run(max_ticks=3)` on a 20ms always-failing callback)**: Observed `PollSummary(ticks=3, succeeded=3, failed=0, stopped_by_error_limit=False)` with `actual_successes=0` in `20/20` trials. Expected `succeeded=0` (never exceeding actual successful callback executions).
  - **Level 1 (`Controlled timing`)**:
    - Single contended tick (`max_ticks=1`): Observed `PollSummary(ticks=1, succeeded=1, failed=0, stopped_by_error_limit=False)` with `actual_successes=0` (`5/5`). Expected `succeeded=0`.
    - Error-limit masking (`max_consecutive_errors=2, max_ticks=3`, Tick 1 fails, Tick 2 contends, Tick 3 fails): Observed `PollSummary(ticks=3, succeeded=1, failed=2, stopped_by_error_limit=False)` (`5/5`). Expected `succeeded=0` and `stopped_by_error_limit=True` after the two consecutive failing callback executions.
    - Concurrent `run()` loops: Observed `PollSummary(ticks=1, succeeded=1, failed=0, stopped_by_error_limit=False)` on the contending loop with `actual_successes=0` (`5/5`).
- **Controls**:
  - **Negative control (uncontended)**: Running the same always-failing callback with `max_consecutive_errors=2, max_ticks=3` without lock contention returned `PollSummary(ticks=2, succeeded=0, failed=2, stopped_by_error_limit=True)`.
  - **Clean `HEAD` (`94abe9e`) parity control**: Loading the uninstrumented `HEAD:src/norma/runtime/poller.py` reproduced the exact same `PollSummary(ticks=1, succeeded=1, failed=0, stopped_by_error_limit=False)` and `PollSummary(ticks=3, succeeded=1, failed=2, stopped_by_error_limit=False)` results.

### Suggested fix

Check the boolean return value of `self.run_once()` inside `BoundedPoller.run()` (`src/norma/runtime/poller.py:64-68`):

```python
            try:
                executed = self.run_once()
                if executed:
                    ticks += 1
                    succeeded += 1
                    consecutive_errors = 0
                else:
                    skipped += 1  # optional PollSummary.skipped field with default=0 for backward compatibility
            except Exception:
                ticks += 1
                failed += 1
                consecutive_errors += 1
                if consecutive_errors >= self._max_consecutive_errors:
                    stopped_by_error = True
                    break
```

If callers still expect `max_ticks` to bound total loop attempts even under sustained contention, keep `ticks += 1` (or track `skipped` separately while still gating `succeeded += 1` and `consecutive_errors = 0` strictly behind `if executed:`). Note: **Not tested** (shared source worktree is read-only).

## Bug 18: Go and Rust CircuitBreaker Permanently Wedges in half_open After Probe Panic (Liveness)

**Conditions** · Requires a caller or server boundary that recovers from callback panics

**Location**: `go/jobs/breaker.go:115-125`, `go/jobs/breaker.go:146-151`, `rust/crates/norma-core/src/jobs.rs:167-204`

### Impact

When a Go or Rust caller shares a `CircuitBreaker` across requests or worker threads and a half-open probe callback panics (with the panic caught by a Go `recover()` middleware/HTTP server or Rust `std::panic::catch_unwind` / panicking worker thread), the breaker permanently leaks a half-open probe slot. With `half_open_max_calls == 1` (the standard single-probe setting), a single panicking probe permanently wedges the breaker in `half_open`: every subsequent call — even after the upstream is healthy and arbitrarily many `recovery_timeout` cooldown windows elapse — immediately fails with `ErrCircuitOpen` / `CallError::CircuitOpen` (`half-open probe capacity exhausted`). With `half_open_max_calls == K`, `K` panicking probes produce the same permanent outage. The breaker never recovers on its own; only an explicit manual `Reset()` / `reset()` call clears the wedged state.

### Trigger scenario

Required configuration: Go `jobs.NewCircuitBreaker(name, failureThreshold, recoveryTimeout, halfOpenMaxCalls, clock)` or Rust `CircuitBreaker::new(name, failure_threshold, recovery_timeout, half_open_max_calls)` with `failureThreshold >= 1`, any finite `recoveryTimeout >= 0`, and `halfOpenMaxCalls = 1` (or `K >= 1`).

1. Invoke normal failing calls (`failureThreshold` times) until the breaker transitions `closed` → `open`.
2. Wait at least `recoveryTimeout` and poll `State()` / `state()` (or invoke `Call()` / `call()`), transitioning `open` → `half_open` with `half_open_in_flight = 0`.
3. Invoke a half-open probe whose callback panics (`panic(...)`), with the panic caught by caller/server panic isolation (Go `defer recover()` or Rust worker thread / `catch_unwind`) so the process and shared `CircuitBreaker` stay alive. (For `half_open_max_calls = K`, repeat `K` times.)
4. Restore upstream health so all subsequent callbacks would succeed, wait arbitrarily many `recoveryTimeout` intervals (`10×` `recoveryTimeout` in the reproduction), and keep calling `Call()` / `call()`. Every call is rejected permanently with `half-open probe capacity exhausted`.

### Root cause

- **Go (`go/jobs/breaker.go`)**:
  - `beforeCall()` (`go/jobs/breaker.go:172-187`, uninstrumented `HEAD` lines `146-151`) increments `b.halfOpenInFlight++` while `b.state == StateHalfOpen` and rejects calls whenever `b.halfOpenInFlight >= b.halfOpenMaxCalls`.
  - `Call(fn func() error) error` (`go/jobs/breaker.go:123-141`, uninstrumented `HEAD` lines `115-125`) invokes `fn()` without any `defer` cleanup. When `fn()` panics, unwinding skips both `recordFailure()` and `recordSuccess()`, leaving `b.state == StateHalfOpen` and `b.halfOpenInFlight` permanently incremented.
  - `maybeTransitionToHalfOpenLocked()` (`go/jobs/breaker.go:158-163`, uninstrumented `HEAD` lines `132-137`) only runs when `b.state == StateOpen`, so elapsed time never clears `b.halfOpenInFlight` once in `StateHalfOpen`.

- **Rust (`rust/crates/norma-core/src/jobs.rs`)**:
  - `CircuitBreaker::call` (`rust/crates/norma-core/src/jobs.rs:205-247`, uninstrumented `HEAD` lines `167-204`) locks `self.inner`, increments `guard.half_open_in_flight += 1` under `BreakerState::HalfOpen`, and drops the `MutexGuard` before invoking `op()`.
  - Because no RAII `Drop` guard tracks the admitted probe, a panic inside `op()` unwinds past `match op()` without calling `record_success()`, `record_failure()`, or decrementing `half_open_in_flight` (and without poisoning the mutex).
  - `maybe_transition_to_half_open` (`rust/crates/norma-core/src/jobs.rs:129-139`) only fires when `guard.state == BreakerState::Open`, so waiting past `recovery_timeout` never unwedges `BreakerState::HalfOpen`.

By contrast, Python's `CircuitBreaker` (`src/norma/jobs/breaker.py:150-237`, uninstrumented `HEAD` lines `107-163`) tracks `_half_open_epoch` and releases the probe slot in `except BaseException:` via `_release_half_open_probe(probe_epoch)`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 12/12 |

- **Test script**: `repro/test_bugMC-18_breaker_half_open_wedge.sh`
- **Method**: Level 0 (`Public API`) — no source modification, no state injection, real wall-clock timers (`clock == nil` in Go, `CircuitBreaker::new` in Rust) with `recoveryTimeout = 20ms`, polling and invoking healthy callbacks across `10×` `recoveryTimeout` (`200ms`).
- **Source modifications**: None.
- **Exact command**:
```bash
timeout -k 10s 3m repro/test_bugMC-18_breaker_half_open_wedge.sh confirmation/shared-worktree < /dev/null
```
- **Decisive verbatim output** (affected Go and Rust implementations; full log at `confirmation/MC-18/repro.log`):
```text
--- Go CircuitBreaker (go/jobs/breaker.go) ---
  [Go trial 1 tick  1/10 elapsed=20ms] state=half_open healthy_runs=0 err=circuit breaker is open: circuit breaker "go-upstream" half-open probe capacity exhausted
  [Go trial 1 tick  5/10 elapsed=101ms] state=half_open healthy_runs=0 err=circuit breaker is open: circuit breaker "go-upstream" half-open probe capacity exhausted
  [Go trial 1 tick 10/10 elapsed=201ms] state=half_open healthy_runs=0 err=circuit breaker is open: circuit breaker "go-upstream" half-open probe capacity exhausted
  [Go trial 1 summary] final_state=half_open failures=1 healthy_runs=0 exhausted_rejects=10/10 elapsed=201ms wedged=true
Go (halfOpenMaxCalls=1) wedged: 5/5
Go (halfOpenMaxCalls=2 after 2 panics) wedged: true

--- Rust CircuitBreaker (rust/crates/norma-core/src/jobs.rs) ---
  [Rust trial 1 tick  1/10 elapsed=20ms] state=HalfOpen healthy_runs=0 err=circuit open: circuit breaker 'rust-upstream' half-open probe capacity exhausted
  [Rust trial 1 tick  5/10 elapsed=100ms] state=HalfOpen healthy_runs=0 err=circuit open: circuit breaker 'rust-upstream' half-open probe capacity exhausted
  [Rust trial 1 tick 10/10 elapsed=200ms] state=HalfOpen healthy_runs=0 err=circuit open: circuit breaker 'rust-upstream' half-open probe capacity exhausted
  [Rust trial 1 summary] final_state=HalfOpen failures=1 healthy_runs=0 exhausted_rejects=10/10 elapsed=200ms wedged=true
Rust (half_open_max_calls=1) wedged: 5/5
Rust (half_open_max_calls=2 after 2 panics) wedged: true
```
- **Observed vs. expected**: After the panicking half-open probe unwinds, the upstream is healthy and 10 active caller attempts span `200ms` (`10×` `recoveryTimeout`), yet `healthy_runs=0`, `state` stays `half_open`, and `10/10` calls fail with `half-open probe capacity exhausted`. Expected behavior is that the probe slot is released (or the breaker re-opens and recovers after one cooldown) so a subsequent healthy call executes and closes the breaker.
- **Controls (reported separately from the batch table above)**:
  - **Python negative control (`src/norma/jobs/breaker.py`)**: Under the same `failure_threshold=1`, `recovery_timeout_s=0.02`, `half_open_max_calls=1` setup, aborting a half-open probe with `KeyboardInterrupt` (`BaseException`) releases the probe slot and the next healthy call succeeds and closes the breaker:
    ```text
    [Python control] post_abort_state=half_open next_call_result='healthy' final_state=closed recovered=True
    ```
  - **Clean uninstrumented `HEAD` (`94abe9e`) control**: Re-running the exact same script against a clean `git archive HEAD` checkout reproduced identically (`Go 5/5`, `Go multi true`, `Rust 5/5`, `Rust multi true`, `Python recovered=True`; see `confirmation/MC-18/repro-clean-head.log`).

### Suggested fix

Add epoch-guarded unwind cleanup matching Python's `CircuitBreaker._release_half_open_probe` (`src/norma/jobs/breaker.py:150-170`) — or record failure on unwind if panics are intended to re-open the breaker — in both Go and Rust:

- **Go (`go/jobs/breaker.go`)**: Track `halfOpenEpoch uint64` incremented in `maybeTransitionToHalfOpenLocked()`. Return `(probeEpoch uint64, isHalfOpen bool, err error)` from `beforeCall()`. In `Call()`, track `completed := false` before invoking `fn()` and install a `defer` that, if `!completed && isHalfOpen`, acquires `b.mu` and decrements `b.halfOpenInFlight` when `b.state == StateHalfOpen && b.halfOpenEpoch == probeEpoch && b.halfOpenInFlight > 0` (without suppressing the original panic).
- **Rust (`rust/crates/norma-core/src/jobs.rs`)**: Track `half_open_epoch: u64` in `InnerState` incremented in `maybe_transition_to_half_open`. Create a local RAII `ProbeGuard` holding `(&CircuitBreaker<F>, Option<u64>, bool)` whose `Drop` implementation acquires `self.inner` and decrements `half_open_in_flight` (clamped at 0) if the guard was not disarmed before unwind and `state == BreakerState::HalfOpen && half_open_epoch == epoch`; disarm the guard on normal return before calling `record_success()` / `record_failure()`.

*Status of suggested fix*: Not tested (confirmation was performed against the read-only checkout without modifying source files).

## Bug 19: SQLiteBackend Concurrent Query Thread Deadlocks Permanently After atomic_rebuild (Liveness)

**Conditions** · Applies to file-backed databases using the reader pool; concurrent close also risks native crashes

**Location**: `src/norma/storage/sqlite.py:213-229`, `src/norma/storage/sqlite.py:353-381`

### Impact

When `SQLiteBackend.atomic_rebuild()` runs concurrently with `SQLiteBackend.query()` on a file-backed database (including with the default `reader_pool_size=4`), any in-flight `query()` thread that finishes after the pool swap permanently deadlocks inside `self._reader_pool.put(reader)` (`queue.LifoQueue.put` -> `not_full.wait()`). The thread never returns, never raises, and never recovers — even after `atomic_rebuild()` succeeds cleanly, after waiting `>10x` `busy_timeout_ms`, and even after `SQLiteBackend.close()` is called.

Subsequent callers do not resolve the defect:
- Because `N + 1` reader handles now compete for an `N`-slot `LifoQueue`, the next clean `db.query()` caller unblocks the hung thread only by inheriting the permanent `put()` deadlock itself (pigeonhole deadlock transfer).
- Meanwhile, the stale/closed pre-rebuild connection is inserted into the live rebuilt `LifoQueue`, poisoning the active pool so subsequent concurrent `db.query()` callers fail with `sqlite3.ProgrammingError: Cannot operate on a closed database.`
- In addition, because `_close_handles()` calls `reader.close()` on active `check_same_thread=False` connections without draining in-flight queries, concurrent execution during `fetchall()` was also observed to trigger a native CPython `sqlite3` `SIGSEGV` (exit code 139) in an exploratory stress run.

All library subsystems built on `SQLiteBackend.query()` (`SQLiteFullTextBackend`, `SQLiteVectorBackend`, `SQLiteJobQueue`, `SQLiteRecallStore`, `SQLiteCheckpointStore`, `SQLiteLLMCache`, `SQLiteUsageLedger`, `SQLiteSyncStateStore`, `WatermarkReplicaPusher`, `CachedHttpFetcher`) are exposed whenever `atomic_rebuild()` runs on a shared live backend.

### Trigger scenario

Requires a file-backed `SQLiteBackend` (default `SQLiteConfig(path=db_path)`, `reader_pool_size=4`) with normal concurrent read and rebuild traffic:

1. **Thread 1 (reader)** calls `db.query("SELECT id, a, b, c FROM docs")`, passes `self._ensure_open()`, checks out a generation-1 reader via `reader = self._reader_pool.get()`, and executes the query (`reader.execute(...).fetchall()` followed by `[dict(row) for row in rows]`).
2. **Thread 2 (rebuilder)** concurrently calls `db.atomic_rebuild(populate_fn)`:
   - Acquires `self._writer_lock` (which `query()` intentionally does not acquire on the file-backed non-transaction read path).
   - Calls `self._close_handles()`, closing all generation-1 reader handles in `self._all_readers` (without draining active `query()` threads) and setting `self._closed = True`.
   - Swaps the staging file into place with `os.replace(staging, target)`.
   - In its `finally:` block, sets `self._closed = False`, opens a new writer, creates a brand-new `self._reader_pool = queue.LifoQueue(maxsize=max(1, self._config.reader_pool_size))`, and immediately fills all `N` slots with `N` freshly opened generation-2 readers (`qsize() == maxsize == N`).
   - Releases `self._writer_lock` and returns normally.
3. **Thread 1 (reader)** exits its `try:` block (either after finishing `[dict(row) for row in rows]` or after `reader.execute()` raises `sqlite3.ProgrammingError`) and enters `finally: self._reader_pool.put(reader)`.
4. Because `self._reader_pool` now points to the newly created, already-full generation-2 `LifoQueue`, `self._reader_pool.put(reader)` blocks indefinitely on `self.not_full.wait()`.
5. If **Thread 3** later invokes `db.query(...)`, popping one generation-2 handle frees a slot, allowing Thread 1 to push its closed generation-1 handle into the live generation-2 pool; Thread 3 then blocks permanently on its own `finally: self._reader_pool.put(...)`, and subsequent concurrent readers pop the closed generation-1 handle and raise `sqlite3.ProgrammingError: Cannot operate on a closed database.`

### Root cause

In `src/norma/storage/sqlite.py` (clean `HEAD` `94abe9e`):

1. **No reader synchronization or draining before swap (`src/norma/storage/sqlite.py:353-381`, `384-391`)**: `atomic_rebuild()` acquires only `self._writer_lock` (line 353), whereas `query()` intentionally bypasses `self._writer_lock` for file-backed reads outside an active transaction (lines 220-229). `_close_handles()` (lines 384-391) closes all connections in `self._all_readers` immediately without waiting for checked-out readers to return, and `atomic_rebuild()` then allocates and completely fills a new `queue.LifoQueue(maxsize=max(1, self._config.reader_pool_size))` (lines 374-381).
2. **Attribute re-lookup and unbounded blocking `put()` in `query()` (`src/norma/storage/sqlite.py:224-229`)**:
   ```python
   reader = self._reader_pool.get()
   try:
       rows = reader.execute(sql, params).fetchall()
       return [dict(row) for row in rows]
   finally:
       self._reader_pool.put(reader)
   ```
   Line 224 pops from the generation-1 queue, while line 229 re-evaluates `self._reader_pool` (now the full generation-2 queue) and calls `.put(reader)` with default `block=True, timeout=None`. There is no pool-generation check, no local binding of the checked-out pool, and `close()` (lines 393-399) does not drain or notify waiters on `self._reader_pool`, so blocked threads stay stuck permanently.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test path**: `repro/test_bugMC-19_sqlite_reader_pool_deadlock.py`
- **Method**: Level 0 (`Public API`) — default `reader_pool_size=4`, `busy_timeout_ms=200`, no hooks, no artificial sleeps in the system under test, no state injection, no source modifications.
- **Exact command**:
  ```bash
  timeout -k 10s 90s env PYTHONUNBUFFERED=1 PYTHONPATH=confirmation/shared-worktree/src .venv/bin/python repro/test_bugMC-19_sqlite_reader_pool_deadlock.py < /dev/null 2>&1 | tee confirmation/MC-19/repro.log; exit ${PIPESTATUS[0]}
  ```
- **Decisive verbatim output** (from `confirmation/MC-19/repro.log`, exit code 0):
  ```text
  [Level 0 Trial 1] triggered=True rebuilds=6 reads=118 pool=4/4 closed_before_close=False observations(t,alive,blocked_on_put,hb_ticks)=[(0.5, True, True, 10), (1.0, True, True, 19), (1.5, True, True, 29)] after_db_close(alive=True,blocked=True) hb_ticks_total=39
  --- Live stack of deadlocked query() thread (Trial 1) ---
  File "<local-path>", line 1015, in _bootstrap
      self._bootstrap_inner()
    File "<local-path>", line 1044, in _bootstrap_inner
      self.run()
    File "<local-path>", line 995, in run
      self._target(*self._args, **self._kwargs)
    File "repro/test_bugMC-19_sqlite_reader_pool_deadlock.py", line 79, in reader_worker
      db.query(READ_SQL)
    File "confirmation/shared-worktree/src/norma/storage/sqlite.py", line 307, in query
      self._reader_pool.put(reader)
    File "<local-path>", line 159, in put
      self.not_full.wait()
    File "<local-path>", line 359, in wait
      waiter.acquire()
  --- End stack ---
  [Level 0 Trial 2] triggered=True rebuilds=7 reads=127 pool=4/4 closed_before_close=False observations(t,alive,blocked_on_put,hb_ticks)=[(0.5, True, True, 10), (1.0, True, True, 20), (1.5, True, True, 30)] after_db_close(alive=True,blocked=True) hb_ticks_total=40
  [Level 0 Trial 3] triggered=True rebuilds=1 reads=11 pool=4/4 closed_before_close=False observations(t,alive,blocked_on_put,hb_ticks)=[(0.5, True, True, 10), (1.0, True, True, 20), (1.5, True, True, 30)] after_db_close(alive=True,blocked=True) hb_ticks_total=40
  [Level 0 Trial 4] triggered=True rebuilds=1 reads=12 pool=4/4 closed_before_close=False observations(t,alive,blocked_on_put,hb_ticks)=[(0.5, True, True, 10), (1.0, True, True, 20), (1.5, True, True, 30)] after_db_close(alive=True,blocked=True) hb_ticks_total=40
  [Level 0 Trial 5] triggered=True rebuilds=5 reads=90 pool=4/4 closed_before_close=False observations(t,alive,blocked_on_put,hb_ticks)=[(0.5, True, True, 10), (1.0, True, True, 20), (1.5, True, True, 30)] after_db_close(alive=True,blocked=True) hb_ticks_total=40
  [Summary: Level 0 Public API (default reader_pool_size=4)] 5/5 deadlocked
  [Secondary: Pool Poisoning + Deadlock Transfer] {'pool_size': 4, 'initial_rebuilds': 5, 't1_unblocked_by_c': True, 'tc_deadlocked_on_return': True, 'foreign_handles_in_live_pool': 1, 'tc_unblocked_by_wave': True, 'wave_errors': ["ProgrammingError('Cannot operate on a closed database.')"], 'wave_still_deadlocked_on_put': 1}
  [Negative Control] PASS elapsed=0.282s before_rows=15000 after=[{'n': 15000}] pool=4/4 foreign_handles=0
  BUG MC-19 REPRODUCED (Level 0 — Pure Public API)
  ```
- **Observed vs. expected**:
  - **Observed**: In 5/5 trials, after `atomic_rebuild()` returned cleanly and while an independent heartbeat thread ticked continuously (`39–40` ticks over `2.0s`, `10x` `busy_timeout_ms`), the concurrent `query()` thread stayed permanently frozen in `self._reader_pool.put(reader)` -> `queue.py:159` -> `self.not_full.wait()`, even after `db.close()`. A subsequent clean caller `C` unblocked the hung thread only by deadlocking on its own `put()`, leaving 1 foreign closed handle inside the 4-slot live pool and causing a subsequent 4-thread wave to raise `ProgrammingError('Cannot operate on a closed database.')` with 1 wave thread permanently deadlocked on `put()`.
  - **Expected**: Every `query()` call either completes cleanly or raises a clean error and returns promptly without deadlocking, and `atomic_rebuild()` leaves the rebuilt reader pool containing only live generation-2 connections.
- **Negative control**: Sequential `query()` -> `atomic_rebuild()` -> `query()` on the same table and `SQLiteConfig` completed in `0.282s` with `0` hangs, `0` errors, `pool=4/4`, and `foreign_handles=0`.
- **Clean pre-instrumentation verification**: Running the exact same test against a clean `git archive HEAD src/` (`94abe9e`, with zero instrumentation) reproduced identically (`5/5` deadlocked at `sqlite.py:229`, `self._reader_pool.put(reader)`, plus pool poisoning and deadlock transfer; see `confirmation/MC-19/repro_clean_head.log`).

### Suggested fix

Coordinate reader checkouts and pool replacement with a reader/writer gate or generation-tracked reader pool so that `atomic_rebuild()` (and `close()`) never close in-use reader handles or swap a full queue underneath active `query()` calls:

1. Introduce a condition-protected reader-pool generation/drain barrier (e.g., `_pool_cond` + `_active_readers` + `_rebuilding` flag, or an RWLock where `query()` holds shared read checkout and `atomic_rebuild()` acquires exclusive drain before `_close_handles()`):
   - New `query()` calls wait while `_rebuilding` is true (or acquire a shared lock) before checking out from the current pool.
   - `atomic_rebuild()` sets `_rebuilding = True` under `_pool_cond`, waits until `_active_readers == 0` (draining all in-flight `query()` threads safely before calling `_close_handles()` so no active `sqlite3.Connection` is ever closed concurrently), performs `os.replace`, creates and populates the new pool, clears `_rebuilding`, and calls `_pool_cond.notify_all()`.
2. As defense in depth inside `query()`, bind `(pool, gen) = (self._reader_pool, self._pool_gen)` locally at checkout time and, in `finally:`, return `reader` only if `pool is self._reader_pool` and `not self._closed`; otherwise close `reader` locally and never call blocking `put()` onto a replacement pool.

*Fix status*: Not applied or tested in-tree because the provided checkout is a shared read-only worktree.

## Bug 20: BoundedPoller.stop Cannot Interrupt Uninterruptible Sleep Interval (Liveness)

**Conditions** · Occurs with the default sleep function when stop arrives during inter-tick sleep

**Location**: `src/norma/runtime/poller.py:39-41`, `src/norma/runtime/poller.py:75-78`

### Impact

Any caller running `norma.runtime.BoundedPoller.run()` in a background thread with the default `sleep_fn=time.sleep` and calling `poller.stop()` for graceful shutdown is blocked for the entire remaining `interval_s` whenever `stop()` arrives after the post-tick `_stop_event.is_set()` check.

- **Observed harm**: Calling `poller.stop()` sets `_stop_event` and returns immediately, but the poller thread does not wake from `time.sleep(self._interval_s)`. With the default `interval_s=1.0`, shutdown stalls for ~0.98 s instead of <1 ms; with a realistic background ingestion/sync interval such as `interval_s=30.0`, a caller's `worker.join(timeout=1.0)` times out with `worker.is_alive() == True`, causing graceful shutdown to fail (orphaned worker thread or forced termination by a process supervisor when `interval_s` exceeds the shutdown grace period).
- **Recovery**: For a finite `interval_s`, the OS sleep timer eventually expires after `interval_s` seconds, after which the loop header `while not self._stop_event.is_set():` observes the flag and exits cleanly. However, `stop()` itself has zero effect while sleeping, so shutdown latency scales as `O(interval_s)` instead of `O(1)`.

### Trigger scenario

Required configuration: `BoundedPoller(callback, interval_s=T)` with default `sleep_fn=time.sleep`, `T > 0` (including the default `interval_s=1.0`), and `run(max_ticks=None)` or `max_ticks > 1`.

| Step | Worker thread (`poller.run()`) | Controlling thread |
|---|---|---|
| 1 | Enters `while not self._stop_event.is_set():` and runs tick 1 (`self.run_once()`). | Waits while background polling is active. |
| 2 | Tick 1 completes; evaluates `if self._stop_event.is_set():` (`False`). | — |
| 3 | Enters uninterruptible `self._sleep(self._interval_s)` (`time.sleep(T)`). | — |
| 4 | Blocked inside `time.sleep(T)`. | Calls `poller.stop()`, which calls `self._stop_event.set()`. |
| 5 | Remains blocked inside `time.sleep(T)` for the entire remaining duration of `T`; does not wake on `_stop_event`. | Calls `worker.join(timeout=grace_s)` (`grace_s < T`); join times out with `worker.is_alive() == True`. |

(The same outcome also occurs if `poller.stop()` lands in the race window between the `if self._stop_event.is_set():` check and entering `self._sleep(self._interval_s)`.)

### Root cause

In `src/norma/runtime/poller.py` (clean `HEAD` `94abe9e`, lines 24–41 and 75–78; instrumented working tree lines 26–68 and 183–217):

- `BoundedPoller.__init__` (lines 30, 35, 37) creates `self._stop_event = threading.Event()` for stop signaling, but defaults `sleep_fn` to `time.sleep` (`self._sleep = sleep_fn`).
- `BoundedPoller.stop()` (lines 39–41) promises `"Signal the poller loop to exit after the current tick."` and only calls `self._stop_event.set()`.
- `BoundedPoller.run()` (lines 75–78) performs a non-atomic check-then-sleep:
  ```python
  if self._stop_event.is_set():
      break
  if max_ticks is None or ticks < max_ticks:
      self._sleep(self._interval_s)
  ```

Because `time.sleep` is oblivious to `threading.Event`, setting `self._stop_event` cannot wake the sleeping thread. Any `stop()` arriving after line 75 cannot interrupt the sleep interval, leaving the thread unresponsive until `interval_s` completely elapses.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 7/7 |

- **Test file**: `repro/test_bugMC-20_poller_uninterruptible_sleep.py`
- **Method**: Level 0 (`Public API`) — no source modifications, no private-state injection, default `sleep_fn=time.sleep`. Covers 5 trials at `interval_s=0.5s`, 1 trial with all default constructor arguments (`interval_s=1.0s`), and 1 trial at a realistic background sync interval (`interval_s=30.0s`), plus 2 negative controls.
- **Exact command**:
```bash
timeout -k 10s 60s env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src .venv/bin/pytest -v -s -p no:cacheprovider --tb=short repro/test_bugMC-20_poller_uninterruptible_sleep.py < /dev/null 2>&1 | tee confirmation/MC-20/repro.log; echo "PYTEST_PIPESTATUS=${PIPESTATUS[0]}"
```
- **Decisive verbatim output** (from `confirmation/MC-20/repro.log`):
```text
runs/p1-norma/norma/.specular-output/repro/test_bugMC-20_poller_uninterruptible_sleep.py::test_stop_during_sleep_level0_trials [trial 1/5] interval_s=0.500 grace_s=0.100 alive_after_grace=True stop_latency_s=0.480s ticks=1 succeeded=1 failed=0
[trial 2/5] interval_s=0.500 grace_s=0.100 alive_after_grace=True stop_latency_s=0.480s ticks=1 succeeded=1 failed=0
[trial 3/5] interval_s=0.500 grace_s=0.100 alive_after_grace=True stop_latency_s=0.480s ticks=1 succeeded=1 failed=0
[trial 4/5] interval_s=0.500 grace_s=0.100 alive_after_grace=True stop_latency_s=0.480s ticks=1 succeeded=1 failed=0
[trial 5/5] interval_s=0.500 grace_s=0.100 alive_after_grace=True stop_latency_s=0.480s ticks=1 succeeded=1 failed=0
Level 0 (Public API) batch summary: triggered=5/5 (expected 0/5)
FAILED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-20_poller_uninterruptible_sleep.py::test_default_interval_stop_blocks_shutdown [default-args] interval_s=1.000 grace_s=0.150 alive_after_grace=True stop_latency_s=0.980s ticks=1 succeeded=1
FAILED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-20_poller_uninterruptible_sleep.py::test_long_interval_graceful_shutdown_hangs [long-interval] interval_s=30.000 grace_s=1.000 alive_after_grace=True waited_s=1.000s
FAILED
runs/p1-norma/norma/.specular-output/repro/test_bugMC-20_poller_uninterruptible_sleep.py::test_controls_interruptible_wait_and_in_tick_stop [control-event-wait] interval_s=30.000 alive_after_grace=False stop_latency_s=0.000117s
[control-stop-during-tick] interval_s=30.000 alive_after_grace=False stop_latency_s=0.000071s ticks=1
PASSED
========================= 3 failed, 1 passed in 4.85s ==========================
PYTEST_PIPESTATUS=1
```
- **Observed vs expected**: In all 5/5 trials with `interval_s=0.500` (where `stop()` was called 0.020 s after tick 1), `stop_latency_s` was `0.480s` (`0.020 + 0.480 = 0.500s`) and `alive_after_grace=True` after `0.100s`; with default `BoundedPoller(cb)` (`interval_s=1.000`), `stop_latency_s` was `0.980s` and `alive_after_grace=True` after `0.150s`; with `interval_s=30.000`, `alive_after_grace=True` after a `1.000s` shutdown join. Expected behavior is prompt exit on `stop()` well below the grace deadline.
- **Controls (reported separately, PASSED)**:
  - An equivalent loop waiting via `stop_event.wait(timeout=30.0)` woke and exited in `0.000117s` (`alive_after_grace=False`).
  - Calling `BoundedPoller.stop()` *during* tick 1 (before line 75) exited in `0.000071s` (`alive_after_grace=False`, `ticks=1`), isolating the defect specifically to the post-line-75 uninterruptible sleep path.

### Suggested fix

Use `self._stop_event.wait(self._interval_s)` as the default inter-tick wait while preserving the optional `sleep_fn` injection point for deterministic unit tests (such as `tests/test_agent_layer.py:193`):

```python
    def __init__(
        self,
        callback: Callable[[], None],
        *,
        interval_s: float = 1.0,
        max_consecutive_errors: int = 5,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._callback = callback
        self._interval_s = max(0.0, interval_s)
        self._max_consecutive_errors = max(1, max_consecutive_errors)
        self._sleep = sleep_fn
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
```

And in `BoundedPoller.run()` (replacing lines 75–78):

```python
            if self._stop_event.is_set():
                break
            if max_ticks is None or ticks < max_ticks:
                if self._sleep is None:
                    if self._stop_event.wait(self._interval_s):
                        break
                else:
                    self._sleep(self._interval_s)
```

- **Tested status**: Not applied to the read-only source worktree; the `threading.Event.wait(timeout=30.0)` mechanism was verified in the reproduction script's `test_controls_interruptible_wait_and_in_tick_stop` control (`0.000117s` stop latency vs `30.0s` interval).

## Bug 21: WatermarkReplicaPusher Silently Drops Equal-Cursor Rows Across Runs and Masks Regressions &lt;= last_cursor

**Location**: `src/norma/storage/sync_pusher.py:226-235` (HEAD `94abe9e`; lines `257-279` in the trace-instrumented working tree)

### Impact

Callers of `WatermarkReplicaPusher.push_stream()` suffer two permanent replication failures with no error or downstream recovery:

1. **Permanent silent data loss across push boundaries**: When two distinct rows share the same `cursor_field` value (for example, millisecond-precision timestamps produced by `utc_now_iso()`) and a push boundary falls between them, the second row is silently skipped during the next `push_stream()` run. Neither `SQLiteReplicaSink` nor `PostgresReplicaSink` ever receives the row, `rows_synced` undercounts, and subsequent runs never recover it.
2. **Silent suppression of `SyncConflictError` on severe cursor regressions**: When a stream advances past the stored watermark `last_cursor` and then regresses to any cursor value `<= last_cursor` (for example, `0006 -> 0004` or `0006 -> 0003` when `last_cursor == "0004"`), `push_stream()` does not raise `SyncConflictError`. Instead, it silently skips the regressed row, writes the pre-regression rows to the sink, permanently advances the stored watermark in `SyncStateStore` to the higher cursor (`"0006"`), and returns a normal `SyncWatermark`. Non-monotonic regressions inside the `<= last_cursor` prefix (for example, `0003 -> 0001 -> 0005` with `last_cursor == "0004"`) are likewise silently ignored.

### Trigger scenario

Required setup: `WatermarkReplicaPusher` backed by `SQLiteSyncStateStore` (or `PostgresSyncStateStore`) and `SQLiteReplicaSink` (or `PostgresReplicaSink`) via the public `norma.storage` API.

**Scenario A — Equal-cursor rows across push boundaries:**
1. Run 1 calls `pusher.push_stream("docs", iter([{"id": "1", "updated_at": "2026-01-01T00:00:00.000Z", "text": "alpha"}]), cursor_field="updated_at")`. The stored watermark advances to `cursor="2026-01-01T00:00:00.000Z"`, `rows_synced=1`.
2. A second distinct row `{"id": "2", "updated_at": "2026-01-01T00:00:00.000Z", "text": "beta-same-ms"}` is written with the same timestamp (or falls on the next page), followed by `{"id": "3", "updated_at": "2026-01-01T00:00:00.001Z", "text": "gamma"}`.
3. Run 2 calls `pusher.push_stream("docs", iter([row1, row2]), cursor_field="updated_at")` and then `pusher.push_stream("docs", iter([row1, row2, row3]), cursor_field="updated_at")`.
4. Row `"2"` is skipped on every run; the replica sink contains only `["1", "3"]`, `watermark.cursor` advances to `"2026-01-01T00:00:00.001Z"`, and Run 3 re-pushing `[row1, row2, row3]` never replicates `"2"`.

**Scenario B — Cursor regression to `<= last_cursor`:**
1. Run 1 syncs rows with cursors `"0001"` through `"0004"`, persisting `last_cursor = "0004"`.
2. Run 2 calls `pusher.push_stream("docs", iter([{"id": "5", "seq": "0006", "text": "ok"}, {"id": "6", "seq": "0003", "text": "regressed"}]), cursor_field="seq")` (or with `"0004"` for row `"6"`).
3. No `SyncConflictError` is raised; row `"5"` is written to the sink, row `"6"` is dropped, and the durable watermark advances to `"0006"`.

### Root cause

In `src/norma/storage/sync_pusher.py:257-279` (HEAD `94abe9e` lines 226–235):

```python
        for row in rows:
            cursor_val = str(row[cursor_field])
            if last_cursor and cursor_val <= last_cursor:
                continue
            if batch_max_cursor and cursor_val < batch_max_cursor:
                raise SyncConflictError(
                    f"stream '{stream_id}' cursor regressed: {cursor_val!r} < {batch_max_cursor!r}"
                )
            batch_max_cursor = cursor_val
            pending_batch.append(row)
```

1. **Equal-cursor drop**: Within a single run, the strict inequality `cursor_val < batch_max_cursor` permits non-strictly-monotonic equal cursors (both rows at the same timestamp are accepted and replicated). Across runs, however, `SyncWatermark` persists only a single scalar `cursor` string (no boundary key / tie-breaker) and the filter uses `cursor_val <= last_cursor`. Any new row arriving with `cursor_val == last_cursor` after a prior push is indistinguishable from already-synced rows and is unconditionally skipped.
2. **Masked regression**: Because `if last_cursor and cursor_val <= last_cursor: continue` executes *before* any monotonicity check and no per-stream `prev_cursor` is tracked across all observed rows, once a row advances `batch_max_cursor` past `last_cursor` (for example, `"0006" > "0004"`), any subsequent regressed row with `cursor_val <= last_cursor` (`"0004"`, `"0003"`, `"0001"`) short-circuits at `continue` and never reaches the `SyncConflictError` check. Regressions within the `<= last_cursor` prefix similarly bypass monotonicity checking.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugCR-D-6_watermark_cursor.py`
- **Method**: Level 0 (`Public API`) — pure black-box calls to `SQLiteBackend`, `SQLiteSyncStateStore`, `SQLiteReplicaSink`, and `WatermarkReplicaPusher.push_stream()`, with zero source modifications, zero state injection, and zero timing hooks (`_tla_trace.is_enabled("sync") == False`).
- **Command**:
```bash
timeout -k 10s 60s bash -c '
set -euo pipefail
LOG="confirmation/CR-D-6/repro.log"
: > "$LOG"
for i in 1 2 3 4 5; do
  echo "=== TRIAL $i ===" | tee -a "$LOG"
  PYTHONDONTWRITEBYTECODE=1 python3 repro/test_bugCR-D-6_watermark_cursor.py 2>&1 | tee -a "$LOG"
done
' < /dev/null
```
- **Decisive verbatim output (identical across all 5 trials)**:
```text
[CONTROL-1 same-run equal cursor] wm.cursor='2026-01-01T00:00:00.000Z' wm.rows_synced=2 sink.row_count=2 replicated_keys=['1', '2']
[BUG-A run2a equal-cursor only] wm.cursor='2026-01-01T00:00:00.000Z' wm.rows_synced=1 sink.row_count=1 replicated_keys=['1'] (expected ['1', '2'])
[BUG-A run2b after later row] wm.cursor='2026-01-01T00:00:00.001Z' wm.rows_synced=2 sink.row_count=2 replicated_keys=['1', '3'] (expected ['1', '2', '3'])
[BUG-A run3 permanence check] wm.cursor='2026-01-01T00:00:00.001Z' wm.rows_synced=2 sink.row_count=2 replicated_keys=['1', '3'] (row '2' permanently missing)
[CONTROL-2 regression 0006->0005 > last(0004)] raised: stream 'docs' cursor regressed: '0005' < '0006'
[BUG-B regression below-last (0006->0003 <= 0004)] NO SyncConflictError raised! returned wm.cursor='0006' stored.cursor='0006' rows_synced=5 replicated_keys=['1', '2', '3', '4', '5']
[BUG-B regression equal-last (0006->0004 <= 0004)] NO SyncConflictError raised! returned wm.cursor='0006' stored.cursor='0006' rows_synced=5 replicated_keys=['1', '2', '3', '4', '5']
[BUG-B prefix regression 0003->0001->0005 with last=0004] NO SyncConflictError raised! wm.cursor='0005' replicated_keys=['1', 'p3']
```
- **Observed vs expected**:
  - *Equal-cursor cross-run*: Expected `replicated_keys=['1', '2', '3']` and `rows_synced=3`; observed `replicated_keys=['1', '3']` and `rows_synced=2`, with row `'2'` permanently absent on Run 3.
  - *Regression `<= last_cursor`*: Expected `SyncConflictError` whenever cursor decreases (`0006 -> 0003`, `0006 -> 0004`, `0003 -> 0001`); observed silent success returning `wm.cursor='0006'` (or `'0005'`) and persisting the advanced watermark.
- **Negative controls (separate from defect counts)**:
  - *Control 1*: Equal cursors within a single `push_stream()` call both replicate (`replicated_keys=['1', '2']`), confirming equal cursors are accepted by the pusher itself.
  - *Control 2*: Regressing from `"0006"` to `"0005"` (`> last_cursor "0004"`) raises `SyncConflictError: stream 'docs' cursor regressed: '0005' < '0006'`.

### Suggested fix

1. **Track stream-wide monotonicity before skipping already-synced rows**: Maintain `prev_seen_cursor: str = ""` across every row yielded by `rows` and raise `SyncConflictError` whenever `prev_seen_cursor and cursor_val < prev_seen_cursor`, *before* checking whether `cursor_val` is already covered by `last_cursor`. This guarantees that both mid-stream regressions across `last_cursor` (`0006 -> 0004`, `0006 -> 0003`) and prefix regressions (`0003 -> 0001`) always raise `SyncConflictError`.
2. **Eliminate boundary equal-cursor loss**: Support a composite cursor / tie-breaker key (for example, `(cursor_val, row_key)` stored in `SyncWatermark.metadata` or a composite cursor format, skipping only `(cursor_val, row_key) <= (last_cursor, last_key)`), or — if keeping scalar cursors with idempotent sinks — track the set/hash of row keys synced at `last_cursor` in `watermark.metadata` so already-synced boundary rows remain zero-write no-ops while new rows sharing `last_cursor` are upserted rather than dropped.
3. **Not tested**: The fix was not applied or executed because the checked-out worktree is read-only.

## Bug 22: WatermarkReplicaPusher Lexicographic String Comparison Corrupts Unpadded Numeric Cursors

**Location**: `src/norma/storage/sync_pusher.py:257-279` (pre-instrumentation `src/norma/storage/sync_pusher.py:227-234`)

### Impact

Callers using `WatermarkReplicaPusher.push_stream()` to replicate rows ordered by monotonically increasing integer or unpadded numeric string cursors (for example, SQLite `INTEGER PRIMARY KEY AUTOINCREMENT` / `rowid` or PostgreSQL `SERIAL` / `BIGSERIAL` columns) suffer two permanent failures:

1. **Permanent replication halt (single push across a digit-width boundary)**: Pushing monotonic cursors `1..12` in one call aborts at row `10` with a false `SyncConflictError` (`'10' < '9'`). Earlier batches (e.g., rows `1..8` when `batch_size=2`) are already flushed to the replica sink while the watermark remains unwritten (`None`), and every subsequent retry fails identically at row `10`.
2. **Permanent silent data loss (incremental pushes across a digit-width boundary)**: After an earlier push persists watermark `"9"`, every subsequent row with cursor `10..89` (80 rows) satisfies `str(cursor) <= "9"` and is silently skipped with `0` sink writes and no error. Once a later row such as `90` arrives (`"90" > "9"`), the sink accepts `90..99` and the persisted watermark advances to `"99"`, permanently stranding rows `10..89` below the watermark so future rescans never recover them (and subsequent rows `100..989` are then dropped against `"99"`).

Both effects are observed directly through the public storage APIs and affect any replica consumer reading `__norma_replica_rows` from `SQLiteReplicaSink` or `PostgresReplicaSink`. Neither failure recovers automatically.

### Trigger scenario

Required configuration: `WatermarkReplicaPusher` backed by `SQLiteSyncStateStore` (or `PostgresSyncStateStore`) and `SQLiteReplicaSink` (or `PostgresReplicaSink`) replicating a stream whose `cursor_field` holds monotonically increasing integers or unpadded numeric strings.

**Mode A — Single push spanning `9` to `10`:**
1. Populate a source SQLite table `events(id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT)` with 12 rows (`id` 1..12).
2. Query `SELECT id, payload FROM events ORDER BY id` and pass the iterator to `pusher.push_stream("events", iter(rows), cursor_field="id")` with `batch_size=2`.
3. Rows `1..8` flush in 4 batches; row `9` sets `batch_max_cursor = "9"`; row `10` coerces to `"10"`, evaluates `"10" < "9"` as `True`, and raises `SyncConflictError`.

**Mode B — Incremental pushes after persisting watermark `"9"`:**
1. Insert rows `1..9` and call `pusher.push_stream("events", ..., cursor_field="id")`. Watermark `"9"` is persisted (`rows_synced=9`, sink has 9 rows).
2. Insert rows `10..89` and call `pusher.push_stream("events", ..., cursor_field="id")`. Every row `10..89` satisfies `str(id) <= "9"` and is skipped; `push_stream` returns watermark `"9"` with `0` new sink writes and no error.
3. Insert rows `90..99` and call `pusher.push_stream("events", ..., cursor_field="id")`. Rows `90..99` satisfy `"90" > "9"` and are written; the watermark advances to `"99"` (`rows_synced=19`, sink has 19 rows; rows `10..89` are missing).
4. Re-push all rows `1..99`. Zero writes occur because all missing rows `10..89` satisfy `str(id) <= "99"`.

### Root cause

In `WatermarkReplicaPusher.push_stream()` at `src/norma/storage/sync_pusher.py:257-279` (pre-instrumentation `HEAD` `94abe9e` lines `226-234`):

```python
for row in rows:
    cursor_val = str(row[cursor_field])
    if last_cursor and cursor_val <= last_cursor:
        continue
    if batch_max_cursor and cursor_val < batch_max_cursor:
        raise SyncConflictError(
            f"stream '{stream_id}' cursor regressed: {cursor_val!r} < {batch_max_cursor!r}"
        )
    batch_max_cursor = cursor_val
```

`push_stream()` unconditionally converts `row[cursor_field]` to a string with `str(...)` and performs both watermark filtering (`<=`) and monotonicity checking (`<`) using Python lexicographic string order. Lexicographic comparison is only order-preserving for fixed-width zero-padded strings or canonical ISO-8601 timestamps; for unpadded decimal numbers (`int` or numeric `str`), digit-width transitions invert order (`"10" < "9"`, `"10".."89" <= "9"`, `"100".."989" <= "99"`). Neither `WatermarkReplicaPusher`, `SyncWatermark`, nor `SQLiteSyncStateStore` / `PostgresSyncStateStore` validates or normalizes cursor ordering.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test path**: `repro/test_bugCR-D-7_numeric_cursor_lexicographic.py`
- **Method**: Level 0 (`Public API` only; no timing hooks, state injection, or source modifications).
- **Exact command**:
```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src timeout -k 10s 30s .venv/bin/pytest -p no:cacheprovider -v -s repro/test_bugCR-D-7_numeric_cursor_lexicographic.py < /dev/null
```
- **Decisive verbatim output lines** (from Bug 22.log (`repro/CR-D-7.log`)):
```text
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-7_numeric_cursor_lexicographic.py::TestBugCRD7NumericCursorLexicographic::test_cross_push_watermark_9_permanently_drops_rows_10_to_89 [BUG-CROSS-PUSH-DROP] after rows 10..89: wm_cursor='9' wm_rows_synced=9 sink_rows=9 new_sink_writes=0 (expected: wm_cursor='89', wm_rows_synced=89, sink_rows=89)
[BUG-PERMANENT-LOSS] after rows 90..99: wm_cursor='99' wm_rows_synced=19 sink_rows=19 missing_count=80 missing_range=10..89 (expected: wm_cursor='99', sink_rows=99, missing_count=0)
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-7_numeric_cursor_lexicographic.py::TestBugCRD7NumericCursorLexicographic::test_single_push_monotonic_int_cursors_raises_false_sync_conflict [BUG-SINGLE-PUSH] observed=SyncConflictError("stream 'events' cursor regressed: '10' < '9'") sink_rows=8 watermark=None (expected: no error, 12 rows synced, watermark cursor='12')
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-7_numeric_cursor_lexicographic.py::TestBugCRD7NumericCursorLexicographic::test_unpadded_numeric_string_cursors_both_failure_modes [BUG-UNPADDED-STR] single_push_err=SyncConflictError("stream 'str_single' cursor regressed: '10' < '9'") cross_push_cursor='9' sink_rows=9 (expected: 89 rows synced, cursor='89')
PASSED
```
- **Observed vs. expected**:
  - Single push of monotonic integer cursors `1..12`: observed `SyncConflictError("stream 'events' cursor regressed: '10' < '9'")` with `sink_rows=8` and `watermark=None`; expected all 12 rows replicated and watermark `"12"`.
  - Cross-push after watermark `"9"`: observed `0` new sink writes for rows `10..89` and permanent loss of 80 rows (`10..89`) once `90..99` advanced the watermark to `"99"` (`sink_rows=19`); expected all 99 rows in the sink (`missing_count=0`).
  - Unpadded numeric strings (`"1".."10"`, `"1".."9"` → `"10".."89"`): identical `SyncConflictError` and silent drop.
- **Control** (reported separately): `test_control_zero_padded_cursors_succeed` pushed the same rows with 4-digit zero-padded cursors (`"0001".."0012"`) and produced `[CONTROL-PADDED] wm_cursor='0012' wm_rows_synced=12 sink_rows=12`.

### Suggested fix

Add a typed cursor comparison / key-extraction strategy to `WatermarkReplicaPusher` (not tested, as the shared worktree is read-only):

1. Support an explicit `cursor_key: Callable[[str], Any] | None = None` (or `cursor_order: Literal["lexicographic", "int", "auto"]`) parameter on `WatermarkReplicaPusher` / `push_stream()`, or compare as signed integers (`int`) whenever both compared cursor strings represent base-10 integers (or when raw `row[cursor_field]` is `int` and `last_cursor` parses as `int`), falling back to lexicographic string comparison only for non-numeric cursors (and rejecting mixed numeric/non-numeric transitions explicitly rather than silently dropping rows).
2. Document cursor ordering semantics on `ReplicaPusher.push_stream()` and `WatermarkReplicaPusher` so callers know whether numeric or lexicographic ordering applies, while preserving `SyncWatermark.cursor: str` contract compatibility (`contracts/sync-watermark-v1.schema.json`).

## Bug 23: PgVectorBackend Concurrent activate_generation Creates Two Active Generations Under READ COMMITTED

**Conditions** · Tested against a live PostgreSQL server; SQLite serializes writes and is unaffected

**Location**: `src/norma/retrieval/pg.py:261-275,370-401`

### Impact

When two callers concurrently promote vector generations in the same namespace on `PgVectorBackend`, both transactions commit and leave two rows with `status = 'active'` permanently in `__norma_vector_generations`. Because no reconciliation or guard removes duplicate active rows, every subsequent caller depending on a single active generation per namespace is affected:

- `PgVectorBackend.active_generation()` (`src/norma/retrieval/pg.py:370-375`) runs `SELECT ... WHERE namespace = %s AND status = 'active' LIMIT 1` with no `ORDER BY`, returning an arbitrary row. In the reproduction, a benign `PgVectorBackend.upsert_vectors()` call on the currently returned generation rewrote its heap tuple in PostgreSQL and caused `active_generation()` to silently flip to the other active generation with zero `activate_generation()` calls.
- `PgVectorBackend.search()` (`src/norma/retrieval/pg.py:491-516`) and `HybridRetriever.search()` (`src/norma/retrieval/hybrid.py:185-196`) resolve the active generation via `active_generation()` and raise `VectorModelMismatchError` (or query stale vectors / fail with `VectorDimensionError`) when the arbitrary row returned does not match the caller's newly activated model.
- `PgVectorBackend.retire_generation()` (`src/norma/retrieval/pg.py:403-413`) on the reported active generation leaves the namespace with the second generation still active instead of retired.
- The corrupted state persists across new database connections and pool restarts until an uncontended third activation or manual database intervention retires the extra active row.

By contrast, `SQLiteVectorBackend` (`src/norma/retrieval/vector.py:157-178`) also omits a partial unique index in its schema DDL, but `SQLiteBackend.transaction()` (`src/norma/storage/sqlite.py:310-380`) serializes writes with `self._writer_lock` and `BEGIN IMMEDIATE`, so concurrent `SQLiteVectorBackend.activate_generation()` calls do not trigger dual-active state via public APIs.

### Trigger scenario

Required configuration: `PostgresBackend` (default `min_pool_size=2, max_pool_size=10`, PostgreSQL default `READ COMMITTED` transaction isolation) backing `PgVectorBackend`.

**Case A — No prior active generation in namespace:**
1. Create two generations `g1` (e.g., `model_id="embed-v1"`, `dimension=3`) and `g2` (`model_id="embed-v2"`, `dimension=2`) in the same namespace (`status = 'building'`), and upsert vectors into each.
2. Two concurrent callers invoke `PgVectorBackend.activate_generation(g1)` (Tx1) and `PgVectorBackend.activate_generation(g2)` (Tx2) on separate pooled connections.
3. Both transactions execute `UPDATE __norma_vector_generations SET status = 'retired' WHERE namespace = %s AND status = 'active' AND generation_id != %s` before either sets its own row to `'active'`. Neither matches any row or acquires any row lock.
4. Tx1 updates `g1` to `status = 'active'` and commits; Tx2 updates `g2` to `status = 'active'` and commits. Both rows remain `'active'`.

**Case B — Existing active generation `g0` in namespace:**
1. `g0` is `'active'`; `g1` and `g2` are `'building'` in the same namespace.
2. Tx1 (`activate_generation(g1)`) runs its retire `UPDATE`, locking and retiring `g0`.
3. Tx2 (`activate_generation(g2)`) starts its retire `UPDATE` while Tx1 is still uncommitted. Tx2's statement snapshot sees `g0` as `'active'` and `g1` as `'building'`; Tx2 blocks on `g0`'s row lock.
4. Tx1 updates `g1` to `status = 'active'` and commits.
5. Tx2 unblocks. Under PostgreSQL `READ COMMITTED`, EvalPlanQual re-evaluates `g0` (now `'retired'`, skipped) without rescanning the table for `g1` (which was `'building'` in Tx2's statement snapshot). Tx2 retires 0 rows.
6. Tx2 updates `g2` to `status = 'active'` and commits. Both `g1` and `g2` remain `'active'`.

### Root cause

1. **Missing database uniqueness invariant**: Both `PgVectorBackend._ensure_tables()` (`src/norma/retrieval/pg.py:260-276`) and `build_pg_schema_ddl()` (`src/norma/storage/postgres.py:78-92`) create `__norma_vector_generations` with only `PRIMARY KEY (generation_id)` and no partial unique index constraining `(namespace)` (or `(tenant_id, namespace)`) `WHERE status = 'active'`. (`SQLiteVectorBackend._ensure_tables()` at `src/norma/retrieval/vector.py:157-179` similarly creates only a non-unique index on `(namespace, status)`.)
2. **Unsynchronized `READ COMMITTED` swap**: `PostgresBackend.transaction()` (`src/norma/storage/postgres.py:189-196`) checks out independent connections from `psycopg_pool.ConnectionPool` at PostgreSQL's default `READ COMMITTED` isolation level, and both `PostgresBackend` (`src/norma/storage/postgres.py:161`) and `PgVectorBackend` (`src/norma/retrieval/pg.py:304`) declare `supports_concurrent_writers=True`. Inside `PgVectorBackend.activate_generation()` (`src/norma/retrieval/pg.py:377-401`), the retire `UPDATE` and activate `UPDATE` take no namespace-scoped lock (such as `pg_advisory_xact_lock`) and rely solely on row-level `UPDATE` locking, which fails under both Case A (no shared row locked) and Case B (statement snapshot + EvalPlanQual skips newly activated rows).
3. **Nondeterministic reader**: `PgVectorBackend.active_generation()` (`src/norma/retrieval/pg.py:370-375`) selects `LIMIT 1` without an `ORDER BY`, amplifying duplicate active rows into nondeterministic generation selection and silent flips whenever PostgreSQL MVCC relocates a tuple.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 19/20 (no initial active); 20/20 (with initial active `g0`) |

- **Test path**: `repro/test_bugCR-D-18_pg_concurrent_activate.py`
- **Method**: Level 0 (`Public API`) against unmodified `norma` source (`shared-worktree`, commit `94abe9e`) and a live PostgreSQL 16.9 server (`m.daocloud.io/docker.io/library/postgres:16-bullseye`). No source modifications, failpoints, state injection, or sleeps inside `norma` were used.
- **Exact command**:
```bash
timeout -k 10s 120s env PYTHONPATH=confirmation/shared-worktree/src confirmation/CR-D-18/.repro-venv/bin/python -u repro/test_bugCR-D-18_pg_concurrent_activate.py < /dev/null 2>&1 | tee confirmation/CR-D-18/repro.log
```
- **Decisive verbatim output** (full log at `confirmation/CR-D-18/repro.log`):
```text
PostgreSQL server_version='16.9 (Debian 16.9-1.pgdg110+1)' transaction_isolation='read committed'
PgVectorBackend.capabilities().supports_concurrent_writers=True
Schema indexes on norma_repro_ff5875f8.__norma_vector_generations: [{'indexname': '__norma_vector_generations_pkey', 'indexdef': 'CREATE UNIQUE INDEX __norma_vector_generations_pkey ON norma_repro_ff5875f8.__norma_vector_generations USING btree (generation_id)'}]
[Level 0 - Public API, no initial active] dual_active=19/20
[Level 0 - Public API, with initial active g0] dual_active=20/20
[Consequences on namespace=ns-b-0]
  fresh_active_ids: ['gen-37e0b73b5a0d', 'gen-e83ae85f54a5']
  first_active_id: gen-37e0b73b5a0d
  first_active_model: embed-v1
  other_active_id: gen-e83ae85f54a5
  other_active_model: embed-v2
  search_mismatch_error: generation 'gen-37e0b73b5a0d' uses model 'embed-v1', but query requested 'embed-v2'
  hybrid_mismatch_error: generation 'gen-37e0b73b5a0d' uses model 'embed-v1', but query requested 'embed-v2'
  active_after_benign_upsert: gen-e83ae85f54a5
  flipped_without_activate: True
  active_after_retire_one: gen-37e0b73b5a0d
[Control 1 - PG sequential] active_count=1 active_ids=['gen-9538119479ae']
[Control 2 - SQLite concurrent] dual_active=0/20
RESULT: REPRODUCED (Level 0 - Public API)
```
- **Observed vs expected**: Expected at most one generation with `status = 'active'` per namespace after concurrent `activate_generation()` calls, with deterministic `active_generation()` / `search()` and zero active generations after retiring it. Observed two simultaneous active generations (`19/20` without prior active, `20/20` with prior active `g0`), `VectorModelMismatchError` in both `PgVectorBackend.search()` and `HybridRetriever.search()`, silent active-generation flip after an unrelated `upsert_vectors()`, and a lingering active generation after `retire_generation()`.
- **Controls** (reported separately from the table above):
  - Sequential `PgVectorBackend.activate_generation(g1)` then `activate_generation(g2)`: `active_count=1` (`['gen-9538119479ae']`).
  - Concurrent `SQLiteVectorBackend.activate_generation()` over 20 trials: `dual_active=0/20` (serialized by `SQLiteBackend.transaction()`'s `_writer_lock` + `BEGIN IMMEDIATE`).

### Suggested fix

1. **Serialize namespace activations in `PgVectorBackend.activate_generation()`** (`src/norma/retrieval/pg.py:377-401`): Inside `with self._backend.transaction() as conn:`, acquire a transaction-scoped PostgreSQL advisory lock keyed by schema/tenant/namespace before running the retire and activate updates, e.g.:
   ```sql
   SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))
   ```
   with key `f"{self._schema}:__norma_vector_generations:{target.tenant_id}:{target.namespace}"`, and re-verify the target generation exists inside the same transaction.
2. **Enforce single active generation at the schema layer** in both `PgVectorBackend._ensure_tables()` (`src/norma/retrieval/pg.py:260-276`) and `build_pg_schema_ddl()` (`src/norma/storage/postgres.py:78-92`), as well as defense-in-depth in `SQLiteVectorBackend._ensure_tables()` (`src/norma/retrieval/vector.py:157-179`):
   ```sql
   CREATE UNIQUE INDEX IF NOT EXISTS idx_norma_vgen_one_active
   ON __norma_vector_generations (tenant_id, namespace)
   WHERE status = 'active'
   ```
   (using `{self._gen_table}` / `{safe_schema}.__norma_vector_generations` on PostgreSQL; note that `PgVectorBackend.activate_generation()` should also scope its retire `UPDATE` by `tenant_id` if multi-tenant RLS is enabled).

*Fix testing status*: Not tested against modified source (the confirmation checkout is read-only).

## Bug 24: Python Envelope.from_dict and __post_init__ Allow Integrity Bypass and Fail-Open Deserialization

**Location**: `src/norma/blobs/envelope.py:35-50`, `src/norma/blobs/envelope.py:70-97`

### Impact

Any caller relying on `norma.blobs.Envelope.load()` or `Envelope.from_dict()` as a fail-closed integrity and schema boundary for offline transfer envelopes experiences three permanent failures:

1. **Complete SHA-256 integrity bypass**: Modifying an envelope's `payload` and clearing `"payload_sha256": ""` causes `Envelope.load()` / `Envelope.from_dict()` to succeed silently and overwrite `payload_sha256` with a freshly computed SHA-256 digest of the tampered payload. Because `Envelope` is frozen and self-consistent after construction, the forged digest persists across downstream checks and subsequent `dump()`/`load()` cycles without recovery.
2. **Fail-open schema deserialization**: Envelopes violating `contracts/envelope-v1.schema.json`—carrying unknown top-level keys (`additionalProperties: false`), omitting required provenance metadata (`producer`, `created_at`, `provenance`), or supplying wrong JSON types (`kind: null`, `producer: 42`, `created_at: 12345`, `provenance: [["k", "v"]]`)—are silently accepted with fabricated defaults (`"unknown"`, current wall-clock time, `{}`) or coerced values (`"None"`, `"42"`, `{"k": "v"}`), breaking cross-language parity with Go, Rust, and TypeScript.
3. **Unhandled exception crashes**: Malformed `provenance` values (`123`, `"abc"`), non-JSON-serializable payloads in `from_dict()`, and corrupted non-UTF-8 files in `Envelope.load()` leak raw `TypeError`, `ValueError`, and `UnicodeDecodeError` instead of `EnvelopeError`, bypassing callers' `except EnvelopeError:` / `except NormaError:` error handlers.

### Trigger scenario

No special configuration, concurrency, or fault injection is required. Using the default public API from `norma.blobs`:

1. Create and persist a valid `Envelope`:
   - `env = Envelope(kind="export.bundle", producer="norma-producer", provenance={"source": "unit-test"}, created_at="2026-01-15T12:00:00.000Z", payload={"items": [1, 2, 3], "amount": 100})`
   - `env.dump(path, fsync=False)`
2. Trigger integrity bypass: edit the JSON file to alter `payload` (e.g., `amount = 999999`, append `999` to `items`) and set `"payload_sha256": ""`, then call `Envelope.load(path)`.
3. Trigger fail-open deserialization: call `Envelope.from_dict()` with (a) an unknown key `"unexpected_extra": "injected-field"`, (b) `"producer"`, `"created_at"`, and `"provenance"` removed, or (c) wrong types `kind=None`, `producer=42`, `created_at=12345`, `provenance=[["k", "v"]]`.
4. Trigger raw exception leaks: call `Envelope.from_dict()` with `provenance=123`, `provenance="abc"`, or `payload=object()`, or write invalid UTF-8 bytes `b"\xff\xfe\x80\x81"` to disk and call `Envelope.load(path)`.

### Root cause

- **Integrity bypass (`src/norma/blobs/envelope.py:33,43-50,80-88`)**: `Envelope` uses `payload_sha256: str = ""` as its default for fresh construction, and `Envelope.__post_init__()` executes `if not self.payload_sha256: object.__setattr__(self, "payload_sha256", computed)` (lines 44–45). `Envelope.from_dict()` delegates directly to `cls(..., payload_sha256=str(data["payload_sha256"]))` (line 87) without checking that `data["payload_sha256"]` is a non-empty 64-character lowercase hex string. When the input contains `"payload_sha256": ""`, `__post_init__` takes the empty-string branch instead of the `elif self.payload_sha256 != computed:` check, forging a valid hash for the tampered payload.
- **Incomplete key/type validation (`src/norma/blobs/envelope.py:70-88`)**: `from_dict()` checks only 4 keys (`"schema_version"`, `"kind"`, `"payload"`, `"payload_sha256"`) at line 74, ignores extra keys despite `"additionalProperties": false` in `contracts/envelope-v1.schema.json:6`, supplies fallback defaults for missing `producer`/`created_at`/`provenance` at lines 83–85, omits non-empty checks on `producer`/`created_at` in `__post_init__`, and blindly casts inputs with `str(...)` and `dict(...)` instead of validating exact JSON types (`str`, `Mapping`).
- **Missing exception translation (`src/norma/blobs/envelope.py:43,85,93-96`)**: `dict(data.get("provenance", {}))` raises raw `TypeError` (non-iterable such as `123` or `None`) or `ValueError` (non-pair iterable such as `"abc"`); `canonical_json(self.payload)` raises raw `TypeError` on non-JSON values; and `Envelope.load()` catches only `(OSError, json.JSONDecodeError)` at line 95, missing `UnicodeDecodeError` raised by `Path(path).read_text(encoding="utf-8")` at line 94.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Escalation level**: Level 0 (`Public API` — pure black-box calls to `Envelope`, `Envelope.dump`, `Envelope.load`, `Envelope.from_dict`; no source modifications).
- **Test file**: `repro/test_bugCR-D-22_envelope_integrity_and_validation.py`
- **Exact command**:
```bash
timeout -k 10s 2m env PYTHONPATH=confirmation/shared-worktree/src \
  .venv/bin/pytest -v -s --tb=short \
  repro/test_bugCR-D-22_envelope_integrity_and_validation.py < /dev/null
```
- **Decisive verbatim output lines** (full capture in `confirmation/CR-D-22/repro.log`):
```text
[BUG1-OBSERVED] Envelope.load() ACCEPTED tampered envelope with payload_sha256=''
  original_sha256 = 25090068603195fba12f590ffc4e9e91cd5fac4a3a1c611f2d11e2f212ee205b
  tampered_payload = {'amount': 999999, 'items': [1, 2, 3, 999]}
  forged_sha256   = 603d8943f31536c11099333e440277bffc41cca0659597cb5915e7f7a52579b2
  expected_hash_of_tampered = 603d8943f31536c11099333e440277bffc41cca0659597cb5915e7f7a52579b2
  schema_valid=False, ts_control=REJECTED:EnvelopeError:envelope payload_sha256 must be a lowercase 64-hex SHA-256 digest
FAILED
...
[BUG2A-OBSERVED] Envelope.from_dict() ACCEPTED unknown extra key 'unexpected_extra'
  returned={'schema_version': 1, 'kind': 'export.bundle', 'producer': 'norma-producer', 'created_at': '2026-01-15T12:00:00.000Z', 'provenance': {'source': 'unit-test'}, 'payload_sha256': '25090068603195fba12f590ffc4e9e91cd5fac4a3a1c611f2d11e2f212ee205b', 'payload': {'items': [1, 2, 3], 'amount': 100}}
  schema_valid=False, ts_control=REJECTED:EnvelopeError:unknown envelope field 'unexpected_extra'
FAILED
...
[BUG2B-OBSERVED] Envelope.from_dict() ACCEPTED envelope missing producer/created_at/provenance
  fabricated producer='unknown', created_at='2026-12-22T14:16:33.381Z', provenance={}
  schema_valid=False, ts_control=REJECTED:EnvelopeError:envelope producer must be non-empty
FAILED
...
[BUG2C-OBSERVED] Envelope.from_dict() COERCED invalid types instead of raising EnvelopeError
  kind=None -> 'None'
  producer=42 -> '42'
  created_at=12345 -> '12345'
  provenance=[['k','v']] -> {'k': 'v'}
  schema_valid=False, ts_control=REJECTED:EnvelopeError:envelope kind must be non-empty
FAILED
...
[BUG3-OBSERVED] leaked raw exception: provenance=123 -> TypeError: 'int' object is not iterable
[BUG3-OBSERVED] leaked raw exception: provenance='abc' -> ValueError: dictionary update sequence element #0 has length 1; 2 is required
[BUG3-OBSERVED] leaked raw exception: payload=object() -> TypeError: Object of type object is not JSON serializable
[BUG3-OBSERVED] leaked raw exception: Envelope.load(invalid_utf8) -> UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 0: invalid start byte
FAILED
```
- **Observed vs. expected**: All 5 defective cases should raise `EnvelopeError` (matching `contracts/envelope-v1.schema.json` and the sibling TypeScript `parseEnvelope` control, which rejected every invalid record with `EnvelopeError`). Instead, Python accepted the tampered and schema-invalid envelopes and leaked raw `TypeError`, `ValueError`, and `UnicodeDecodeError`.
- **Control** (passes in the same suite): tampering `payload` while leaving the original non-empty `payload_sha256` intact raises `EnvelopeError`:
```text
[CONTROL] tamper with original hash raised EnvelopeError: envelope payload_sha256 mismatch: declared=25090068603195fba12f590ffc4e9e91cd5fac4a3a1c611f2d11e2f212ee205b, actual=f55f5cb4835b95fc4ae24cbe18a6bedce78adc7aeedfd7bac150a244609a7ddf
PASSED
```

### Suggested fix

In `src/norma/blobs/envelope.py`:

1. Validate `Envelope.from_dict()` strictly against `contracts/envelope-v1.schema.json` before calling `cls(...)`:
   - Reject unknown keys (`set(data.keys()) - _ALLOWED_KEYS`) with `EnvelopeError`.
   - Require all 7 fields (`schema_version`, `kind`, `producer`, `created_at`, `provenance`, `payload_sha256`, `payload`) with `EnvelopeError`.
   - Enforce exact types instead of coercing via `str()`/`dict()`: `kind`, `producer`, `created_at` must be non-empty `str` (trimmed); `provenance` must be a `Mapping` with string keys; `payload_sha256` must be a `str` matching `^[0-9a-f]{64}$` (rejecting `""` before `__post_init__` can recompute it).
   - Wrap `canonical_json(self.payload)` `TypeError`/`ValueError` in `EnvelopeError` inside `__post_init__`, and validate `producer.strip()`, `created_at.strip()`, and `isinstance(self.schema_version, int) and not isinstance(self.schema_version, bool)`.
2. In `Envelope.load()`, catch `(OSError, UnicodeDecodeError, json.JSONDecodeError)` and raise `EnvelopeError`.
3. Add regression cases to `contracts/fixtures/envelope-v1.json` and `tests/test_blobs.py` covering `payload_sha256: ""`, unknown keys, missing required fields, wrong field types, and invalid UTF-8 bytes.

*Not tested* (the target checkout is a read-only shared worktree).

## Bug 25: TypeScript BlobStore and atomicWriteFile Ignore Short Writes, Leak FDs, and Double-Close FDs

**Conditions** · Short writes and descriptor leaks require write limits or I/O errors; double-close requires rename failure

**Location**: `typescript/src/blobs.ts:125-149`, `typescript/src/jobs.ts:167-187`

### Impact

Callers of `@norma/core` in TypeScript (`ContentAddressedBlobStore.put`, `atomicWriteFile`, and `dumpEnvelope`) suffer three distinct, permanent or process-wide failures:

1. **Silent data truncation and permanent CAS corruption (short writes)**: When `fs.writeSync(fd, data)` performs a short write (for example under `RLIMIT_FSIZE`, Linux's `MAX_RW_COUNT` 2 GiB − 4 KiB per-syscall limit, disk quotas, or interrupted writes), both `ContentAddressedBlobStore.put()` and `atomicWriteFile()` ignore the returned byte count and return success while publishing a truncated file.
   - For `ContentAddressedBlobStore.put()`, a truncated object is hard-linked at `objects/<sha[:2]>/<sha>`. Subsequent `get(sha, true)` calls fail with `BlobCorruptionError`, `verifyAll()` flags the digest as corrupted, and `get(sha, false)` returns truncated bytes. The corruption is **permanent**: retrying `put(data)` even after the resource limit is lifted hits the `existsSync(dest) && statSync(dest).isFile()` fast path and returns `created: false` without repairing the stored object.
   - For `atomicWriteFile()` and `dumpEnvelope()`, an existing valid file at `path` is atomically replaced by truncated bytes; `loadEnvelope()` subsequently fails permanently with `EnvelopeError` (`SyntaxError: Unterminated string in JSON ...`).
2. **Permanent file descriptor exhaustion (`blobs.ts` FD leak)**: Whenever `writeSync()` or `fsyncSync()` throws inside `ContentAddressedBlobStore.put()` (e.g., `EFBIG`, `ENOSPC`, `EIO`), the opened staging FD is never closed. Each failed `put()` leaks one open FD pointing to a deleted `.blob-*` file until `RLIMIT_NOFILE` is exhausted, causing subsequent valid operations—including `store.get()` on existing healthy blobs—to fail with `EMFILE: too many open files`.
3. **Cross-thread file descriptor hijacking (`jobs.ts` double-close)**: When `renameSync(tmpPath, path)` throws after `closeSync(fd)` already freed the descriptor number, `atomicWriteFile()` calls `closeSync(fd)` a second time in its `catch` block. Because `node:worker_threads` and libuv worker threads share the OS process FD table (and POSIX `open(2)` allocates the lowest free FD), the second `closeSync(fd)` silently closes a live FD just opened by another thread, causing `EBADF: bad file descriptor` failures (or, if recycled again, writes to the wrong file).

### Trigger scenario

All three defects trigger through unmodified public APIs on Node.js (`v23.7.0`, Linux):

1. **Short-write truncation**:
   1. Run a process with a file-size limit smaller than the payload (e.g., `ulimit -f 2`, setting `RLIMIT_FSIZE = 2048` bytes).
   2. Call `store.put(new Uint8Array(4096).fill(0x41))`, `atomicWriteFile(targetFile, "B".repeat(4096), true)`, and `dumpEnvelope(envFile, largeEnvelope, true)`.
   3. POSIX `write(2)` at offset `0 < RLIMIT_FSIZE` writes 2048 bytes and returns `2048` without raising `SIGXFSZ` or `EFBIG`. Both functions discard `2048`, call `fsyncSync`/`closeSync`, and publish the truncated 2048-byte files.
   4. Call `store.get(meta.sha256, true)`, retry `store.put(payload)` without the limit, and call `loadEnvelope(envFile)`.
2. **FD leak in `ContentAddressedBlobStore.put()`**:
   1. Store one valid blob so the store has readable data.
   2. In a process with `SIGXFSZ` ignored, `RLIMIT_FSIZE = 0`, and `RLIMIT_NOFILE = 64`, call `store.put(nonEmptyBytes)` repeatedly (catching `EFBIG`).
   3. After 20 failed calls, `/proc/self/fd` holds 20 leaked `.blob-*` descriptors; after 46 failed calls, further `put()` calls and `store.get(validDigest, true)` fail with `EMFILE`.
3. **Double-close of reused FD in `atomicWriteFile()`**:
   1. Thread 1 calls `atomicWriteFile(existingDirPath, "hello", false)` in a loop so `closeSync(fd)` succeeds and `renameSync(tmpPath, existingDirPath)` throws `EISDIR`.
   2. Concurrently in the same process (`node:worker_threads`), Thread 2 opens `victim.txt`, calls `fstatSync(fd)` and `readSync(fd, ...)`, and closes `fd`.
   3. Thread 2's `openSync()` reuses the FD number freed by Thread 1's first `closeSync(fd)` while Thread 1 is in `renameSync()`; Thread 1's `catch` block executes `closeSync(fd)` again and closes Thread 2's live descriptor.

### Root cause

- **Discarded `writeSync` return count** (`typescript/src/blobs.ts:128` in `HEAD` / line `166` in instrumented checkout; `typescript/src/jobs.ts:169` in `HEAD` / line `212` in instrumented checkout):
  Both sites invoke a single `writeSync(fd, data)` and ignore the returned byte count. Unlike Python's `handle.write`, Go's `(*os.File).Write`, or Rust's `Write::write_all`, Node.js `fs.writeSync` performs a single `write(2)` syscall and may return fewer bytes than requested without throwing. Because there is no loop writing remaining bytes (or checking `written === expectedBytes`), short writes silently succeed and are published via `linkSync` / `renameSync`.
- **Missing `closeSync(fd)` on error in `blobs.ts`** (`typescript/src/blobs.ts:125-149` in `HEAD` / lines `147-193` in instrumented checkout):
  `closeSync(fd)` is called only on the happy path at line `132` (`176` instrumented) after `writeSync` and `fsyncSync`. The `finally` block (lines `143-149` / `187-193`) only calls `unlinkSync(staging)` and never closes `fd`, so any exception from `writeSync` or `fsyncSync` leaks `fd`.
- **Unconditional second `closeSync(fd)` in `jobs.ts`** (`typescript/src/jobs.ts:173-180` in `HEAD` / lines `216-223` in instrumented checkout):
  `closeSync(fd)` runs at line `173` (`216` instrumented) before `renameSync(tmpPath, path)` at line `174` (`217`). When `renameSync` throws, the `catch` block unconditionally calls `closeSync(fd)` again at line `177` (`220`) without tracking whether `fd` was already closed, wrapping it in `try { ... } catch {}` (`// Ignore already-closed descriptor during error cleanup.`). If another thread reused that FD integer in the intervening window, `closeSync(fd)` silently closes the other thread's live FD.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 (short writes: BlobStore 5/5, atomicWriteFile 5/5, dumpEnvelope 5/5; FD leak 5/5; double-close 5/5) |

- **Test file**: `repro/test_bugCR-D-23_ts_write_fd_lifecycle.mjs`
- **Method**: Level 0 (`Public API` only; zero source modifications, zero mocks)
- **Command**:
```bash
timeout -k 10s 120s node repro/test_bugCR-D-23_ts_write_fd_lifecycle.mjs < /dev/null 2>&1 | tee repro/CR-D-23.log
```
- **Decisive verbatim output** (from Bug 25.log (`repro/CR-D-23.log`)):
```text
=== PART 1: Short Writes (Level 0, RLIMIT_FSIZE=2048B) ===
  [Trial 1] BlobStore.put() returned created=true reportedSize=4096, actualOnDiskSize=2048
  [Trial 1] BlobStore.get(sha, true) threw BlobCorruptionError: blob '6896d9ea3f73a4434f5832bc65714e7d066f177373f36f34dc8a6f735daa41b1' failed integrity check (actual sha256=3a34c8dc4aec1554c04e0d0e61179d08362b329029db4632f5f086c37be74caa)
  [Trial 1] After unlimited retry put(): retryMeta.created=false, verifyAll()=[6896d9ea3f73a4434f5832bc65714e7d066f177373f36f34dc8a6f735daa41b1], stillCorrupted=true
  [Trial 1] atomicWriteFile() silently truncated 4096B -> 2048B on disk
  [Trial 1] dumpEnvelope() silently truncated to 2048B; loadEnvelope() threw EnvelopeError: failed to read envelope '<local-path>': SyntaxError: Unterminated string in JSON at position 2048 (line 9 column 1805)
  [Control: Python BlobStore under same ulimit -f 2] FAILED_CLOSED errno=27 [Errno 27] File too large | stored_hashes=[]
  PART 1 SUMMARY: BlobStore=5/5, atomicWriteFile=5/5, dumpEnvelope=5/5, pyControl=true

=== PART 2: FD Leak in blobs.ts put() (Level 0, RLIMIT_FSIZE=0, RLIMIT_NOFILE=64) ===
  [Trial 1] Before: totalFds=19 leakedBlobFds=0 | After 20 failed put(): totalFds=39 leakedBlobFds=20
  [Trial 1] efbigCount=46, emfileOnPut=34 (first EMFILE at iter 46)
  [Trial 1] Subsequent store.get(validExistingBlob) failed: EMFILE: EMFILE: too many open files, open '<local-path>'
  [Control: atomicWriteFile under same EFBIG + NOFILE=64] efbig=80, emfile=0, leakedTmpFds=0
  PART 2 SUMMARY: triggered=5/5, controlClean=5/5

=== PART 3: Double-Close FD Hijack in jobs.ts atomicWriteFile() (Level 0, worker_threads) ===
(node:256773) Warning: File descriptor 31 closed but not opened in unmanaged mode
  [Trial 1] writerCalls=19 (EISDIR=19), victimOpens=10650, victimEBADF={fstat:1, read:1, close:1}, first={"op":"fstatSync","fd":30,"opens":10650,"code":"EBADF","message":"EBADF: bad file descriptor, fstat"}
  [Trial 2] writerCalls=7 (EISDIR=7), victimOpens=8846, victimEBADF={fstat:1, read:1, close:1}, first={"op":"fstatSync","fd":30,"opens":8846,"code":"EBADF","message":"EBADF: bad file descriptor, fstat"}
  [Trial 3] writerCalls=8 (EISDIR=8), victimOpens=8276, victimEBADF={fstat:1, read:1, close:1}, first={"op":"fstatSync","fd":30,"opens":8276,"code":"EBADF","message":"EBADF: bad file descriptor, fstat"}
  [Trial 4] writerCalls=15 (EISDIR=15), victimOpens=9831, victimEBADF={fstat:0, read:0, close:1}, first={"op":"closeSync","fd":30,"opens":9831,"code":"EBADF","message":"EBADF: bad file descriptor, close"}
  [Trial 5] writerCalls=5 (EISDIR=5), victimOpens=8244, victimEBADF={fstat:0, read:0, close:1}, first={"op":"closeSync","fd":30,"opens":8244,"code":"EBADF","message":"EBADF: bad file descriptor, close"}
  [Control: valid rename target] writerCalls=20000, victimOpens=171269, victimTotalEBADF=0
  PART 3 SUMMARY: triggered=5/5, controlClean=1/1
```
- **Observed vs. expected**:
  - *Short writes*: Observed silent publication of 2048-byte truncated files and permanent CAS corruption (`BlobCorruptionError` / `EnvelopeError`). Expected fail-closed error (`EFBIG`) with zero truncated files published, matching the Python control (`FAILED_CLOSED errno=27`, `stored_hashes=[]`).
  - *FD leak*: Observed exact 1:1 FD leakage (`leakedBlobFds=20` after 20 failures) culminating in `EMFILE` on `store.get()` for a valid existing blob. Expected 0 leaked FDs, matching the `atomicWriteFile` control (`efbig=80, emfile=0, leakedTmpFds=0`).
  - *Double-close*: Observed `EBADF` on an unrelated worker thread's live FD (`fd=30`) in 5/5 trials within 5–19 calls (plus Node's `Warning: File descriptor 31 closed but not opened in unmanaged mode`). Expected 0 `EBADF` errors on concurrent threads, matching the valid-rename control (`20,000` writer calls, `171,269` victim opens, `0` `EBADF`).

### Suggested fix

Add a shared `writeAllSync(fd: number, data: Uint8Array): void` helper (encoding `string` inputs via `new TextEncoder().encode(data)` in `atomicWriteFile`) and track FD ownership with a nullable `fd: number | null` sentinel in both `typescript/src/blobs.ts` and `typescript/src/jobs.ts`:

```ts
function writeAllSync(fd: number, bytes: Uint8Array): void {
  let offset = 0;
  while (offset < bytes.byteLength) {
    const written = writeSync(fd, bytes, offset, bytes.byteLength - offset);
    if (written <= 0) {
      throw new NormaError(`short write: wrote ${offset} of ${bytes.byteLength} bytes`);
    }
    offset += written;
  }
}
```

In both `ContentAddressedBlobStore.put()` and `atomicWriteFile()`:
1. Initialize `let fd: number | null = openSync(...);`.
2. Call `writeAllSync(fd, bytes)` and optional `fsyncSync(fd)`.
3. Close once and immediately clear the sentinel before publishing:
   ```ts
   const toClose = fd;
   fd = null;
   closeSync(toClose);
   ```
4. In `finally` / `catch`, close **only** when `fd !== null`:
   ```ts
   if (fd !== null) {
     try {
       closeSync(fd);
     } catch {
       // Best-effort cleanup on error path.
     }
     fd = null;
   }
   ```
5. Update `typescript/types/node-builtins.d.ts` to include the `(fd: number, buffer: Uint8Array, offset?: number, length?: number): number` overload of `writeSync` and `TextEncoder`.

*(Not applied or tested against the read-only shared checkout.)*

## Bug 26: Cross-Language Envelope and CanonicalJSON Serialization/Validation Parity Breakage

**Location**: `go/blobs/envelope.go:24-32`, `go/blobs/envelope.go:54-69`, `go/blobs/envelope.go:109-127`, `src/norma/blobs/envelope.py:20`, `src/norma/blobs/envelope.py:64-67`, `rust/crates/norma-core/src/json.rs:100-105`, `typescript/src/blobs.ts:60-78`

### Impact

Real callers using the exported `Envelope` and canonical-JSON APIs across Norma's Python, Go, Rust, and TypeScript SDKs suffer immediate, permanent round-trip failures, cross-language interoperability breakage, and fail-open schema bypasses:

1. **Go self-roundtrip and cross-language failure on struct payloads**: Any Go caller wrapping a Go struct whose JSON field tags are not in alphabetical declaration order—including Norma's own contract structs (`contracts.RecallRecord`, `contracts.VectorGeneration`, `contracts.UsageRecord`, `contracts.SyncWatermark`)—via `blobs.NewEnvelope` + `Dump` produces an on-disk envelope that Go's own `blobs.Load` as well as Python, Rust, and TypeScript immediately reject with `payload_sha256 mismatch`.
2. **Cross-language rejection of valid Python float and 64-bit integer payloads**: Any Python `Envelope` containing a whole-valued `float` (such as `hit_rate_at_k: 1.0`, `confidence: 1.0`, or `cost_usd: 0.0`) is permanently rejected with `payload_sha256 mismatch` by Go, Rust, and TypeScript. Valid envelopes containing 64-bit integers $> 2^{53}$ (e.g., `9007199254740993`) are likewise rejected with `payload_sha256 mismatch` by Go and Rust due to `float64` precision loss.
3. **Go schema validation bypass (fail-open parity break)**: Go `DecodeEnvelope` silently accepts envelopes with `"provenance": null` or omitted `provenance`, omitted `payload` (when `payload_sha256` equals `sha256("null")`), and mismatched-case keys (`"SCHEMA_VERSION"`, `"KIND"`, etc.), whereas `contracts/envelope-v1.schema.json`, Python, Rust, and TypeScript reject them.
4. **Python silent persistence of corrupted or invalid-JSON envelopes**: Mutating a Python `Envelope`'s payload container after construction and calling `env.dump()` silently persists an envelope whose `payload_sha256` does not match its `payload`, which then fails on `Envelope.load()` across all SDKs. Passing `float("nan")` (or `Infinity`) succeeds in Python `canonical_json()` / `Envelope.dump()` and writes non-RFC-8259 JSON (`NaN`), which Go, Rust, and TypeScript reject as malformed JSON.
5. **TypeScript invalid canonical JSON and self-roundtrip failure**: TypeScript `canonicalJson()` emits invalid JSON `"[1,,2]"` for arrays containing `undefined` and `"{}"` for `Date` instances (ignoring `.toJSON()`). Calling `createEnvelope` + `dumpEnvelope` + `loadEnvelope` with either payload permanently fails TypeScript's own `loadEnvelope` with `EnvelopeError: envelope payload_sha256 mismatch`.

None of these failures recover automatically; on-disk envelopes remain permanently unreadable or schema-violating until rewritten.

### Trigger scenario

All five failure modes trigger directly through standard exported public APIs with default configuration (no fault injection or concurrency required):

1. **Go struct round-trip**: Construct a `contracts.RecallRecord` (whose fields begin with `schema_version`, `record_id`, `namespace`, ...), call `blobs.NewEnvelope("recall.record", rec, "go-svc", map[string]any{"source": "go"})`, persist via `env.Dump(path, false)`, and read back via `blobs.Load(path)` (or Python/Rust/TS loaders).
2. **Go `DecodeEnvelope` precision and schema parity**:
   - In Python, dump `Envelope(kind="ids", payload={"id": 9007199254740993})` and load it via Go `blobs.Load` or Rust `Envelope::load`.
   - Pass JSON objects containing `"provenance": null`, missing `"payload"` with `payload_sha256 = sha256("null")`, or uppercase field names (`"SCHEMA_VERSION"`, `"KIND"`, ...) to Go `blobs.DecodeEnvelope` vs. Python `Envelope.from_dict`, Rust `Envelope::from_json`, and TypeScript `parseEnvelope`.
3. **Cross-language float `1.0`**: In Python, create and dump `Envelope(kind="eval.report", payload={"hit_rate_at_k": 1.0})`, then load the file via Go `blobs.Load`, Rust `Envelope::load`, and TypeScript `loadEnvelope`.
4. **Python mutation & `NaN`**:
   - Create `payload = {"items": [1, 2]}; env = Envelope(kind="export", payload=payload)`, call `payload["items"].append(3)`, call `env.dump(path)`, then call `Envelope.load(path)`.
   - Create `Envelope(kind="metrics", payload={"score": float("nan")})`, call `env.dump(path)`, then load in Go, Rust, and TypeScript.
5. **TypeScript `undefined` array element & `Date`**:
   - Call `canonicalJson([1, undefined, 2])` and `createEnvelope("ts.array", [1, undefined, 2])` → `dumpEnvelope(path, env)` → `loadEnvelope(path)`.
   - Call `canonicalJson({ ts: new Date("2026-01-15T12:00:00.000Z") })` and `createEnvelope("ts.date", { ts: new Date("2026-01-15T12:00:00.000Z") })` → `dumpEnvelope(path, env)` → `loadEnvelope(path)`.

### Root cause

1. **Go `CanonicalJSON`, `NewEnvelope`, and `DecodeEnvelope`** (`go/blobs/envelope.go:24-32`, `54-69`, `109-127`):
   - `CanonicalJSON` delegates directly to `json.NewEncoder(&buf).Encode(value)` (`go/blobs/envelope.go:26-28`). Go's `encoding/json` sorts map keys but marshals struct fields in struct-declaration order. `NewEnvelope` hashes the struct payload in declaration order (`envelope.go:54,64`), whereas `DecodeEnvelope` decodes `Payload` (`any`) into `map[string]any` (`envelope.go:110-113`), causing `Validate()` (`envelope.go:92-104`) to hash keys in alphabetical order and fail with `payload_sha256 mismatch`.
   - `DecodeEnvelope` omits `dec.UseNumber()`, decoding every JSON number in `Payload` as `float64` and truncating integers $> 2^{53}$ before re-encoding in `Validate()`.
   - `DecodeEnvelope` silently replaces `nil` `Provenance` with `map[string]any{}` (`envelope.go:120-122`), does not verify presence of the `"payload"` key (defaulting to `nil` → `"null"`), and relies on `encoding/json`'s case-insensitive struct-tag matching even when `dec.DisallowUnknownFields()` is enabled.
2. **Python `canonical_json` and `Envelope.dump`** (`src/norma/blobs/envelope.py:20`, `64-67`):
   - `canonical_json` calls `json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))` without normalizing whole-valued finite floats (emitting `1.0` instead of `1`) and with Python's default `allow_nan=True` (emitting non-RFC-8259 `NaN`/`Infinity`).
   - `Envelope` stores `self.payload` by reference without defensive copying, and `Envelope.dump` (`envelope.py:64-67`) writes `json.dumps(self.to_dict(), ...)` (also `allow_nan=True`) without re-checking `payload_sha256` against the current payload, unlike Go (`envelope.go:131`), Rust (`blobs.rs:673`), and TypeScript (`blobs.ts:359`).
3. **Rust `JsonValue::write_to` and `Parser::parse_number`** (`rust/crates/norma-core/src/json.rs:15`, `100-105`, `286-335`):
   - `JsonValue::Number(f64, bool)` stores all numbers as `f64`, losing precision for integers $> 2^{53}$.
   - In `write_to` (`json.rs:100-105`), non-integer numbers (`is_int == false`, such as parsed `1.0`) take the `else` branch `n.to_string()`, which in Rust formats `1.0_f64` as `"1"`, disagreeing with Python's `"1.0"` digest.
4. **TypeScript `canonicalJson`** (`typescript/src/blobs.ts:60-78`):
   - For primitive `undefined`, `JSON.stringify(undefined)` returns JS `undefined` (`blobs.ts:62`). In array serialization (`blobs.ts:64-66`), `value.map((item) => canonicalJson(item)).join(",")` converts `undefined` to an empty slot, producing invalid JSON `"[1,,2]"`, while `dumpEnvelope` writes `JSON.stringify(verified, null, 2)` (`blobs.ts:360`), which serializes `[1, undefined, 2]` as `[1, null, 2]`.
   - For objects (`blobs.ts:67-77`), `canonicalJson` iterates `Object.keys(obj)` without invoking `.toJSON()`. A `Date` has no own enumerable keys, so `canonicalJson(new Date(...))` returns `"{}"`, while `dumpEnvelope`'s `JSON.stringify` writes the ISO-8601 string. `loadEnvelope` then hashes the JSON-deserialized array/string and rejects the file with `payload_sha256 mismatch`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/1 |

- **Test path**: `repro/test_bugCR-D-24_envelope_parity.sh`
- **Method**: Level 0 (`Public API`) — no source modifications, no timing hooks, no state injection; target checkout accessed read-only.
- **Exact command**:
  ```bash
  set -o pipefail; timeout -k 10s 2m repro/test_bugCR-D-24_envelope_parity.sh < /dev/null 2>&1 | tee confirmation/CR-D-24/repro.log
  ```
- **Positive control (separate)**: A baseline envelope with integer/string payload `{"count": 2, "items": ["alpha", "beta"]}` dumped by Python loaded cleanly with identical SHA-256 (`96cf003acec04be853c94a80e7c4a7b6b6197156c7ec681a54424afc354a3a1d`) across Python, Go, Rust, and TypeScript.
- **Decisive verbatim output**:
  ```text
  === CASE 1: Go NewEnvelope(struct) -> Dump -> Load self-roundtrip & cross-lang ===
  Go:     exit=1 | DUMP_OK: canon_prefix={"schema_version":1,"record_id":"rec-1", sha=c9cbdf1a3ccfe6eee2349f48f553b9d751f357ab85a1e66f2f77206ec5cd1491
  LOAD_ERR: envelope validation failed: payload_sha256 mismatch (declared=c9cbdf1a3ccfe6eee2349f48f553b9d751f357ab85a1e66f2f77206ec5cd1491 actual=eeef68779294a8b827aebbbd8f3edea5d85b7d13c131e81d02f4390c3888f0d7)
  Python: exit=1 | norma.core.errors.EnvelopeError: envelope payload_sha256 mismatch: declared=c9cbdf1a3ccfe6eee2349f48f553b9d751f357ab85a1e66f2f77206ec5cd1491, actual=eeef68779294a8b827aebbbd8f3edea5d85b7d13c131e81d02f4390c3888f0d7
  Rust:   exit=1 | ERR: envelope error: envelope payload_sha256 mismatch: declared=c9cbdf1a3ccfe6eee2349f48f553b9d751f357ab85a1e66f2f77206ec5cd1491, actual=eeef68779294a8b827aebbbd8f3edea5d85b7d13c131e81d02f4390c3888f0d7
  TS:     exit=1 | ERR: EnvelopeError: envelope payload_sha256 mismatch: declared=c9cbdf1a3ccfe6eee2349f48f553b9d751f357ab85a1e66f2f77206ec5cd1491, actual=eeef68779294a8b827aebbbd8f3edea5d85b7d13c131e81d02f4390c3888f0d7

  === CASE 2: Go DecodeEnvelope missing UseNumber() + permissive validation parity ===
  2a Python (int64=9007199254740993): OK sha=2185812179ffd2b19c8154d2d409599d231fb75ef4968df59b7f02b435c094fa
  2a Go:   exit=1 | ERR: envelope validation failed: payload_sha256 mismatch (declared=2185812179ffd2b19c8154d2d409599d231fb75ef4968df59b7f02b435c094fa actual=24bb430971eb50f964e63784a7ad4f3411bc7cdb1659188e371150793e872da1)
  2a Rust: exit=1 | ERR: envelope error: envelope payload_sha256 mismatch: declared=2185812179ffd2b19c8154d2d409599d231fb75ef4968df59b7f02b435c094fa, actual=24bb430971eb50f964e63784a7ad4f3411bc7cdb1659188e371150793e872da1
  2b provenance=null:
     Go:   OK: kind=k provenance=map[] payload=map[] sha=44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a (exit=0)
     Rust: ERR: envelope error: missing object 'provenance' (exit=1)
     TS:   ERR: EnvelopeError: envelope provenance must be an object (exit=1)
  2c missing payload (sha=sha256('null')):
     Go:   OK: kind=k provenance=map[] payload=<nil> sha=74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b (exit=0)
     Py:   norma.core.errors.EnvelopeError: envelope missing required field 'payload' (exit=1)
     Rust: ERR: envelope error: missing 'payload' (exit=1)
     TS:   ERR: EnvelopeError: envelope missing required field 'payload' (exit=1)
  2d uppercase keys:
     Go:   OK: kind=k provenance=map[] payload=map[] sha=44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a (exit=0)
     Py:   norma.core.errors.EnvelopeError: envelope missing required field 'schema_version' (exit=1)
     Rust: ERR: envelope error: unknown envelope field 'CREATED_AT' (exit=1)
     TS:   ERR: EnvelopeError: unknown envelope field 'SCHEMA_VERSION' (exit=1)

  === CASE 3: Python float 1.0 envelope rejected by Go, Rust, and TS ===
  Python: OK canon={"hit_rate_at_k":1.0} sha=ad09d4b6efc540f6f7a8b049a79478be3030cc658ccba8b050b52dea94495b34
  Go:     exit=1 | ERR: envelope validation failed: payload_sha256 mismatch (declared=ad09d4b6efc540f6f7a8b049a79478be3030cc658ccba8b050b52dea94495b34 actual=63fabceb59c420c7466fa5e6a93edcdbaa7f702872b03a4b52c679c670a52783)
  Rust:   exit=1 | ERR: envelope error: envelope payload_sha256 mismatch: declared=ad09d4b6efc540f6f7a8b049a79478be3030cc658ccba8b050b52dea94495b34, actual=63fabceb59c420c7466fa5e6a93edcdbaa7f702872b03a4b52c679c670a52783
  TS:     exit=1 | ERR: EnvelopeError: envelope payload_sha256 mismatch: declared=ad09d4b6efc540f6f7a8b049a79478be3030cc658ccba8b050b52dea94495b34, actual=63fabceb59c420c7466fa5e6a93edcdbaa7f702872b03a4b52c679c670a52783

  === CASE 4: Python dump() skips re-validation after payload mutation & allows NaN ===
  4a Python dump() after payload mutation: SUCCEEDED (wrote mismatched envelope)
  4a Python load() of own dumped file: FAILED -> envelope payload_sha256 mismatch: declared=02d21651bf4a0c676159456cd47d09d4ac585db5ed1324ac191f3e98640846a3, actual=7aff5dcbe562761bfd9d8569cdd3226d3944acad6539db5d62ad3f67d9a45d0a
  4b Python canonical_json(NaN)={"score":NaN} dump(): SUCCEEDED
  4b Go load(py_nan.json):   ERR: envelope validation failed: invalid character 'N' looking for beginning of value (exit=1)
  4b Rust load(py_nan.json): ERR: envelope error: invalid envelope JSON: contract validation error: unexpected byte 0x4e at offset 95 (exit=1)
  4b TS load(py_nan.json):   ERR: EnvelopeError: failed to read envelope '.../py_nan.json': SyntaxError: Unexpected token 'N', ..." "score": NaN
    },
   "... is not valid JSON (exit=1)

  === CASE 5: TypeScript canonicalJson invalid JSON '[1,,2]' and '{}' breaking own Dump->Load ===
  5a TS [1, undefined, 2]: exit=1
     CANON=[1,,2] valid_json=false
     LOAD_ERR: EnvelopeError: envelope payload_sha256 mismatch: declared=1b4a2022b0702d87a15a49f031e9795ab6824cb3945c106bcfa5ad55c2e945cc, actual=1c23fa80cb2ff873ebd7b1ab23948cef02042de199810c9a58dc7e01ba709967
  5b TS { ts: new Date(...) }: exit=1
     CANON={"ts":{}}
     LOAD_ERR: EnvelopeError: envelope payload_sha256 mismatch: declared=ab70b7038e06ecdbdce93ae626d712f89b21d4caad2ca11ebd2fa98a4f30a4f1, actual=5d51a71abdc4bdad925ec1ff2292384201f5161bb6b715be3fedf5bac8832a4e
  ```
- **Observed vs. expected**: Expected every valid envelope dumped by one SDK to verify cleanly on reload in the same SDK and across all four SDKs, and every schema-invalid envelope (`null` provenance, missing payload, mismatched-case keys, `NaN`) to fail closed identically. Instead, Go and TypeScript fail their own `Dump` → `Load` round-trips, Go/Rust/TS reject valid Python whole-float envelopes, Go/Rust reject 64-bit integer envelopes, Go accepts schema-invalid envelopes, and Python silently persists mutated or `NaN` envelopes.

### Suggested fix

Not tested (read-only confirmation checkout):

1. **Define a single cross-language canonical number rule (e.g., RFC 8785 / JCS style)**:
   - Normalize whole-valued finite floats (e.g., `1.0` → `1`, `-0.0` → `0`) in Python `canonical_json` (and reject `NaN`/`Infinity` with `allow_nan=False` in both `canonical_json` and `Envelope.dump`).
   - Preserve exact 64-bit integers in Go (`dec.UseNumber()` plus canonical number normalization) and Rust (store exact `i64`/`u64` alongside `f64` in `JsonValue::Number` instead of lossy `f64` for integers).
2. **Go `CanonicalJSON` & `DecodeEnvelope`** (`go/blobs/envelope.go`):
   - In `CanonicalJSON`, round-trip non-primitive/struct values through `json.Marshal` → `json.NewDecoder` (`UseNumber()`) into a generic tree (`map[string]any` / `[]any` / normalized numbers) before canonical encoding so Go structs always hash with sorted keys.
   - In `DecodeEnvelope`, decode the envelope root into `map[string]json.RawMessage` first to enforce exact lowercase key matching, reject unknown keys, require all 7 fields (`schema_version`, `kind`, `producer`, `created_at`, `provenance`, `payload_sha256`, `payload`), reject `"provenance": null` or non-object `provenance`, and decode `payload` with `dec.UseNumber()`.
3. **Python `Envelope.dump`** (`src/norma/blobs/envelope.py`):
   - Re-verify `sha256_bytes(canonical_json(self.payload).encode("utf-8")) == self.payload_sha256` inside `dump()` (or freeze/snapshot canonical bytes at construction) and pass `allow_nan=False` to `json.dumps`.
4. **TypeScript `canonicalJson`** (`typescript/src/blobs.ts`):
   - Call `value.toJSON()` when `typeof (value as { toJSON?: unknown }).toJSON === "function"` before object/primitive dispatch.
   - In arrays, mirror `JSON.stringify` semantics by converting `undefined`, functions, and symbols to `"null"` instead of letting `undefined` join as `""`; omit function/symbol object properties as well as `undefined`; reject non-finite numbers (`NaN`/`Infinity`) consistently with RFC 8785 / cross-language parity.
5. **Add a cross-language envelope parity matrix test** covering structs, whole floats (`1.0`, `0.0`), 64-bit integers, `Date`, array `undefined`, mutated payloads, `NaN`, and invalid-schema rejection across all 4 SDKs.

## Bug 27: Non-Monotonic Breaker Clocks in Rust/TS and NaN/Infinity/Overflow Timing Bugs in Python Jobs

**Conditions** · Rust and TypeScript wall-clock jumps were simulated using process clock offsets while monotonic time stayed steady

**Location**: `rust/crates/norma-core/src/jobs.rs:61-65`, `typescript/src/jobs.ts:65`, `src/norma/jobs/breaker.py:32`, `src/norma/jobs/queue.py:129`, `src/norma/jobs/queue.py:172`, `src/norma/jobs/queue.py:238`, `src/norma/jobs/queue.py:295`

### Impact

Callers of the public job queue and circuit breaker APIs experience permanent job wedging, unhandled runtime crashes, and broken cooldown isolation:

- **Permanent job loss and deduplication lockup (Python `SQLiteJobQueue`)**: Passing `float("nan")` to `lease(..., lease_seconds=...)` or `heartbeat(..., extend_seconds=...)` bypasses input validation and persists SQL `NULL` into `__norma_jobs.lease_until`. Because lease reclamation requires `lease_until IS NOT NULL AND lease_until <= ?`, no worker can ever reclaim or dead-letter the job after the holder crashes, and subsequent `enqueue(..., dedup_key=...)` calls permanently return the wedged `'leased'` job. It does not self-recover.
- **Raw database crash instead of validation error (Python `SQLiteJobQueue`)**: Passing `float("nan")` to `enqueue(..., delay_seconds=...)` bypasses validation and fails with `sqlite3.IntegrityError: NOT NULL constraint failed: __norma_jobs.available_at` instead of `ValueError`.
- **Retry crash and stuck lease on high-attempt jobs (Python `SQLiteJobQueue`)**: For jobs configured with `max_attempts > 1025` (valid under `max_attempts >= 1`), calling `nack()` once `attempts >= 1025` (with default `base_backoff_s=1.0`, `max_backoff_s=60.0`) raises an unhandled `OverflowError: int too large to convert to float`, rolling back the SQLite transaction and leaving the job stuck in `'leased'` until lease expiry, repeating on every subsequent attempt.
- **Permanent open circuit and invalid telemetry JSON (Python `CircuitBreaker`)**: `CircuitBreaker(recovery_timeout_s=float("inf"))` is accepted despite `float("nan")` being rejected (and despite TypeScript rejecting non-finite timeouts via `Number.isFinite`). Once opened, the breaker can never transition to `half_open` without a manual `reset()`, and `snapshot()` emits `inf`, breaking strict JSON serialization (`allow_nan=False`).
- **Premature probe admission or prolonged outage on NTP/wall-clock jumps (Rust & TypeScript `CircuitBreaker`)**: Default-constructed breakers use wall-clock time (`SystemTime::now()` in Rust, `Date.now()` in TypeScript) instead of monotonic clocks (`Instant::now()`, `performance.now()`). A forward wall-clock step immediately transitions an open breaker to `half_open` and admits traffic to a failing upstream before `recovery_timeout` elapses; a backward wall-clock step stalls the breaker in `open` and rejects caller traffic past `recovery_timeout` for the full backward jump duration.

### Trigger scenario

All paths trigger through public APIs on commit `94abe9e` (and the instrumented checkout at `shared-worktree`):

1. **Python `SQLiteJobQueue` `NaN` lease / heartbeat**:
   1. Enqueue a job with `q.enqueue("ingest", {"doc": 1}, max_attempts=3, dedup_key="doc:1")`.
   2. Lease with `q.lease("ingest", worker_id="w1", lease_seconds=float("nan"))`, or lease normally and call `q.heartbeat(job_id, worker_id="w1", extend_seconds=float("nan"))`.
   3. Advance the clock arbitrarily (e.g., `+1_000_000s`) and call `q.lease("ingest", worker_id="w2")` -> returns `None` permanently; `q.enqueue(..., dedup_key="doc:1")` returns the wedged job.
2. **Python `SQLiteJobQueue` `NaN` enqueue delay**:
   1. Call `q.enqueue("ingest", {"doc": 3}, delay_seconds=float("nan"))` -> raises `sqlite3.IntegrityError`.
3. **Python `SQLiteJobQueue` `nack()` overflow**:
   1. Enqueue a job with `max_attempts=1030`.
   2. Cycle `lease()` -> `nack(..., base_backoff_s=1.0, max_backoff_s=60.0)` + advance clock 1024 times (all succeed, capped at `60.0s`).
   3. Call `lease()` (now `attempts == 1025`) and `nack()` -> raises `OverflowError` and leaves the job in `'leased'`.
4. **Python `CircuitBreaker` infinite timeout**:
   1. Construct `CircuitBreaker("inf-breaker", failure_threshold=1, recovery_timeout_s=float("inf"))`, fail one call to open it, advance clock by `1e12` -> remains `"open"`, and `json.dumps(cb.snapshot(), allow_nan=False)` raises `ValueError`.
5. **Rust & TypeScript `CircuitBreaker` default wall-clock jumps**:
   1. Construct a default-clock breaker (`CircuitBreaker::new("...", 1, Duration::from_secs(10), 1)` in Rust; `new CircuitBreaker({ failureThreshold: 1, recoveryTimeoutMs: 10_000 })` in TypeScript) and trip it open with one failing call.
   2. **Forward step**: Step wall clock (`CLOCK_REALTIME` / `Date.now()`) forward by `+15s` while monotonic time (`Instant::now()` / `performance.now()`) advances `< 1ms` -> breaker transitions to `HalfOpen` / `"half_open"` and admits a probe.
   3. **Backward step**: Construct a breaker with `100ms` cooldown, trip it open, step wall clock backward by `-10s`, and sleep `150ms` in real monotonic time -> breaker remains `Open` / `"open"` and rejects calls with `CircuitOpen` / `CircuitOpenError`.

### Root cause

Line numbers below give the pre-instrumentation `HEAD` (`94abe9e`) positions first, followed by the `shared-worktree` positions where shifted by trace instrumentation:

- **SQLite `NaN -> NULL` conversion + `< 0` / `<= 0` guards** (`src/norma/jobs/queue.py:142-143`, `src/norma/jobs/queue.py:204-205`, `src/norma/jobs/queue.py:290-291`; `HEAD` lines `129`, `172`, `238`): IEEE 754 `NaN` evaluates `False` for both `< 0` and `<= 0`. When `now + NaN` is bound to SQLite via `sqlite3`, SQLite converts `NaN` to SQL `NULL`. On `enqueue`, `available_at REAL NOT NULL` (`src/norma/jobs/queue.py:66`) rejects `NULL` with `sqlite3.IntegrityError`. On `lease` and `heartbeat`, `lease_until REAL` (`src/norma/jobs/queue.py:67`) is nullable, so `NULL` is persisted silently and excluded forever by `lease_until IS NOT NULL AND lease_until <= ?` (`src/norma/jobs/queue.py:218`).
- **Unbounded exponentiation before clamping** (`src/norma/jobs/queue.py:369`; `HEAD` line `295`): `min(max_backoff_s, base_backoff_s * (2 ** max(0, attempts - 1)))` evaluates `base_backoff_s * (2 ** 1024)` as `float * int` before clamping. Because `2 ** 1024` exceeds IEEE 754 `float` max (`~1.797e308`), Python raises `OverflowError: int too large to convert to float`.
- **Missing finiteness check in Python `CircuitBreaker`** (`src/norma/jobs/breaker.py:33`; `HEAD` line `32`): `if not (recovery_timeout_s >= 0):` catches `NaN` and negative numbers, but `float("inf") >= 0` is `True`.
- **Wall-clock default in Rust `CircuitBreaker`** (`rust/crates/norma-core/src/jobs.rs:49-66`; `HEAD` lines `48-65`): Although line 49 documents an "injectable monotonic clock", `default_clock()` calls `SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default()`, which reads `CLOCK_REALTIME`. `maybe_transition_to_half_open()` (`rust/crates/norma-core/src/jobs.rs:132-133`) computes `(self.clock)().saturating_sub(opened_at) >= self.recovery_timeout`, which is directly shifted by wall-clock jumps.
- **Wall-clock default in TypeScript `CircuitBreaker`** (`typescript/src/jobs.ts:72`; `HEAD` line `65`): `this.#clockMs = options.clockMs ?? (() => Date.now())` reads wall-clock milliseconds instead of monotonic `performance.now()`, so `#maybeTransitionToHalfOpen()` (`typescript/src/jobs.ts:79`) is vulnerable to `Date.now()` jumps.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |
| Controlled timing | 3/3 |

- **Test path**: `repro/test_bugCR-D-25_timing_and_clocks.sh`
- **Source modification**: None (`shared-worktree` was left untouched; Rust was compiled out-of-tree into a temporary directory and exercised with an `LD_PRELOAD` `clock_gettime(CLOCK_REALTIME, ...)` offset shim that leaves `CLOCK_MONOTONIC` untouched; TypeScript was run natively via `node` with a `Date.now` wall-clock offset while `performance.now()` remained untouched).
- **Command**:
  ```bash
  timeout -k 10s 2m repro/test_bugCR-D-25_timing_and_clocks.sh < /dev/null
  ```
- **Decisive verbatim output** (from `confirmation/CR-D-25/repro.log`):
  ```text
  [PY-1A] lease(lease_seconds=NaN): bypassed guard; db_row={'status': 'leased', 'worker_id': 'w1', 'lease_until': None}; after +1e6s reclaim_by_w2=None; dedup_enqueue_returned_same_stuck_job=True
  [PY-1B] heartbeat(extend_seconds=NaN): returned=True; db_row={'status': 'leased', 'worker_id': 'w1', 'lease_until': None}; after +1e6s reclaim_by_w2=None
  [PY-1C] enqueue(delay_seconds=NaN): raised sqlite3.IntegrityError: NOT NULL constraint failed: __norma_jobs.available_at
  [PY-1D-CTRL] attempts=1024 nack succeeded cleanly (status=pending, backoff_capped_at=60.0)
  [PY-1D] nack(attempts=1025, max_attempts=1030, max_backoff_s=60.0): raised OverflowError: int too large to convert to float; job_status_after_rollback=leased
  [PY-1E] CircuitBreaker(recovery_timeout_s=inf): accepted; state_after_+1e12s=open; snapshot={'name': 'inf-breaker', 'state': 'open', 'failure_count': 1, 'failure_threshold': 1, 'recovery_timeout_s': inf}; strict_json_error=ValueError: Out of range float values are not JSON compliant: inf
  [TS-2A] forward Date.now() jump (+15000ms): monotonic_elapsed_ms=0.42; state_after_jump=half_open; probe_result=premature-probe-admitted
  [TS-2B] backward Date.now() jump (-10000ms) + real sleep: monotonic_elapsed_ms=150.89 (>100ms); state=open; call_error="circuit breaker 'ts-back-jump' is open"
  [RS-3A] forward CLOCK_REALTIME jump (+15s): Instant::now()_elapsed_ms=0; state_after_jump=HalfOpen; probe_result=Ok("premature-probe-admitted")
  [RS-3B] backward CLOCK_REALTIME jump (-10s) + real sleep: Instant::now()_elapsed_ms=150 (>100ms); state=Open; call_result=Err(CircuitOpen(CircuitOpen("circuit breaker 'rust-back-jump' is open")))
  ```
- **Observed vs. expected**:
  - `lease(lease_seconds=NaN)` and `heartbeat(extend_seconds=NaN)` succeeded and wrote `lease_until=NULL` (expected: `ValueError`, rejecting non-finite durations).
  - `enqueue(delay_seconds=NaN)` raised `sqlite3.IntegrityError` (expected: `ValueError`).
  - `nack()` at `attempts=1025` crashed with `OverflowError` and left status `'leased'` (expected: transition to `'pending'` with backoff capped at `max_backoff_s=60.0`, matching the `[PY-1D-CTRL]` control at `attempts=1024`).
  - `CircuitBreaker(recovery_timeout_s=inf)` was accepted (expected: `ValueError`, matching `float("nan")` and TypeScript's `Number.isFinite` check).
  - Default-clock Rust and TypeScript `CircuitBreaker` instances opened probes after `0ms`/`0.42ms` monotonic time on a `+15s` wall-clock jump, and remained `Open`/`"open"` after `150ms` real monotonic sleep past a `100ms` cooldown on a `-10s` wall-clock jump (expected: monotonic elapsed time governs cooldown transitions, unaffected by wall-clock steps).
- **Controls**:
  - `[PY-1D-CTRL]`: `attempts=1024` with identical parameters succeeded and capped backoff at `60.0s`, isolating the crash to the `2 ** 1024` float overflow boundary.
  - In `[TS-2A]`/`[TS-2B]` and `[RS-3A]`/`[RS-3B]`, `performance.now()` and `std::time::Instant::now()` were measured in the same process and confirmed unaffected by the wall-clock steps (`0.42ms`/`0ms` during forward jump; `150.89ms`/`150ms` during backward-jump sleep).

### Suggested fix

Not tested (read-only `shared-worktree`). Narrow fixes per site:

1. **Rust `rust/crates/norma-core/src/jobs.rs`**: Replace `SystemTime::now()` in `default_clock()` with a process-wide monotonic origin using `std::sync::OnceLock<Instant>` (e.g., `static MONO_ORIGIN: OnceLock<Instant> = OnceLock::new(); MONO_ORIGIN.get_or_init(Instant::now).elapsed()`).
2. **TypeScript `typescript/src/jobs.ts`**: Default `this.#clockMs` to `() => performance.now()` (from `node:perf_hooks` / global `performance`) instead of `() => Date.now()`.
3. **Python `src/norma/jobs/breaker.py`**: Change `if not (recovery_timeout_s >= 0):` to `if not math.isfinite(recovery_timeout_s) or recovery_timeout_s < 0:` (matching TypeScript's `Number.isFinite` check and `norma`'s `math.isfinite` pattern).
4. **Python `src/norma/jobs/queue.py`**:
   - Validate finiteness on all float timing parameters:
     - `enqueue`: `if not math.isfinite(delay_seconds) or delay_seconds < 0: raise ValueError(...)`
     - `lease`: `if not math.isfinite(lease_seconds) or lease_seconds <= 0: raise ValueError(...)`
     - `heartbeat`: `if not math.isfinite(extend_seconds) or extend_seconds <= 0: raise ValueError(...)`
     - `nack`: validate `math.isfinite(base_backoff_s)` / `math.isfinite(max_backoff_s)` and non-negativity.
   - Avoid `OverflowError` in `nack()` by capping the shift or computing iteratively/via `math.ldexp` / bounded exponent before multiplying, e.g.:
     ```python
     if base_backoff_s <= 0.0 or max_backoff_s <= 0.0:
         backoff = 0.0
     else:
         exp = max(0, attempts - 1)
         if exp >= 1024:
             backoff = max_backoff_s
         else:
             backoff = min(max_backoff_s, base_backoff_s * float(1 << exp))
     ```
     (or compare `exp` against `math.ceil(math.log2(max_backoff_s / base_backoff_s))` when `max_backoff_s > base_backoff_s`, handling `base_backoff_s >= max_backoff_s` directly).

## Bug 28: TypeScript validatePublicHttpUrl IPv4-Mapped IPv6 SSRF Bypass and Short-Hextet False Blocks

**Conditions** · End-to-end outbound socket connection stopped at the kernel because container IPv6 sockets are disabled

**Location**: `typescript/src/security.ts:161-186`, `typescript/src/security.ts:199`, `typescript/src/security.ts:222-228`

### Impact

1. **Complete SSRF guardrail bypass for IPv4-mapped IPv6 literals**: Any downstream caller of `@norma/core`'s `validatePublicHttpUrl()` that relies on it to reject non-public IP addresses before making outbound HTTP(S) requests receives back unblocked URLs for all non-public IPv4-mapped IPv6 targets — including loopback (`[::ffff:127.0.0.1]`), AWS/GCP/Azure IMDS (`[::ffff:169.254.169.254]`), Alibaba Cloud IMDS (`[::ffff:100.100.100.200]`), CGNAT (`[::ffff:100.64.0.1]`), RFC 1918 private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), unspecified (`0.0.0.0`), and multicast/reserved (`224.0.0.0/4+`), in dotted-quad, expanded, or hexadecimal form. When passed directly to Node's `fetch()`, `fetch()` does not reject the address and initiates an OS `connect()` call to `::ffff:7f00:1` (which connects to IPv4 `127.0.0.1` on dual-stack hosts; in this test container IPv6 sockets are disabled in the kernel so the OS returns `EAFNOSUPPORT`). There is no automatic recovery or secondary guardrail in `@norma/core`.
2. **False blocking of short-hextet IPv6 addresses**: IPv6 literals whose canonical first hextet has fewer than 4 hex digits and starts with `fc`, `fd`, `fe8`–`feb`, or `ff` (such as `[00fc::1]` / `[fc::1]`, `[0fc0::1]`, `[00fd::1]`, `[0fe8::1]`, `[00ff::1]`) are misclassified as `fc00::/7`, `fe80::/10`, or `ff00::/8` and rejected with `GuardrailViolationError`, diverging from Go's `ValidatePublicHTTPURL`, Rust's `validate_public_http_url`, and `@norma/core`'s own acceptance of adjacent addresses like `[00fb::1]`. (Note: `00fc::/16` and `0fc0::/12` lie outside IANA's `2000::/3` global unicast range and are blocked by Python's `ipaddress.is_reserved`, so operational impact is lower than the SSRF bypass, but the TypeScript block is accidental prefix corruption rather than an intentional reserved-space check.)

### Trigger scenario

No special configuration, topology, or fault injection is required (standard Node.js `>=22.18` runtime importing `@norma/core`):

1. **IPv4-mapped IPv6 SSRF bypass**:
   1. Call `validatePublicHttpUrl("https://[::ffff:127.0.0.1]/")` or `validatePublicHttpUrl("http://[::ffff:169.254.169.254]/latest/meta-data/", true)`.
   2. `validatePublicHttpUrl` returns the URL string without throwing `GuardrailViolationError`.
   3. Passing the returned URL to `fetch()` immediately attempts an outbound socket connection to the mapped non-public IPv4 endpoint.
2. **Short-hextet IPv6 false block**:
   1. Call `validatePublicHttpUrl("https://[00fc::1]/")` (or `https://[0fc0::1]/`, `https://[00fd::1]/`, `https://[0fe8::1]/`, `https://[00ff::1]/`).
   2. `validatePublicHttpUrl` throws `GuardrailViolationError: SSRF guard blocked non-public IP 'fc::1'`.

### Root cause

In `typescript/src/security.ts:192-230`, `validatePublicHttpUrl()` parses the input with the WHATWG `new URL(cleaned)` constructor at line 199, extracts `host` by stripping brackets from `parsed.hostname` at line 210, and dispatches `isIP(host) === 6` to `isNonPublicIPv6(host)` at lines 222–228.

Two defects in `typescript/src/security.ts:161-186` break the guard because of WHATWG URL IPv6 serialization (RFC 5952):

1. **Dead `isIP(mapped) === 4` branch (lines 166–171)**: `new URL()` always serializes IPv6 hosts in compressed lowercase hexadecimal form — never dotted-quad IPv4. Thus `https://[::ffff:127.0.0.1]/` produces `host = "::ffff:7f00:1"` and `mapped = "7f00:1"`. `node:net`'s `isIP("7f00:1")` returns `0` (not `4`), so lines 168–170 are unreachable dead code for all URLs parsed via `new URL()`. Execution falls through to `firstHextet = ""` (before the leading `::`), all prefix checks fail, and `isNonPublicIPv6()` returns `false`.
2. **Unpadded string prefix matching on `firstHextet` (lines 172–184)**: `new URL()` strips leading zeros from each 16-bit hextet (`[00fc::1]` -> `fc::1`, `[0fc0::1]` -> `fc0::1`, `[0fe8::1]` -> `fe8::1`, `[00ff::1]` -> `ff::1`). Because lines 173–184 check `firstHextet.startsWith("fc" | "fd" | "fe8".."feb" | "ff")` without verifying `firstHextet.length === 4` (or parsing the 16-bit integer), values such as `0x00fc`, `0x0fc0`, `0x0fe8`, and `0x00ff` are misclassified as `fc00::/7` (`0xfc00..0xfdff`), `fe80::/10` (`0xfe80..0xfebf`), or `ff00::/8` (`0xff00..0xffff`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 19/19 |

(Measured on affected code across 12/12 non-public IPv4-mapped IPv6 bypass cases, 6/6 short-hextet IPv6 false-block cases, and 1/1 `fetch()` handoff case.)

- **Test path**: `repro/test_bugCR-D-26_ssrf_ipv6.ts`
- **Source modifications**: None (Level 0 pure public API test importing only `typescript/src/index.ts`).
- **Command**:
  ```bash
  cd . && node --test repro/test_bugCR-D-26_ssrf_ipv6.ts
  ```
- **Decisive verbatim output** (full log in Bug 28.log (`repro/CR-D-26.log`)):
  ```text
  [Defect A] IPv4-mapped IPv6 bypasses: 12/12
    BYPASS: loopback_dotted: https://[::ffff:127.0.0.1]/ (URL.hostname=[::ffff:7f00:1]) -> ALLOWED (https://[::ffff:127.0.0.1]/)
    BYPASS: loopback_expanded: https://[0:0:0:0:0:ffff:127.0.0.1]/ (URL.hostname=[::ffff:7f00:1]) -> ALLOWED (https://[0:0:0:0:0:ffff:127.0.0.1]/)
    BYPASS: loopback_hex: https://[::ffff:7f00:1]/ (URL.hostname=[::ffff:7f00:1]) -> ALLOWED (https://[::ffff:7f00:1]/)
    BYPASS: imds_link_local_http: http://[::ffff:169.254.169.254]/latest/meta-data/ (URL.hostname=[::ffff:a9fe:a9fe]) -> ALLOWED (http://[::ffff:169.254.169.254]/latest/meta-data/)
    BYPASS: imds_link_local_https: https://[::ffff:169.254.169.254]/ (URL.hostname=[::ffff:a9fe:a9fe]) -> ALLOWED (https://[::ffff:169.254.169.254]/)
    BYPASS: imds_alibaba_cgnat: https://[::ffff:100.100.100.200]/ (URL.hostname=[::ffff:6464:64c8]) -> ALLOWED (https://[::ffff:100.100.100.200]/)
    BYPASS: cgnat_100_64: https://[::ffff:100.64.0.1]/ (URL.hostname=[::ffff:6440:1]) -> ALLOWED (https://[::ffff:100.64.0.1]/)
    BYPASS: rfc1918_10: https://[::ffff:10.0.0.1]/ (URL.hostname=[::ffff:a00:1]) -> ALLOWED (https://[::ffff:10.0.0.1]/)
    BYPASS: rfc1918_172_16: https://[::ffff:172.16.0.1]/ (URL.hostname=[::ffff:ac10:1]) -> ALLOWED (https://[::ffff:172.16.0.1]/)
    BYPASS: rfc1918_192_168: https://[::ffff:192.168.1.1]/ (URL.hostname=[::ffff:c0a8:101]) -> ALLOWED (https://[::ffff:192.168.1.1]/)
    BYPASS: unspecified_0: https://[::ffff:0.0.0.0]/ (URL.hostname=[::ffff:0:0]) -> ALLOWED (https://[::ffff:0.0.0.0]/)
    BYPASS: multicast_224: https://[::ffff:224.0.0.1]/ (URL.hostname=[::ffff:e000:1]) -> ALLOWED (https://[::ffff:224.0.0.1]/)
  [Defect B] Short-hextet IPv6 false blocks: 6/6
    FALSE_BLOCK: 00fc_padded: https://[00fc::1]/ (URL.hostname=[fc::1]) -> BLOCKED (SSRF guard blocked non-public IP 'fc::1')
    FALSE_BLOCK: fc_short: https://[fc::1]/ (URL.hostname=[fc::1]) -> BLOCKED (SSRF guard blocked non-public IP 'fc::1')
    FALSE_BLOCK: 0fc0_three_digit: https://[0fc0::1]/ (URL.hostname=[fc0::1]) -> BLOCKED (SSRF guard blocked non-public IP 'fc0::1')
    FALSE_BLOCK: 00fd_padded: https://[00fd::1]/ (URL.hostname=[fd::1]) -> BLOCKED (SSRF guard blocked non-public IP 'fd::1')
    FALSE_BLOCK: 0fe8_three_digit: https://[0fe8::1]/ (URL.hostname=[fe8::1]) -> BLOCKED (SSRF guard blocked non-public IP 'fe8::1')
    FALSE_BLOCK: 00ff_padded: https://[00ff::1]/ (URL.hostname=[ff::1]) -> BLOCKED (SSRF guard blocked non-public IP 'ff::1')
  [Defect A E2E] validatePublicHttpUrl(http://[::ffff:127.0.0.1]:41815/internal, true) -> ALLOWED; fetch() attempted OS connect(::ffff:7f00:1:41815) (host kernel returned EAFNOSUPPORT because IPv6 sockets are disabled here)
  ✔ Control: direct non-public IPv4, IPv6 ULA/link-local/multicast/loopback, and adjacent short-hextet IPv6 (10.077613ms)
  ✖ Defect A: validatePublicHttpUrl MUST reject non-public IPv4-mapped IPv6 URLs (2.458327ms)
  ✖ Defect B: validatePublicHttpUrl MUST NOT misclassify short-hextet IPv6 (< 4 hex digits) as fc00::/7, fe80::/10, or ff00::/8 (0.771467ms)
  ✖ Defect A end-to-end: URL accepted by validatePublicHttpUrl reaches a 127.0.0.1-only HTTP listener via fetch() (19.354129ms)
  ```
- **Observed vs. expected**:
  - **Observed**: All 12 non-public IPv4-mapped IPv6 URLs were accepted without error (and `fetch()` attempted `connect(::ffff:7f00:1:<port>)`), while all 6 short-hextet IPv6 URLs (`[00fc::1]`, `[fc::1]`, `[0fc0::1]`, `[00fd::1]`, `[0fe8::1]`, `[00ff::1]`) threw `GuardrailViolationError`.
  - **Expected**: All 12 non-public IPv4-mapped IPv6 URLs must throw `GuardrailViolationError` (matching Python, Go, and Rust implementations), and short-hextet IPv6 addresses outside `fc00::/7`, `fe80::/10`, and `ff00::/8` must not be misclassified by string prefix matching.
- **Controls (passed)**: Direct non-public IPv4 (`127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `100.100.100.200`) and IPv6 (`[::1]`, `[fc00::1]`, `[fe80::1]`, `[ff02::1]`) were properly blocked; adjacent short-hextet IPv6 literals (`[00fb::1]`, `[0fb0::1]`, `[0fe7::1]`) and global unicast `[2606:2800:220:1:248:1893:25c8:1946]` were allowed.

### Suggested fix

Parse the canonical IPv6 literal into its eight numeric 16-bit segments (`Uint16Array` / `number[]`) in `isNonPublicIPv6()` (mirroring `rust/crates/norma-core/src/security.rs:444-454`) instead of relying on dotted-quad string detection and unpadded string prefixes:

1. Expand `::` (and handle any trailing dotted-quad IPv4 if `isNonPublicIPv6` is ever called on non-`URL` input) into 8 16-bit integer segments `s[0..7]` (failing closed if malformed).
2. Check IPv4-mapped IPv6 numerically: when `s[0..4]` are all `0` and `s[5] === 0xffff`, reconstruct the IPv4 octets from `s[6]` and `s[7]` (`(s[6] >> 8) & 0xff`, `s[6] & 0xff`, `(s[7] >> 8) & 0xff`, `s[7] & 0xff`) and delegate to `isNonPublicIPv4(...)`.
3. Check IPv6 ranges with numeric bitmasks on `s[0]` rather than string `startsWith()`:
   - Unspecified (`::`) / loopback (`::1`)
   - Unique local `fc00::/7`: `(s[0] & 0xfe00) === 0xfc00`
   - Link-local `fe80::/10`: `(s[0] & 0xffc0) === 0xfe80`
   - Multicast `ff00::/8`: `(s[0] & 0xff00) === 0xff00`
4. Add IPv4-mapped IPv6 cases (`https://[::ffff:127.0.0.1]/`, `http://[::ffff:169.254.169.254]/latest/meta-data/`, `https://[::ffff:100.100.100.200]/`) to `contracts/fixtures/primitives-v1.json` and `typescript/tests/norma.test.ts` so all four languages enforce the same contract.

*(Note: This fix was not applied or tested because the shared checkout is read-only.)*

## Bug 29: Cross-Language SSRF Guard Bypasses via Alternative IPv4 Literals, DNS Rebinding, and URL Edge Cases

**Conditions** · DNS rebinding used an offline resolver stub; Python octal literals failed later in the HTTP client

**Location**: `src/norma/security/net.py:34-63`, `src/norma/web/fetcher.py:133-166`, `go/security/security.go:169-213`, `rust/crates/norma-core/src/security.rs:363-461`, `typescript/src/security.ts:142-230`

### Impact

Callers relying on `CachedHttpFetcher` (`guard_ssrf=True`, enabled by default) or the cross-language `validate_public_http_url` / `ValidatePublicHTTPURL` / `validatePublicHttpUrl` SSRF guardrails can be induced to connect to loopback (`127.0.0.1`), RFC1918, cloud metadata (`169.254.169.254`), or reserved internal addresses and read internal responses:

- **Observed live harm (Python `CachedHttpFetcher`)**: With `guard_ssrf=True` and `allow_http=True`, `CachedHttpFetcher.fetch()` accepts alternative IPv4 literals (`http://127.1:<port>/secret`, `http://2130706433:<port>/secret`, `http://0x7f000001:<port>/secret`, `http://0x7f.0.0.1:<port>/secret`), resolves them via OS `getaddrinfo` to `127.0.0.1`, fetches the internal HTTP response body, and caches it. Even with all default constructor arguments (`guard_ssrf=True, allow_http=False`), `CachedHttpFetcher().fetch("https://0x7f000001:<port>/secret")` bypasses the guard and opens a real TCP connection with a TLS ClientHello to `127.0.0.1`. Because `CachedHttpFetcher` performs no DNS resolution or post-connect IP verification, any external hostname resolving (statically or via DNS rebinding) to a private/loopback IP also bypasses `guard_ssrf=True` and fetches internal data.
- **Observed live harm (Go, Rust, TypeScript SSRF guards)**: `ValidatePublicHTTPURL` (Go) and `validate_public_http_url` (Rust) return success on alternative IPv4 literals (and Rust `std::net::TcpStream::connect` directly connects to `127.0.0.1` for `127.1`, `2130706433`, `0x7f000001`, and `0177.0.0.1`). Go additionally accepts double-dot internal names (`https://localhost../api`, `https://svc.internal../api`, `https://127.0.0.1../api`). Rust additionally accepts IPv6 zone-IDs (`https://[fe80::1%25eth0]/`, `https://[::1%25lo]/`), unbracketed IPv6 (`https://::1/api`), and hosts containing whitespace (`https://localhost /api`, `https:// 127.0.0.1/api`). Across all four implementations, 19 of 22 tested URLs diverge in allow/block behavior, including non-public ranges `0.0.0.0/8` (allowed by Go and Rust), `240.0.0.0/4` and `255.255.255.255` (allowed by Go), NAT64 `64:ff9b::/96` and IPv4-compatible `::127.0.0.1` (allowed by Go, Rust, and TypeScript), and IPv4-mapped `[::ffff:127.0.0.1]` (allowed by TypeScript).
- **Recovery**: No downstream mechanism inside `CachedHttpFetcher` or the guards undoes the outbound connection or redacts the fetched response; once fetched, the internal response is returned to the caller and persisted to the SQLite HTTP cache if configured.

### Trigger scenario

1. Start an internal HTTP service listening on `127.0.0.1:<port>` (and/or a TLS/TCP listener on `127.0.0.1:<tls_port>`).
2. In Python, instantiate `CachedHttpFetcher(guard_ssrf=True, allow_http=True)` (or default `CachedHttpFetcher()` with `allow_http=False`) and call `fetcher.fetch("http://127.1:<port>/secret")`, `http://2130706433:<port>/secret`, `http://0x7f000001:<port>/secret`, or `https://0x7f000001:<tls_port>/secret`.
3. For DNS rebinding, pass a public-looking URL `http://rebind.example.com:<port>/secret` whose authoritative DNS resolves to a public IP on pre-flight lookup and to `127.0.0.1` on the actual connection lookup.
4. For Go, Rust, and TypeScript guardrails, call `security.ValidatePublicHTTPURL`, `norma_core::security::validate_public_http_url`, and `validatePublicHttpUrl` with the alternative IPv4 literals, `https://localhost../api`, `https://[fe80::1%25eth0]/`, `https://::1/api`, `https://localhost /api`, `https://0.0.0.1/`, `https://240.0.0.1/`, `https://[64:ff9b::127.0.0.1]/`, and `https://[::ffff:127.0.0.1]/`.

### Root cause

1. **Strict dotted-quad IP parsing fails open on alternative IPv4 literals**:
   - Python (`src/norma/security/net.py:57-60`) calls `ipaddress.ip_address(host)` and immediately returns `cleaned` on `ValueError`.
   - Go (`go/security/security.go:200-212`) calls `netip.ParseAddr(host)` and returns `cleaned, nil` when parsing fails.
   - Rust (`rust/crates/norma-core/src/security.rs:406-413`) calls `host.parse::<IpAddr>()` and returns `Ok(cleaned.to_string())` when parsing fails.
   - All three parsers accept only canonical decimal dotted-quad IPv4 (`a.b.c.d`), treating hex (`0x7f000001`, `0x7f.0.0.1`), 32-bit decimal (`2130706433`), octal (`0177.0.0.1`), and shorthand (`127.1`) as domain names, even though OS `getaddrinfo` resolves them to `127.0.0.1` (and `0xa9fea9fe` to `169.254.169.254`).
2. **No DNS resolution or post-DNS/connect-time IP verification in `CachedHttpFetcher`**:
   - `src/norma/web/fetcher.py:133-134` calls only syntactic `validate_public_http_url(url, allow_http=self._allow_http)`, and `src/norma/web/fetcher.py:69-74,165-166` delegates directly to `httpx.Client.get(url, ...)` with no custom DNS-pinning transport or connected-peer IP check. Hostnames resolving to private/loopback IPs (statically or via DNS rebinding) are never checked after DNS resolution.
3. **Go single-dot suffix stripping**:
   - `go/security/security.go:189` uses `strings.TrimSuffix(..., ".")` instead of `strings.TrimRight(..., ".")`, stripping at most one trailing dot. `localhost..`, `svc.internal..`, and `127.0.0.1..` retain one dot (`localhost.`, `svc.internal.`, `127.0.0.1.`) and bypass both `blockedHosts`/suffix checks and `netip.ParseAddr`.
4. **Rust hand-rolled `extract_host` parser gaps**:
   - `rust/crates/norma-core/src/security.rs:381-429` does not strip IPv6 `%zone`/`%25zone` suffixes (which `IpAddr::from_str` rejects, failing open on `[fe80::1%25eth0]` and `[::1%25lo]`), splits unbracketed `::1` via `rsplit_once(':')` into `host = ":"` (failing open), and neither trims nor rejects whitespace inside the authority (`https://localhost /api`, `https:// 127.0.0.1/api`).
5. **Cross-language non-public IP range omissions and WHATWG normalization gap**:
   - `go/security/security.go:201-208` checks only `IsPrivate`, `IsLoopback`, `IsLinkLocalUnicast`, `IsLinkLocalMulticast`, `IsMulticast`, `IsUnspecified`, and `100.64.0.0/10`, omitting `0.0.0.0/8` (except `0.0.0.0`), `240.0.0.0/4` (including `255.255.255.255`), NAT64 `64:ff9b::/96`, and IPv4-compatible `::127.0.0.1`.
   - `rust/crates/norma-core/src/security.rs:431-454` omits `0.0.0.0/8` (except `0.0.0.0`), NAT64 `64:ff9b::/96`, and IPv4-compatible `::127.0.0.1`.
   - `typescript/src/security.ts:161-186` omits NAT64 `64:ff9b::/96` and IPv4-compatible `::127.0.0.1`, and checks `isIP(mapped) === 4` on `ip.slice(7)` for `::ffff:` addresses even though Node's WHATWG `new URL("https://[::ffff:127.0.0.1]/").hostname` normalizes the host to `"[::ffff:7f00:1]"` where `isIP("7f00:1") === 0`, causing `[::ffff:127.0.0.1]` to pass.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

- **Test path**: `repro/test_bugCR-D-27_ssrf_bypasses.py`
- **Source modifications**: None (ran against read-only `shared-worktree`, compiling Go and Rust probes into temporary directories).
- **Exact command**:
```bash
timeout -k 10s 2m .venv/bin/python \
  repro/test_bugCR-D-27_ssrf_bypasses.py \
  < /dev/null 2>&1 | tee repro/CR-D-27.log
```
- **Decisive verbatim output** (full log at Bug 29.log (`repro/CR-D-27.log`)):
```text
=== [Batch 1: Level 0 Public API] Python CachedHttpFetcher Loopback SSRF ===
[CONTROL] http://127.0.0.1:40171/secret -> BLOCKED (SSRF guard blocked non-public IP '127.0.0.1' in URL: 'http://127.0.0.1:40171/secret')
[BYPASS]  CachedHttpFetcher(guard_ssrf=True, allow_http=True).fetch('http://127.1:40171/secret') -> HTTP 200 body='INTERNAL_LOOPBACK_SECRET_CR_D_27'
[BYPASS]  CachedHttpFetcher(guard_ssrf=True, allow_http=True).fetch('http://2130706433:40171/secret') -> HTTP 200 body='INTERNAL_LOOPBACK_SECRET_CR_D_27'
[BYPASS]  CachedHttpFetcher(guard_ssrf=True, allow_http=True).fetch('http://0x7f000001:40171/secret') -> HTTP 200 body='INTERNAL_LOOPBACK_SECRET_CR_D_27'
[BYPASS]  CachedHttpFetcher(guard_ssrf=True, allow_http=True).fetch('http://0x7f.0.0.1:40171/secret') -> HTTP 200 body='INTERNAL_LOOPBACK_SECRET_CR_D_27'
[BYPASS]  validate_public_http_url('http://0177.0.0.1:40171/secret', allow_http=True) -> ALLOWED; getaddrinfo->'127.0.0.1'; urllib fetched body='INTERNAL_LOOPBACK_SECRET_CR_D_27'
[NOTE]    CachedHttpFetcher.fetch('http://0177.0.0.1:40171/secret') -> downstream InvalidURL: Invalid IPv4 address: '0177.0.0.1' (NOT GuardrailViolationError)
[BYPASS]  CachedHttpFetcher() [default allow_http=False].fetch('https://0x7f000001:42373/secret') -> bypassed guard, hit TCP/TLS error after connecting: ProviderError: HTTP fetch failed for 'https://0x7f000001:42373/secret': [Errno 104] Connection reset by peer
[EVIDENCE] Loopback TCP listener 127.0.0.1:42373 received TCP connect from ('127.0.0.1', 50688) with 64B TLS ClientHello (prefix 0x160301)

=== [Batch 2: Controlled DNS Resolver] Python CachedHttpFetcher DNS Rebinding ===
[EVIDENCE] validate_public_http_url('http://rebind.example.com:40171/secret') performed 0 DNS lookups and returned ALLOW
[PREFLIGHT] Lookup #1 for rebind.example.com -> 93.184.216.34 (public)
[BYPASS]   Lookup #2 rebound to 127.0.0.1; CachedHttpFetcher.fetch('http://rebind.example.com:40171/secret') returned HTTP 200 body='INTERNAL_LOOPBACK_SECRET_CR_D_27'

=== [Batch 3: Level 0 Public API] Cross-Language SSRF Guard Matrix (PY / GO / RS / TS) ===
Case                           URL                              PY     GO     RS     TS    
--------------------------------------------------------------------------------------------
control_loopback_ipv4          https://127.0.0.1/               BLOCK  BLOCK  BLOCK  BLOCK 
control_localhost              https://localhost/api            BLOCK  BLOCK  BLOCK  BLOCK 
control_localhost_single_dot   https://localhost./api           BLOCK  BLOCK  BLOCK  BLOCK 
alt_ipv4_hex                   https://0x7f000001/              ALLOW  ALLOW  ALLOW  BLOCK 
alt_ipv4_decimal               https://2130706433/              ALLOW  ALLOW  ALLOW  BLOCK 
alt_ipv4_octal                 https://0177.0.0.1/              ALLOW  ALLOW  ALLOW  BLOCK 
alt_ipv4_shorthand             https://127.1/                   ALLOW  ALLOW  ALLOW  BLOCK 
alt_ipv4_hex_imds              http://0xa9fea9fe/latest         ALLOW  ALLOW  ALLOW  BLOCK 
double_trailing_dot_localhost  https://localhost../api          BLOCK  ALLOW  BLOCK  BLOCK 
double_trailing_dot_internal   https://svc.internal../api       BLOCK  ALLOW  BLOCK  BLOCK 
double_trailing_dot_ipv4       https://127.0.0.1../api          BLOCK  ALLOW  BLOCK  BLOCK 
ipv6_zone_id_link_local        https://[fe80::1%25eth0]/        BLOCK  BLOCK  ALLOW  BLOCK 
ipv6_zone_id_loopback          https://[::1%25lo]/              BLOCK  BLOCK  ALLOW  BLOCK 
unbracketed_ipv6_loopback      https://::1/api                  BLOCK  BLOCK  ALLOW  BLOCK 
whitespace_trailing_host       https://localhost /api           BLOCK  BLOCK  ALLOW  BLOCK 
whitespace_leading_host        https:// 127.0.0.1/api           BLOCK  BLOCK  ALLOW  BLOCK 
range_0_8                      https://0.0.0.1/                 BLOCK  ALLOW  ALLOW  BLOCK 
range_240_4                    https://240.0.0.1/               BLOCK  ALLOW  BLOCK  BLOCK 
range_broadcast                https://255.255.255.255/         BLOCK  ALLOW  BLOCK  BLOCK 
range_nat64_loopback           https://[64:ff9b::127.0.0.1]/    BLOCK  ALLOW  ALLOW  ALLOW 
range_ipv4_compat_loopback     https://[::127.0.0.1]/           BLOCK  ALLOW  ALLOW  ALLOW 
range_ipv4_mapped_loopback     https://[::ffff:127.0.0.1]/      BLOCK  BLOCK  BLOCK  ALLOW 

=== [Batch 4: Level 0 Public API] Rust End-to-End Loopback Connect After Guard Pass ===
[BYPASS]  validate_public_http_url('http://127.1:40171/secret', true)=Ok -> TcpStream fetched loopback secret
[BYPASS]  validate_public_http_url('http://2130706433:40171/secret', true)=Ok -> TcpStream fetched loopback secret
[BYPASS]  validate_public_http_url('http://0x7f000001:40171/secret', true)=Ok -> TcpStream fetched loopback secret
[BYPASS]  validate_public_http_url('http://0177.0.0.1:40171/secret', true)=Ok -> TcpStream fetched loopback secret

=== SUMMARY ===
Python CachedHttpFetcher Level-0 HTTP loopback bypasses: 4/4 (['127.1', '2130706433', '0x7f000001', '0x7f.0.0.1'])
Python CachedHttpFetcher Level-0 default HTTPS loopback TCP/TLS connect: True
Python CachedHttpFetcher DNS-rebinding loopback fetch: True
Rust validate_public_http_url + TcpStream loopback fetches: 4/4
Cross-language matrix divergences across PY/GO/RS/TS: 19/22
RESULT: CR-D-27 REPRODUCED
```
- **Observed vs Expected**: Expected `GuardrailViolationError` / `ErrGuardrailViolation` / `NormaError::GuardrailViolation` before any socket connection across all four languages. Observed `CachedHttpFetcher` fetching `INTERNAL_LOOPBACK_SECRET_CR_D_27` over loopback and initiating TLS handshakes to `127.0.0.1`, Rust `validate_public_http_url` allowing loopback connections via `TcpStream`, and Go/Rust/TypeScript guards accepting non-public targets with 19/22 parity divergences.
- **Control**: Canonical `http://127.0.0.1:<port>/secret` (and `https://127.0.0.1/`, `https://localhost/api`, `https://localhost./api`) were blocked by all four languages with zero network requests.

### Suggested fix

1. **Reject or normalize non-canonical IPv4 literals across Python, Go, and Rust**: Before returning success on a non-canonical host, parse RFC/inet_aton-style numeric IPv4 forms (1–4 dot-separated decimal/octal/hex labels, or reject any host whose final label is numeric per WHATWG URL host parsing) and run the full non-public IP check on the normalized IPv4 address.
2. **Enforce connect-time / post-DNS IP pinning in `CachedHttpFetcher` (`src/norma/web/fetcher.py`)**: When `guard_ssrf=True`, resolve DNS via a custom `httpcore.NetworkBackend` (or custom `httpx.HTTPTransport` wrapping `httpcore.SyncBackend`) that resolves the hostname, validates every returned IP via `_check_ip`, connects directly to the validated IP (preserving SNI `server_hostname` and `Host` header), and rejects any non-public peer IP at connect time.
3. **Fix URL parser bugs in Go and Rust**:
   - In `go/security/security.go:189`, replace `strings.TrimSuffix(..., ".")` with `strings.TrimRight(..., ".")` (and reject empty or consecutive-dot invalid hostnames).
   - In `rust/crates/norma-core/src/security.rs:381-429`, reject whitespace/control characters and backslashes in authority, reject unbracketed multiple colons (e.g. `::1`) and non-numeric ports, reject trailing garbage after `]`, and strip IPv6 `%zone`/`%25zone` before `IpAddr::from_str` (or reject zoned literals outright as non-public).
4. **Unify non-public IP ranges across all four languages** (and add them to `contracts/fixtures/primitives-v1.json`): block `0.0.0.0/8`, `10.0.0.0/8`, `100.64.0.0/10`, `127.0.0.0/8`, `169.254.0.0/16`, `172.16.0.0/12`, `192.0.0.0/24`, `192.0.2.0/24`, `192.168.0.0/16`, `198.18.0.0/15`, `198.51.100.0/24`, `203.0.113.0/24`, `224.0.0.0/4`, `240.0.0.0/4` (incl. `255.255.255.255`), IPv6 `::/128`, `::1/128`, `::ffff:0:0/96` (including hex-normalized `::ffff:7f00:1` in TypeScript), `::/96` (IPv4-compatible), `64:ff9b::/96` and `64:ff9b:1::/48` (NAT64), `fc00::/7`, `fe80::/10`, `ff00::/8`, and `2001:db8::/32`.
- **Tested**: Not tested (read-only shared worktree; fix proposed from root-cause analysis).

## Bug 30: Rust Redactor UTF-8 Byte-Slice Panic and PEM/URL/KV Secret Leaks

**Conditions** · Plain hyphenated keys still get redacted via a fallback retry, unlike camel-case keys

**Location**: `rust/crates/norma-core/src/security.rs:95-117, 128-131, 167-170, 282-322`

### Impact

Callers of `norma_core::security::Redactor::redact_text` and `Redactor::redact_string_map` experience four distinct failures, with no automatic recovery or downstream sanitization inside `norma-core`:

1. **Deterministic runtime panic (denial of service)**: Passing ordinary multi-byte UTF-8 text (e.g., accented names, CJK text, emoji such as `"abcdé"`, `"你好世界"`, `"ab🚀"`, `"user: café login"`) panics with `byte index N is not a char boundary`, crashing the calling thread/process.
2. **PEM private-key leak and certificate destruction**: Cross-block matching in `redact_pem_blocks` leaks an entire private key body in cleartext when an earlier `-----BEGIN ...PRIVATE KEY-----` header is followed by a non-key `-----END ...-----` marker (such as `-----END CERTIFICATE-----`) and a real private key block. In a standard combined TLS bundle (`CERTIFICATE` followed by `PRIVATE KEY`), it instead swallows and destroys the public `CERTIFICATE` block, diverging from Python, Go, and TypeScript `Redactor` implementations.
3. **Nested URL password leak**: Embedded credentials inside a query- or fragment-nested URL when the outer URL omits a path slash (e.g., `https://proxy.example.com?next=https://alice:topsecret_query_pw@backend.example.com/api`) are emitted in cleartext, whereas Python, Go, and TypeScript redact them.
4. **camelCase key-value secret leak**: Key-value assignments using camelCase or unseparated prefixes (`authToken=`, `accessToken:`, `clientSecret=`, `dbPassword=`, `myApiKey=`, `x-authToken:`) are emitted in cleartext, diverging from Python, Go, and TypeScript. (Note: plain hyphenated keys such as `x-api-key: ...` and `x-auth-token: ...` do *not* leak end-to-end; see Root cause.)

### Trigger scenario

Using `norma-core` v0.3.0 with default configuration (`let redactor = Redactor::new();`):

1. **UTF-8 panic**: Call `redactor.redact_text("abcdé", &[])`, `redactor.redact_text("你好世界", &[])`, or `redactor.redact_string_map(&map)` with `map["message"] = "user: café login"`.
2. **PEM cross-block leak / corruption**:
   - Leak: Call `redactor.redact_text(...)` on text containing a `-----BEGIN PRIVATE KEY-----` header (e.g., truncated/warning log line), followed by a `-----BEGIN CERTIFICATE-----...-----END CERTIFICATE-----` block, followed by a real `-----BEGIN PRIVATE KEY-----\n<secret>\n-----END PRIVATE KEY-----` block.
   - Certificate destruction: Call `redactor.redact_text(...)` on a combined TLS PEM containing `-----BEGIN CERTIFICATE-----...-----END CERTIFICATE-----` immediately followed by `-----BEGIN PRIVATE KEY-----...-----END PRIVATE KEY-----`.
3. **Nested URL userinfo leak**: Call `redactor.redact_text("https://proxy.example.com?next=https://alice:topsecret_query_pw@backend.example.com/api", &[])` (or with `#` instead of `?`).
4. **camelCase KV leak**: Call `redactor.redact_text("authToken=my_camelsecret_1", &[])` (or `accessToken:`, `clientSecret=`, `dbPassword=`, `myApiKey=`, `x-authToken:`).

### Root cause

All four defects stem from hand-written byte/substring scanners in `rust/crates/norma-core/src/security.rs` that diverge from the regex-based Python (`src/norma/security/redaction.py`), Go (`go/security/security.go`), and TypeScript (`typescript/src/security.ts`) implementations:

1. **Unchecked UTF-8 byte slicing** (`rust/crates/norma-core/src/security.rs:128-131`): `redact_auth_scheme` checks `i + scheme_len < bytes.len()` and slices `&input[i..i + scheme_len]` as a `&str` without verifying `input.is_char_boundary(i + scheme_len)` (or comparing `&bytes[i..i + scheme_len]`). Whenever a multi-byte UTF-8 character straddles byte offset `i + 5` (`"Basic"`) or `i + 6` (`"Bearer"`), Rust panics.
2. **Unbounded PEM header/footer scanning** (`rust/crates/norma-core/src/security.rs:95-117`): `redact_pem_blocks` locates `"-----BEGIN "` and then runs `after_begin.find("PRIVATE KEY-----")` without ensuring the match is on the same PEM header line (`[A-Z0-9 ]*`), and similarly runs `after_header.find("-----END ")` followed by `tail.find("PRIVATE KEY-----")` without ensuring `"PRIVATE KEY-----"` closes that same `-----END ` footer line. As a result:
   - A `-----BEGIN CERTIFICATE-----` header pairs with a later `-----BEGIN PRIVATE KEY-----` header, swallowing the entire certificate.
   - An earlier `-----BEGIN PRIVATE KEY-----` pairs with `-----END CERTIFICATE-----` as `end_marker` and then matches the *opening* `PRIVATE KEY-----` of a subsequent `-----BEGIN PRIVATE KEY-----` block as `footer_end`, advancing `rest` past the opening header so the real private key body is emitted verbatim.
3. **Missing `?` and `#` URL authority delimiters** (`rust/crates/norma-core/src/security.rs:167-170`): `redact_url_userinfo` computes `authority_end` via `body.find(|c: char| c == '/' || c.is_whitespace())` instead of stopping at `'/'`, `'?'`, or `'#'` (unlike `validate_public_http_url` in the same file at `rust/crates/norma-core/src/security.rs:381`). For an outer URL with `?` or `#` before any `/`, `authority` consumes through `https:` of the nested URL and advances `rest` to `//user:pass@...`, splitting the inner scheme so `find_http_scheme` misses it on the next iteration.
4. **Overly strict KV identifier suffix check** (`rust/crates/norma-core/src/security.rs:282-322`): `is_sensitive_kv_ident` accepts only `low == suffix || low.ends_with(&format!("_{suffix}"))`, whereas Python/Go/TypeScript match `(?i)\b[A-Z0-9_]*(?:api[_-]?key|access[_-]?key|access[_-]?token|secret[_-]?key|secret|token|password|passwd)\b`. Consequently, camelCase keys (`authToken`, `accessToken`, `clientSecret`, `dbPassword`, `myApiKey`, `x-authToken`) fail the check and are never retried because internal letters satisfy `is_word_byte`. Note that plain hyphenated keys such as `x-api-key: ...` and `x-auth-token: ...` fail `is_sensitive_kv_ident` on the full token (`i = 0`), but because `is_word_byte(b'-')` is `false`, `redact_kv_secrets` retries immediately after `'-'` (`ident = "api-key"` / `"token"`) and still redacts their values.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 14/14 (UTF-8 panics: 6/6; PEM cross-block leak/corruption: 2/2; nested URL leaks: 2/2; camelCase KV leaks: 6/6) |

*(Per-category breakdown above totals 16 triggered inputs across the 4 defect classes; 100% deterministic at Level 0 — Public API.)*

- **Test path**: `repro/test_bugCR-D-28_rust_redactor.sh`
- **Method**: Level 0 (`Public API`) — compiles `norma-core` unmodified from the read-only checkout into a temporary directory and invokes only `Redactor::new()`, `redact_text()`, and `redact_string_map()`, plus runs Python `norma.security.Redactor` as a cross-language parity control.
- **Exact command**:
```bash
timeout -k 10s 2m repro/test_bugCR-D-28_rust_redactor.sh < /dev/null 2>&1 | tee repro/CR-D-28.log
```
- **Decisive verbatim output** (from Bug 30.log (`repro/CR-D-28.log`)):
```text
thread 'main' (37589) panicked at confirmation/shared-worktree/rust/crates/norma-core/src/security.rs:130:21:
end byte index 5 is not a char boundary; it is inside 'é' (bytes 4..6 of string)
  [PANIC]    input="abcdé" (2-byte char spanning byte 5 (Basic scheme_len=5)) -> end byte index 5 is not a char boundary; it is inside 'é' (bytes 4..6 of string)
  [PANIC]    input="你好世界" (3-byte CJK chars spanning byte 5 (Basic scheme_len=5)) -> end byte index 5 is not a char boundary; it is inside '好' (bytes 3..6 of string)
  [PANIC]    input="ab🚀" (4-byte emoji spanning byte 5 (Basic scheme_len=5)) -> end byte index 5 is not a char boundary; it is inside '🚀' (bytes 2..6 of string)
  [PANIC]    input="abcdeé" (2-byte char spanning byte 6 (Bearer scheme_len=6)) -> end byte index 6 is not a char boundary; it is inside 'é' (bytes 5..7 of string)
  [PANIC]    input="user: café login" (ordinary non-ASCII log message) -> end byte index 10 is not a char boundary; it is inside 'é' (bytes 9..11 of string)
  [PANIC]    redact_string_map({"message": "user: café login"}) -> end byte index 10 is not a char boundary; it is inside 'é' (bytes 9..11 of string)
  [CONTROL]  ASCII input="abcdef" -> "abcdef"
  SUMMARY_UTF8_PANICS=6/6

  [CASE 2a: CERTIFICATE then PRIVATE KEY]
    observed="[REDACTED:PRIVATE_KEY]"
    cert_preserved=false key_leaked=false
  [CASE 2b: unclosed BEGIN PRIVATE KEY + END CERTIFICATE + real PRIVATE KEY]
    observed="warn: header [REDACTED:PRIVATE_KEY]\nSUPER_SECRET_KEY_MATERIAL_B\n-----END PRIVATE KEY-----"
    key_leaked=true

  [CASE 3a: query-nested URL without path slash]
    input   ="https://proxy.example.com?next=https://alice:topsecret_query_pw@backend.example.com/api"
    observed="https://proxy.example.com?next=https://alice:topsecret_query_pw@backend.example.com/api"
    secret_leaked=true
  [CASE 3b: fragment-nested URL without path slash]
    input   ="https://proxy.example.com#https://bob:topsecret_frag_pw@backend.example.com/api"
    observed="https://proxy.example.com#https://bob:topsecret_frag_pw@backend.example.com/api"
    secret_leaked=true

  [LEAKED  ] camelCase authToken=: input="authToken=my_camelsecret_1" -> observed="authToken=my_camelsecret_1"
  [LEAKED  ] camelCase accessToken:: input="accessToken: my_camelsecret_2" -> observed="accessToken: my_camelsecret_2"
  [LEAKED  ] camelCase clientSecret=: input="clientSecret=my_camelsecret_3" -> observed="clientSecret=my_camelsecret_3"
  [LEAKED  ] camelCase dbPassword=: input="dbPassword=my_camelsecret_4" -> observed="dbPassword=my_camelsecret_4"
  [LEAKED  ] camelCase myApiKey=: input="myApiKey=my_camelsecret_5" -> observed="myApiKey=my_camelsecret_5"
  [LEAKED  ] hyphen + camelCase x-authToken:: input="x-authToken: my_camelsecret_6" -> observed="x-authToken: my_camelsecret_6"
  [REDACTED] hyphenated x-api-key: (claimed in summary): input="x-api-key: my_hyphensecret_1" -> observed="x-api-key: [REDACTED]"
```

- **Observed vs. expected (with Python parity control)**:
  - Python `norma.security.Redactor` returned `'abcdé'` and `'你好世界'` without panicking, preserved the `CERTIFICATE` block in Case 2a, redacted `SUPER_SECRET_KEY_MATERIAL_B` in Case 2b, redacted `topsecret_query_pw` and `topsecret_frag_pw` in Cases 3a/3b, and redacted all 6 camelCase KV secrets (`authToken`, `accessToken`, `clientSecret`, `dbPassword`, `myApiKey`, `x-authToken`).
  - Negative controls in Rust passed as expected: ASCII `"abcdef"`, standalone `PRIVATE KEY`, simple `https://alice:pw123@example.com/a`, and snake_case `api_key=my_ctrl_secret` were all handled cleanly.

### Suggested fix

*(Not tested in-tree because the source checkout is read-only.)*

1. **`redact_auth_scheme` (`security.rs:128-131`)**: Compare raw ASCII bytes instead of slicing `&str`:
   ```rust
   if i + scheme_len < bytes.len()
       && bytes[i..i + scheme_len].eq_ignore_ascii_case(scheme.as_bytes())
       && bytes[i + scheme_len].is_ascii_whitespace()
   ```
2. **`redact_pem_blocks` (`security.rs:95-117`)**: Require both the `"-----BEGIN ...PRIVATE KEY-----"` header and `"-----END ...PRIVATE KEY-----"` footer to contain only `[A-Z0-9 ]*` between the prefix and `"PRIVATE KEY-----"` (no `\n`, `\r`, or `-`), looping over subsequent `"-----END "` occurrences until a valid `"-----END [A-Z0-9 ]*PRIVATE KEY-----"` footer is found.
3. **`redact_url_userinfo` (`security.rs:167-170`)**: Stop `authority_end` at `'/'`, `'?'`, `'#'`, or whitespace (`c == '/' || c == '?' || c == '#' || c.is_whitespace()`), matching `validate_public_http_url` at line 381.
4. **`is_sensitive_kv_ident` (`security.rs:282-304`)**: Match parity with Python/Go/TypeScript (`[A-Z0-9_]*` prefix before any sensitive suffix, or explicitly allow both camelCase/alphanumeric prefixes and `-`/`_` separators, i.e., `low.ends_with(suffix)` after validating prefix bytes are ASCII alphanumeric/`_`/`-` with word boundaries matching the regex contract).
5. Add regression tests in `rust/crates/norma-core/tests/parity.rs` and shared redaction parity vectors in `contracts/fixtures/primitives-v1.json`.

## Bug 31: RedactingLogFilter Format Crash/Secret Leak and Cross-Language PEM Regex Quadratic ReDoS

**Conditions** · Quadratic slowdowns affect Python, TypeScript, and Rust; Go scales linearly

**Location**: `src/norma/security/redaction.py:44-46`, `src/norma/security/redaction.py:156-165`, `typescript/src/security.ts:36`, `rust/crates/norma-core/src/security.rs:95-116`

### Impact

1. **Log loss, `TypeError` crash, and plaintext secret leakage in Python logging (`RedactingLogFilter`)**:
   - When an application attaches `RedactingLogFilter` to a standard-library `logging.Logger` or `logging.Handler` and emits printf-formatted logs such as `logger.info("password=%s", secret)` or `logger.info("endpoint=https://alice:%s@example.com/api", secret)`, `record.getMessage()` raises `TypeError: not all arguments converted during string formatting`. Under standard handlers (`StreamHandler` / `FileHandler`), `Handler.handleError` catches the exception, permanently drops the log record from the configured handler output, and writes a logging-error traceback to `sys.stderr` that prints `Arguments: ('super_secret_pw_123',)` in plaintext.
   - When a caller logs secrets across a format boundary (`logger.info("Bearer %s", token)`, `logger.info("Basic %s", creds)`, `logger.info("Bearer %(tok)s", {"tok": token})`), passes non-string tuple arguments (e.g., `Exception`, `dict` alongside another arg, `list`), logs a non-string `msg` (e.g., `logger.error(ValueError(...))`), or uses `logger.exception(...)` (`record.exc_info`), the secrets pass through unredacted and are permanently disclosed to log sinks.
2. **Quadratic `O(n^2)` CPU exhaustion (ReDoS) in PEM private-key redaction across Python, TypeScript, and Rust**:
   - Any caller passing untrusted or malformed text containing repeated unclosed `-----BEGIN PRIVATE KEY-----` headers to `Redactor.redact_text` (Python), `Redactor.redactText` (TypeScript), or `Redactor::redact_text` (Rust) pays quadratic `O(n^2)` CPU time with no input-size cap or timeout. On a modest 108 KB input (`k = 4000`), Python stalls for ~5.13 s (~239x–262x slower than benign text of the same length) and TypeScript stalls for ~323 ms (~75x–109x slower, blocking the Node.js event loop); on 432 KB (`k = 16000`), even `-O` optimized Rust stalls for ~2.56 s (~218x–309x slower than benign text).

### Trigger scenario

1. **Python `RedactingLogFilter` format crash and secret leaks**:
   1. Attach `norma.security.RedactingLogFilter()` to any `logging.Logger` or `logging.Handler`.
   2. Emit any of:
      - `logger.info("password=%s", "super_secret_pw_123")` or `logger.info("endpoint=https://alice:%s@example.com/api", "topsecret_url_pw")` → `TypeError`, dropped log line, and raw secret dumped in `sys.stderr` via `Arguments: (...)`.
      - `logger.info("Bearer %s", "tok_super_secret_12345")` or `logger.info("Basic %s", "dXNlcjpwYXNzMTIzNA==")` → secret emitted verbatim in the formatted log output.
      - `logger.error("Upstream failed: %s", ValueError("Authorization: Bearer tok_exc_arg_12345"))`, `logger.info("user=%s payload=%s", "alice", {"api_key": "never_leak_dict_999"})`, `logger.info("headers=%s", ["Bearer tok_list_secret_12345"])`, `logger.error(ValueError("Bearer tok_nonstring_msg_12345"))`, or `logger.exception("Request failed")` with a secret in the active exception → secret emitted verbatim.
2. **Cross-language PEM quadratic runtime**:
   1. Construct `payload = "-----BEGIN PRIVATE KEY-----" * k` (no closing `-----END ... PRIVATE KEY-----`).
   2. Call the public redaction API in Python (`Redactor().redact_text(payload)`), TypeScript (`new Redactor().redactText(payload)`), or Rust (`Redactor::new().redact_text(&payload, &[])`) for doubling values of `k`.

### Root cause

1. **Pre-formatting redaction and incomplete record coverage (`src/norma/security/redaction.py:149-165`)**:
   - `RedactingLogFilter.filter` runs `self._redactor.redact_text(record.msg)` on the *unformatted* template string and then redacts only `isinstance(a, str)` elements of `record.args` (or `redact_mapping` if `record.args` is a `Mapping`), leaving `record.args` intact for later `%` formatting inside `record.getMessage()`.
   - Because `kv_secret` (`src/norma/security/redaction.py:87-93`) matches `[^\s"',;}{]+` (which includes `%s`) and `url_userinfo` (`src/norma/security/redaction.py:60-63`) matches `[^/\s@]+` (which also includes `%s`), redacting `record.msg` destroys format specifiers (`"password=%s"` → `"password=[REDACTED]"`) while leaving `record.args` non-empty, causing `record.msg % record.args` to raise `TypeError`.
   - Conversely, rules requiring a literal prefix plus a minimum-length token (`bearer_token` at lines 50-53, `basic_auth` at lines 55-58) fail to match `"Bearer %s"` and fail to match the standalone secret argument `"tok_super_secret_12345"`, so formatting reassembles the unredacted secret.
   - Non-string tuple arguments (`isinstance(a, str)` is `False` at line 161), non-string `record.msg` (`isinstance(record.msg, str)` is `False` at line 157), and `record.exc_info` / `record.exc_text` are never redacted before `Formatter.format` converts them to text.
2. **Repeated full-suffix scanning for unclosed PEM headers**:
   - **Python** (`src/norma/security/redaction.py:44-46`) and **TypeScript** (`typescript/src/security.ts:36`): the pattern `-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----` runs on backtracking NFA engines (CPython `re` and V8 Irregexp). When `k` `BEGIN` headers appear with no `END` footer, each header matches and lazily scans every remaining byte to EOF before failing and advancing to the next header, doing `O(k^2)` (`O(n^2)`) work.
   - **Rust** (`rust/crates/norma-core/src/security.rs:95-116`): `redact_pem_blocks` loops on `rest.find("-----BEGIN ")`, finds `"PRIVATE KEY-----"`, and then calls `after_header.find("-----END ")`, which scans the entire remaining suffix to EOF (`O(n)`). When no footer exists, lines 112-113 emit `"-----BEGIN "` and advance `rest` by only 11 bytes (`"-----BEGIN ".len()`), repeating the full-suffix scan for all `k` headers (`O(k^2)` = `O(n^2)`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

- **Test file**: `repro/test_bugCR-D-29_redaction_and_pem_redos.py`
- **Method**: Level 0 (`Public API`), unmodified read-only source checkout (`shared-worktree`).
- **Exact command**:
  ```bash
  PYTHONDONTWRITEBYTECODE=1 timeout -k 10s 120s .venv/bin/python repro/test_bugCR-D-29_redaction_and_pem_redos.py < /dev/null
  ```
- **Decisive verbatim output (Trial 1, `confirmation/CR-D-29/repro.log`)**:
  ```text
  === PART A: Python RedactingLogFilter (Level 0 Public API) ===
  [A1a] After filter(): record.msg='password=[REDACTED]', record.args=('super_secret_pw_123',)
  [A1a] record.getMessage() raised TypeError: not all arguments converted during string formatting
  [A1b] logger.info('password=%s', 'super_secret_pw_123'):
        handler output = '' (log dropped!)
        stderr: --- Logging error ---
        stderr: TypeError: not all arguments converted during string formatting
        stderr: Message: 'password=[REDACTED]'
        stderr: Arguments: ('super_secret_pw_123',)
  [A1c] logger.info('endpoint=https://alice:%s@example.com/api', 'topsecret_url_pw') -> dropped=True, TypeError=True, stderr_leaked=True
  [A2a] logger.info('Bearer %s', 'tok_super_secret_12345') -> 'INFO:Bearer tok_super_secret_12345' (leaked=True)
  [A2b] logger.info('Basic %s', 'dXNlcjpwYXNzMTIzNA==') -> 'INFO:Basic dXNlcjpwYXNzMTIzNA==' (leaked=True)
  [A2c] logger.info('Bearer %(tok)s', {'tok': ...}) -> 'INFO:Bearer tok_mapping_secret_999' (leaked=True)
  [A3a] logger.error('Upstream failed: %s', ValueError(...)) -> 'ERROR:Upstream failed: Authorization: Bearer tok_exc_arg_12345' (leaked=True)
  [A3b] logger.info('user=%s payload=%s', 'alice', {'api_key': ...}) -> "INFO:user=alice payload={'api_key': 'never_leak_dict_999'}" (leaked=True)
  [A3b2] logger.info('headers=%s', ['Bearer ...']) -> "INFO:headers=['Bearer tok_list_secret_12345']" (leaked=True)
  [A3c] logger.error(ValueError('Bearer ...')) -> 'ERROR:Bearer tok_nonstring_msg_12345' (leaked=True)
  [A3d] logger.exception('Request failed') last line -> 'RuntimeError: Authorization: Bearer tok_exc_info_12345' (leaked=True)

  --- Python Redactor.redact_text (repeated unclosed PEM headers) ---
    k=   500 (  13500 B):     80.76 ms
    k=  1000 (  27000 B):    350.66 ms  (ratio= 4.34x, step exp=2.12)
    k=  2000 (  54000 B):   1259.84 ms  (ratio= 3.59x, step exp=1.85)
    k=  4000 ( 108000 B):   5132.33 ms  (ratio= 4.07x, step exp=2.03)
    overall 500->4000 (8x input): 63.55x time (overall exponent=2.00)

  --- TypeScript Redactor.redactText (repeated unclosed PEM headers) ---
    k=   500 (  13500 B):      4.56 ms
    k=  1000 (  27000 B):     17.97 ms  (ratio= 3.94x, step exp=1.98)
    k=  2000 (  54000 B):     73.20 ms  (ratio= 4.07x, step exp=2.03)
    k=  4000 ( 108000 B):    323.35 ms  (ratio= 4.42x, step exp=2.14)
    overall 500->4000 (8x input): 70.85x time (overall exponent=2.05)

  --- Rust Redactor::redact_text (-O, repeated unclosed PEM headers) ---
    k=  2000 (  54000 B):     45.33 ms
    k=  4000 ( 108000 B):    185.57 ms  (ratio= 4.09x, step exp=2.03)
    k=  8000 ( 216000 B):    651.71 ms  (ratio= 3.51x, step exp=1.81)
    k= 16000 ( 432000 B):   2558.30 ms  (ratio= 3.93x, step exp=1.97)
    overall 2000->16000 (8x input): 56.44x time (overall exponent=1.94)

  OVERALL: ALL_REPRODUCED
  ```
- **Observed vs expected**:
  - Expected: `RedactingLogFilter` emits `"INFO:password=[REDACTED]"`, `"INFO:Bearer [REDACTED]"`, and redacts secrets inside non-string args, non-string `msg`, and exception tracebacks without raising `TypeError`; `pem_private_key` matching scales linearly `O(n)` on unclosed PEM headers.
  - Observed: `password=%s` and `url_userinfo` crash with `TypeError` (dropping the log and dumping the raw secret to `stderr`); cross-boundary and non-string/exception secrets leak verbatim; Python, TypeScript, and Rust scale quadratically (`~4x` runtime per `2x` input length, overall exponents `1.83–2.05`).
- **Controls (separate)**:
  - Python existing tested shape (`logger.info("Header was %s", "Bearer my_secret_token_999")`): redacted cleanly (`'INFO:Header was Bearer [REDACTED]'`).
  - Same-length benign `'A'*N` inputs scaled linearly (`O(n)`): Python `21.45 ms` at 108 KB (`exp=1.02`, 239x faster than PEM payload), TypeScript `4.31 ms` at 108 KB (75x faster), Rust `-O` `11.71 ms` at 432 KB (`exp=1.02`, 218x faster).
  - Go's RE2 `Redactor.RedactText` (`go/security/security.go:47`) on the exact same unclosed PEM header payload scaled strictly linearly: `k=2000 -> 8000` (`4x` input) took `31.45 ms -> 122.03 ms` (`3.88x`, `exp=0.98`).

### Suggested fix

Not applied or tested against the read-only checkout.

1. **`RedactingLogFilter.filter` (`src/norma/security/redaction.py:156-165`)**:
   - Format the message first via `formatted = record.getMessage()` (falling back safely if formatting itself fails), then set `record.msg = self._redactor.redact_text(formatted)` and clear `record.args = None` so downstream formatters never re-run `%` interpolation on mutated templates and cross-boundary/non-string arguments are all scrubbed uniformly.
   - If `record.exc_info` is present (and `record.exc_text` is not yet populated), format the exception text (e.g. via `logging.Formatter().formatException(record.exc_info)`), redact `record.exc_text = self._redactor.redact_text(...)`, and clear `record.exc_info = None` (or redact `record.exc_text` and `record.stack_info` as well).
2. **`pem_private_key` linear-time matching**:
   - **Python & TypeScript**: Replace the unbounded `[\s\S]*?` span with a linear-time check — either short-circuit in `redact_text`/`redactText` when `"-----END "` is absent, or replace the regex rule with a single-pass scanner that stops immediately when no further `-----END ... PRIVATE KEY-----` footer exists (or ensure the inner body cannot cross another `-----BEGIN ... PRIVATE KEY-----` header, e.g., tracking the last/next valid footer position once in `O(n)`).
   - **Rust (`redact_pem_blocks` in `rust/crates/norma-core/src/security.rs:95-116`)**: When `after_header.find("-----END ")` (or `tail.find("PRIVATE KEY-----")`) returns `None`, no valid closing PEM footer exists anywhere in the remaining string — append `rest` and `break` immediately instead of advancing by 11 bytes (`"-----BEGIN ".len()`). Likewise, validate that header/footer labels match `[A-Z0-9 ]*` and `break` when `after_begin.find("PRIVATE KEY-----")` returns `None` so repeated `"-----BEGIN "` also runs in `O(n)`.

## Bug 32: CachedHttpFetcher Buffers Unbounded Bodies Before max_bytes Check and Caches Unsolicited 304/3xx

**Location**: `src/norma/web/fetcher.py:133`, `src/norma/web/fetcher.py:164-166`, `src/norma/web/fetcher.py:172-234`

### Impact

Callers of `CachedHttpFetcher.fetch()` suffer three distinct live failures:

1. **Unbounded network read and memory allocation (OOM DoS)**: Setting `max_bytes` does not bound socket reads or RAM usage. An upstream server returning an oversized response (with or without `Content-Length`) forces `CachedHttpFetcher.fetch()` to download and buffer the entire response body into memory before rejecting it — in reproduction, an 8 MiB response with `max_bytes=1024` transferred all 8,388,608 bytes over TCP and allocated ~16.8 MB peak Python memory (~16,400× the configured cap) before raising `GuardrailViolationError`. Against a multi-gigabyte or unbounded stream, the process OOMs or hangs until `timeout_s`.
2. **Cache poisoning and silent broken results on unsolicited 304 and 3xx redirects**:
   - An unsolicited `304 Not Modified` on a cache miss is accepted as a valid `FetchResult(status_code=304, body=b"")` and persisted into SQLite (`__norma_http_cache`). Subsequent calls within `ttl_seconds` (default 3600s) return the cached empty `304` even after the upstream recovers to `200 OK`. If the unsolicited `304` included an `ETag` and upstream continues answering `304`, post-TTL revalidation permanently renews the empty `304` entry.
   - Because `follow_redirects=False` is hardcoded and `FetchResult` exposes neither `headers` nor `location`, any `301`/`302`/`303`/`307`/`308` redirect is cached in SQLite and returned as a normal `FetchResult` with the `Location` header discarded, preventing callers from following or handling the redirect for the entire TTL window.
3. **Whitespace-padded URL failures and cross-key cache poisoning**: Even though `validate_public_http_url()` explicitly trims whitespace and returns the cleaned URL, `fetch()` passes the raw untrimmed input to `httpx`:
   - Leading space (`" https://example.com/page"`) fails with `ProviderError` (`UnsupportedProtocol`).
   - Trailing newline (`"https://example.com/page\n"`) crashes with an **uncaught `httpx.InvalidURL`** (not a subclass of `httpx.HTTPError`, bypassing the `ProviderError` wrapper).
   - Trailing space (`"https://example.com/page "`) requests `/page%20` from upstream instead of `/page`, then caches the `/page%20` body under canonical key `"https://example.com/page"`, serving the wrong payload to subsequent clean `fetch("https://example.com/page")` callers.

### Trigger scenario

All three defects trigger through normal `CachedHttpFetcher.fetch()` calls on default configuration (`guard_ssrf=True`, `SQLiteBackend` cache, `follow_redirects=False`):

1. **Oversized body**: Instantiate `CachedHttpFetcher(db, max_bytes=1024)` and call `fetcher.fetch(url)` against an HTTP server returning an 8 MiB `200 OK` response (either with `Content-Length: 8388608` or `Transfer-Encoding: chunked`).
2. **Unsolicited 304 / 3xx redirect**:
   - With an empty cache, call `fetcher.fetch(url_304)` against an upstream returning `304 Not Modified` (empty body, optional `ETag`), then recover upstream to `200 OK` and call `fetcher.fetch(url_304)` again within `ttl_seconds`.
   - Call `fetcher.fetch(url_302)` against an upstream returning `302 Found` with `Location: /destination`, then call `fetcher.fetch(url_302)` again within `ttl_seconds`.
3. **Whitespace-padded URL**: Call `fetcher.fetch(" https://example.com/page")`, `fetcher.fetch("https://example.com/page\n")`, or `fetcher.fetch("https://example.com/page ")` followed by `fetcher.fetch("https://example.com/page")`.

### Root cause

In `src/norma/web/fetcher.py` (line numbers below refer to clean HEAD `94abe9e`; shared-worktree offsets are noted in Supporting evidence):

1. **Non-streaming fetch before size check (`src/norma/web/fetcher.py:164-166`, `206-210`)**:
   `_do_request()` invokes `self._client.get(url, headers=req_headers)` instead of `self._client.stream("GET", ...)`. `httpx.Client.get()` eagerly reads the entire response stream into `resp._content` before returning, ignoring both `Content-Length` and `self._max_bytes`. The guard `if len(body) > self._max_bytes:` at line 207 runs only after the full payload has already been downloaded and buffered in memory.
2. **Over-permissive status filter and missing redirect metadata (`src/norma/web/fetcher.py:22-35`, `72`, `172`, `203-234`)**:
   `CachedHttpFetcher.__init__` sets `follow_redirects=False` (line 72) and `FetchResult` (lines 22-35) has no `headers` or `location` field. In `fetch()`, line 172 handles `304` only when `cached is not None`, and line 203 rejects only `resp.status_code >= 400`. Consequently, unsolicited `304` (`cached is None`) and all `3xx` redirects fall through to lines 215-234, which persist them in `__norma_http_cache` and return them as valid `FetchResult` objects.
3. **Discarded cleaned URL (`src/norma/web/fetcher.py:132-134`, `165`; `src/norma/security/net.py:34-63`)**:
   `validate_public_http_url()` strips leading/trailing whitespace (`cleaned = url.strip()`) and returns `cleaned`, and `canonicalize_url()` also calls `url.strip()` (`src/norma/web/urls.py:40`). Line 133 discards the returned `cleaned` URL, so line 165 passes the raw `url` to `self._client.get(url, ...)`. Additionally, `httpx.InvalidURL` does not inherit from `httpx.HTTPError`, so control characters like `\n` escape `except httpx.HTTPError` at line 169 uncaught.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugCR-D-30_cached_http_fetcher.py`
- **Method**: Level 0 (`Public API` only; real local `ThreadingHTTPServer` plus documented `transport` constructor parameter for SSRF-enabled tests).
- **Source modification**: None.
- **Exact command**:
```bash
timeout -k 10s 2m env PYTHONPATH="confirmation/shared-worktree/src" .venv/bin/pytest -v -s repro/test_bugCR-D-30_cached_http_fetcher.py < /dev/null
```

- **Decisive verbatim output** (full log in Bug 32.log (`repro/CR-D-30.log`)):
```text
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-30_cached_http_fetcher.py::test_bug_unbounded_body_buffered_before_max_bytes_check_real_http [BUG-1a Content-Length] max_bytes=1024, wire_bytes_sent=8388608, peak_mem_bytes=16811431, error=GuardrailViolationError('response body 8388608 bytes exceeds max_bytes=1024')
[BUG-1a Chunked] max_bytes=1024, wire_bytes_sent=8388608, peak_mem_bytes=16823407, error=GuardrailViolationError('response body 8388608 bytes exceeds max_bytes=1024')
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-30_cached_http_fetcher.py::test_bug_unbounded_body_buffered_with_default_ssrf_guard [BUG-1b SSRF-enabled] max_bytes=1024, yielded_bytes=8388608, peak_mem_bytes=8473064, error=GuardrailViolationError('response body 8388608 bytes exceeds max_bytes=1024')
[CONTROL streaming] max_bytes=1024, yielded_bytes=65536
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-30_cached_http_fetcher.py::test_bug_unsolicited_304_and_3xx_redirects_cached_without_location [BUG-2a Unsolicited 304 initial] result=FetchResult(url='http://127.0.0.1:39697/unsolicited-304', canonical_url='http://127.0.0.1:39697/unsolicited-304', status_code=304, content_type='application/octet-stream', body=b'', etag='"bogus-304"', last_modified=None, from_cache=False, revalidated=False), cache_rows=[{'canonical_url': 'http://127.0.0.1:39697/unsolicited-304', 'status_code': 304, 'body_len': 0, 'etag': '"bogus-304"'}]
[BUG-2a Unsolicited 304 subsequent within TTL] result=FetchResult(url='http://127.0.0.1:39697/unsolicited-304', canonical_url='http://127.0.0.1:39697/unsolicited-304', status_code=304, content_type='application/octet-stream', body=b'', etag='"bogus-304"', last_modified=None, from_cache=True, revalidated=False), upstream_hits=1
[BUG-2a Unsolicited 304 revalidated after TTL] result=FetchResult(url='http://127.0.0.1:39697/unsolicited-304', canonical_url='http://127.0.0.1:39697/unsolicited-304', status_code=304, content_type='application/octet-stream', body=b'', etag='"bogus-304"', last_modified=None, from_cache=True, revalidated=True)
[BUG-2b 302 redirect initial] result=FetchResult(url='http://127.0.0.1:39697/moved', canonical_url='http://127.0.0.1:39697/moved', status_code=302, content_type='text/html', body=b'<html>Moved</html>', etag=None, last_modified=None, from_cache=False, revalidated=False), has_location=False, has_headers=False, cache_rows=[{'canonical_url': 'http://127.0.0.1:39697/moved', 'status_code': 302, 'body': b'<html>Moved</html>'}]
[BUG-2b 302 redirect cached] result=FetchResult(url='http://127.0.0.1:39697/moved', canonical_url='http://127.0.0.1:39697/moved', status_code=302, content_type='text/html', body=b'<html>Moved</html>', etag=None, last_modified=None, from_cache=True, revalidated=False), redirect_hits=1
PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-30_cached_http_fetcher.py::test_bug_discarded_validated_url_whitespace_failures_and_cache_poisoning [BUG-3a Leading space] validated='https://example.com/page', error=ProviderError("HTTP fetch failed for 'https://example.com/page': Request URL is missing an 'http://' or 'https://' protocol.")
[BUG-3b Trailing newline] validated='https://example.com/page', uncaught=InvalidURL: Invalid non-printable ASCII character in URL, '\n' at position 24.
[BUG-3c Trailing space] seen_request_urls=['https://example.com/page%20'], r_trail.body=b'wrong-trailing-space-page', r_clean.body=b'wrong-trailing-space-page', r_clean.from_cache=True
PASSED

============================== 4 passed in 1.39s ===============================
```

- **Observed vs. expected**:
  - **Size cap**: Observed 8,388,608 bytes read off the wire and 16,811,431–16,823,407 bytes peak RAM before rejecting `max_bytes=1024`. Expected immediate rejection on `Content-Length > max_bytes` and streaming abort as soon as accumulated bytes exceed `max_bytes`.
  - **Status handling**: Observed unsolicited `304` and `302` cached into `__norma_http_cache` and returned as valid `FetchResult` without `Location`. Expected unsolicited `304` and unhandled `3xx` responses to raise `ProviderError` (or safely follow SSRF-validated redirects / expose `Location` without caching) rather than poisoning the cache.
  - **URL normalization**: Observed trimmed URLs failing with `ProviderError` / uncaught `httpx.InvalidURL` or requesting `/page%20` while caching under `/page`. Expected `fetch()` to use the cleaned URL returned by `validate_public_http_url()` (and `url.strip()` when `guard_ssrf=False`).
- **Controls**:
  - Small response (`8` bytes <= `max_bytes=1024`) on the same real HTTP server succeeds cleanly (`200`, `b"ok-small"`).
  - Streaming control using `httpx.Client.stream("GET", ...)` + `resp.iter_bytes()` against the identical 8 MiB stream stops after the first 64 KiB chunk (`yielded_bytes=65536` vs `8388608`).
  - Existing baseline suite (`tests/test_web.py`) passes 3/3 on the same checkout.

### Suggested fix

Not tested (read-only shared worktree). Narrow correction in `src/norma/web/fetcher.py`:

1. **Use cleaned URL**: Capture `url = validate_public_http_url(url, allow_http=self._allow_http)` when `self._guard_ssrf` is enabled (and `url = url.strip()` otherwise), and also catch `httpx.InvalidURL` alongside `httpx.HTTPError` if invalid URLs can still reach `httpx`.
2. **Stream responses with hard byte cap**: Replace `self._client.get(url, headers=req_headers)` with `with self._client.stream("GET", url, headers=req_headers) as resp:` inside `_do_request()`. Before reading body bytes:
   - Handle `304` revalidation (only when `cached is not None`).
   - Reject non-2xx responses (e.g., `if not (200 <= resp.status_code < 300): raise ProviderError(...)`, or implement SSRF-checked redirect following with a hop limit, never caching `3xx` or unsolicited `304`).
   - If a valid numeric `Content-Length` header exceeds `self._max_bytes`, raise `GuardrailViolationError` immediately without reading the body.
   - Stream via `resp.iter_bytes()` into a `bytearray`, raising `GuardrailViolationError` and closing the stream immediately as soon as `len(buf) > self._max_bytes`.

## Bug 33: PostgresBackend Omits RLS Tenant Context, Ignores Role/Timeout Config, and Has TIMESTAMPTZ/TEXT DDL Drift

**Conditions** · Manual PostgreSQL row-level security policies also break store writes and hide readable rows

**Location**: `src/norma/storage/postgres.py:28-111`, `src/norma/storage/postgres.py:168-209`, `src/norma/storage/postgres.py:247-368`, `src/norma/storage/sync_pusher.py:133-181`, `src/norma/retrieval/pg.py:271-272`

### Impact

Callers who enable multi-tenant isolation (`enable_rls=True`), role separation (`owner_role` / `runtime_role`), query timeouts (`statement_timeout_ms`), or schema bootstrapping (`build_pg_schema_ddl()`) on `PostgresBackend` observe four unmasked failures in real PostgreSQL:

1. **Cross-tenant data leakage when bootstrapped via `build_pg_schema_ddl()` or using owner/runtime role separation**: Even when `PostgresConfig(enable_rls=True, owner_role=..., runtime_role=...)` is configured and `backend.capabilities().supports_rls` reports `True`, `build_pg_schema_ddl()` creates tables with `relrowsecurity = False` and zero RLS policies, `transaction(tenant_id=None)` fails open without setting `app.tenant_id`, and `runtime_role` is never activated (`current_user` remains `owner_role`, which bypasses standard non-`FORCE` PostgreSQL RLS). Tenant B / unscoped readers directly read Tenant A's rows.
2. **Hard write failures (`42501`) and silent empty reads/deletes under real PostgreSQL RLS**: When an operator manually enables PostgreSQL RLS policies keyed on `current_setting('app.tenant_id', true)`, `PostgresSyncStateStore.set_watermark()` and `PostgresReplicaSink.upsert_batch()` raise PostgreSQL `InsufficientPrivilege` (`42501: new row violates row-level security policy`), while `get_watermark()`, `list_watermarks()`, `delete_watermark()`, `PostgresReplicaSink.row_count()`, and `PostgresBackend.bulk_read()` silently return `None`, `[]`, `False`, or `0` for existing tenant rows.
3. **Unenforced `statement_timeout_ms` on normal queries and writes**: Slow queries executed through `PostgresBackend.query()`, `execute()`, and `transaction()` run with PostgreSQL's default `statement_timeout = 0` (unlimited) instead of the configured `statement_timeout_ms`, risking connection-pool exhaustion and lock contention.
4. **Contract-breaking RFC 3339 timestamp drift and broken round-trip equality**: When tables are bootstrapped via `build_pg_schema_ddl()` (`TIMESTAMPTZ`) and then accessed through `PostgresSyncStateStore` or `PgVectorBackend` (whose `CREATE TABLE IF NOT EXISTS` declares `TEXT` and becomes a no-op), timestamps read back via `str(row[...])` change from RFC 3339 (`"2026-01-15T12:00:00.123Z"`) to Python `datetime.__str__()` space-separated format (`"2026-01-15 12:00:00.123000+00:00"`), breaking `SyncWatermark` equality and violating the `format: "date-time"` contract in `contracts/sync-watermark-v1.schema.json` and `contracts/vector-generation-v1.schema.json`.

All four defects are permanent and unmasked; no downstream mechanism resolves or masks them.

### Trigger scenario

1. **RLS omission & fail-open**: Configure `PostgresConfig(dsn=..., schema="norma_rls_ddl", enable_rls=True)`, apply every DDL statement from `build_pg_schema_ddl("norma_rls_ddl", enable_pgvector=False)`, write a watermark for `tenant_a` via `PostgresSyncStateStore.set_watermark()`, then query `__norma_sync_state` through `backend.transaction(tenant_id="tenant_b")`, `backend.transaction()` (`tenant_id=None`), and `backend.bulk_read()`. All three return `tenant_a`'s row.
2. **Broken store/sink interoperability with active PostgreSQL RLS**: Enable PostgreSQL RLS + `FORCE ROW LEVEL SECURITY` with a `tenant_id = current_setting('app.tenant_id', true)` policy on `__norma_sync_state` and `__norma_replica_rows`, connect as non-superuser `norma_runtime` with `enable_rls=True`, and invoke `PostgresSyncStateStore.set_watermark(..., tenant_id="tenant_a")` and `PostgresReplicaSink.upsert_batch(..., tenant_id="tenant_a")` (both fail with SQLSTATE `42501`), then read/delete rows inserted under a scoped `backend.transaction(tenant_id="tenant_a")` using `get_watermark`, `list_watermarks`, `delete_watermark`, `row_count`, and `bulk_read` (all return `None`/`[]`/`False`/`0`).
3. **Ignored `owner_role` / `runtime_role`**: Connect as table owner `norma_owner` (granted membership in `norma_runtime`) with `PostgresConfig(..., owner_role="norma_owner", runtime_role="norma_runtime", enable_rls=True)` against a table protected by standard `ENABLE ROW LEVEL SECURITY` (without `FORCE`). Execute `SELECT current_user` and a query inside `backend.transaction(tenant_id="tenant_b")`. `current_user` remains `norma_owner`, bypassing RLS and returning both `tenant_a` and `tenant_b` rows.
4. **Ignored `statement_timeout_ms`**: Configure `PostgresConfig(..., statement_timeout_ms=50)` and execute `SHOW statement_timeout` and `SELECT pg_sleep(0.25)` via `backend.query()`, `backend.execute()`, and `backend.transaction()` (all succeed with `statement_timeout = '0'`), contrasted with `backend.bulk_read()` (cancels with SQLSTATE `57014`).
5. **`TIMESTAMPTZ` vs `TEXT` DDL drift**: Apply `build_pg_schema_ddl("norma_ddl_drift", enable_pgvector=False)`, instantiate `PostgresSyncStateStore(backend, schema="norma_ddl_drift")` and `PgVectorBackend(backend, schema="norma_ddl_drift")`, store `SyncWatermark(stream_id="s1", cursor="001", updated_at="2026-01-15T12:00:00.123Z")` and create/activate a `VectorGeneration`, then read both back.

### Root cause

- **Missing RLS DDL & unset tenant GUC**:
  - `build_pg_schema_ddl()` (`src/norma/storage/postgres.py:47-111`) accepts no `enable_rls` flag and emits no `ENABLE ROW LEVEL SECURITY` or `CREATE POLICY` statements.
  - `PostgresBackend.execute()` (`src/norma/storage/postgres.py:168-177`), `query()` (`src/norma/storage/postgres.py:179-187`), and `bulk_read()` (`src/norma/storage/postgres.py:198-208`) have no `tenant_id` parameter and never call `set_config('app.tenant_id', ...)`.
  - `PostgresBackend.transaction()` (`src/norma/storage/postgres.py:190-196`) guards `set_config` behind `if self._config.enable_rls and tenant_id is not None:`, failing open when `tenant_id` is omitted.
  - `PostgresSyncStateStore` (`src/norma/storage/postgres.py:269-368`) calls `self._backend.query()` / `execute()` directly without setting `app.tenant_id`, and `PostgresReplicaSink.upsert_batch()` (`src/norma/storage/sync_pusher.py:145`) calls `self._backend.transaction()` without forwarding its `tenant_id` parameter (`row_count()` at `src/norma/storage/sync_pusher.py:175` likewise uses `query()`). `PgVectorBackend` (`src/norma/retrieval/pg.py:303`) reports `supports_rls=self._backend.config.enable_rls` while never passing `tenant_id` to `transaction()` (`src/norma/retrieval/pg.py:382`, `src/norma/retrieval/pg.py:441`).
- **Unused role configuration**: `PostgresConfig.owner_role` and `runtime_role` (`src/norma/storage/postgres.py:33-34`) are declared and documented as role-separation config (`src/norma/storage/postgres.py:29`) but are never read, validated, or applied via `SET [LOCAL] ROLE` or DDL ownership/grants anywhere in the codebase.
- **Timeout scoped only to `bulk_read()`**: `PostgresBackend.__init__()` (`src/norma/storage/postgres.py:137-143`), `execute()`, `query()`, and `transaction()` never apply `self._config.statement_timeout_ms`; only `bulk_read()` (`src/norma/storage/postgres.py:204-207`) executes `SELECT set_config('statement_timeout', %s, true)`.
- **DDL type mismatch + `str()` deserialization**: `build_pg_schema_ddl()` defines `TIMESTAMPTZ` for `__norma_sync_state.updated_at` (`src/norma/storage/postgres.py:73`) and `__norma_vector_generations.created_at` / `activated_at` (`src/norma/storage/postgres.py:88-89`), whereas `PostgresSyncStateStore.__init__()` (`src/norma/storage/postgres.py:247`) and `PgVectorBackend._ensure_tables()` (`src/norma/retrieval/pg.py:271-272`) emit `CREATE TABLE IF NOT EXISTS ... TEXT`. When bootstrapped by `build_pg_schema_ddl()`, PostgreSQL returns `TIMESTAMPTZ` (OID 1184) which `psycopg` decodes as `datetime.datetime`, and `_row_to_watermark()` (`src/norma/storage/postgres.py:266`) / `_row_to_generation()` (`src/norma/retrieval/pg.py:319-320`) convert via `str(...)`, yielding a space-separated timestamp instead of RFC 3339.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

- **Test file**: `repro/test_bugCR-D-31_postgres_rls_roles_timeout_ddl.py`
- **Method**: Level 0 (`Public API`) against unmodified source and an ephemeral real PostgreSQL 16.9 Docker container (`m.daocloud.io/docker.io/library/postgres:16-bullseye`). Zero modifications to repository source files.
- **Exact command**:
```bash
timeout -k 10s 120s .venv/bin/python -u repro/test_bugCR-D-31_postgres_rls_roles_timeout_ddl.py < /dev/null 2>&1 | tee repro/CR-D-31.log
```
- **Decisive verbatim output** (from Bug 33.log (`repro/CR-D-31.log`)):
```text
[SETUP] Driver: pure-python PostgreSQL v3.0 wire-protocol adapter (real PG 16 TCP socket)
[SETUP] Endpoint: 172.17.0.12:5432
[SETUP] Server: PostgreSQL 16.9 (Debian 16.9-1.pgdg110+1) on x86_64-pc-linux-gnu, compiled by gcc (Debian 10.2.1-6) 10.2.1 20210110, 64-bit
test_1_ddl_no_rls_and_missing_tenant_context_leaks_data ...
[TEST 1] pg_class RLS flags after build_pg_schema_ddl: [{'relname': '__norma_sync_state', 'relrowsecurity': False, 'relforcerowsecurity': False}, {'relname': '__norma_vector_generations', 'relrowsecurity': False, 'relforcerowsecurity': False}]
[TEST 1] pg_policies count after build_pg_schema_ddl: 0
[TEST 1] app.tenant_id -> query=None, bulk_read=None, tx(None)=None, tx('tenant_b')='tenant_b'
[TEST 1] Tenant A rows visible to tenant_b tx: [{'tenant_id': 'tenant_a', 'stream_id': 'secret_stream'}]
[TEST 1] Tenant A rows visible to bulk_read: [{'tenant_id': 'tenant_a', 'stream_id': 'secret_stream'}]
[TEST 1] Tenant A rows visible to tx(tenant_id=None): [{'tenant_id': 'tenant_a', 'stream_id': 'secret_stream'}]
ok
test_2_real_pg_rls_breaks_sync_store_replica_sink_and_bulk_read ...
[TEST 2] PostgresSyncStateStore.set_watermark error: [42501] new row violates row-level security policy for table "__norma_sync_state"
[TEST 2] PostgresReplicaSink.upsert_batch error: [42501] new row violates row-level security policy for table "__norma_replica_rows"
[TEST 2] Under real RLS -> get_watermark=None, list=[], delete=False, replica.row_count=0, bulk_read=[] (control scoped tx saw [{'tenant_id': 'tenant_a', 'cursor': '001'}])
ok
test_3_owner_role_and_runtime_role_ignored_bypasses_rls ...
[TEST 3] Configured runtime_role='norma_runtime' -> actual query user={'cu': 'norma_owner', 'su': 'norma_owner'}, tx user='norma_owner'
[TEST 3] Bug (runtime_role ignored, owner bypasses RLS): [{'tenant_id': 'tenant_a', 'val': 'secret_a'}, {'tenant_id': 'tenant_b', 'val': 'secret_b'}]
[TEST 3] Control (SET LOCAL ROLE 'norma_runtime', RLS enforced): [{'tenant_id': 'tenant_b', 'val': 'secret_b'}]
ok
test_4_statement_timeout_ms_ignored_outside_bulk_read ...
[TEST 4] Configured statement_timeout_ms=50 -> query='0', tx='0', bulk_read='50ms'
[TEST 4] query()/execute()/transaction() completed pg_sleep(0.25) without timeout
[TEST 4] Control bulk_read() raised: [57014] canceling statement due to statement timeout
ok
test_5_timestamptz_vs_text_ddl_drift_breaks_rfc3339 ...
[TEST 5] Drift schema column types (build_pg_schema_ddl): [{'table_name': '__norma_sync_state', 'column_name': 'updated_at', 'data_type': 'timestamp with time zone'}, {'table_name': '__norma_vector_generations', 'column_name': 'activated_at', 'data_type': 'timestamp with time zone'}, {'table_name': '__norma_vector_generations', 'column_name': 'created_at', 'data_type': 'timestamp with time zone'}]
[TEST 5] Direct schema column types (store/vector DDL):   [{'table_name': '__norma_sync_state', 'column_name': 'updated_at', 'data_type': 'text'}, {'table_name': '__norma_vector_generations', 'column_name': 'activated_at', 'data_type': 'text'}, {'table_name': '__norma_vector_generations', 'column_name': 'created_at', 'data_type': 'text'}]
[TEST 5] Drift  SyncWatermark.updated_at:  '2026-01-15 12:00:00.123000+00:00' (input='2026-01-15T12:00:00.123Z')
[TEST 5] Direct SyncWatermark.updated_at:  '2026-01-15T12:00:00.123Z' (input='2026-01-15T12:00:00.123Z')
[TEST 5] Drift  VectorGeneration created_at='2026-12-22 15:00:48.023000+00:00', activated_at='2026-12-22 15:00:48.146000+00:00'
[TEST 5] Direct VectorGeneration created_at='2026-12-22T15:00:48.662Z', activated_at='2026-12-22T15:00:48.785Z'
ok

----------------------------------------------------------------------
Ran 5 tests in 8.191s

OK
```
- **Observed vs Expected & Controls**:
  - **RLS DDL / context**: Observed `relrowsecurity=False`, `0` policies, `tenant_a` row leaked to `tenant_b` and `bulk_read`, and under active PG RLS `PostgresSyncStateStore` / `PostgresReplicaSink` crashed with `42501` and returned `None`/`0`. Control: a scoped `backend.transaction(tenant_id="tenant_a")` set `app.tenant_id='tenant_a'` and returned only `tenant_a`'s row.
  - **Role separation**: Observed `current_user='norma_owner'` bypassing non-`FORCE` RLS and returning 2 tenants' rows despite `runtime_role='norma_runtime'`. Control: issuing `SET LOCAL ROLE norma_runtime` returned only `tenant_b`'s row.
  - **Timeout**: Observed `statement_timeout='0'` and `pg_sleep(0.25)` succeeding in `query()`, `execute()`, and `transaction()` despite `statement_timeout_ms=50`. Control: `bulk_read()` set `statement_timeout='50ms'` and raised `[57014] canceling statement due to statement timeout`.
  - **DDL drift**: Observed `TIMESTAMPTZ` columns producing `'2026-01-15 12:00:00.123000+00:00'` (failing RFC 3339 and `SyncWatermark` equality). Control: direct store/vector schema (`TEXT`) preserved `'2026-01-15T12:00:00.123Z'` and exact equality.

### Suggested fix

1. **Enforce `enable_rls` fail-closed across all execution paths and DDL**:
   - Accept `tenant_id: str | None = None` on `PostgresBackend.execute()`, `query()`, and `bulk_read()` (as well as `transaction()`). When `self._config.enable_rls` is `True`, fail closed (raise `ValueError` / `NormaError`) if `tenant_id` is `None` or blank, and execute `SELECT set_config('app.tenant_id', %s, true)` inside a transaction on every query/write path.
   - Update `PostgresSyncStateStore` (`get_watermark`, `set_watermark`, `list_watermarks`, `delete_watermark`) and `PostgresReplicaSink` (`upsert_batch` passing `tenant_id=tenant_id` to `self._backend.transaction(...)`, and `row_count`) and `PgVectorBackend` to propagate `tenant_id`.
   - Extend `build_pg_schema_ddl(..., enable_rls: bool = False, owner_role: str | None = None, runtime_role: str | None = None)` to emit `ALTER TABLE ... ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, tenant isolation `CREATE POLICY` statements (using `current_setting('app.tenant_id', true)`), and ownership/grant statements when roles are provided.
2. **Validate and apply `owner_role`, `runtime_role`, and `statement_timeout_ms`**:
   - Validate `owner_role` and `runtime_role` with `_validate_schema_name()` (or an identifier validator) and validate `statement_timeout_ms > 0` in `PostgresConfig.__post_init__()`.
   - Apply `SET LOCAL ROLE <runtime_role>` (or pool `configure` callback setting `ROLE` and `statement_timeout`) on runtime connections/transactions, and apply `statement_timeout_ms` in `execute()`, `query()`, `transaction()`, and `bulk_read()` (or via pool connection `options` / `configure`).
3. **Unify timestamp DDL and RFC 3339 serialization**:
   - Make `build_pg_schema_ddl()`, `PostgresSyncStateStore`, and `PgVectorBackend` agree on column types (either `TIMESTAMPTZ` everywhere or `TEXT` everywhere), and add a `_format_pg_timestamp(value)` helper in `_row_to_watermark()` and `_row_to_generation()` that converts `datetime` values via `value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")` so deserialized timestamps always conform to RFC 3339 (`format: "date-time"`).

*Status of fix*: Not tested (read-only confirmation run).

## Bug 34: MCPGuard Never Enforces allowed_roots, Fails Open on Tool Allowlist, and Misses Mutating Tool Variants

**Location**: src/norma/runtime/mcp_guard.py:15-71

### Impact

Callers of `norma.runtime.MCPGuardrail` and `MCPGuardrailPolicy` (exported publicly from `src/norma/runtime/__init__.py:3-16`) experience four unmasked guardrail failures:

1. **Filesystem root escape on tool calls**: Configuring `MCPGuardrailPolicy(allowed_roots=(workspace,))` and calling `guard.check_tool_call("read_file", {"path": "/etc/passwd"})` (or relative traversal `../secret.txt`) returns `None` instead of raising `GuardrailViolationError`, even though `check_tool_call` documents that it validates `"optional path arguments"`. Any caller relying on `check_tool_call` as the tool-invocation gate proceeds with out-of-root file access; the violation is not recovered downstream.
2. **Fail-open default allowlist and read-only bypass on mutating tool variants**: A default `MCPGuardrail()` (`read_only=True`, `allowed_tools=None`) allows arbitrary unlisted tool names as well as uppercase/whitespace-padded variants of the built-in mutating verbs (`"Write"`, `"DELETE"`, `" write "`) and common MCP compound tool names (`"write_file"`, `"delete_file"`, `"update_record"`, `"insert_row"`, `"execute_sql"`), allowing state-mutating tools to run under `read_only=True`.
3. **Invalid policy bounds and non-positive `clamp_limit` return values**: `MCPGuardrailPolicy` accepts `max_result_rows <= 0` and `max_payload_bytes < 0`. Calling `guard.clamp_limit(10)` with `max_result_rows=0` returns `0` and with `max_result_rows=-5` returns `-5`, violating the documented `[1, policy.max_result_rows]` contract. In SQLite, passing a negative `LIMIT` (`SELECT ... LIMIT -5`) removes the upper bound completely and returns all rows (observed: 25/25 rows returned).
4. **Raw untyped exceptions instead of `GuardrailViolationError`**: Passing non-JSON-serializable values (such as a `Path` object), circular dicts, or lone UTF-16 surrogates in `arguments` to `check_tool_call`, or a NUL-byte string (`\x00`) to `check_path_contained`, leaks raw `TypeError`, `ValueError`, or `UnicodeEncodeError` instead of raising `GuardrailViolationError`, bypassing caller `except GuardrailViolationError:` handling.

### Trigger scenario

All four defects trigger deterministically via public API calls on `MCPGuardrail` and `MCPGuardrailPolicy` with no special topology, concurrency, or fault injection:

1. **Unenforced `allowed_roots`**:
   - Construct `guard = MCPGuardrail(MCPGuardrailPolicy(allowed_roots=(workspace,)))`.
   - Call `guard.check_tool_call("read_file", {"path": "/etc/passwd"})` or `guard.check_tool_call("read_file", {"path": str(workspace / ".." / "secret.txt")})`.
   - Observed: returns `None` without calling `check_path_contained()`.
2. **Fail-open default allowlist & missed mutating variants**:
   - Construct default `guard = MCPGuardrail()` (`read_only=True`, `allowed_tools=None`).
   - Call `guard.check_tool_call(name, {"target": "x"})` for `name` in `["Write", "DELETE", " write ", "write_file", "delete_file", "update_record", "insert_row", "execute_sql", "unlisted_arbitrary_tool"]`.
   - Observed: all 9 calls return `None`.
3. **Unvalidated policy & `clamp_limit` violation**:
   - Construct `MCPGuardrail(MCPGuardrailPolicy(max_result_rows=0))` and `MCPGuardrail(MCPGuardrailPolicy(max_result_rows=-5, max_payload_bytes=-1))`.
   - Call `clamp_limit(10)` on each.
   - Observed: returns `0` and `-5` respectively (and SQLite `SELECT id FROM items LIMIT -5` returns all 25 rows).
4. **Raw exception leakage**:
   - Call `guard.check_tool_call("read_file", {"path": workspace / "notes.md"})` (a `Path` value) -> raises raw `TypeError`.
   - Call `guard.check_tool_call("read_file", circular_dict)` -> raises raw `ValueError`.
   - Call `guard.check_tool_call("read_file", {"q": "\ud800"})` -> raises raw `UnicodeEncodeError`.
   - Call `guard.check_path_contained(f"{workspace}/safe\x00/etc/passwd")` -> raises raw `ValueError`.

### Root cause

In `src/norma/runtime/mcp_guard.py:14-71`:

- **Missing path validation in `check_tool_call()`** (`mcp_guard.py:34-55`): Despite line 41 stating `"""Validate tool name, read-only policy, payload size, and optional path arguments."""`, lines 42-54 only check `allowed_tools`, `read_only`/`mutating_tools`, and serialized payload size. `check_tool_call()` never inspects `arguments` for path values (or accepts explicit path parameters) and never invokes `self.check_path_contained()`.
- **Fail-open `allowed_tools=None` and exact-match `mutating_tools`** (`mcp_guard.py:19-22,42-47`): Line 19 defaults `allowed_tools` to `None`, and line 42 skips allowlist enforcement whenever `allowed_tools is None`, contradicting line 1 (`"""Fail-closed MCP tool invocation guardrails."""`). Line 44 tests `tool_name in self._policy.mutating_tools` with exact, case-sensitive membership against only 5 bare lowercase strings (`{"write", "delete", "update", "insert", "execute"}`), without `.strip().lower()` normalization or token/prefix matching (e.g., `write_file`, `delete_file`, `execute_sql`).
- **Missing `MCPGuardrailPolicy.__post_init__` validation and unchecked upper bound in `clamp_limit()`** (`mcp_guard.py:14-25,67-71`): `MCPGuardrailPolicy` has no `__post_init__` check requiring `max_result_rows >= 1` and `max_payload_bytes >= 0`. Consequently, `clamp_limit()` checks only `if requested < 1:` (line 69) and returns `min(requested, self._policy.max_result_rows)` (line 71), which returns `<= 0` whenever `max_result_rows <= 0`.
- **Unwrapped serialization and path resolution exceptions** (`mcp_guard.py:49,58`): Line 49 calls `json.dumps(arguments, ensure_ascii=False).encode("utf-8")` without catching `(TypeError, ValueError, UnicodeEncodeError)`, and line 58 calls `Path(target).expanduser().resolve()` without catching `(TypeError, ValueError, OSError)` (such as embedded NUL bytes), leaking raw built-in exceptions instead of `GuardrailViolationError`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

- **Test path**: `repro/test_bugCR-D-32_mcp_guard.py`
- **Method**: Level 0 (`Public API`, zero source modifications, zero state injection)
- **Exact command**:
```bash
timeout -k 10s 60s env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src .venv/bin/pytest -p no:cacheprovider -v -s --tb=short repro/test_bugCR-D-32_mcp_guard.py < /dev/null
```
- **Decisive verbatim output lines** (full capture in Bug 34.log (`repro/CR-D-32.log`)):
```text
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-32_mcp_guard.py::test_control_direct_check_path_contained_blocks_outside_path PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-32_mcp_guard.py::test_control_exact_lowercase_mutating_tool_blocked PASSED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-32_mcp_guard.py::test_bug_allowed_roots_unenforced_in_check_tool_call OBSERVED allowed_roots bypasses via check_tool_call: [('read_file', {'path': '/etc/passwd'}), ('read_file', {'path': '<local-path>'}), ('read_file', {'path': '<local-path>'})]
FAILED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-32_mcp_guard.py::test_bug_fail_open_default_allowlist_and_mutating_variants_bypass OBSERVED default MCPGuardrail() (read_only=True, allowed_tools=None) permitted tools: ['Write', 'DELETE', ' write ', 'write_file', 'delete_file', 'update_record', 'insert_row', 'execute_sql', 'unlisted_arbitrary_tool']
FAILED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-32_mcp_guard.py::test_bug_unvalidated_policy_and_clamp_limit_violates_lower_bound OBSERVED clamp_limit(10) with max_result_rows=0 -> 0; with max_result_rows=-5 -> -5 (SQLite SELECT ... LIMIT -5 returned 25/25 rows); max_payload_bytes=-1 accepted=-1
FAILED
runs/p1-norma/norma/.specular-output/repro/test_bugCR-D-32_mcp_guard.py::test_bug_non_json_arguments_and_nul_path_leak_raw_exceptions OBSERVED raw non-GuardrailViolationError exceptions leaked: [('non_json_Path', 'TypeError', 'Object of type PosixPath is not JSON serializable'), ('circular_ref', 'ValueError', 'Circular reference detected'), ('lone_surrogate', 'UnicodeEncodeError', "'utf-8' codec can't encode character '\\ud800' in position 7: surrogates not allowed"), ('nul_byte_path', 'ValueError', 'lstat: embedded null character in path')]
FAILED
========================= 4 failed, 2 passed in 0.14s ==========================
```
- **Observed vs expected**:
  - Observed: `check_tool_call()` allowed `/etc/passwd`, an outside file, and `../secret.txt` despite `allowed_roots=(workspace,)`; default `MCPGuardrail()` permitted all 9 mutating/unlisted tool variants under `read_only=True`; `clamp_limit(10)` returned `0` and `-5` (returning 25/25 SQLite rows); non-JSON/circular/surrogate arguments and NUL-byte paths raised raw `TypeError`/`ValueError`/`UnicodeEncodeError`.
  - Expected: `check_tool_call()` enforces `allowed_roots` on path arguments and fails closed on disallowed/mutating tools with `GuardrailViolationError`; `MCPGuardrailPolicy` rejects `max_result_rows < 1` / `max_payload_bytes < 0` so `clamp_limit()` always returns a value in `[1, max_result_rows]`; malformed arguments and NUL-byte paths raise `GuardrailViolationError`.
- **Controls** (reported separately): Both baseline controls passed in the same run — calling `guard.check_path_contained(outside)` directly raised `GuardrailViolationError` (`test_control_direct_check_path_contained_blocks_outside_path PASSED`), and calling `guard.check_tool_call()` with exact lowercase `"write"`, `"delete"`, `"update"`, `"insert"`, `"execute"` raised `GuardrailViolationError` (`test_control_exact_lowercase_mutating_tool_blocked PASSED`).

### Suggested fix

*(Not tested in the shared read-only worktree.)*

1. **Validate `MCPGuardrailPolicy` in `__post_init__`**: Enforce `max_result_rows >= 1` and `max_payload_bytes >= 0` (raising `ValueError` consistent with `PostgresConfig.__post_init__` in `src/norma/storage/postgres.py:41-44`), and normalize `mutating_tools` / `allowed_tools` entries (trimmed lowercase). Also evaluate switching default `allowed_tools` to fail-closed (or requiring explicit opt-in such as `allow_unlisted_tools=False`) to honor the fail-closed module contract.
2. **Enforce `allowed_roots` in `check_tool_call()`**: Support explicit path arguments (e.g., `paths: Sequence[Path | str] | None = None`) and/or recursively validate path-typed/path-keyed fields in `arguments` (such as `path`, `file_path`, `filepath`, `target_path`, `dir`, `directory`, `root`, and `Path` instances) via `self.check_path_contained()` whenever `allowed_roots` is configured or path arguments are supplied.
3. **Normalize and tokenize tool names for `read_only` checks**: Reject empty/whitespace tool names with `GuardrailViolationError`; normalize `tool_name` with `.strip().lower()` and match `mutating_tools` against both the normalized full name and delimiter-separated tokens (`_`, `-`, `.`, `/`, `:`) so `"Write"`, `"DELETE"`, `"write_file"`, `"delete_file"`, and `"execute_sql"` are blocked under `read_only=True`.
4. **Convert serialization and path errors to `GuardrailViolationError`**: Wrap `json.dumps(..., allow_nan=False).encode("utf-8")` in `try/except (TypeError, ValueError, UnicodeEncodeError) as exc: raise GuardrailViolationError(...) from exc`, and check for `\x00` / catch `(TypeError, ValueError, OSError)` in `check_path_contained()` to raise `GuardrailViolationError`.

## Bug 35: Rust Hand-Rolled JSON Parser Rejects Valid Surrogates, Suffers O(N^2) String Rescan, Rounds Large Ints, and Overflows Stack

**Location**: rust/crates/norma-core/src/json.rs:15,81-106,234-397

### Impact

Real callers of `norma_core::json::JsonValue`, `norma_core::blobs::Envelope`, and `norma_core::contracts` (`SyncWatermark`, `VectorGeneration`, `UsageRecord`, `RecallRecord`) experience five permanent, unrecoverable correctness and availability failures:

1. **Cross-language interoperability failure on non-BMP text**: Valid RFC 8259 JSON containing UTF-16 surrogate pairs (such as `"\uD83D\uDE00"`, emitted by standard encoders like Python's `json.dumps(..., ensure_ascii=True)`) is rejected by `JsonValue::parse` and `Envelope::load`.
2. **Quadratic CPU DoS on large strings**: Parsing a single 262 KiB ASCII string takes ~1.88 s even in `-O` release builds (scaling ~4× per 2× length, 260× from 16 KiB to 262 KiB), stalling callers that load document payloads or recall content.
3. **Silent integer corruption and cross-language `Envelope` integrity failure**:
   - Integers `> 2^53` (e.g., `9007199254740993`) are silently rounded (`9007199254740992`) in `JsonValue::as_i64()`, `JsonValue::to_json_string()`, and `SyncWatermark::from_json()` (`rows_synced`). Valid envelopes produced by Python `norma.blobs.envelope.Envelope` with `> 2^53` integers fail Rust `Envelope::load()` with `envelope payload_sha256 mismatch`.
   - Integers `> i64::MAX` or `< i64::MIN` (e.g., `10^20`, `-10^20`) silently saturate to `i64::MAX` / `i64::MIN` in both `as_i64()` and `to_json_string()`.
4. **Spec-violating acceptance and unparseable serialization**: Illegal RFC 8259 numbers (`01`, `-01`, `1.`) are accepted by `JsonValue::parse`, while `JsonValue::to_json_string()` and `Envelope::dump()` serialize non-finite `f64` values (`NaN`, `inf`, `-inf`) as invalid unquoted JSON that `Envelope::load()` cannot read back.
5. **Process-aborting stack overflow**: Deeply nested arrays or objects (e.g., depth 100,000) exhaust the call stack and terminate the entire process with `SIGABRT` (`fatal runtime error: stack overflow, aborting`), which cannot be caught with `Result` or `catch_unwind`.

### Trigger scenario

All five defects trigger directly via unmodified `norma-core` (commit `94abe9ee`, compiled with `rustc 1.100.0 --edition=2021 -O`) public APIs:

1. Pass `r#""\uD83D\uDE00""#` to `JsonValue::parse` or a valid RFC 8259 envelope file containing `"payload":{"msg":"\uD83D\uDE00"}` to `Envelope::load`.
2. Pass JSON strings `"aaa..."` of sizes `16384`, `32768`, `65536`, `131072`, and `262144` bytes to `JsonValue::parse` and measure elapsed time.
3. Pass `"9007199254740993"` to `JsonValue::parse`, pass a `SyncWatermark` JSON object with `"rows_synced":9007199254740993` to `SyncWatermark::from_json`, and load a valid Python-created `Envelope` file whose payload is `{"id":9007199254740993}` via `Envelope::load`.
4. Pass `"100000000000000000000"` and `"-100000000000000000000"` to `JsonValue::parse`, then inspect `as_i64()` and `to_json_string()`.
5. Pass `"01"`, `"-01"`, and `"1."` to `JsonValue::parse`; construct `Envelope::new("metric", JsonValue::Number(f64::NAN, false), ...)`, call `dump()`, and call `Envelope::load()` on the written file.
6. Pass `"[".repeat(100_000) + &"]".repeat(100_000)` and `"{\"a\":".repeat(100_000) + "0" + &"}".repeat(100_000)` to `JsonValue::parse`.

### Root cause

In `rust/crates/norma-core/src/json.rs`:

- **Surrogate rejection (`rust/crates/norma-core/src/json.rs:234-254`)**: On `\uXXXX`, line 250 immediately calls `char::from_u32(code)` without checking for a high surrogate (`0xD800..=0xDBFF`) followed by a `\uYYYY` low surrogate (`0xDC00..=0xDFFF`). Because Rust `char` excludes surrogates, valid RFC 8259 surrogate pairs always return `Err(NormaError::ContractValidation("invalid unicode scalar"))`.
- **O(N^2) string rescan (`rust/crates/norma-core/src/json.rs:267-278`)**: Even though `JsonValue::parse(input: &str)` already accepts valid UTF-8, line 270 calls `std::str::from_utf8(&self.bytes[self.pos..])` on the entire remaining input slice for every regular character in the string, validating $\sum_{k=1}^{N} k = \Theta(N^2)$ bytes.
- **Lossy `f64` representation, saturating `as i64`, lax number grammar, and unguarded float formatting (`rust/crates/norma-core/src/json.rs:15`, `rust/crates/norma-core/src/json.rs:81-106`, `rust/crates/norma-core/src/json.rs:286-335`)**:
  - `JsonValue::Number(f64, bool)` stores all numbers as `f64` via `slice.parse::<f64>()` (line 326), losing exactness above $2^{53}$.
  - `as_i64()` (line 83) and `write_to()` (line 102) cast `*n as i64`, which saturates out-of-range values to `i64::MAX` / `i64::MIN` and re-emits rounded integers. In `rust/crates/norma-core/src/blobs.rs:565`, `Envelope::validate()` hashes `self.payload.to_json_string()`, causing SHA-256 verification to fail on valid cross-language envelopes with integers `> 2^53`.
  - `parse_number()` (lines 286-335) delegates directly to Rust `f64::from_str` without enforcing RFC 8259 Section 6 rules prohibiting leading zeros (`01`, `-01`) or empty fractional parts (`1.`).
  - `write_to()` (line 104) writes `n.to_string()` without rejecting non-finite `f64`, emitting `NaN`, `inf`, and `-inf`. Neither `Envelope::new`/`dump` (`rust/crates/norma-core/src/blobs.rs:516-540`) nor `UsageRecord::to_json` (`rust/crates/norma-core/src/contracts.rs:578-630`) prevents non-finite values from reaching `to_json_string()`.
- **Unbounded recursion (`rust/crates/norma-core/src/json.rs:170-190`, `rust/crates/norma-core/src/json.rs:337-397`)**: `parse_value` ↔ `parse_array` / `parse_object` recurse directly with no depth counter or maximum nesting limit (and `write_to` / `Drop` are likewise recursive).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

- **Test file**: `repro/test_bugCR-D-33_json_parser.sh`
- **Method**: Level 0 (`Public API`), unmodified `norma-core` compiled in release mode (`rustc --edition=2021 -O`) outside the read-only shared worktree. No source modifications.
- **Exact command**:
  ```bash
  timeout -k 10s 120s repro/test_bugCR-D-33_json_parser.sh < /dev/null
  ```
- **Decisive verbatim output** (full capture in `confirmation/CR-D-33/repro.log`):
  ```text
  --- [1] UTF-16 Surrogate Pair Rejection (json.rs:250) ---
  Control BMP \u0041: Ok(String("A"))
  Observed JsonValue::parse("\"\\uD83D\\uDE00\""): Err(ContractValidation("invalid unicode scalar"))
  BUG_CONFIRMED[1a]: Valid RFC 8259 surrogate pair rejected
  Observed Envelope::load(surrogate payload): Err(Envelope("invalid envelope JSON: contract validation error: invalid unicode scalar"))
  BUG_CONFIRMED[1b]: Envelope::load fails on valid RFC 8259 surrogate-escaped JSON

  --- [2] O(N^2) UTF-8 Re-validation in parse_string (json.rs:270) ---
    len=  16384 bytes ->     7.221 ms
    len=  32768 bytes ->    27.172 ms
    len=  65536 bytes ->   108.403 ms
    len= 131072 bytes ->   429.223 ms
    len= 262144 bytes ->  1879.337 ms
  Scaling ratios: t(262KB)/t(131KB) = 4.38x (O(N^2) expects ~4.0x), t(262KB)/t(16KB) = 260.3x (O(N^2) expects ~256x, O(N) expects ~16x)
  BUG_CONFIRMED[2]: Quadratic O(N^2) string parsing latency confirmed (release -O)

  --- [3] Large Integer > 2^53 Silent Rounding (json.rs:15, 83, 102) ---
  Control 2^53 (9007199254740992): as_i64=Some(9007199254740992), to_json=9007199254740992
  Observed 2^53+1 (9007199254740993): as_i64=Some(9007199254740992), to_json=9007199254740992
  Observed SyncWatermark::from_json(rows_synced=9007199254740993) -> rows_synced=9007199254740992
  Observed Envelope::load(valid Python envelope with id=9007199254740993): Err(Envelope("envelope payload_sha256 mismatch: declared=2185812179ffd2b19c8154d2d409599d231fb75ef4968df59b7f02b435c094fa, actual=24bb430971eb50f964e63784a7ad4f3411bc7cdb1659188e371150793e872da1"))

  --- [4] Saturation of Integers > i64::MAX (json.rs:83, 102) ---
  Observed 10^20 (100000000000000000000): as_i64=Some(9223372036854775807), to_json=9223372036854775807
  Observed -10^20 (-100000000000000000000): as_i64=Some(-9223372036854775808), to_json=-9223372036854775808

  --- [5] Illegal JSON Numbers Accepted & Non-Finite Serialization (json.rs:104, 286-335) ---
  Observed JsonValue::parse("01"): Ok(Number(1.0, true))
  Observed JsonValue::parse("-01"): Ok(Number(-1.0, true))
  Observed JsonValue::parse("1."): Ok(Number(1.0, false))
  Observed to_json_string: NaN->"NaN", +Inf->"inf", -Inf->"-inf"
  Observed Envelope::dump(NaN) wrote: {"created_at":"2026-01-01T00:00:00Z","kind":"metric","payload":NaN,"payload_sha256":"d5b592c05dc25b5032553f1b27f4139be95e881f73db33b02b05ab20c3f9981e","producer":"norma","provenance":{},"schema_version":1}
  Observed Envelope::load(dumped NaN envelope): Err(Envelope("invalid envelope JSON: contract validation error: unexpected byte 0x4e at offset 63"))

  --- [6] Unbounded Recursion Stack Overflow (json.rs:337-397) ---
  Control shallow nesting (depth=10): is_ok=true
  Observed child (--stack-overflow-array): success=false, status=ExitStatus(unix_wait_status(6)), stderr="thread 'main' (79462) has overflowed its stack\nfatal runtime error: stack overflow, aborting"
  Observed child (--stack-overflow-object): success=false, status=ExitStatus(unix_wait_status(6)), stderr="thread 'main' (79464) has overflowed its stack\nfatal runtime error: stack overflow, aborting"
  ```
- **Observed vs. expected**:
  - Surrogate pairs should decode to `U+1F600` (`"😀"`), matching RFC 8259 and Python `Envelope.load`.
  - String parsing should run in $O(N)$ time (<1 ms for 262 KiB), not $O(N^2)$ (~1.88 s).
  - Exact 64-bit integers (`9007199254740993`) should round-trip losslessly without breaking `Envelope` SHA-256 verification, and out-of-range integers (`10^20`) should not silently saturate to `i64::MAX`.
  - `01`, `-01`, and `1.` should return `Err(NormaError::ContractValidation(_))`, and serialization should reject (or safely prevent) non-finite floats instead of writing unparseable `NaN`/`inf`.
  - Deeply nested JSON should return a depth-limit `Err(NormaError::ContractValidation(_))` rather than crashing the process with `SIGABRT`.
- **Controls (separate)**:
  - Rust BMP escape `"\u0041"` → `Ok(String("A"))`; `9007199254740992` ($2^{53}$) → exact `9007199254740992`; depth-10 array → `Ok(...)`.
  - Python `norma.blobs.envelope.Envelope.load` cleanly loaded both `env_surrogate.json` (`{'msg': '😀'}`) and `env_large_int.json` (`{'id': 9007199254740993}`), and Python `json.loads` rejected `'01'`, `'-01'`, and `'1.'`.

### Suggested fix

Not tested (read-only shared worktree):

1. **Surrogate pairs (`parse_string`)**: When `\uXXXX` yields a high surrogate (`0xD800..=0xDBFF`), require a following `\uYYYY` low surrogate (`0xDC00..=0xDFFF`) and combine via `0x10000 + (((hi - 0xD800) << 10) | (lo - 0xDC00))`; reject lone surrogates.
2. **Linear-time string parsing (`parse_string`)**: Store `&'a str` on `Parser<'a>` (since `JsonValue::parse` takes `&str`), slice contiguous unescaped byte runs `[run_start..self.pos]` and push via `out.push_str(&self.input[run_start..self.pos])` in $O(N)$ without per-byte `from_utf8`.
3. **Exact integer representation & strict number grammar**:
   - Represent numbers using a typed representation (e.g., `Int(i64)` / `UInt(u64)` / `Float(f64)` or a dedicated `JsonNumber` enum) so `i64` values do not pass through `f64`, and return `None` from `as_i64()` when out of `i64` range instead of saturating via `as i64`.
   - Enforce RFC 8259 Section 6 in `parse_number`: integer part is either `0` or `[1-9][0-9]*`; `.` must be followed by at least one digit; `e`/`E` must be followed by at least one digit.
   - Guard serialization against non-finite floats (e.g., fallible `to_json_string() -> Result<String>` or rejecting non-finite numbers at construction/validation in `Envelope` and `JsonValue`).
4. **Depth limit**: Track `depth: usize` in `Parser` (e.g., `MAX_DEPTH = 128` or `256`), incrementing in `parse_array`/`parse_object` and returning `Err(NormaError::ContractValidation("maximum JSON nesting depth exceeded"))` when exceeded.

## Bug 36: Cross-Language Contract Deserialization Fail-Open Validation in Python/Go and Schema Parity Drift in Rust/TS

**Location**: `src/norma/core/types.py:109-126,220-234,275-293,352-372`; `go/contracts/contracts.go:22-226`; `rust/crates/norma-core/src/contracts.rs:130-677`; `rust/crates/norma-core/src/json.rs:80-86,286-335`; `typescript/src/contracts.ts:118-377`

### Impact

Real callers exchanging `VectorGeneration`, `RecallRecord`, `UsageRecord`, and `SyncWatermark` JSON across Python, Go, Rust, and TypeScript suffer permanent data corruption, silent validation bypass, and cross-language interoperability failures:

- **Python silent soft-deletion and durable corruption (observed)**:
  - `RecallRecord.from_dict` coerces `"tombstone": "false"` via `bool(...)` into `True`. When persisted through `SQLiteRecallStore.put` (`src/norma/memory/recall.py:52-96`), the record is permanently stored with `tombstone = 1` (and pruned from FTS if configured), causing `SQLiteRecallStore.get` and `list_active` to hide the record permanently. Passing a string `"doc:1"` for `evidence_refs` silently splits it into `('d', 'o', 'c', ':', '1')`.
  - `UsageRecord.from_dict` accepts negative token counts, negative costs/latency, invalid enums (`operation="image"`, `status="corrupted"`), and coerces `"cache_hit": "false"` to `True`. Persisting through `SQLiteUsageLedger.record` (`src/norma/llm/ledger.py:49-77`) permanently corrupts `SQLiteUsageLedger.summary()` aggregates.
  - `SyncWatermark.from_dict` accepts empty `stream_id` and negative `rows_synced`, which `SQLiteSyncStateStore.set_watermark` (`src/norma/storage/sync_state.py:87-142`) persists verbatim.
  - All 9/9 official invalid golden fixtures under `contracts/fixtures/*-v1.json` pass Python's `from_dict` without error, and unknown keys (`additionalProperties: false`) are silently ignored.
- **Go silent default corruption and fail-open acceptance (observed)**:
  - A schema-valid minimal `RecallRecord` omitting optional `"confidence"` decodes with `Confidence == 0.0` instead of schema default `1.0`, causing downstream confidence thresholds or rankings to treat valid records as zero-confidence.
  - `DecodeStrict` silently accepts invalid payloads missing required fields (`UsageRecord.{input_tokens,output_tokens,latency_ms}`, `SyncWatermark.cursor`), explicit JSON `null` on non-nullable fields, uppercase/case-mismatched keys (`SCHEMA_VERSION`, `STREAM_ID`, `CURSOR`, `UPDATED_AT`), and explicit `"status": ""` on `UsageRecord`.
- **Rust and TypeScript schema drift and silent integer corruption (observed)**:
  - TypeScript `parseVectorGeneration` rejects schema-valid payloads with `"chunker_version": ""` (allowed by `contracts/vector-generation-v1.schema.json:25` and accepted by Python, Go, and Rust), breaking cross-language interchange.
  - Rust accepts empty optional strings (`tenant_id`, `kind`, `origin`, `source_machine_id`, and `namespace` on `UsageRecord`/`SyncWatermark`) violating `minLength: 1` (rejected by JSON Schema and TypeScript).
  - Rust (`JsonValue::Number(f64, bool)`) and TypeScript (`Number.isInteger`) silently corrupt integers `> 2^53` (`9007199254740993` → `9007199254740992`); Rust further silently saturates oversized integers (`99999999999999999999`) to `i64::MAX`.
  - All four languages skip RFC 3339 / `date-time` validation, accepting arbitrary non-empty strings (`"not-a-date"`) and empty `activated_at: ""`.

None of these corrupted states or cross-language rejections are repaired or masked downstream.

### Trigger scenario

Using only public SDK deserializers and storage APIs (default configuration, Norma `v0.3.0`):

1. **Python**:
   - Pass any of the 9 invalid records from `contracts/fixtures/{vector-generation,recall-record,llm-usage,sync-watermark}-v1.json` or a payload with unknown keys to `{VectorGeneration,RecallRecord,UsageRecord,SyncWatermark}.from_dict(...)`.
   - Pass `{"schema_version": 1, "record_id": "rec-live-1", "namespace": "notes", "content": "Important production fact", "evidence_refs": ["doc:1"], "confidence": 1.5, "tombstone": "false", "created_at": "not-a-date", "updated_at": "not-a-date", "extra_key": True}` to `RecallRecord.from_dict(...)`, persist with `SQLiteRecallStore.put(rec)`, and query `store.get("rec-live-1", namespace="notes")` and `store.list_active(namespace="notes")`.
   - Pass negative `input_tokens`/`output_tokens`/`cost_usd`/`latency_ms`, invalid `operation="image"`, and `"cache_hit": "false"` to `UsageRecord.from_dict(...)`, persist with `SQLiteUsageLedger.record(...)`, and query `ledger.summary()`.
2. **Go**:
   - Call `contracts.DecodeStrict(payload, &dst)` with a minimal valid `RecallRecord` omitting `"confidence"`, an invalid `UsageRecord` omitting required `input_tokens`/`output_tokens`/`latency_ms`, a `SyncWatermark` omitting `cursor`, payloads with `null` on non-nullable fields, uppercase keys (`SCHEMA_VERSION`/`STREAM_ID`/`CURSOR`/`UPDATED_AT`), or `"status": ""`.
3. **Rust**:
   - Parse and call `from_json` on a `RecallRecord`/`UsageRecord` with empty optional `minLength: 1` fields (`"tenant_id": ""`, `"namespace": ""`), a `SyncWatermark` with `"rows_synced": 9007199254740993` or `99999999999999999999`, and a `VectorGeneration` with `"created_at": "not-a-date", "activated_at": ""`.
4. **TypeScript**:
   - Call `parseVectorGeneration` with schema-valid `"chunker_version": ""`, `parseSyncWatermark` with `JSON.parse(...rows_synced: 9007199254740993...)` and `1e20`, and `parseVectorGeneration` with `"created_at": "not-a-date", "activated_at": ""`.

### Root cause

1. **Python (`src/norma/core/types.py:109-126`, `src/norma/core/types.py:220-234`, `src/norma/core/types.py:275-293`, `src/norma/core/types.py:352-372`)**: All four `from_dict` classmethods blindly cast fields via `int(...)`, `float(...)`, `str(...)`, `bool(...)`, and `data.get(...)` with zero schema validation—never checking `additionalProperties: false`, required-field presence (`schema_version`, `namespace`, `metric`, `status`), exact JSON types (`bool` is truthy for non-empty strings like `"false"`), enum membership, numeric bounds, string `minLength`, or `date-time` format. Meanwhile, `tests/test_contracts.py:65-72` only validated invalid fixtures with optional `jsonschema` and never invoked `model_cls.from_dict(case["record"])`, letting the missing validation pass CI unnoticed.
2. **Go (`go/contracts/contracts.go:22-226`)**: `DecodeStrict` unmarshals directly into non-pointer value structs via `encoding/json.Decoder`. Go's `encoding/json` (a) leaves zero values for both omitted fields and explicit JSON `null` (masking omitted required `UsageRecord.{input_tokens,output_tokens,latency_ms}`, omitted required `SyncWatermark.cursor`, and `null` on non-nullable fields), (b) zeroes omitted optional `RecallRecord.Confidence` to `0.0` instead of schema default `1.0`, and (c) performs case-insensitive struct-tag matching even under `DisallowUnknownFields()`. In addition, `UsageRecord.Validate()` (`:168`) allows `u.Status == ""`, `Validate()` omits optional `minLength: 1` checks, and timestamps are not parsed as RFC 3339.
3. **Rust (`rust/crates/norma-core/src/contracts.rs:29-37`, `rust/crates/norma-core/src/contracts.rs:130-677`; `rust/crates/norma-core/src/json.rs:80-86`, `rust/crates/norma-core/src/json.rs:286-335`)**: `opt_str_default` never checks non-emptiness for optional `minLength: 1` fields and `validate()` omits them; `JsonValue::Number(f64, bool)` parses all numbers as `f64` and casts `*n as i64` in `as_i64()`, silently losing precision above `2^53` and saturating overflowing integers to `i64::MAX`; timestamps are only checked for non-empty trimmed text.
4. **TypeScript (`typescript/src/contracts.ts:118-160`, `typescript/src/contracts.ts:242`)**: `parseVectorGeneration` validates `chunker_version` with `optionalString` (which enforces `val.trim().length > 0`) even though `vector-generation-v1.schema.json:25` has no `minLength`; `requireInt` and `optionalInt` check `Number.isInteger` instead of `Number.isSafeInteger`; timestamps are not parsed as RFC 3339 / ISO-8601.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

- **Test path**: `repro/test_bugCR-D-34_contract_parity.py`
- **Source modification**: None (read-only checkout, Level 0 pure public API).
- **Exact command**:

```bash
timeout -k 10s 5m env PYTHONDONTWRITEBYTECODE=1 .venv/bin/python repro/test_bugCR-D-34_contract_parity.py < /dev/null
```

- **Key verbatim output** (full log in `confirmation/CR-D-34/repro.log`):

```text
=== [1/4] Python SDK (src/norma/core/types.py) ===
  [BUG:PY-FIXTURE] vector-generation-v1.json/wrong_schema_version (schema_version must be 1): jsonschema=REJECTED, VectorGeneration.from_dict=ACCEPTED -> VectorGeneration(..., schema_version=2)
  [BUG:PY-FIXTURE] recall-record-v1.json/confidence_out_of_range (confidence must be in [0.0, 1.0]): jsonschema=REJECTED, RecallRecord.from_dict=ACCEPTED -> RecallRecord(..., confidence=1.5, ...)
  [BUG:PY-FIXTURE] llm-usage-v1.json/negative_input_tokens (input_tokens must be >= 0): jsonschema=REJECTED, UsageRecord.from_dict=ACCEPTED -> UsageRecord(..., input_tokens=-1, ...)
  [BUG:PY-FIXTURE] sync-watermark-v1.json/negative_rows_synced (rows_synced must be >= 0): jsonschema=REJECTED, SyncWatermark.from_dict=ACCEPTED -> SyncWatermark(..., rows_synced=-5, ...)
  [CONTROL:PY-ENVELOPE] Envelope.from_dict rejected 3/3 invalid envelope fixtures
  [BUG:PY-UNKNOWN-KEY] SyncWatermark.from_dict accepted unknown key -> s1
  [BUG:PY-RECALL-SOFT-DELETE] RecallRecord.from_dict({'tombstone': 'false', 'confidence': 1.5}) -> rec.tombstone=True; SQLiteRecallStore.get('rec-live-1')=None, list_active()=[], include_tombstoned=True -> tombstone=True, confidence=1.5
  [BUG:PY-EVIDENCE-SPLIT] evidence_refs='doc:1' silently split into ('d', 'o', 'c', ':', '1')
  [BUG:PY-USAGE-LEDGER] UsageRecord.from_dict accepted negative tokens/cost, invalid enum 'image'/'corrupted', cache_hit='false'->True; SQLiteUsageLedger.summary()={'calls': 1, 'input_tokens': -100, 'output_tokens': -50, 'cache_hits': 1, 'total_cost_usd': -1.25}
  [BUG:PY-SYNC-STATE] SyncWatermark.from_dict accepted stream_id='' and rows_synced=-5; SQLiteSyncStateStore.get_watermark('') -> rows_synced=-5

=== [2/4] Go SDK (go/contracts/contracts.go) ===
  [CONTROL:GO] unknown field on SyncWatermark -> rejected (contract validation failed: json: unknown field "unexpected")
  [BUG:GO-CONFIDENCE-ZERO] omitted confidence decoded as 0.0 (schema default is 1.0); omitted tenant_id="" kind="" origin=""
  [BUG:GO-OMIT-REQ-USAGE] omitted required input_tokens/output_tokens/latency_ms ACCEPTED -> in=0 out=0 lat=0.0 status=""
  [BUG:GO-OMIT-REQ-CURSOR] omitted required cursor ACCEPTED -> cursor=""
  [BUG:GO-NULL-NONNULLABLE] null on non-nullable UsageRecord fields ACCEPTED -> in=0 out=0 lat=0.0 cache_hit=false status=""
  [BUG:GO-NULL-WM] null on non-nullable SyncWatermark cursor/rows_synced/metadata ACCEPTED -> cursor="" rows=0
  [BUG:GO-CASE-INSENSITIVE] uppercase keys SCHEMA_VERSION/STREAM_ID/CURSOR/UPDATED_AT ACCEPTED -> stream="s3" cursor="42"
  [BUG:GO-EMPTY-STATUS] UsageRecord explicit status="" ACCEPTED (violates enum [ok,error])
  [BUG:GO-MINLEN-DATETIME] VectorGeneration accepted tenant_id="", created_at="not-a-date", activated_at="" (chunker_version="")

=== [3/4] Rust SDK (rust/crates/norma-core/src/contracts.rs & json.rs) ===
  [CONTROL:RUST] VectorGeneration accepted schema-valid chunker_version=""
  [CONTROL:RUST] SyncWatermark rejected unknown field
  [BUG:RUST-OPT-MINLEN-DATETIME] RecallRecord::from_json ACCEPTED tenant_id="" kind="" origin="" source_machine_id="" created_at="not-a-date"
  [BUG:RUST-USAGE-EMPTY-NS] UsageRecord::from_json ACCEPTED tenant_id="" namespace=""
  [BUG:RUST-INT-PRECISION] rows_synced=9007199254740993 silently corrupted to 9007199254740992
  [BUG:RUST-INT-SATURATE] rows_synced=99999999999999999999 silently saturated to i64::MAX=9223372036854775807
  [BUG:RUST-DATETIME] VectorGeneration::from_json ACCEPTED created_at="not-a-date" activated_at=Some("")

=== [4/4] TypeScript SDK (typescript/src/contracts.ts) ===
  [CONTROL:TS] parseRecallRecord rejected tenant_id='' (diverges from Rust/Go/Python)
  [BUG:TS-EMPTY-CHUNKER] schema-valid chunker_version="" REJECTED -> field 'chunker_version' must be a non-empty string
  [BUG:TS-UNSAFE-INT] rows_synced=9007199254740993 ACCEPTED as unsafe integer 9007199254740992 (isSafeInteger=false)
  [BUG:TS-UNSAFE-INT-1E20] rows_synced=1e20 ACCEPTED (Number.isInteger(1e20)=true, isSafeInteger=false)
  [BUG:TS-DATETIME] parseVectorGeneration ACCEPTED created_at="not-a-date" activated_at=""

TOTAL REPRODUCED GROUPS: 15
```

- **Observed vs. expected**: All four SDKs are specified to fail closed identically against `contracts/*-v1.schema.json`. Instead, Python accepts 9/9 invalid golden fixtures and silently mutates `"false"` into `True` (soft-deleting records in `SQLiteRecallStore` and corrupting `SQLiteUsageLedger`); Go zeroes omitted `confidence` to `0.0` instead of `1.0` and fails open on omitted required fields, `null`s, case-mismatched keys, and `status: ""`; Rust accepts empty optional `minLength: 1` fields and corrupts/saturates integers `> 2^53`; TypeScript rejects valid `chunker_version: ""` and accepts unsafe integers.
- **Controls**: `jsonschema.Draft202012Validator` rejected 9/9 invalid golden fixtures; Python `Envelope.from_dict` rejected 3/3 invalid envelope fixtures; Go and Rust rejected unknown fields; Rust accepted valid `chunker_version: ""`; TypeScript rejected `tenant_id: ""`.

### Suggested fix

Not tested (read-only worktree).

1. **Python (`src/norma/core/types.py`, `src/norma/core/errors.py`, `tests/test_contracts.py`)**: Add strict contract validation (and a typed `ContractValidationError(NormaError)`) to all four `from_dict` methods: verify `isinstance(data, Mapping)`, reject unknown keys, enforce required keys without silent fallback, enforce exact JSON types (rejecting `bool` where `int`/`float` is required and non-`bool` for `tombstone`/`cache_hit`, and requiring `list`/`tuple` for `evidence_refs`), check enums, bounds, `minLength: 1`, and RFC 3339 `date-time`. Update `tests/test_contracts.py` to invoke `model_cls.from_dict(case["record"])` on every invalid fixture and assert failure.
2. **Go (`go/contracts/contracts.go`)**: Parse the top-level JSON into `map[string]json.RawMessage` (verifying exact case-sensitive keys, no duplicates, no unknown keys, presence of all required fields, and rejecting `null` on non-nullable fields), apply schema defaults (`Confidence = 1.0`, `TenantID = "default"`, `Status = "ok"`, etc.) only when keys are absent, reject explicit `status: ""` and empty optional `minLength: 1` fields, and parse timestamps with `time.Parse(time.RFC3339Nano, ...)`.
3. **Rust (`rust/crates/norma-core/src/contracts.rs`, `src/json.rs`)**: Represent exact integers separately in `JsonValue` (e.g., `JsonValue::Int(i64)` / `JsonValue::Float(f64)` parsed with `str::parse::<i64>()`) so `i64` values do not lose precision or saturate via `f64`; enforce non-empty checks on optional `minLength: 1` fields; validate RFC 3339 `date-time` strings.
4. **TypeScript (`typescript/src/contracts.ts`)**: Allow empty string for `chunker_version` (matching `vector-generation-v1.schema.json:25`), switch `Number.isInteger` to `Number.isSafeInteger` in `requireInt`/`optionalInt`, and validate RFC 3339 / ISO-8601 `date-time` strings.
5. **Cross-language fixtures (`contracts/fixtures/*-v1.json`)**: Add shared golden test cases for unknown fields, omitted required zero-valued fields, `null` on non-nullable fields, `"tombstone": "false"`, minimal omitted optional defaults (including `confidence` default `1.0`), empty `chunker_version`, empty optional `minLength: 1` fields, and invalid `date-time` strings across all four test suites.

## Bug 37: Retrieval RRF, GuardedReranker, Vector Filtering, and Cross-Language fuse_channels Edge-Case Bugs

**Conditions** · Go intentionally documents a zero limit as unlimited, diverging from Python, Rust, and TypeScript

**Location**: `src/norma/retrieval/hybrid.py:81-205`, `src/norma/retrieval/rerank.py:94-179`, `src/norma/retrieval/vector.py:238-279,406-591`, `src/norma/retrieval/pg.py:331-617`, `go/retrieval/retrieval.go:58-133`, `typescript/src/retrieval.ts:48-117`

### Impact

Callers using Norma's retrieval primitives experience crashes, silent recall loss, ranking corruption, cross-namespace data exposure, and cross-language contract divergence, with no downstream recovery mechanism:

- **Uncaught crash & ranking inversion (`reciprocal_rank_fusion` / `HybridRetriever`)**: Passing `rrf_k=-1` (directly or via `HybridConfig`) raises an uncaught `ZeroDivisionError`. When documents have multiple vector chunks sharing a `parent_id`, subsequent documents have their `vector_rank` inflated by the duplicate chunk count, lowering their RRF score and inverting final search order against FTS-ranked documents.
- **Silent recall loss (`HybridRetriever.search(filter_ids=...)`)**: Passing document-level `filter_ids` drops all chunked vectors (`record_id != parent_id`), emptying vector-only queries and removing the semantic signal from hybrid queries. On the FTS side, post-filtering after `limit * candidate_multiplier` permanently starves allowed documents whenever enough higher-ranked unscoped documents match the query.
- **Broken fail-open & `preserve_pool` guarantees (`GuardedReranker`)**: A `Reranker` implementation that mutates its input `candidates` list in place (clearing, reversing, or appending) corrupts `GuardedReranker`'s fallback order, drops all results on fallback, silently drops unscored tail items under `preserve_pool=True`, or crashes fail-open recovery with an unhandled `KeyError`.
- **Non-finite score poisoning & cross-namespace vector leakage (`SQLiteVectorBackend`, `PgVectorBackend`)**: Under `dot` and `l2` metrics, `NaN`/`Inf` vectors are accepted on upsert and query—allowing `+inf` vectors to hijack rank `#1` (`score=inf`), causing `NaN` queries to silently return `[]` (or emit invalid pgvector literals `"[nan,1]"` / `"[inf,1]"` to PostgreSQL). Passing another namespace's `generation_id` alongside `namespace="tenant-public"` returns vectors belonging to `"tenant-secret"`.
- **TypeScript crash & silent metadata loss (`fuseChannels`)**: Channel names matching `Object.prototype` properties (`"toString"`, `"__proto__"`, `"constructor"`, etc.) throw `NormaError` under default weights; with an explicit `"__proto__"` weight, `channelRanks` and `channelContributions` are silently dropped as `{}`.
- **Cross-language parity divergence (`go/retrieval.FuseChannels`)**: Passing `limit=0` returns all hits in Go instead of `[]` as in Python, Rust, and TypeScript (note: Go intentionally documents `0 means unlimited` in `go/retrieval/retrieval.go:68` and asserts it in `go/retrieval/retrieval_test.go:50-61`, creating a cross-language contract mismatch for callers sharing `limit=0`).

### Trigger scenario

All triggers operate strictly through Norma's public APIs:

1. **RRF `ZeroDivisionError`**: Call `reciprocal_rank_fusion([FullTextHit(doc_id="d1", score=1.0)], [], rrf_k=-1)` or `HybridRetriever(fts=fts, config=HybridConfig(rrf_k=-1)).search("alpha")`.
2. **Multi-chunk rank inflation**: Call `reciprocal_rank_fusion(fts_hits, vec_hits, rrf_k=60)` where `vec_hits` contains 10 chunks with `parent_id="doc-a"` ahead of 1 chunk with `parent_id="doc-b"`, while `fts_hits` ranks `doc-c` at position 4. `doc-b` receives `vector_rank=11` (`1/71`) instead of `2` (`1/62`), falling behind `doc-c` (`1/64`).
3. **`filter_ids` chunk drop & FTS starvation**:
   - Index FTS doc `doc-a` and chunk vector `VectorRecord(record_id="doc-a#chunk0", parent_id="doc-a", values=(1.0, 0.0))`, then call `HybridRetriever(fts=fts, vector=vec).search("hybrid", query_vector=(1.0, 0.0), model_id="m1", filter_ids={"doc-a"})` (or with `query_text=""`).
   - Index 10 high-BM25 docs (`noise-00`..`noise-09`) and 1 lower-BM25 doc (`allowed-doc`) matching `"sqlite"`, then call `HybridRetriever(fts=fts, config=HybridConfig(candidate_multiplier=2)).search("sqlite", filter_ids={"allowed-doc"}, limit=2)`.
4. **Mutable pool in `GuardedReranker`**: Wrap a `Reranker` whose `score(query, candidates)` calls `candidates.clear()`, `candidates.reverse()`, or `candidates.append(extra)` before raising or returning partial scores, then call `GuardedReranker(reranker, fallback_on_error=True, preserve_pool=True).rerank("q", base_cands)`.
5. **Vector `NaN`/`Inf` & cross-namespace leak**:
   - Create a `dot` or `l2` generation on `SQLiteVectorBackend` or `PgVectorBackend`, upsert `(math.inf, 0.0)` and `(math.nan, 0.0)`, then query `(1.0, 0.0)` and `(math.nan, 1.0)`.
   - Create and populate a generation in `namespace="tenant-secret"`, then call `search((1.0, 0.0), model_id="m1", namespace="tenant-public", generation_id=gen_secret.generation_id)`.
6. **TypeScript prototype keys & Go `limit=0`**:
   - In TypeScript: call `fuseChannels({ toString: ["doc-a"] })`, `fuseChannels(JSON.parse('{"__proto__": ["doc-a"]}'))`, and `fuseChannels(JSON.parse('{"__proto__": ["doc-a"]}'), { weights: JSON.parse('{"__proto__": 1.0}') })`.
   - In Go: call `retrieval.FuseChannels(channels, nil, 60, 0)`.

### Root cause

- **`src/norma/retrieval/hybrid.py:71-135`**: Neither `HybridConfig` nor `reciprocal_rank_fusion` validates `rrf_k >= 1` or finite non-negative weights (unlike `fuse_channels` at lines 36–49), allowing `rrf_k + rank == 0` at lines 104 and 110. Lines 101 and 106 use raw `enumerate(..., start=1)` so skipped duplicate `doc_id` / `parent_id` entries still increment `rank` (unlike `fuse_channels` line 52 which deduplicates first).
- **`src/norma/retrieval/hybrid.py:169-196`**, **`src/norma/retrieval/vector.py:522-533`**, **`src/norma/retrieval/pg.py:542-583`**: `HybridRetriever.search` applies `filter_ids` to FTS only after truncating to `pool_limit` (`limit * candidate_multiplier`), and passes document-level `filter_ids` directly to `vector.search`, whose SQL filters only `record_id IN (...)` / `record_id = ANY(%s)` without matching `parent_id`.
- **`src/norma/retrieval/rerank.py:94-179`**: `GuardedReranker.rerank` passes its internal mutable `pool` list directly to `self._reranker.score(query, pool)` at line 111, then iterates the same `pool` reference in `_fallback` (line 130/168) and `preserve_pool` (line 141), trusting its contents to match the pre-call `base_ranks` and `by_id` dicts.
- **`src/norma/retrieval/vector.py:422-542`** & **`src/norma/retrieval/pg.py:447-525`**: Only `gen.metric == "cosine"` runs `normalize_unit_vector(...)`; `dot` and `l2` execute `tuple(float(v) for v in ...)` with no `math.isfinite` or boolean checks. In `search(...)`, when `generation_id is not None`, both backends load `self._get_generation(generation_id)` without checking `gen.namespace == namespace` or filtering vectors by `namespace`.
- **`typescript/src/retrieval.ts:61-96`**: Line 67 evaluates `weights[channelName] ?? 1.0` on a plain object inheriting `Object.prototype`, resolving prototype keys (`toString`, `__proto__`, etc.) to functions/objects that fail `Number.isFinite(weight)`. Lines 86–95 initialize `ranks = {}` / `contribs = {}` and assign `ranks[channelName] = rank`, invoking the `__proto__` setter instead of defining an own property.
- **`go/retrieval/retrieval.go:67-131`**: `FuseChannels` uses non-pointer `limit int` with `0` as "unlimited" (`if limit > 0 && len(fused) > limit`), returning all hits on `limit=0`, whereas Python (`hybrid.py:38-39`), Rust (`retrieval.rs:69-71`), and TypeScript (`retrieval.ts:57-59`) return `[]`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

- **Test file**: `repro/test_bugCR-D-35_retrieval.py`
- **Method**: Level 0 (`Public API` — zero source modifications; exercises Python `SQLiteFullTextBackend`, `SQLiteVectorBackend`, `PgVectorBackend` via offline recording backend matching `tests/test_sqlite_vec_and_pg.py`, `HybridRetriever`, `reciprocal_rank_fusion`, `GuardedReranker`, Go `retrieval.FuseChannels`, and TypeScript `fuseChannels`).
- **Command**:
  ```bash
  timeout -k 10s 2m .venv/bin/python \
    repro/test_bugCR-D-35_retrieval.py < /dev/null
  ```
- **Decisive verbatim output** (full log in Bug 37.log (`repro/CR-D-35.log`)):
  ```text
  === [1A] reciprocal_rank_fusion(rrf_k=-1) ZeroDivisionError ===
  CONTROL fuse_channels(rrf_k=-1) -> ValueError: rrf_k must be a positive integer
  BUG_TRIGGERED direct reciprocal_rank_fusion(rrf_k=-1) -> ZeroDivisionError: float division by zero
  BUG_TRIGGERED HybridRetriever(HybridConfig(rrf_k=-1)).search -> ZeroDivisionError: float division by zero

  === [1B] reciprocal_rank_fusion multi-chunk parent_id rank inflation ===
  CONTROL (1 chunk for doc-a): doc-b vector_rank=2 score=0.016129 > doc-c score=0.015625; order=['doc-a', 'fts-1', 'doc-b', 'fts-2', 'fts-3', 'doc-c']
  BUG_TRIGGERED (10 chunks for doc-a): doc-b vector_rank=11 (expected 2), score=0.014085 < doc-c score=0.015625; INVERTED order=['doc-a', 'fts-1', 'fts-2', 'fts-3', 'doc-c', 'doc-b']

  === [2A & 2B] HybridRetriever.search(filter_ids=...) drops chunks & starves FTS ===
  CONTROL (no filter_ids): doc-a fts_rank=1, vector_rank=1
  BUG_TRIGGERED [2A hybrid filter_ids={'doc-a'}]: doc-a fts_rank=1, vector_rank=None (chunk vector dropped!)
  BUG_TRIGGERED [2A vector-only filter_ids={'doc-a'}]: hits=[] (expected ['doc-a'])
  CONTROL [2B]: fts.search('sqlite', limit=20) finds allowed-doc at rank 11/11
  BUG_TRIGGERED [2B]: HybridRetriever.search('sqlite', filter_ids={'allowed-doc'}, limit=2) returned [] (FTS starved by pool_limit=4!)

  === [3] GuardedReranker passes mutable pool list ===
  BUG_TRIGGERED [3a clear+raise]: degraded=True, results=() (expected ['d1', 'd2'])
  BUG_TRIGGERED [3b reverse+raise]: fallback order=['d2', 'd1'] (expected ['d1', 'd2'])
  BUG_TRIGGERED [3c append+raise]: fail-open fallback crashed with unhandled KeyError: 'injected'
  BUG_TRIGGERED [3d clear+partial]: preserve_pool=True returned ['d1'] (dropped 'd2'!)

  === [4A & 4B] SQLiteVectorBackend & PgVectorBackend NaN/Inf + Cross-Namespace Leak ===
  CONTROL [4A cosine]: rejected NaN with VectorValidationError: vector elements must be finite
  BUG_TRIGGERED [4A SQLite dot upsert/search]: top hit=poison-inf score=inf (Inf vector accepted and hijacked rank #1)
  BUG_TRIGGERED [4A SQLite dot NaN query]: returned [] silently (expected VectorValidationError)
  BUG_TRIGGERED [4A SQLite l2 NaN/Inf upsert + NaN query]: accepted NaN/Inf upsert and NaN query silently returned []
  CONTROL [4B SQLite active_generation]: tenant-public search -> []
  BUG_TRIGGERED [4B SQLite cross-namespace]: search(namespace='tenant-public', generation_id='gen-5a4e020eb82c') leaked record_id='secret-doc', namespace='tenant-secret'
  BUG_TRIGGERED [4A PG dot upsert]: accepted NaN/Inf and emitted pgvector SQL params ['[nan,1]', '[inf,1]']
  BUG_TRIGGERED [4A+4B PG search]: namespace='tenant-public' + generation_id='gen-pg-secret' + NaN query emitted params=('[nan,1]', 'gen-pg-secret', -1.0, 10) and leaked record_id='pg-secret-doc', namespace='tenant-secret'

  === [5] Cross-language fuse_channels(limit=0) parity (Python vs TS vs Go) ===
  PYTHON fuse_channels(..., limit=0) -> [] (len=0)
  BUG_TRIGGERED [5 Go FuseChannels(limit=0)]: returned ['doc-a', 'doc-b', 'doc-c'] (len=3) instead of [] (diverges from Python/Rust/TS; note go/retrieval/retrieval.go:68 documents 0=unlimited)

  === [6] TypeScript fuseChannels prototype-key lookup crash & metadata loss ===
  CONTROL [6 Python]: fuse_channels({'toString': ['doc-a'], '__proto__': ['doc-b']}) -> [('doc-a', {'toString': 1}), ('doc-b', {'__proto__': 1})]
  TS fuseChannels(..., { limit: 0 }) -> []
  BUG_TRIGGERED [6a TS 'toString']: threw NormaError: invalid weight for channel 'toString': function toString() { [native code] }
  BUG_TRIGGERED [6b TS '__proto__' default weights]: threw NormaError: invalid weight for channel '__proto__': [object Object]
  BUG_TRIGGERED [6c TS '__proto__' explicit weight]: score=0.016393, channelRanksKeys=[], channelContribsKeys=[] (silently lost!)

  ALL CR-D-35 LEVEL-0 REPRODUCTIONS CONFIRMED.
  ```
- **Observed vs. expected**: Every case violated the documented/expected behavior while its corresponding control (`fuse_channels(rrf_k=-1)`, single-chunk `doc-a`, unfiltered `HybridRetriever`, `fts.search`, `cosine` NaN validation, active-generation namespace isolation, Python prototype channel names, Python/TS `limit=0`) behaved as expected.

### Suggested fix

Not tested (read-only worktree). Narrow corrections per component:

1. **`src/norma/retrieval/hybrid.py`**:
   - Validate `rrf_k >= 1` (rejecting `bool`/non-int) and finite non-negative `fts_weight`/`vector_weight` in both `HybridConfig.__post_init__` and `reciprocal_rank_fusion`.
   - Maintain independent 1-based dense counters (`fts_rank`, `vec_rank`) incremented only when adding a previously unseen `doc_id` / `parent_id` key.
   - Push `filter_ids` into `FullTextBackend.search` (with SQL `AND f.doc_id IN (...)` / `ANY(%s)`), or expand/paginate when a custom backend lacks `filter_ids`.
2. **`src/norma/retrieval/vector.py` & `src/norma/retrieval/pg.py`**:
   - Match `filter_ids` against `(record_id IN (...) OR parent_id IN (...))` (and `= ANY(%s)` in PG), leveraging the existing `idx_norma_vec_gen_parent` index.
   - Extract a shared finite-vector validation helper rejecting booleans and non-finite (`NaN`/`Inf`) floats for all metrics (`cosine`, `dot`, `l2`) on both `upsert_vectors` and `search`, and validate `metric in ("cosine", "dot", "l2")` in `create_generation`.
   - In `search(..., generation_id=...)`, verify `gen.namespace == namespace` (returning `[]` or raising `VectorValidationError` on mismatch) and scope vector rows to `namespace`.
3. **`src/norma/retrieval/rerank.py`**:
   - Store `pool_tuple = tuple(pool)` and pass `pool_tuple` to `self._reranker.score(query, pool_tuple)` so no reranker can mutate the internal pool.
4. **`typescript/src/retrieval.ts`**:
   - Use `Object.hasOwn(weights, channelName) ? weights[channelName] : 1.0` for weight lookup, and use `Object.create(null)` (or `Object.defineProperty`) when populating `channelRanks` and `channelContributions`.
5. **`go/retrieval/retrieval.go`**:
   - Either align with Python/Rust/TypeScript via an explicit optional limit (`*int` or options struct where `nil` = unlimited and `0` = empty slice) or explicitly document the Go sentinel divergence in `contracts/README.md`.

## Bug 38: SQLite sqlite-vec Read Write-Lock/Rebuild Breakage and PgVector HNSW Index/CONCURRENTLY Failures

**Conditions** · SQLite issues require the optional vector extension; a query ordering error also forces full-scan fallback

**Location**: `src/norma/retrieval/vector.py:139-143,448-466,513-520,683-737`, `src/norma/storage/sqlite.py:434-545`, `src/norma/retrieval/pg.py:533-561,619-653`, `src/norma/storage/postgres.py:137-143,168-177`

### Impact

When the optional `sqlite-vec` extension is installed (the default `prefer_sqlite_vec=True` path), callers of `SQLiteVectorBackend` and `HybridRetriever` experience four concrete failures on normal public API operations:

1. **Permanent write breakage after `SQLiteBackend.atomic_rebuild()` (observed live)**: Every subsequent `SQLiteVectorBackend.upsert_vectors()` call crashes permanently with `sqlite3.OperationalError: no such module: vec0` and rolls back, while `acceleration_tier` still reports `"sqlite-vec"` and `capabilities().supports_ann_index` remains `True`. The instance never recovers on its own.
2. **Read-only search acquires a `BEGIN IMMEDIATE` write lock (observed live)**:
   - Concurrent WAL readers calling `SQLiteVectorBackend.search()` or `HybridRetriever.search()` serialize behind any active in-process `SQLiteBackend.transaction()` for the writer's full duration (`0.251s` vs `0.0002s` without `sqlite-vec`), defeating WAL reader-pool concurrency.
   - When an external SQLite connection holds a write transaction, read-only `search()` stalls for the entire `busy_timeout_ms` (`0.251s` vs `0.0001s` without `sqlite-vec`) before failing `BEGIN IMMEDIATE` and falling back to full scan.
   - Opening `SQLiteVectorBackend` on a `SQLiteConfig(read_only=True)` backend fails immediately in `__init__` with `sqlite3.OperationalError: attempt to write a readonly database`.
3. **Deadline overruns in `sqlite-vec` search (observed live)**: `_search_vec0()` neither accepts nor checks `deadline_seconds`. Under a concurrent writer holding `transaction()` for `0.25s`, `HybridRetriever.search(..., deadline_seconds=0.05)` stalls `0.25s` (5× over budget) inside `_search_vec0()`, and on an empty active generation returns `[]` without raising `QueryBudgetExceededError`. (On non-empty generations with `sqlite-vec v0.1.9`, an interacting SQL error in `_search_vec0()` — `Only a single 'ORDER BY distance' clause is allowed on vec0 KNN queries` — forces fallback to L0, where L0 raises `QueryBudgetExceededError` only *after* `_search_vec0()` has already overrun the deadline.)
4. **Unused `L2` `vec0` virtual tables built for `metric="dot"` (observed live)**: Every `upsert_vectors()` on a `metric="dot"` generation creates a `distance_metric=L2` `vec0` virtual table (plus 4 shadow tables) and performs per-row `DELETE`/`INSERT` writes that `search()` never reads (`gen.metric in ("cosine", "l2")`).

Additionally, in `PgVectorBackend` (statically/contract-verified; live PostgreSQL + `pgvector` server execution is environment-limited here because `psycopg` and `pgvector` are not installed):
5. **`PgVectorBackend.create_hnsw_index(concurrently=True)` fails on PostgreSQL**: `CREATE INDEX CONCURRENTLY` is sent through `PostgresBackend.execute()`, which uses `psycopg` with default `autocommit=False` (implicit transaction block + `conn.commit()`), causing PostgreSQL to reject the DDL with `ActiveSqlTransaction: CREATE INDEX CONCURRENTLY cannot run inside a transaction block`.
6. **`PgVectorBackend.search()` prevents HNSW index usage**: The query orders `DESC` on a transformed expression (`1.0 - (embedding <=> %s::vector)`, `-(embedding <#> %s::vector)`, or `-(embedding <-> %s::vector)`) wrapped in a subquery, which PostgreSQL's planner cannot match to an HNSW operator-class KNN index scan.

### Trigger scenario

Prerequisites for the live SQLite failures: `sqlite-vec` installed (tested with `sqlite-vec v0.1.9` on SQLite `3.50.4`), `SQLiteVectorBackend(db, prefer_sqlite_vec=True)` (default).

1. **Post-rebuild `upsert_vectors()` crash**:
   1. Open a file-backed `SQLiteBackend(db_path)` and construct `vec = SQLiteVectorBackend(db)`.
   2. Create a generation `g1`, upsert vectors, and activate `g1`.
   3. Call `db.atomic_rebuild(populate_fn)` preserving the vector tables.
   4. Call `vec.upsert_vectors("g1", [...])` → raises `sqlite3.OperationalError: no such module: vec0` on every subsequent call.
2. **Write-lock contention & read-only failure**:
   1. Hold `with db.transaction():` in a writer thread (or `BEGIN IMMEDIATE` in another SQLite connection) while a reader calls `vec.search(...)` or `HybridRetriever(vector=vec).search(...)` → reader blocks for the writer's duration or `busy_timeout_ms`.
   2. Reopen the database with `SQLiteBackend(SQLiteConfig(path=db_path, read_only=True))` and call `SQLiteVectorBackend(ro_db)` → raises `sqlite3.OperationalError: attempt to write a readonly database`.
3. **Deadline overrun**:
   1. Hold `with db.transaction():` for `0.25s` while calling `HybridRetriever(vector=vec).search(..., deadline_seconds=0.05)` on an empty active generation (or non-empty generation) → stalls `~0.25s` inside `_search_vec0()`; empty generation returns `[]` with no `QueryBudgetExceededError`.
4. **Unused `dot` `vec0` table**:
   1. Create a generation with `metric="dot"` and call `vec.upsert_vectors(...)` → creates and populates `__norma_vec0_*` with `distance_metric=L2`, which `vec.search()` never queries.
5. **PgVector HNSW / `CONCURRENTLY`**:
   1. On PostgreSQL + `pgvector`, call `PgVectorBackend.create_hnsw_index(metric="cosine", concurrently=True)` or `PgVectorBackend.search(..., model_id="m1")`.

### Root cause

- **Missing extension reload after `atomic_rebuild()`**: `SQLiteVectorBackend.__init__` (`src/norma/retrieval/vector.py:138-141`) loads `sqlite-vec` once into `self._backend`'s initial writer connection and caches `self._has_sqlite_vec = True`. When `SQLiteBackend.atomic_rebuild()` (`src/norma/storage/sqlite.py:477-534`) closes all handles and reopens fresh connections via `_open_raw_connection()`, `sqlite-vec` is never reloaded. `upsert_vectors()` (`src/norma/retrieval/vector.py:448-466`) unconditionally executes `CREATE VIRTUAL TABLE IF NOT EXISTS ... USING vec0(...)` with no reload or guard, causing `no such module: vec0`.
- **Write lock on read-only search**: `_search_vec0()` (`src/norma/retrieval/vector.py:694`) wraps its `SELECT` in `with self._backend.transaction() as conn:`, which acquires `self._writer_lock` and executes `BEGIN IMMEDIATE` (`src/norma/storage/sqlite.py:313-317`). `SQLiteVectorBackend.__init__` (`src/norma/retrieval/vector.py:140-143`) also executes `transaction()` and `_ensure_tables()` unconditionally, rejecting `read_only=True` backends.
- **Unchecked `deadline_seconds` in `_search_vec0()`**: `search()` computes `deadline` at `src/norma/retrieval/vector.py:513` and checks it only before calling `_search_vec0()` (`src/norma/retrieval/vector.py:517-520`), never passing `deadline` into `_search_vec0()` (`src/norma/retrieval/vector.py:683-737`). Furthermore, `_search_vec0()` uses `ORDER BY v.distance ASC, v.record_id ASC` (`src/norma/retrieval/vector.py:714`), which `sqlite-vec v0.1.9` rejects (`Only a single 'ORDER BY distance' clause is allowed on vec0 KNN queries`), causing `_search_vec0()` to always fall back to L0 after paying the write-lock wait.
- **Dead `L2` `vec0` table for `metric="dot"`**: `upsert_vectors()` (`src/norma/retrieval/vector.py:448-450`) checks only `if self._has_sqlite_vec:` and defaults non-cosine metrics to `distance_metric = "L2"`, whereas `search()` (`src/norma/retrieval/vector.py:517`) restricts `vec0` queries to `gen.metric in ("cosine", "l2")`.
- **PgVector HNSW search and `CONCURRENTLY` DDL**: `PgVectorBackend.search()` (`src/norma/retrieval/pg.py:534-558`) aliases `1.0 - (embedding <=> %s::vector) AS score` (and negated `<#>`/`<->`) inside a subquery and sorts `ORDER BY score DESC, record_id ASC`, preventing HNSW KNN index scans. `create_hnsw_index(concurrently=True)` (`src/norma/retrieval/pg.py:644-652`) calls `self._backend.execute(...)`, while `PostgresBackend.__init__` (`src/norma/storage/postgres.py:137-143`) creates `psycopg_pool.ConnectionPool` without `autocommit=True` and `execute()` (`src/norma/storage/postgres.py:168-177`) runs `cur.execute(sql, params)` + `conn.commit()` inside a transaction block.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test path**: `repro/test_bugCR-D-36_sqlite_vec_and_pgvector.py`
- **Method**: Level 0 (`Public API`, zero source modifications, real `sqlite-vec v0.1.9` on SQLite `3.50.4`; static/contract verification for `PgVectorBackend` SQL and `PostgresBackend.execute()`).
- **Exact command**:
```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src \
  timeout -k 10s 60s .venv/bin/python \
  repro/test_bugCR-D-36_sqlite_vec_and_pgvector.py \
  < /dev/null 2>&1 | tee repro/CR-D-36.log
```
- **Decisive verbatim output** (full log at Bug 38.log (`repro/CR-D-36.log`)):
```text
=== TEST 1: atomic_rebuild() permanently breaks sqlite-vec upsert_vectors() ===
[BEFORE rebuild] acceleration_tier=sqlite-vec, hits=['v1']
[AFTER rebuild]  acceleration_tier=sqlite-vec (still reports sqlite-vec active on reopened connection)
[BUG TRIGGERED]  attempt 1 upsert_vectors() raised OperationalError: no such module: vec0
[BUG TRIGGERED]  attempt 2 upsert_vectors() raised OperationalError: no such module: vec0
[CONTROL]        prefer_sqlite_vec=False upsert_vectors() after rebuild returned 1

=== TEST 2: sqlite-vec read-only DB failure & BEGIN IMMEDIATE write-lock contention ===
[BUG TRIGGERED]  same-process writer held tx 0.25s; sqlite-vec search() blocked for 0.251s (hits=['a'])
[CONTROL]        prefer_sqlite_vec=False search() while writer held tx took 0.0002s (hits=['a'])
[BUG TRIGGERED]  external writer held BEGIN IMMEDIATE; sqlite-vec search() stalled 0.251s (>= busy_timeout 0.25s) due to BEGIN IMMEDIATE write lock (hits=['a'])
[CONTROL]        prefer_sqlite_vec=False search() under external write lock took 0.0001s (hits=['a'])
[BUG TRIGGERED]  SQLiteVectorBackend(read_only=True) failed in __init__: attempt to write a readonly database

=== TEST 3: sqlite-vec deadline_seconds handling & interacting vec0 ORDER BY failure ===
[INTERACTING BUG] _search_vec0 SQL fails on sqlite-vec: Only a single 'ORDER BY distance' clause is allowed on vec0 KNN queries
[DEADLINE OVERRUN] non-empty gen HybridRetriever.search(deadline_seconds=0.05) stalled 0.251s (5x over budget) in _search_vec0 before L0 fallback raised QueryBudgetExceededError=True ('vector search exceeded deadline before scoring')
[BUG TRIGGERED]  empty-gen HybridRetriever.search(deadline_seconds=0.05) stalled 0.250s (5x over budget) and returned [] WITHOUT raising QueryBudgetExceededError

=== TEST 4: metric='dot' builds and populates an unused distance_metric=L2 vec0 table ===
[BUG TRIGGERED]  metric='dot' created 5 vec0 tables/shadows; DDL: 'CREATE VIRTUAL TABLE __norma_vec0_5fe02c8cddc3521f USING vec0(\n                        record_id TEXT PRIMARY KEY,\n                        embedding FLOAT[2] distance_metric=L2\n                    )'
[BUG TRIGGERED]  unused vec0 table __norma_vec0_5fe02c8cddc3521f populated with 2 rows (distance_metric=L2)
[PROOF UNUSED]   after emptying __norma_vec0_5fe02c8cddc3521f, dot search() still returns [('big', 10.0), ('unit', 1.0)]

=== TEST 5: PgVectorBackend SQL & PostgresBackend.execute() transaction-block verification ===
[PG SEARCH SQL]
SELECT record_id, namespace, parent_id, version, metadata_json, score
                FROM (
                    SELECT
                        record_id, namespace, parent_id, version, metadata_json,
                        1.0 - (embedding <=> %s::vector) AS score
                    FROM norma_repro.__norma_vectors
                    WHERE generation_id = %s 
                ) AS scored
                WHERE score >= %s
                ORDER BY score DESC, record_id ASC
                LIMIT %s
[PG HNSW SQL]
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_norma_vec_hnsw_cosine
            ON norma_repro.__norma_vectors
            USING hnsw (embedding vector_cosine_ops)
            WITH (m = 16, ef_construction = 64)
[PG TX CHECK]    PostgresBackend.__init__ omits autocommit=True and execute() calls cur.execute() + conn.commit() (runs inside transaction block; PG rejects CREATE INDEX CONCURRENTLY)

SUMMARY: Public API live SQLite sqlite-vec defects reproduced 5/5 trials; PgVector SQL/transaction defects verified statically.
```
- **Observed vs. expected**:
  - Expected: `upsert_vectors()` continues working after `atomic_rebuild()`; read-only `search()` runs on pooled WAL readers without taking a write lock and works on `read_only=True` DBs; `deadline_seconds` is enforced inside `_search_vec0()`; `metric="dot"` does not build an unused `L2` `vec0` table; `PgVectorBackend.search()` orders ascending on the raw pgvector distance operator so HNSW indexes can be used; `create_hnsw_index(concurrently=True)` runs in autocommit mode outside a transaction block.
  - Observed: All four SQLite `sqlite-vec` defects manifest deterministically across 5/5 trials on live `sqlite-vec`; both `PgVectorBackend` SQL/transaction defects are confirmed in emitted SQL and `PostgresBackend.execute()`.
- **Negative controls**:
  - `prefer_sqlite_vec=False`: `upsert_vectors()` succeeds after `atomic_rebuild()` (returns `1`); concurrent `search()` during an active in-process writer transaction completes in `0.0002s` (not blocked); `search()` under an external `BEGIN IMMEDIATE` write lock completes in `0.0001s` (not stalled).

### Suggested fix

Not tested (read-only worktree). Narrow fixes:

1. **Extension lifecycle on `SQLiteBackend` + read-only safety**: Support connection-init hooks on `SQLiteBackend` (invoked on `_writer`, pooled readers, and reopened handles inside `atomic_rebuild()`) so `sqlite-vec` is loaded on every connection (writer and readers) and automatically reloaded after rebuilds. Skip `_ensure_tables()` / write transactions when the backend is `read_only=True`.
2. **Lock-free `vec0` reads & `deadline_seconds` enforcement**: Execute `_search_vec0()` via the WAL reader pool (`self._backend.query(...)` or a pooled reader helper) instead of `self._backend.transaction()`. Pass `deadline` into `_search_vec0()`, enforce it before/after the query (and via `conn.set_progress_handler` where appropriate), and remove the secondary `, v.record_id ASC` from the `vec0` `ORDER BY` (tie-breaking in Python, which lines 736 already do) so `sqlite-vec` executes the KNN query.
3. **Skip `vec0` for `metric="dot"`**: Guard the `vec0` creation/upsert block in `upsert_vectors()` with `if self._has_sqlite_vec and gen.metric in ("cosine", "l2"):` to match `search()`.
4. **PgVector HNSW scan & `CONCURRENTLY` autocommit**: Order by the raw distance operator ascending (`ORDER BY embedding <=> %s::vector ASC LIMIT %s`, or `<#>`/`<->` respectively) and compute similarity/apply `min_score` and tie-breaking around or outside the KNN scan (note also that pgvector HNSW requires fixed-dimension `vector(N)` columns or cast expression indexes). Add an autocommit execution path on `PostgresBackend` (e.g., `execute_autocommit()` using `conn.set_autocommit(True)`) and use it for `CREATE INDEX CONCURRENTLY`.

## Bug 39: BlobStore list_hashes Accepts Trailing Newline, Uppercase Hex, and Misplaced Shards Breaking verify_all

**Conditions** · Requires externally placed files inside the blob directory; trailing-newline and uppercase issues vary by language

**Location**: `src/norma/blobs/store.py:16,227-246`; `go/blobs/store.go:231-279`; `rust/crates/norma-core/src/blobs.rs:450-491`; `typescript/src/blobs.ts:226-256`

### Impact

Any caller auditing or enumerating a `ContentAddressedBlobStore` via `verify_all()` (`VerifyAll()` / `verifyAll()`) or `list_hashes()` (`ListHashes()` / `listHashes()`) suffers permanent, unmasked failures whenever the on-disk `objects/` directory contains a stray or externally placed 64-hex filename in the wrong 2-character subdirectory, a trailing-newline filename, or (in Rust) an uppercase/whitespace-padded hex filename:

- **Store-wide integrity verification aborts across all four languages**: A single 64-hex file inside a mismatched 2-character directory (e.g., `objects/aa/bb00...` or a 2-character backup directory `objects/bk/<sha256>`) causes `verify_all()` to fail with an unhandled `FileNotFoundError` (Python), `os.ErrNotExist` (Go), `NormaError::Io(NotFound)` (Rust), or `ENOENT` (TypeScript), preventing verification of every healthy blob in the store.
- **False corruption reported for intact blobs (Python and Rust)**:
  - In Python and Rust, a stray file `objects/<aa>/<sha>\n` alongside a valid blob `objects/<aa>/<sha>` causes `verify_all()` to hash the valid canonical blob and report `"<sha>\n"` as corrupted; without the canonical blob, `verify_all()` crashes with not-found.
  - In Rust, an uppercase hex filename `objects/<aa>/<UPPERCASE_SHA>` alongside a valid lowercase blob causes `verify_all()` to report the uppercase digest as corrupted (and on case-insensitive filesystems such as macOS APFS or Windows NTFS, an uppercase blob file alone triggers the same false corruption); without a lowercase counterpart on Linux, `verify_all()` crashes with `NotFound`.
- **Broken `list_hashes()` invariants**: `list_hashes()` returns digests for which `exists(d)` is `false` and `get(d)` fails, emits duplicate digests when a misplaced copy coexists with the canonical blob, and violates its documented sorted-order guarantee in Python and TypeScript.
- **Recovery**: The store does not self-heal; every subsequent `list_hashes()` and `verify_all()` call reproduces the failure until the offending file is manually removed from disk.

### Trigger scenario

1. Initialize `ContentAddressedBlobStore` on a local directory `root` (Python, Go, Rust, or TypeScript) and store a valid blob via `put(b"healthy blob")` (digest `8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966` at `objects/8e/8e9b12fd...`).
2. One of the following on-disk entries exists under `root/objects/` (e.g., from manual recovery, backup subdirectories with 2-character names, shell scripting, or cross-platform/case-insensitive filesystem sync):
   - **Misplaced shard (all 4 languages)**: `objects/aa/bb00000000000000000000000000000000000000000000000000000000000000` (prefix `bb` != shard `aa`).
   - **Trailing newline (Python and Rust)**: `objects/8e/8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966\n`.
   - **Uppercase hex (Rust)**: `objects/8e/8E9B12FD9092329CFEFDEEE84EA59F8188D0BA608DC21014BF001594E6021966`.
3. Call `list_hashes()` followed by `verify_all()` (`ListHashes()`/`VerifyAll()` in Go, `listHashes()`/`verifyAll()` in TypeScript).

### Root cause

`verify_all()` assumes every string emitted by `list_hashes()` is a canonical lowercase 64-hex digest stored at `path_for(digest)` (`objects/<digest[:2]>/<digest>`), and checks `sha256_file(path_for(digest)) != digest` without catching missing-file errors. However, `list_hashes()` fails to enforce those invariants when scanning `objects/`:

1. **Missing shard-prefix check (all 4 languages)**:
   - Python (`src/norma/blobs/store.py:227-246`): checks `len(shard.name) != 2` and `_SHA256_RE.match(entry.name)` without checking `entry.name[:2] == shard.name`. Because it concatenates per-shard listings without a final sort, misplaced entries also break sorted order.
   - Go (`go/blobs/store.go:231-279`): checks `len(shard.Name()) != 2` and `sha256Re.MatchString(entry.Name())` without checking `strings.HasPrefix(entry.Name(), shard.Name())`.
   - Rust (`rust/crates/norma-core/src/blobs.rs:450-491`): checks `shard_name.len() != 2` and `validate_sha256(name).is_ok()` without checking `name.starts_with(shard_name)`.
   - TypeScript (`typescript/src/blobs.ts:226-256`): checks `shard.length !== 2` and `SHA256_RE.test(entry)` without checking `entry.slice(0, 2) === shard`.
2. **Python `$` matches before trailing newline**:
   - In `src/norma/blobs/store.py:16`, `_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")` uses `$` instead of `\Z` (or `fullmatch`). In Python's `re` module, `$` matches immediately before a trailing `\n`. `list_hashes()` appends the raw 65-character `entry.name` (`"<64-hex>\n"`). `verify_all()` then passes it to `path_for()`, whose `_validate_sha256()` strips whitespace and resolves `objects/<aa>/<64-hex>`, hashing the valid file to 64-character `actual` and finding `actual != digest` (or raising `FileNotFoundError` if the canonical file is absent).
3. **Rust accepts whitespace/uppercase via `validate_sha256()` and pushes raw filename**:
   - In `rust/crates/norma-core/src/blobs.rs:239-251` and `rust/crates/norma-core/src/blobs.rs:470-472`, `list_hashes()` calls `validate_sha256(name).is_ok()`, which trims whitespace and lowercases ASCII hex, then pushes the un-normalized raw `name.to_string()`. `verify_all()` normalizes `path_for(&digest)` to lowercase/trimmed, hashes the canonical file to lowercase `actual`, and compares `actual != digest` against the un-normalized string, causing false corruption or `Io(NotFound)`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/1 |

- **Test file**: `repro/test_bugCR-D-37_blobstore_list_hashes.py`
- **Source modification**: None (executed against unmodified read-only checkout).
- **Exact command**:
  ```bash
  set -o pipefail && timeout -k 10s 180s .venv/bin/python -B repro/test_bugCR-D-37_blobstore_list_hashes.py < /dev/null | tee confirmation/CR-D-37/repro.log
  ```
- **Decisive captured output lines** (full log at `confirmation/CR-D-37/repro.log`):
  - **Python** (misplaced shard, duplicate/unsorted listing, trailing newline false corruption and crash):
    ```json
    "misplaced_shard": {
      "healthy_sha": "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
      "list_hashes": [
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
        "bb00000000000000000000000000000000000000000000000000000000000000"
      ],
      "exists_misplaced": false,
      "verify_all": "EXCEPTION:FileNotFoundError: [Errno 2] No such file or directory: '<local-path>'"
    },
    "misplaced_duplicate_unsorted": {
      "list_hashes": [
        "d14eccd7caab56bb1b0042546d728172943278dedbb869603a0be39dd3b5d9e6",
        "aa9cd89cd79ad9b3d0671d41e86efc58cfb38a8208659373cc7ee0e85e43e5b7",
        "d14eccd7caab56bb1b0042546d728172943278dedbb869603a0be39dd3b5d9e6"
      ],
      "is_sorted": false,
      "has_duplicates": true
    },
    "trailing_newline_with_healthy": {
      "healthy_sha": "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
      "list_hashes": [
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966\n"
      ],
      "verify_all": [
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966\n"
      ]
    },
    "trailing_newline_alone": {
      "list_hashes": [
        "cc11111111111111111111111111111111111111111111111111111111111111\n"
      ],
      "verify_all": "EXCEPTION:FileNotFoundError: [Errno 2] No such file or directory: '<local-path>'"
    }
    ```
  - **Go** (misplaced shard):
    ```json
    "misplaced_shard": {
      "exists_misplaced": false,
      "healthy_sha": "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
      "list_hashes": [
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
        "bb00000000000000000000000000000000000000000000000000000000000000"
      ],
      "verify_all": "ERROR:open <local-path> no such file or directory"
    }
    ```
  - **Rust** (misplaced shard, trailing newline false corruption, uppercase hex false corruption and crash):
    ```json
    "misplaced_shard": {
      "healthy_sha": "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
      "list_hashes": [
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
        "bb00000000000000000000000000000000000000000000000000000000000000"
      ],
      "exists_misplaced": false,
      "verify_all": "ERROR:Io(Os { code: 2, kind: NotFound, message: \"No such file or directory\" })"
    },
    "trailing_newline_with_healthy": {
      "list_hashes": [
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966\n"
      ],
      "verify_all": "RETURNED:[\"8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966\\n\"]"
    },
    "uppercase_with_healthy": {
      "healthy_sha": "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
      "list_hashes": [
        "8E9B12FD9092329CFEFDEEE84EA59F8188D0BA608DC21014BF001594E6021966",
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966"
      ],
      "verify_all": "RETURNED:[\"8E9B12FD9092329CFEFDEEE84EA59F8188D0BA608DC21014BF001594E6021966\"]"
    },
    "uppercase_alone": {
      "list_hashes": [
        "DD22222222222222222222222222222222222222222222222222222222222222"
      ],
      "verify_all": "ERROR:Io(Os { code: 2, kind: NotFound, message: \"No such file or directory\" })"
    }
    ```
  - **TypeScript** (misplaced shard):
    ```json
    "misplaced_shard": {
      "healthy_sha": "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
      "list_hashes": [
        "8e9b12fd9092329cfefdeee84ea59f8188d0ba608dc21014bf001594e6021966",
        "bb00000000000000000000000000000000000000000000000000000000000000"
      ],
      "exists_misplaced": false,
      "verify_all": "EXCEPTION:ENOENT: ENOENT: no such file or directory, open '<local-path>'"
    }
    ```
- **Observed vs expected**: Expected `list_hashes()` to ignore stray/non-canonical or misplaced entries and return only `["8e9b12fd..."]`, with `verify_all()` returning an empty list `[]`. Observed `list_hashes()` emitting nonexistent/non-canonical/duplicate/unsorted entries and `verify_all()` crashing with not-found errors or reporting false corruption.
- **Controls**:
  - Clean store control across all 4 languages returned `[healthy_sha]` from `list_hashes()` and empty corrupted lists from `verify_all()`.
  - Cross-language controls on the same stray files confirm intended filtering: Go and TypeScript cleanly ignore `<sha>\n` (`list_hashes` = `[healthy_sha]`, `verify_all` = empty), and Python, Go, and TypeScript cleanly ignore `<UPPERCASE_SHA>` (`list_hashes` = `[healthy_sha]`, `verify_all` = empty).

### Suggested fix

Enforce strict canonical lowercase 64-hex filename validation and shard-prefix alignment in `list_hashes()` across all four implementations:

1. **Python** (`src/norma/blobs/store.py:16`, `src/norma/blobs/store.py:235-237`):
   - Change `_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")` (or use `_SHA256_RE.fullmatch(entry.name)` with `[0-9a-f]{64}`).
   - Check `entry.name.startswith(shard.name)` (i.e., `entry.name[:2] == shard.name`) before appending.
2. **Go** (`go/blobs/store.go:248-252`):
   - Require `strings.HasPrefix(entry.Name(), shard.Name())` in addition to `!entry.IsDir() && sha256Re.MatchString(entry.Name())`.
3. **Rust** (`rust/crates/norma-core/src/blobs.rs:469-473`):
   - Replace `validate_sha256(name).is_ok()` with a strict canonical check: `name.len() == 64 && name.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')) && &name[..2] == shard_name`.
4. **TypeScript** (`typescript/src/blobs.ts:239-243`):
   - Require `entry.startsWith(shard)` in addition to `SHA256_RE.test(entry) && statSync(join(shardPath, entry)).isFile()`.

*(Fix not tested in source tree because this confirmation ran against a read-only checkout.)*

## Bug 40: SQLite URI Silent :memory: Fallback, Non-WAL Synchronous Ignored, Migration Splitting, and FTS Normalization Bugs

**Location**: `src/norma/storage/sqlite.py:68-70`, `src/norma/storage/sqlite.py:408-416`, `src/norma/storage/migrations.py:90-105`, `src/norma/storage/migrations.py:118-127`, `src/norma/storage/sync_state.py:78-85`, `src/norma/retrieval/fts.py:17`, `src/norma/retrieval/fts.py:72-74`

### Impact

Six independent defects in Norma's local SQLite storage, schema migration, sync-state, and FTS5 retrieval modules directly affect real callers through public APIs with no automatic recovery:

1. **Silent total data loss on two-slash relative SQLite URIs**: Callers opening `default_registry.open("sqlite://mydb.db")` or `open_sqlite_from_uri("sqlite://mydb.db")` receive an in-memory `:memory:` database (`db.path is None`) without error or warning; no file is created on disk and all committed rows are permanently lost on `close()`. (Similarly, `sqlite://dir/mydb.db` drops `dir` and targets `/mydb.db`.)
2. **Silently ignored durability configuration when `wal_mode=False`**: Callers configuring `SQLiteConfig(path=..., wal_mode=False, synchronous="EXTRA" | "NORMAL" | "OFF")` remain stuck at SQLite's default `PRAGMA synchronous = 2` (`FULL`) on the writer connection—silently downgrading `"EXTRA"` durability or ignoring `"NORMAL"`/`"OFF"`.
3. **Migration crashes on single-line multi-statement SQL**: `MigrationRunner.apply()` fails with `sqlite3.ProgrammingError: You can only execute one statement at a time.` and rolls back whenever two statements share a line or a second statement begins on the same line after a semicolon.
4. **Schema evolution crashes on case-differing SQLite columns**: `ensure_additive_columns()` fails with `sqlite3.OperationalError: duplicate column name: ...` and rolls back all genuinely missing columns in the same transaction whenever an existing SQLite column differs in ASCII case from the caller's `column_defs` key.
5. **Stale failover ownership in watermark store**: `SQLiteSyncStateStore.set_watermark()` returns `False` and retains the previous node's `source_machine_id` when a failover node updates `source_machine_id` without changing `cursor`, `content_hash`, `rows_synced`, or `metadata` (the same omission also exists in `PostgresSyncStateStore.set_watermark` and `InMemorySyncStateStore.set_watermark`).
6. **Dropped FTS document updates and broken multilingual full-text search**:
   - Upserting a changed `FullTextDocument` whose `(title, collection, body)` shares a NUL-byte concatenation with the existing document's fields collides on `content_hash`, causing `upsert_document()` to return `False` and skip updating both `__norma_fts_docs` and `__norma_fts_index` (also duplicated in `src/norma/retrieval/pg.py:34-36`).
   - Non-ASCII, non-CJK scripts (Cyrillic, Greek, Arabic, Hebrew, etc.) are completely stripped before SQLite FTS5's `unicode61` tokenizer sees them, making Cyrillic documents unsearchable (`search("Москва") == []`), while accented Latin words (`"café"`, `"résumé"`, `"naïve"`, `"über"`) are truncated/split (`"caf"`, `"r sum"`, `"na ve"`, `"ber"`), producing false-positive matches (e.g., `"café"` matches `"caf"`).

### Trigger scenario

All six defects trigger deterministically via single-threaded public API calls using standard `norma.core`, `norma.storage`, and `norma.retrieval` entry points:

1. **Silent `:memory:` fallback**: Call `default_registry.open("sqlite://mydb.db")`, create a table, insert a row, close, and reopen `"sqlite://mydb.db"`.
2. **Ignored non-WAL `synchronous`**: Open a file-backed `SQLiteBackend(SQLiteConfig(path=db_path, wal_mode=False, synchronous="EXTRA"))` (or `"NORMAL"` / `"OFF"`) and read `PRAGMA synchronous` on the writer connection inside `with db.transaction() as conn:`.
3. **Single-line multi-statement migration**: Call `MigrationRunner(db).apply([MigrationSpec(version=1, name="inline_multi", sql="CREATE TABLE a (id INTEGER PRIMARY KEY); CREATE TABLE b (id INTEGER PRIMARY KEY);")])`.
4. **Case-sensitive additive columns**: Create `CREATE TABLE items (ID TEXT PRIMARY KEY, Title TEXT)` and call `ensure_additive_columns(db, "items", {"title": "TEXT", "extra": "TEXT"})`.
5. **Stale failover `source_machine_id`**: Store a `SyncWatermark(..., cursor="0010", content_hash="sha256:abc", rows_synced=10, source_machine_id="machine-a")`, then call `store.set_watermark(...)` with the same logical fields but `source_machine_id="machine-b"`, and call `store.get_watermark("events")`.
6. **FTS NUL-byte collision & script stripping**:
   - Upsert `FullTextDocument(doc_id="d1", title="alpha\x00col_b", collection="col_c", body="secret_d")`, then upsert `FullTextDocument(doc_id="d1", title="alpha", collection="col_b", body="col_c\x00secret_d")` and search `collection="col_b"`.
   - Upsert Cyrillic (`title="Москва", body="Привет мир база данных"`) and accented Latin (`title="Café", body="résumé naïve über"`) alongside `"Caf"`, then query `"Москва"` and `"café"`.

### Root cause

Line numbers below cite clean `HEAD` (`94abe9e`), with instrumented working-tree lines in parentheses where shifted:

1. **`src/norma/storage/sqlite.py:408-416` (`571-579`) — `open_sqlite_from_uri`**:
   `urlparse("sqlite://mydb.db")` parses `mydb.db` into `parsed.netloc` and leaves `parsed.path == ""`. Line 411 (`raw_path = unquote(parsed.path) if "://" in uri else uri`) discards `parsed.netloc`, so `raw_path == ""` matches `if raw_path in ("", "/:memory:", ":memory:"):` and silently selects `":memory:"`.
2. **`src/norma/storage/sqlite.py:68-70` (`69-71`) — `configure_sqlite_connection`**:
   `conn.execute(f"PRAGMA synchronous = {cfg.synchronous}")` is nested inside `if not query_only and not cfg.is_memory() and cfg.wal_mode:`. When `wal_mode=False`, the entire block is skipped and `PRAGMA synchronous` is never applied.
3. **`src/norma/storage/migrations.py:90-105` (`123-138`) — `_split_sql_statements`**:
   Splitting iterates over `sql.splitlines()` and checks `sqlite3.complete_statement(candidate)` only at newline boundaries. Two statements on one line (or a second statement starting after `;` on the same line) satisfy `complete_statement` as a single string, which then fails in `conn.execute(stmt)` (`migrations.py:92`).
4. **`src/norma/storage/migrations.py:118-127` (`151-161`) — `ensure_additive_columns`**:
   `existing = {str(row["name"]) for row in backend.query(f"PRAGMA table_info({safe_table})")}` preserves exact casing and tests `if safe_col in existing:` case-sensitively, whereas SQLite column names are ASCII case-insensitive.
5. **`src/norma/storage/sync_state.py:78-85` (`95-101`) — `SQLiteSyncStateStore.set_watermark`**:
   The no-op `unchanged` check compares `cursor`, `content_hash`, `rows_synced`, and `metadata`, omitting `existing.source_machine_id == watermark.source_machine_id`.
6. **`src/norma/retrieval/fts.py:17,72-74` (`18,73-75`) — `_TOKEN_RUN_RE` & `_indexed_content_hash`**:
   - `_indexed_content_hash` joins `title`, `collection`, and `body` with raw `"\0"` delimiters without escaping or length-prefixing, allowing field-boundary shifts via embedded NUL bytes to hash identically and hit the skip path at `fts.py:173`.
   - `_TOKEN_RUN_RE` matches only `[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+|[A-Za-z0-9_]+`, discarding all non-ASCII, non-CJK Unicode word characters before FTS5's `unicode61` tokenizer receives them.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugCR-D-38_sqlite_migrations_sync_fts.py`
- **Source modifications**: None (Level 0 — Public API only)
- **Exact command**:

```bash
PYTHONPATH="confirmation/shared-worktree/src" \
  .venv/bin/pytest -v -s \
  repro/test_bugCR-D-38_sqlite_migrations_sync_fts.py
```

- **Decisive verbatim output lines** (full log at Bug 40.log (`repro/CR-D-38.log`)):

```text
[SUB-1] uri='sqlite://mydb.db' -> db.path=None, file_created=False (expected file on disk or fail-closed error)
[SUB-1] reopen 'sqlite://mydb.db' -> tables=[] (data lost)
[SUB-2] wal_mode=False synchronous='EXTRA' -> journal_mode='delete', writer PRAGMA synchronous=2 (expected 3)
[SUB-2] wal_mode=False synchronous='NORMAL' -> journal_mode='delete', writer PRAGMA synchronous=2 (expected 1)
[SUB-2] wal_mode=False synchronous='OFF' -> journal_mode='delete', writer PRAGMA synchronous=2 (expected 0)
[SUB-3] inline multi-statement migration raised ProgrammingError: 'You can only execute one statement at a time.'
[SUB-3] mixed-line multi-statement migration raised ProgrammingError: 'You can only execute one statement at a time.'
[SUB-4] ensure_additive_columns(items, {'title','extra'}) on (ID, Title) raised OperationalError: 'duplicate column name: title'; columns after rollback=['ID', 'Title']
[SUB-5] failover set_watermark(source_machine_id='machine-b') -> changed=False, write_count=1, persisted source_machine_id='machine-a' (expected 'machine-b')
[SUB-6A] upsert(doc_v2) -> mutated=False, fts_mutation_count=1, stored={'title': 'alpha\x00col_b', 'collection': 'col_c', 'body': 'secret_d'}, search(collection='col_b')=[], search(collection='col_c')=['d1']
[SUB-6B Cyrillic] normalize('Москва привет мир')='', query('Москва')='', search('Москва')=[]
[SUB-6B Accented Latin] normalize('café résumé naïve über')='caf r sum na ve ber', query('café')='"caf"', search('café')=['en_caf', 'fr1'] (falsely matches 'en_caf' because 'é' was stripped)
============================== 7 passed in 0.15s ===============================
TRIALS_REPRODUCED=5/5
```

- **Observed vs. expected**:
  - `sqlite://mydb.db` opened `:memory:` and lost all data on reopen; expected persisting `mydb.db` (or failing closed on an invalid authority).
  - `wal_mode=False` left `PRAGMA synchronous == 2` for `EXTRA`/`NORMAL`/`OFF`; expected `3`/`1`/`0`.
  - Single-line/mixed-line multi-statement migrations crashed with `ProgrammingError`; expected both statements to execute atomically.
  - `ensure_additive_columns` crashed with `OperationalError: duplicate column name: title` and rolled back `"extra"`; expected skipping existing `Title` case-insensitively and returning `["extra"]`.
  - Failover `set_watermark` returned `False` and kept `source_machine_id='machine-a'`; expected returning `True` and persisting `'machine-b'`.
  - NUL-boundary-colliding `upsert_document(doc_v2)` returned `False` and kept stale `doc_v1`; expected returning `True` and indexing `doc_v2`. Cyrillic search returned `[]` and `"café"` falsely matched `"caf"`; expected Cyrillic documents to match `"Москва"` and accented Latin tokens to remain intact.
- **Negative controls** (all passed in the same run):
  - `[SUB-1 CONTROL]`: 3-slash absolute URI `sqlite:///.../control.db` persisted normally (`persisted=True`).
  - `[SUB-2 CONTROL]`: `wal_mode=True` applied `PRAGMA synchronous` accurately (`EXTRA -> 3`, `NORMAL -> 1`, `OFF -> 0`).
  - `[SUB-3 CONTROL]`: Newline-separated multi-statement migration applied cleanly.
  - `[SUB-4 CONTROL]`: Exact-case `{"Title": "TEXT", "extra": "TEXT"}` succeeded and returned `["extra"]`.
  - `[SUB-5 CONTROL]`: Advancing `cursor` persisted `source_machine_id='machine-b'`.
  - `[SUB-6B CONTROL]`: CJK search `"增量物化"` matched `['cjk1']`.

### Suggested fix

Not tested (read-only confirmation worktree):

1. **`open_sqlite_from_uri`** (`src/norma/storage/sqlite.py`): Handle `parsed.netloc` explicitly—either reject non-empty `netloc` (except explicit `:memory:`) fail-closed with `ValueError`, or combine `parsed.netloc` + `parsed.path` consistently for relative paths, and only map to `:memory:` for explicit `sqlite:///:memory:`, `sqlite://:memory:`, or `:memory:`.
2. **`configure_sqlite_connection`** (`src/norma/storage/sqlite.py`): Move `conn.execute(f"PRAGMA synchronous = {cfg.synchronous}")` outside the `if cfg.wal_mode:` check (still guarded by `if not query_only and not cfg.is_memory():`) and validate `cfg.synchronous` against an allowlist (`OFF`, `NORMAL`, `FULL`, `EXTRA`).
3. **`_split_sql_statements`** (`src/norma/storage/migrations.py`): Split on SQL statement-terminating `;` tokens outside single/double-quoted strings, line (`--`) comments, block (`/* ... */`) comments, and `BEGIN ... END` trigger bodies (validating each emitted chunk with `sqlite3.complete_statement`) rather than splitting only on newlines.
4. **`ensure_additive_columns`** (`src/norma/storage/migrations.py`): Normalize existing column names with `.casefold()` / `.lower()` (and inspect `PRAGMA table_info` inside the same `backend.transaction()`).
5. **`SQLiteSyncStateStore.set_watermark`** (`src/norma/storage/sync_state.py`, plus `PostgresSyncStateStore` and `InMemorySyncStateStore`): Include `and existing.source_machine_id == watermark.source_machine_id` in the `unchanged` comparison.
6. **`SQLiteFullTextBackend`** (`src/norma/retrieval/fts.py`, plus `src/norma/retrieval/pg.py`):
   - Replace NUL concatenation in `_indexed_content_hash` with unambiguous framing (e.g., canonical JSON array `json.dumps([doc.title, doc.collection, doc.body], ensure_ascii=False).encode("utf-8")` or length-prefixed UTF-8 encoding).
   - Broaden `_TOKEN_RUN_RE` from `[A-Za-z0-9_]+` to match Unicode word characters outside CJK blocks (e.g., `[^\W\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+` with Unicode `\w`), preserving Cyrillic, Greek, Arabic, and accented Latin tokens for FTS5's `unicode61` tokenizer.

## Bug 41: Cross-Language canonicalize_url Divergences on %2F Paths, Query Encoding, Trailing Dots, Userinfo, and Ports

**Conditions** · Python HTTP cache collision on password-only userinfo requires disabling the default SSRF guard

**Location**: `go/web/urls.go:63`, `go/web/urls.go:81`, `go/web/urls.go:131-141`, `typescript/src/web.ts:57`, `typescript/src/web.ts:86-98`, `src/norma/web/urls.py:56`, `rust/crates/norma-core/src/web.rs:170-185`

### Impact

Norma contracts its four SDKs (`src/norma`, `go/`, `rust/`, `typescript/`) to produce bit-identical outputs for shared primitives (`contracts/README.md:24-28`), and all four `canonicalize_url` / `CanonicalizeURL` / `canonicalizeUrl` implementations are documented as deterministic keys for deduplication, provenance, and HTTP caching. In practice, valid and malformed URLs trigger permanent, unrecoverable behavioral divergences across languages:

- **Silent path corruption in Go**: `%2F` encoded slash segments (common in REST/GitLab/S3 resource paths) are decoded into literal path separators `/` (and trailing `%2F` is stripped entirely), turning a valid URL into a semantically different route and breaking parity with Python, Rust, and TypeScript.
- **Cross-language cache/deduplication/provenance key splits**: Multiple trailing hostname dots (`example.com..`), query values containing `~` or `*`, dot-segments (`/a/b/../c`), uncompressed IPv6 literals, and password-only userinfo (`:secret@host`) produce different canonical strings across the four SDKs.
- **Cache-key collision in `CachedHttpFetcher` (`guard_ssrf=False`)**: Because Python drops `:secret@` from `https://:secret@example.com/resource`, `src/norma/web/fetcher.py:135` caches the authenticated response under `canonical_url = "https://example.com/resource"` and serves that cached private body (`from_cache=True`) to a subsequent unauthenticated request for `https://example.com/resource` for the entire TTL. (When `guard_ssrf=True`, the default, `src/norma/security/net.py:49-50` rejects URLs with embedded userinfo before `canonicalize_url` is reached; direct callers of `canonicalize_url` and `guard_ssrf=False` fetchers are unguarded.)
- **Fail-open port validation in Rust (and out-of-range ports in Go)**: Rust accepts non-numeric IPv6 ports (`[::1]:notaport`), silently discards trailing garbage after `]` (`[::1]garbage`), and accepts out-of-range ports (`:99999`) on both IPv4/domain and IPv6 hosts; Go also accepts `:99999`, whereas Python and TypeScript reject all of these.

### Trigger scenario

Using default `CanonicalizeOptions` across the four Norma SDK public APIs (no special configuration required):

1. Pass `https://example.com/projects/group%2Frepo/issues` or `https://example.com/items/foo%2F` to all four canonicalizers → Go rewrites `%2F` to `/` (and trims trailing `%2F`).
2. Pass `https://example.com../path` → Go leaves a trailing dot (`https://example.com./path`), while Python, Rust, and TypeScript strip all trailing dots.
3. Pass `https://example.com/search?a=~tilde&b=a*b`, `https://example.com/a/b/../c`, and `https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path` → TypeScript encodes `~` as `%7E`, leaves `*` unescaped, resolves `..`, and compresses IPv6 to `[2001:db8::1]`, diverging from Python, Go, and Rust.
4. Pass `https://:secret@example.com/path` → Python and TypeScript drop `:secret@` while Go and Rust preserve it. With `CachedHttpFetcher(db, guard_ssrf=False)`, calling `fetch("https://:secret@example.com/resource")` followed by `fetch("https://example.com/resource")` causes the second call to hit the SQLite cache and return the first call's body.
5. Pass `https://[::1]:notaport/path`, `https://[::1]garbage/path`, `https://example.com:99999/path`, and `https://[::1]:99999/path` → Rust returns `Ok` for all four (Go also returns `Ok` for `:99999`), whereas Python and TypeScript fail closed with an error.

### Root cause

1. **Go `RawPath` discarded and single-dot trim** (`go/web/urls.go:63`, `go/web/urls.go:81-90`, `go/web/urls.go:131-141`):
   - Line 63 calls `strings.TrimSuffix(strings.ToLower(hostname), ".")`, removing at most one trailing dot instead of all trailing dots (`strings.TrimRight`).
   - Line 81 copies `parsed.Path` (percent-decoded by `url.Parse`) and omits `parsed.RawPath` when building `out := url.URL{..., Path: path}`. Calling `out.String()` re-escapes `Path` without escaping `/`, corrupting `%2F` into `/`; line 86 `strings.TrimRight(path, "/")` additionally strips a decoded trailing `%2F`.
   - Go's `url.Parse` also validates port digits without checking `0..65535`, allowing `:99999`.
2. **TypeScript WHATWG `URL` and `URLSearchParams` semantics** (`typescript/src/web.ts:34`, `typescript/src/web.ts:63`, `typescript/src/web.ts:94-98`):
   - `new URL(cleaned)` performs WHATWG normalization that collapses dot-segments in `pathname` and compresses IPv6 addresses in `hostname`, neither of which Python `urlsplit`, Go `url.Parse`, or Rust's manual parser performs.
   - `new URLSearchParams()` serializes query components per WHATWG `application/x-www-form-urlencoded` (encoding `~` as `%7E` and leaving `*` unescaped), whereas Python `urlencode`, Go `url.QueryEscape`, and Rust `percent_encode_query` follow RFC 3986 unreserved characters (`~` unescaped, `*` encoded as `%2A`).
3. **Python and TypeScript drop password-only userinfo** (`src/norma/web/urls.py:56-58`, `typescript/src/web.ts:57-61`):
   - Python checks `if parts.username:` and TypeScript checks `if (parsed.username.length > 0)`. For `:secret@host`, `username` is `""` (falsy / length 0) while `password` is `"secret"`, so the entire userinfo component is omitted. Go (`out.User = parsed.User`) and Rust (`if let Some(u) = userinfo`) retain `:secret@`.
4. **Rust `split_host_port` omits IPv6 port validation and `u16` bounds checks** (`rust/crates/norma-core/src/web.rs:169-188`):
   - In the IPv6 branch (lines 170–180), `after = &rest[end + 1..]` is only passed to `after.strip_prefix(':')` with no check that `after` is empty or starts with `:` (silently dropping `[::1]garbage`), no ASCII-digit check on the port (accepting `[::1]:notaport`), and no `u16` range check.
   - In the non-IPv6 branch (lines 181–186), `port.chars().all(|c| c.is_ascii_digit())` accepts numeric ports above `65535` (such as `:99999`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 1/1 |

Test file: `repro/test_bugCR-D-39_canonicalize_url_parity.py` (Level 0 — pure public API across all four SDKs, zero source modifications, read-only against the target checkout).

Exact command:
```bash
PYTHONDONTWRITEBYTECODE=1 timeout -k 10s 5m .venv/bin/python repro/test_bugCR-D-39_canonicalize_url_parity.py < /dev/null 2>&1 | tee repro/CR-D-39.log
```

Control (all 3 golden vectors from `contracts/fixtures/primitives-v1.json:4-26` passed identically across all four languages):
```text
[CONTROL PASS] control_strip_default_https_port_tracking_and_fragment
[CONTROL PASS] control_strip_www_and_preserve_trailing_slash
[CONTROL PASS] control_keep_non_default_port_and_normalize_root
```

Decisive verbatim output lines (observed vs expected — all four SDKs are contracted to return bit-identical output or uniformly fail closed on invalid ports, and `CachedHttpFetcher` must not collide `:secret@host` with `host`):
```text
[DIVERGENCE REPRODUCED] go_percent2f_path_segment_corruption
  input      : https://example.com/projects/group%2Frepo/issues
  Python     : OK: https://example.com/projects/group%2Frepo/issues
  Go         : OK: https://example.com/projects/group/repo/issues
  Rust       : OK: https://example.com/projects/group%2Frepo/issues
  TypeScript : OK: https://example.com/projects/group%2Frepo/issues

[DIVERGENCE REPRODUCED] go_percent2f_trailing_segment_stripped
  input      : https://example.com/items/foo%2F
  Python     : OK: https://example.com/items/foo%2F
  Go         : OK: https://example.com/items/foo
  Rust       : OK: https://example.com/items/foo%2F
  TypeScript : OK: https://example.com/items/foo%2F

[DIVERGENCE REPRODUCED] go_double_trailing_dot_hostname
  input      : https://example.com../path
  Python     : OK: https://example.com/path
  Go         : OK: https://example.com./path
  Rust       : OK: https://example.com/path
  TypeScript : OK: https://example.com/path

[DIVERGENCE REPRODUCED] ts_query_encoding_tilde_and_star
  input      : https://example.com/search?a=~tilde&b=a*b
  Python     : OK: https://example.com/search?a=~tilde&b=a%2Ab
  Go         : OK: https://example.com/search?a=~tilde&b=a%2Ab
  Rust       : OK: https://example.com/search?a=~tilde&b=a%2Ab
  TypeScript : OK: https://example.com/search?a=%7Etilde&b=a*b

[DIVERGENCE REPRODUCED] ts_path_dot_segment_resolution
  input      : https://example.com/a/b/../c
  Python     : OK: https://example.com/a/b/../c
  Go         : OK: https://example.com/a/b/../c
  Rust       : OK: https://example.com/a/b/../c
  TypeScript : OK: https://example.com/a/c

[DIVERGENCE REPRODUCED] ts_ipv6_compression
  input      : https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path
  Python     : OK: https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path
  Go         : OK: https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path
  Rust       : OK: https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path
  TypeScript : OK: https://[2001:db8::1]/path

[DIVERGENCE REPRODUCED] py_ts_drop_password_only_userinfo
  input      : https://:secret@example.com/path
  Python     : OK: https://example.com/path
  Go         : OK: https://:secret@example.com/path
  Rust       : OK: https://:secret@example.com/path
  TypeScript : OK: https://example.com/path

[DIVERGENCE REPRODUCED] rust_ipv6_non_numeric_port_accepted
  input      : https://[::1]:notaport/path
  Python     : ERR: ValueError: Port could not be cast to integer value as 'notaport'
  Go         : ERR: invalid URL "https://[::1]:notaport/path": parse "https://[::1]:notaport/path": invalid port ":notaport" after host
  Rust       : OK: https://[::1]:notaport/path
  TypeScript : ERR: NormaError: invalid URL: 'https://[::1]:notaport/path'

[DIVERGENCE REPRODUCED] rust_ipv6_trailing_garbage_silently_dropped
  input      : https://[::1]garbage/path
  Python     : ERR: ValueError: Invalid IPv6 URL
  Go         : ERR: invalid URL "https://[::1]garbage/path": parse "https://[::1]garbage/path": invalid port "garbage" after host
  Rust       : OK: https://[::1]/path
  TypeScript : ERR: NormaError: invalid URL: 'https://[::1]garbage/path'

[DIVERGENCE REPRODUCED] rust_go_out_of_range_port_99999_accepted
  input      : https://example.com:99999/path
  Python     : ERR: ValueError: Port out of range 0-65535
  Go         : OK: https://example.com:99999/path
  Rust       : OK: https://example.com:99999/path
  TypeScript : ERR: NormaError: invalid URL: 'https://example.com:99999/path'

[DIVERGENCE REPRODUCED] rust_go_ipv6_out_of_range_port_99999_accepted
  input      : https://[::1]:99999/path
  Python     : ERR: ValueError: Port out of range 0-65535
  Go         : OK: https://[::1]:99999/path
  Rust       : OK: https://[::1]:99999/path
  TypeScript : ERR: NormaError: invalid URL: 'https://[::1]:99999/path'

=== In-Repo Consumer Impact: CachedHttpFetcher (src/norma/web/fetcher.py:135) ===
  upstream_calls       : 1
  r_auth.canonical_url : https://example.com/resource
  r_auth.body          : PRIVATE_SECRET_BODY
  r_anon.canonical_url : https://example.com/resource
  r_anon.from_cache    : True
  r_anon.body          : PRIVATE_SECRET_BODY

SUMMARY: controls_passed=3/3, bug_divergences_reproduced=11/11
VERIFICATION: All cross-language divergences and consumer cache-key collision REPRODUCED.
```

### Suggested fix

Not tested (read-only source checkout). Narrow fixes to establish full cross-language parity and add regression vectors to `contracts/fixtures/primitives-v1.json`:

1. **Go** (`go/web/urls.go`):
   - Replace `strings.TrimSuffix(..., ".")` with `strings.TrimRight(strings.ToLower(hostname), ".")` and reject an empty host after trimming.
   - Operate on `parsed.EscapedPath()` (preserving `%2F` and setting `RawPath` alongside `Path`, or serializing directly from the escaped path) before trimming trailing literal `/` characters only.
   - Validate `port` with `strconv.ParseUint(port, 10, 16)` when non-empty to enforce `0..65535`.
2. **Python** (`src/norma/web/urls.py:56-58`) and **TypeScript** (`typescript/src/web.ts:57-61`):
   - Preserve userinfo whenever `username` **or** `password` is present (e.g., Python `if parts.username is not None or parts.password is not None:`, TypeScript `if (parsed.username.length > 0 || parsed.password.length > 0)`).
3. **TypeScript** (`typescript/src/web.ts`):
   - Implement an RFC 3986 query encoder (`A-Za-z0-9-_.~` unescaped, space as `+`, `*` as `%2A`) instead of `URLSearchParams.toString()` to match Python, Go, and Rust.
   - Align dot-segment and IPv6 canonicalization explicitly across all four languages (either normalize IPv6 via `ipaddress` / `netip.ParseAddr` / `Ipv6Addr` and dot-segments in Python/Go/Rust, or preserve raw path/IPv6 in TypeScript so all four implement one exact specification).
4. **Rust** (`rust/crates/norma-core/src/web.rs:169-188`):
   - In `split_host_port`, reject any non-empty `after` that does not start with `:` in the IPv6 branch, and validate every non-empty port with `port.chars().all(|c| c.is_ascii_digit())` plus `port.parse::<u16>()` across both IPv6 and non-IPv6 branches.

