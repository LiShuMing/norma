# Norma Standards & Reusable Templates (`standards/`)

本目录是跨仓库共享的多语言版本基线与格式化/静态检查配置模板的**唯一事实来源（Single Source of Truth）**。

## 内容说明

- [versions.toml](versions.toml)：机器可读的语言版本矩阵、最小支持版本、工具链版本与各语言模板映射。
- `templates/`：可直接复制到下游仓库根或对应子目录的标准配置文件：
  - `.editorconfig` — 通用缩进、UTF-8、LF 与第三方/生成目录豁免
  - `ruff.toml` — Python `>=3.11`（CI `3.13`）格式与静态规则基线（100 列）
  - `rustfmt.toml` & `cargo-lints.toml` — Rust Edition 2021 / MSRV 1.94 格式与 Clippy 安全规则
  - `golangci.yml` — Go 1.26.2 `golangci-lint` v2 规则集
  - `tsconfig.base.json` — Node `>=22.18` 零构建严格 TypeScript 配置
  - `.clang-format` & `.clang-tidy` — C++20 / C11 格式与静态检查基线
  - `checkstyle.xml` — Java 21 LTS（最低 17 LTS）Checkstyle 规则
  - `.ocamlformat` — OCaml 5.5.2 格式基线（100 列）
  - `.shellcheckrc` — Bash ShellCheck 规则
  - `CLAUDE.md` — 指向 `AGENTS.md` 的薄兼容入口模板
  - `AGENTS.template.md` & `RULES.template.md` — 新仓治理与提交安全规则起步模板

## 校验与接入

```bash
# 自检 norma 自身与所有模板/多语言包/工程不变量是否与 versions.toml 一致
python3 tools/check_standards.py

# 对任意目标仓库执行离线合规审计（支持全部 9 种语言，不修改目标仓库）
python3 tools/check_standards.py --target /path/to/repo --langs python,go

# 安全预览或同步标准模板到目标仓库（默认 --dry-run）
python3 tools/sync_standards.py --target /path/to/repo --langs python,go

# 检查本机多语言工具链是否满足 versions.toml 最低要求
python3 tools/check_toolchains.py
```

详细工程原则、语言分级与接入方式见根 [STANDARDS.md](../STANDARDS.md) 与 [FORMATTING.md](../FORMATTING.md)。
