# Norma Multi-Language Roadmap & Capability Matrix

本文件追踪 `norma` 作为**多语言开发标准与跨语言基础库**的能力矩阵与演进计划。

## 当前多语言能力矩阵

| 能力域 | Python (`src/norma/`) | Go (`go/`) | Rust (`rust/`) | TypeScript (`typescript/`) | 跨语言契约 (`contracts/`) |
| --- | --- | --- | --- | --- | --- |
| **契约类型与校验** (`VectorGeneration`, `RecallRecord`, `UsageRecord`, `SyncWatermark`, `Envelope`) | 已实现（v0.2） | 已实现（stdlib） | 已实现（zero-dep） | 已实现（Node 22+） | Draft 2020-12 + 黄金夹具 |
| **内容寻址与信封** (`sha256`, `ContentAddressedBlobStore`, `Envelope`) | 已实现 | 已实现 | 已实现 | 已实现 | `envelope-v1` + `primitives-v1` |
| **安全护栏** (`Redactor`, `validate_public_http_url` SSRF) | 已实现 | 已实现 | 已实现 | 已实现 | `primitives-v1` 对齐 |
| **Web 工具** (`canonicalize_url`, 跟踪参数剔除) | 已实现 | 已实现 | 已实现 | 已实现 | `primitives-v1` 对齐 |
| **检索原语** (加权 RRF `fuse_channels`, `normalize_unit_vector`) | 已实现 | 已实现 | 已实现 | 已实现 | `primitives-v1` 对齐 |
| **可靠性原语** (三态 `CircuitBreaker`, `atomic_write`) | 已实现 | 已实现 | 已实现 | 已实现 | 行为对齐 |
| **离线评估指标** (`recall@k`, `precision@k`, `hit@k`, `mrr`, `ndcg@k`, `percentile`) | 已实现 | 已实现 | 已实现 | 已实现 | `primitives-v1` 对齐 |
| **存储与迁移** (SQLite WAL / PostgreSQL / Replica Sync) | 已实现 | 规划中（Phase 2） | 规划中（Phase 2） | 规划中（Phase 3） | `sync-watermark-v1` |
| **全文与向量检索** (FTS5 / `sqlite-vec` / `pgvector` / Rerank) | 已实现 | 规划中（Phase 2） | 规划中（Phase 2） | 规划中（Phase 3） | `vector-generation-v1` |
| **LLM 与记忆层** (Chat/Embed/Cache/Ledger/Recall/Checkpoint) | 已实现 | 规划中（Phase 3） | 规划中（Phase 3） | 规划中（Phase 3） | `llm-usage-v1`, `recall-record-v1` |
| **标准配置与治理工具** (`standards/`, `tools/`) | 跨语言统一（Python 3.11+ stdlib CLI，覆盖 9 种语言审计、工具链体检与安全模板同步） | ← 共享 | ← 共享 | ← 共享 | `standards/versions.toml` |

## 演进阶段

- **Phase 1（已完成）**：建立多语言开发标准唯一事实源（`standards/versions.toml` + `standards/templates/` + `STANDARDS.md` + `FORMATTING.md`）、跨仓审计与工具链自检工具（`tools/`）、共享契约黄金测试夹具（`contracts/fixtures/`），以及 Go 1.26.2 / Rust 1.94 (Edition 2021) / TypeScript (Node 22+) 零依赖核心基础库。
- **Phase 2（规划）**：为 Go 与 Rust 补充可选 SQLite WAL 持久化与迁移器、HTTP 条件缓存客户端（ETag/SSRF）及 `serde` 可选 feature（Rust）。
- **Phase 3（规划）**：为 Go / Rust / TypeScript 补充 OpenAI-compatible & Anthropic 客户端、用量账本持久化与 OpenTelemetry 桥接；扩展 `contracts/` 通用契约（如统一基准测试报告、任务信封等）。
