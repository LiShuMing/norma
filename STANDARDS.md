# Norma 多语言工程开发标准（STANDARDS）

`Norma · 矩尺座` 既是所有个人工程项目的**多语言开发标准与治理基线**，也是领域无关的**跨语言基础库与数据契约集合**。
所有机器可读的版本钉扎与工具配置模板统一维护在 [standards/versions.toml](standards/versions.toml) 与 [standards/templates/](standards/templates/)，并由 [tools/check_standards.py](tools/check_standards.py) 与 [tools/check_toolchains.py](tools/check_toolchains.py) 做自动化离线核验。

---

## 1. 语言分层策略

| 层级 | 语言 | 定位与适用场景 |
| --- | --- | --- |
| **主工程语言（Primary）** | **Python, Rust, Go, TypeScript** | 所有新项目、CLI、服务、数据/Agent 基础设施与机制实验的默认选择；均在 `norma` 中同时提供**标准配置模板**与**零耦合核心基础库**。 |
| **系统 / 参考 / 形式化语言（Reference）** | **C/C++20 (C11), Java, OCaml, Lean 4, Shell/Make** | 底层/算法/JVM 兼容、函数式/形式化证明与胶水脚本；在 `norma` 中提供**统一版本钉扎、格式化/静态检查模板与工具链自检**，按需采用，不强制做新工程默认首选。 |

---

## 2. 权威语言版本与检查矩阵

机器可读事实源见 [standards/versions.toml](standards/versions.toml)。

| 语言 | 版本基线 | 格式化工具与配置 | 静态检查与测试基线 | 注释与文档约定 |
| --- | --- | --- | --- | --- |
| **Python** | `>=3.11`（CI `3.11/3.12/3.13`，推荐 `3.13`） | `ruff format`（[ruff.toml](standards/templates/ruff.toml)，100 列、4 空格、双引号、LF） | `ruff check`（`E,F,I,UP,B,SIM,W,PLW1510,PLW1641,S110,S112`）、`mypy --strict`、`pytest` / `unittest` | 每个源码/测试文件顶层模块 docstring；公开 API 使用清晰 docstring；注释聚焦不变量与 *why* |
| **Rust** | Edition `2021`，MSRV `1.94` | `cargo fmt --all -- --check`（[rustfmt.toml](standards/templates/rustfmt.toml)，100 列、4 空格） | `cargo clippy --all-targets -- -D warnings` + [cargo-lints.toml](standards/templates/cargo-lints.toml)（`undocumented_unsafe_blocks`, `dbg_macro`）、`cargo test --workspace` | `//!` crate/模块文档、`///` 公开条目文档，每处 `unsafe` 强制 `// SAFETY:` |
| **Go** | `1.26.2` | `gofmt -l .`（Tab 缩进，零 diff） | `go vet ./...`、[golangci.yml](standards/templates/golangci.yml)（v2，10 项核心规则）、强制 `go test -race -count=1 ./...` | 所有导出包、类型与函数使用标准 `godoc`（`// SymbolName ...`） |
| **TypeScript** | Node `>=22.18`（CI `24`），TS `>=5.8`（目标 `7.0.2`） | [.editorconfig](standards/templates/.editorconfig)（2 空格、UTF-8、LF） | [tsconfig.base.json](standards/templates/tsconfig.base.json)（`strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`, `verbatimModuleSyntax`）、`tsc --noEmit`、`node --test` | 文件顶部 JSDoc 契约说明；仅用可擦除语法（无 runtime `enum`/`namespace`）以支持 Node 原生直跑 |
| **C / C++** | C++20 默认（C11 用于纯 C），CMake `>=3.22` | 单一根 [.clang-format](standards/templates/.clang-format)（Google 基线、100 列、4 空格、左 `*`） | [.clang-tidy](standards/templates/.clang-tidy)、`-Wall -Wextra -Wpedantic`、ASAN/UBSAN/TSAN、`ctest` | 头文件注明所有权、生命周期与线程语义；`#pragma once`；禁止手写拥有型 `new`/`delete` |
| **Java** | **Java 21 LTS** 推荐（`17` LTS 最低基线） | [.editorconfig](standards/templates/.editorconfig)（4 空格、100 列） | [checkstyle.xml](standards/templates/checkstyle.xml)（禁止 `*` 导入、`equals`/`hashCode` 成对）、`javac -Xlint:all -Werror` | 公开类与接口使用标准 Javadoc；优先 `record`/`sealed`/不可变对象与 `Optional` |
| **OCaml** | `5.5.2`，Dune `>=3.20` | [.ocamlformat](standards/templates/.ocamlformat)（`profile = default`, `margin = 100`） | `dune build` + `dune runtest`（显式 `.mli` 接口） | `.mli` 与导出函数使用 `(** ... *)` OCamldoc |
| **Lean 4** | `4.35.0`，Lake | 2 空格 Lean 标准排版 | `lake build` 开启 `-DwarningAsError=true`；严禁 `sorry`、`admit` 或自定义公理 | 定义与定理使用 `/-- ... -/` 注释说明不变量 |
| **Shell / Make** | Bash（`#!/usr/bin/env bash`） | [.editorconfig](standards/templates/.editorconfig)（`.sh` 2 空格、`Makefile` Tab） | [.shellcheckrc](standards/templates/.shellcheckrc)（`shellcheck -S warning`）、`bash -n` | 第 2 行用途注释；可执行脚本必须 `set -euo pipefail` 且双引号包裹变量展开 |

---

## 3. 通用工程与代码纪律

1. **零业务耦合与能力显式化**：基础库与标准工具严禁硬编码下游仓库名、产品名或业务 Schema；所有能力差异通过显式能力声明与类型化错误 fail-closed 处理，不做静默降级。
2. **优先复用，不造重复轮子**：
   - LLM 客户端/重试/用量账本、SQLite/向量持久化、混合检索 RRF 融合、URL 规范化、SSRF 校验、日志脱敏、原子写入、熔断器等能力，直接依赖 `norma` 对应语言包，不在下游重复手写。
   - 仅当某个纯机制学习/基准实验明确以“从零实现该机制”为目标时，才允许在对应模块 `AGENTS.md` 中声明零依赖例外。
3. **显式优于隐式、直接优于投机抽象**：在边界解析并校验全部默认值（`resolve(request) -> Spec`）；拒绝无调用方的抽象层与死开关；严禁静默吞异常（无裸 `except: pass`）。
4. **文档单一事实源**：
   - 每个仓库根目录维持精简清晰的一套入口：`RULES.md`（提交身份与安全红线）、`AGENTS.md`（编码智能体规范）、`CLAUDE.md`（指向 `AGENTS.md` 的薄入口）、`README.md`（人类总览与命令）、`Makefile`（统一 `doctor`/`test`/`lint`/`fmt` 入口）。
   - 遵循规则优先级：`RULES.md` > 模块级 `AGENTS.md` > 根 `AGENTS.md` > 就近格式化配置 > 本标准文档。
5. **确定性与离线可复现测试**：
   - 默认测试必须 100% 离线、确定性且无网络副作用：使用 loopback（`127.0.0.1:0`）、可注入时钟与独立 fake 实现（不包装生产后端做同义反复测试）。
   - 必须包含工作量不变量测试（如无变更同步 0 写入）与跨语言契约黄金夹具校验（`contracts/fixtures/`）。
   - 真实汇报结果：明确区分 `passed`、`failed`、`skipped`、`blocked` 与 `never-run`，绝不把跳过或仅通过格式检查说成行为验证通过。
6. **仓库卫生与公开内容安全**：
   - 严禁提交 `.env*`（`.env.example` 除外）、私钥/密钥、`.local/`、`.venv/`、`node_modules/`、`target/`、`build/`、SQLite/DuckDB 运行库或 IDE 状态目录。
   - 每次提交与推送前必须按 [RULES.md](RULES.md) 核验 Author/Committer 身份、完整暂存内容与提交说明长度（≤ 2048 字节）。

---

## 4. 下游项目接入指南

### 4.1 接入开发标准

1. **同步标准配置（默认只读预览 `--dry-run`，确认后加 `--apply`）**：
   ```bash
   # 预览即将同步的标准配置模板（不修改目标仓库）
   python3 /path/to/norma/tools/sync_standards.py --target /path/to/your-repo --langs python,go

   # 写入缺失或漂移的模板（新仓可加 --init-governance 初始化 RULES.md / AGENTS.md）
   python3 /path/to/norma/tools/sync_standards.py --target /path/to/your-repo --langs python,go --apply
   ```
2. **统一 `Makefile` 入口**：建议在项目根或语言子目录提供 `doctor`、`test`、`lint`、`fmt`、`check` 目标。
3. **运行跨仓标准体检与卫生检查**（无需安装第三方包，纯 Python 3.11+ 标准库，支持全部 9 种语言）：

```bash
# 检查本机工具链版本是否达标
python3 /path/to/norma/tools/check_toolchains.py --lang python,go,rust,ts

# 审计目标仓库是否符合 Norma 标准与版本钉扎
python3 /path/to/norma/tools/check_standards.py --target /path/to/your-repo --langs python,go

# 在目标仓库中检查暂存区格式与安全卫生（或传入 --base / --head 用于 CI）
python3 /path/to/norma/tools/check_formatting.py
python3 /path/to/norma/tools/check_repo_hygiene.py
```

### 4.2 接入多语言基础库

- **Python**：根 `pyproject.toml`，支持 `uv pip install -e /path/to/norma` 或 `uv pip install "norma @ git+https://github.com/LiShuMing/norma.git"`（可选 extras：`[all-local]`、`[postgres,pgvector]`、`[mcp]`）。
- **Go**：子模块 `go/`（`module github.com/LiShuMing/norma/go`，纯标准库零依赖），可直接 `require github.com/LiShuMing/norma/go` 或本地 `replace`。
- **Rust**：工作区 `rust/`（crate `norma-core`，Edition 2021 / MSRV 1.94，零外部依赖），可通过 `git = "https://github.com/LiShuMing/norma"` 或本地 `path` 引入。
- **TypeScript**：子包 `typescript/`（Node `>=22.18` 原生 TS，零依赖无 `node_modules`），可直接引用 `typescript/src/index.ts`。
- **跨语言数据契约**：共享 JSON Schema（Draft 2020-12）位于 [contracts/](contracts/)，四语言一致的黄金测试夹具位于 [contracts/fixtures/](contracts/fixtures/)。
