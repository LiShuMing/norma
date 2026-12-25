# Norma · 矩尺座

个人多语言工程的**统一开发标准（Standards）**与**零业务耦合基础库（Foundation Library）**。

`norma` 同时承担两项核心职责：
1. **多语言开发标准与治理工具**：以 [standards/versions.toml](standards/versions.toml) 为唯一事实源，统一管理主工程语言（**Python / Rust / Go / TypeScript**）及参考/系统/形式化语言（**C/C++20、Java 21 LTS、OCaml 5.5.2、Lean 4.35.0、Shell/Make**）的版本基线、配置模板与离线合规自检工具。
2. **跨语言数据契约与基础库**：在保持根部 Python 包（`src/norma/`，v0.2）完全向后兼容的前提下，提供共享 JSON Schema + 黄金夹具（`contracts/`），以及 **Go 1.26.2**（`go/`）、**Rust Edition 2021 / MSRV 1.94**（`rust/`）、**TypeScript / Node 22.18+**（`typescript/`）三套零外部依赖核心包。

---

## 仓库结构

```text
norma/
├── VERSION                 # 锁步 SemVer 唯一事实源（同步四语言包与标准元数据）
├── VERSIONING.md           # 三层版本管理规范与双 Tag（vX.Y.Z + go/vX.Y.Z）发版流程
├── llms.txt                # 面向 AI Agents 的一页式能力地图与单行命令索引
├── skills/norma/SKILL.md   # 即插即用 Agent Skill 操作手册（新仓初始化/审计/复用决策/发版）
├── STANDARDS.md            # 多语言工程规范、版本矩阵与下游接入指南
├── FORMATTING.md           # 跨语言格式优先级与 Git diff 轻量门禁规范
├── ROADMAP.md              # 多语言能力矩阵与演进路线图
├── RULES.md                # 强制提交身份与公开内容/凭证安全红线
├── AGENTS.md / CLAUDE.md   # 编码智能体双模式路由入口（下游使用 vs 本仓维护）
├── Makefile                # 一键多语言 manifest / doctor / standards / version-check / lint / test / check
├── standards/
│   ├── versions.toml       # 权威语言与工具链版本钉扎（Single Source of Truth）
│   ├── agent-specs/        # 模块化 Agent 编程规范画像（core / testing / supply-chain-ci / persistence-sqlite / memory-governance）
│   └── templates/          # 可复用标准配置（含 AGENTS.template.md / RULES.template.md / .npmrc / cargo-deny.toml）
├── tools/                  # 零依赖 Python 3.11+ 标准库统一 Agent CLI 与子工具
│   ├── norma_cli.py        # 统一单入口（manifest / doctor / audit / sync / fleet / hygiene / version / snippet，全 --json）
│   ├── agent_spec.py       # AGENTS.md Managed Block 托管块渲染、无损更新与防篡改/漂移校验
│   ├── release.py          # 四语言锁步版本校验与 dry-run-first 版本升级工具
│   ├── check_toolchains.py # 多语言工具链体检
│   ├── check_standards.py  # 本仓不变量自检与下游 9 语言 + .norma.toml 规范审计
│   ├── check_dependencies.py # 离线依赖供应链基线与漏洞豁免账本校验（禁脚本/冷却期/无裸 npx/锁一致）
│   ├── check_ci.py         # 离线 GitHub Actions CI 卫生审计（最小权限/超时/防漂移/凭证不落盘）
│   ├── ratchet.py          # 零依赖单调技术债棘轮引擎（entry/count 基线校验与 --prune 收窄）
│   ├── sync_standards.py   # 默认 --dry-run 的安全配置模板同步与 .norma.toml 落盘
│   ├── check_formatting.py # Git 对象级文本格式检查（跳过 R100 纯移动）
│   └── check_repo_hygiene.py # Git 对象级密钥/敏感文件名/大文件/跨平台路径护栏
├── contracts/              # 跨语言 JSON Schema (Draft 2020-12) 与四语言共享黄金夹具
│   └── fixtures/
├── pyproject.toml          # Python 包根清单（>=3.11，100% 向后兼容）
├── src/norma/              # Python 完整基础库（storage / retrieval / llm / memory / runtime / context / blobs / jobs / security / eval / web / testing）
├── tests/                  # Python 单测、TCK 契约套件、API 快照门禁与标准守卫
├── go/                     # Go 1.26.2 零依赖基础库（module github.com/LiShuMing/norma/go）
├── rust/                   # Rust Edition 2021 / MSRV 1.94 零依赖工作区（crate norma-core）
└── typescript/             # Node >=22.18 原生严格 TypeScript 零依赖包（@norma/core）
```

---

## 语言版本基线速览

权威定义见 [standards/versions.toml](standards/versions.toml) 与 [STANDARDS.md](STANDARDS.md)：

| 层级 | 语言 | 版本基线 | 格式 / 静态检查 |
| --- | --- | --- | --- |
| Primary | **Python** | `>=3.11`（CI `3.11/3.12/3.13`，推荐 `3.13`） | `ruff format` + `ruff check`（100 列）+ `mypy --strict` |
| Primary | **Rust** | Edition `2021`，MSRV `1.94` | `rustfmt`（100 列）+ `cargo clippy --all-targets -- -D warnings` |
| Primary | **Go** | `1.26.2` | `gofmt` + `go vet` + `golangci-lint` v2 + `go test -race` |
| Primary | **TypeScript** | Node `>=22.18`（CI `24`），TS `>=5.8`（目标 `7.0.2`） | `.editorconfig`（2 空格）+ 严格 `tsc --noEmit` + `node --test` |
| Reference | **C / C++** | C++20 / C11，CMake `>=3.22` | 单一根 `.clang-format`（100 列）+ `.clang-tidy` + ASAN/UBSAN |
| Reference | **Java** | **Java 21 LTS** 推荐（`17` LTS 最低） | `checkstyle.xml`（4 空格、100 列）+ `javac -Xlint:all -Werror` |
| Reference | **OCaml / Lean 4 / Shell** | OCaml `5.5.2` / Lean `4.35.0` / Bash | `.ocamlformat` / `-DwarningAsError=true` / `shellcheck -S warning` |

---

## 快速开始与使用

### 1. 面向 AI Agents 开箱即用 & 跨仓标准治理

直接将本仓库路径（或 [llms.txt](llms.txt) / [AGENTS.md](AGENTS.md) / [skills/norma/SKILL.md](skills/norma/SKILL.md)）交给任意 Coding Agent，即可通过零依赖统一入口 `tools/norma_cli.py`（全部子命令支持 `--json`）直接作业：

```bash
# 一键获取完整版本、能力模块、契约、模板与命令清单（JSON）
python3 tools/norma_cli.py manifest --json

# 体检本机主工程语言工具链
python3 tools/norma_cli.py doctor --tier primary --strict --json

# 对任意下游个人仓库做只读 9 语言规范审计（自动读取 .norma.toml）
python3 tools/norma_cli.py audit --target /path/to/repo --json

# 预览或应用标准配置模板 + .norma.toml 版本追踪（默认 --dry-run，--apply 落盘）
python3 tools/norma_cli.py sync --target /path/to/repo --langs python,go --init-governance --write-stamp
python3 tools/norma_cli.py sync --target /path/to/repo --langs python,go --init-governance --write-stamp --apply

# 输出当前版本钉扎的依赖与导入代码片段（python / go / rust / ts）
python3 tools/norma_cli.py snippet --lang go --source git

# 校验四语言锁步版本号或预览发版升级（vX.Y.Z + go/vX.Y.Z）
python3 tools/norma_cli.py version --check --json
python3 tools/norma_cli.py version --bump minor --json
```

### 2. 作为多语言基础库

```bash
# Python（根包，支持本地加速与 PostgreSQL/pgvector 可选 extras）
uv pip install -e .
uv pip install -e ".[all-local]"
uv pip install -e ".[postgres,pgvector]"

# Go（纯标准库，零外部依赖）
make -C go check

# Rust（Edition 2021 / MSRV 1.94，零外部依赖，离线可编可测）
make -C rust check

# TypeScript（Node >= 22.18 原生执行，零 node_modules）
make -C typescript check
```

### 3. 全量一键验证

```bash
make check
```
