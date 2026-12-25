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

## 4. 外部依赖与供应链治理基线

核心基础库（如 Norma 的 Go / Rust / TypeScript 核心包）优先通过语言原生标准库做到**零外部依赖**；对确需引入第三方包的下游工程仓库，统一执行以下供应链基线（参数定义于 [standards/versions.toml](standards/versions.toml) `[dependency_policy]`，由 [tools/check_dependencies.py](tools/check_dependencies.py) 与 `norma_cli.py audit` 离线自动核验）：

1. **禁止默认执行第三方安装脚本（Lifecycle Script Guard）**：
   - Node/TypeScript 仓库必须通过根 `.npmrc` 启用 `ignore-scripts=true`（见模板 [.npmrc](standards/templates/.npmrc)），或在 `pnpm-workspace.yaml` 中配置 `ignoreScripts: true` / 显式 `allowBuilds` 白名单（见模板 [pnpm-workspace.template.yaml](standards/templates/pnpm-workspace.template.yaml)）；仅在 CLI 参数中传 `--ignore-scripts` 不足以防范人工安装误触发。
2. **发布冷却期（Release-Age Cooldown ≥ 72h）**：
   - 有外部依赖的 Node/TS 仓库应配置至少 **72 小时（3 天 / `4320` 分钟）** 的包发布冷却期（pnpm `minimumReleaseAge: 4320`、npm `.npmrc` `min-release-age=3` 或 `.github/dependabot.yml` `cooldown.default-days: 3`），缓解刚发布即被投毒的 0-day 供应链攻击。
3. **禁止无锁临时远程执行（No Ephemeral Exec）**：
   - `package.json` `scripts` 与 `Makefile` 中严禁使用未锁定版本的 `npx`、`pnpm dlx`、`yarn dlx`、`bunx`、`uvx`（`npx --no-install` 除外）。重型审计/静态分析工具应锁死在 `devDependencies` 或独立锁文件的隔离工作区中。
4. **Manifest × Lockfile × 运行时钉扎离线一致**：
   - 严禁使用 `*` / `latest` 等漂移版本范围、明文 `http://` 依赖或未固定 `#tag`/`#sha`/`@tag`/`rev` 的 Git 依赖。
   - 声明外部依赖时必须提交对应锁文件（`package-lock.json` / `pnpm-lock.yaml` / `yarn.lock` / `go.sum` / `Cargo.lock`），且 `packageManager`、`.node-version`、`engines.node`、`@types/node` 主版本及 `package-lock.json` 根导入表必须保持一致。
   - Rust 外部依赖仓库应配置 [cargo-deny.toml](standards/templates/cargo-deny.toml)（保持 `[advisories].ignore = []`、`[bans].wildcards = "deny"`）。
5. **结构化、带过期时间与补丁校验的漏洞豁免账本**：
   - 绝不允许无说明、无期限的永久 `ignore`。临时安全豁免统一登记在 `dependency-security-exceptions.json`（或 `config/dependency-security-exceptions.json`，亦可在 `.norma.toml` `[dependencies].exceptions_file` 指定；模板见 [dependency-security-exceptions.template.json](standards/templates/dependency-security-exceptions.template.json)）：
     - 顶层格式：`{"schema_version": 1, "exceptions": [...]}`；
     - 每条记录必须包含 `workspace`、`package`、`version`（精确版本）、`advisory`（`GHSA`/`CVE`/`RUSTSEC`/`PYSEC`/`GO`）、`owner`、`reason`（≥ 10 字符）、`expires`（`YYYY-MM-DD`，默认不超过 180 天，过期直接 fail-closed 报错）；
     - 若附带本地补丁 `patch: {"path": "...", "sha256": "..."}`，审计器强制校验路径不越界且文件字节 SHA-256 精确匹配。

---

## 5. Agent 研发协作、反脆弱测试与 CI 流程基线

面向 AI Coding Agents 并行协作与长期演进的工程仓，统一执行以下研发、测试与 CI 纪律（CI 卫生由 [tools/check_ci.py](tools/check_ci.py) 随 `norma_cli.py audit` 自动离线核验，存量技术债收敛可使用 [tools/ratchet.py](tools/ratchet.py)）：

1. **Agent 增量迭代闭环与失败熔断**：
   - 迭代期优先只运行变更涉及的定向单测/检查（如 `make check-changed` 或指定单测文件），并限制测试并发 worker 数以保护共享开发机；收尾交接或推送前再运行一次完整全量门禁（`make check`）。
   - **连续失败 2 次熔断**：同一检查因相同根因连续失败 2 次立即停止盲目重跑，先读完整错误定位根因或向人类汇报。
   - **注释与禁止全局屏蔽**：注释只解释不变量与 *why*，不复述字面逻辑；严禁新增文件级全局类型/Lint 屏蔽（如 `@ts-nocheck`、`biome-ignore-all`、宽泛 `noqa`）。
2. **反垃圾 / 反 Flaky 测试红线**：
   - 每个新增单测必须调用真实入口、使用**硬编码预期**，并在回退修复后**必然失败**。
   - 严禁以下测试反模式：① 把生产函数复算结果当 oracle 的同义反复测试；② 仅断言 mock 调用次数、静态常量清单或第三方库行为；③ 侵入私有状态或仅因测试需求在生产代码塞入 `*ForTests` 后门；④ 遗留 `.only` 导致静默跳过；⑤ 依赖真实网络、真实 `sleep` 轮询或 wall-clock 耗时做正确性断言（改用可注入时钟、事件等待或确定性操作计数）。
3. **单调棘轮（Ratchet）收敛存量债务**：
   - 推行新架构约束或清理存量技术债时，使用 [tools/ratchet.py](tools/ratchet.py) 维护只降不升的基线文件（`entry` 列表或 `count` 计数）：新增违规立刻阻断，修复存量后通过 `--prune` 自动收窄基线，归零后删除基线升级为严格门禁。
4. **GitHub Actions CI 安全与效率基线**：
   - **最小权限**：顶层或每个 Job 必须显式声明 `permissions`（默认 `contents: read`），严禁 `pull_request_target` 检出不可信 PR head 代码。
   - **防卡死与并发取消**：所有 PR/push workflow 配置 `concurrency: cancel-in-progress: true`；**每个 Job 必须显式设置 `timeout-minutes`**（建议 ≤ 60 分钟）。
   - **凭证不落盘与版本钉扎**：每个 `actions/checkout` 显式设置 `persist-credentials: false`；严禁使用 `@main`/`@master`/`@HEAD` 漂移 Action ref、`version: latest`、未带 `--ignore-scripts` 的全局 `npm install` 或裸 `npx`/`dlx`/`uvx`。
   - **路径分流（Fail-Closed）**：多语言/重型 CI 对 PR 按变更路径跳过无关语言或容器 Job；对 `main` 推送、Tag 发版或改动 `.github/workflows/` / 共享契约时 fail-closed 执行全量校验。

---

## 6. 下游项目接入指南

### 6.1 接入开发标准与统一 Agent 编程规范继承

1. **按能力画像同步配置与 `AGENTS.md` 托管块（默认只读预览 `--dry-run`，确认后加 `--apply`）**：
   - 专题规范位于 [standards/agent-specs/](standards/agent-specs/)，可选画像：`core`、`testing`、`supply-chain-ci`、`persistence-sqlite`、`memory-governance`。
   - 下游仓可在 `.norma.toml` 声明 `profiles`、`[agent] managed_agents_md = true`、`docs_lang = "en" | "zh"` 以及 `[sync] skip_templates = [...]`（保护自定义 formatter 配置不被覆盖）。
   ```bash
   # 预览即将同步的标准配置、供应链基线与 AGENTS.md 托管块（不修改目标仓库）
   python3 /path/to/norma/tools/norma_cli.py sync \
     --target /path/to/your-repo --langs typescript \
     --profiles core,testing,supply-chain-ci --docs-lang en \
     --init-governance --init-supply-chain --sync-agent-spec --write-stamp

   # 确认后落盘（只原地更新 Managed Block，绝不覆盖区块外的项目独有规则）
   python3 /path/to/norma/tools/norma_cli.py sync \
     --target /path/to/your-repo --langs typescript \
     --profiles core,testing,supply-chain-ci --docs-lang en \
     --init-governance --init-supply-chain --sync-agent-spec --write-stamp --apply
   ```
2. **在下游 CI 中接入 Reusable Workflow（PR 自动强制门禁）**：
   ```yaml
   norma-standards:
     uses: LiShuMing/norma/.github/workflows/norma-audit.yml@v0.3.0
     with:
       strict-warnings: false
   ```
   （升级到带 `norma-audit.yml` 的发布 Tag 后，每个 PR 将自动离线校验语言基线、Managed Block 完整性、供应链策略、CI 卫生与 Git diff 密钥卫生。）
3. **本机多仓批量巡检与升级（零业务耦合）**：
   在仓库外维护本机 `~/.config/norma/fleet.toml`（`schema_version = 1` + `repos = [...]`）：
   ```bash
   python3 /path/to/norma/tools/norma_cli.py fleet audit --config ~/.config/norma/fleet.toml --json
   python3 /path/to/norma/tools/norma_cli.py fleet sync --config ~/.config/norma/fleet.toml --apply
   ```
4. **单仓离线体检与卫生检查**（纯 Python 3.11+ 标准库，支持全部 9 种语言）：

```bash
# 检查本机工具链版本是否达标
python3 /path/to/norma/tools/check_toolchains.py --lang python,go,rust,ts

# 审计目标仓库是否符合 Norma 标准、托管 Agent 规范、依赖供应链与 CI 卫生
python3 /path/to/norma/tools/norma_cli.py audit --target /path/to/your-repo --json

# 单独运行离线依赖供应链 / CI 卫生审计
python3 /path/to/norma/tools/check_dependencies.py --target /path/to/your-repo --json
python3 /path/to/norma/tools/check_ci.py --target /path/to/your-repo --json

# 在目标仓库中检查暂存区格式与安全卫生（或传入 --base / --head 用于 CI）
python3 /path/to/norma/tools/check_formatting.py
python3 /path/to/norma/tools/check_repo_hygiene.py
```

### 6.2 接入多语言基础库

- **Python**：根 `pyproject.toml`，支持 `uv pip install -e /path/to/norma` 或 `uv pip install "norma @ git+https://github.com/LiShuMing/norma.git"`（可选 extras：`[all-local]`、`[postgres,pgvector]`、`[mcp]`）。
- **Go**：子模块 `go/`（`module github.com/LiShuMing/norma/go`，纯标准库零依赖），可直接 `require github.com/LiShuMing/norma/go` 或本地 `replace`。
- **Rust**：工作区 `rust/`（crate `norma-core`，Edition 2021 / MSRV 1.94，零外部依赖），可通过 `git = "https://github.com/LiShuMing/norma"` 或本地 `path` 引入。
- **TypeScript**：子包 `typescript/`（Node `>=22.18` 原生 TS，零依赖无 `node_modules`），可直接引用 `typescript/src/index.ts`。
- **跨语言数据契约**：共享 JSON Schema（Draft 2020-12）位于 [contracts/](contracts/)，四语言一致的黄金测试夹具位于 [contracts/fixtures/](contracts/fixtures/)。
