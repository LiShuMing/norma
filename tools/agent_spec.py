#!/usr/bin/env python3
"""Managed-block Agent programming specification engine for Norma and downstream repos.

Renders compact, profile-driven ``AGENTS.md`` managed blocks from Norma's modular
``standards/agent-specs/*.md`` catalog, upserts them idempotently without overwriting
repository-specific rules, and audits downstream ``AGENTS.md`` files for tampering
or version/profile drift.
Zero third-party dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

BEGIN_MARKER = "<!-- BEGIN norma:managed-agent-spec -->"
END_MARKER = "<!-- END norma:managed-agent-spec -->"
META_LINE_RE = re.compile(
    r"^<!-- norma:meta version=(\S+) profiles=([a-z0-9,-]+) lang=(en|zh) sha256=([0-9a-f]{16}) -->$"
)

KNOWN_PROFILES: tuple[str, ...] = (
    "core",
    "testing",
    "supply-chain-ci",
    "persistence-sqlite",
    "memory-governance",
)
DEFAULT_PROFILES: tuple[str, ...] = ("core", "testing", "supply-chain-ci")
SUPPORTED_DOCS_LANGS: frozenset[str] = frozenset({"en", "zh"})

_PROFILE_BULLETS_EN: dict[str, tuple[str, tuple[str, ...]]] = {
    "core": (
        "Core Engineering & Verification (`core`)",
        (
            "Read `RULES.md` first and before any commit, amend, tag, or push; never commit "
            "secrets, `.env*` (except `.env.example`), runtime DBs, or non-public material.",
            "Validate inputs and resolve defaults at boundaries (fail closed); reuse shared "
            "Norma primitives before hand-rolling; keep comments concise (why, not how) and "
            "forbid file-wide lint/type suppressions.",
            "Iterate with targeted checks (`check-changed` / touched test files), run the full "
            "gate once before handoff, stop after 2 identical-cause failures to diagnose, and "
            "report `passed`, `failed`, `skipped`, and `never-run` honestly.",
        ),
    ),
    "testing": (
        "Deterministic Testing (`testing`)",
        (
            "Keep default suites 100% offline and deterministic (loopback, injectable clocks, "
            "independent fakes) with hardcoded expectations that fail if the fix is reverted.",
            "Avoid anti-patterns: no production-oracle tautologies, no mock-only/constant-list "
            "tests, no `*ForTests()` backdoors, no committed `.only`, and no unguarded "
            "`setTimeout`/wall-clock polling.",
        ),
    ),
    "supply-chain-ci": (
        "Dependency Supply Chain & CI (`supply-chain-ci`)",
        (
            "Keep `.npmrc` (`ignore-scripts=true`, >=72h release cooldown) or equivalent "
            "lockfile/script guards intact; never invoke bare `npx`, `pnpm dlx`, `bunx`, or "
            "`uvx` in scripts or CI.",
            "Pin exact tool/action versions, declare least-privilege CI `permissions`, "
            "`concurrency`, per-job `timeout-minutes`, and `persist-credentials: false`; track "
            "temporary advisories in time-bound `dependency-security-exceptions.json`.",
        ),
    ),
    "persistence-sqlite": (
        "SQLite Persistence (`persistence-sqlite`)",
        (
            "Enable `WAL`, `synchronous=NORMAL`, `foreign_keys=ON`, `temp_store=MEMORY`, and "
            "explicit `busy_timeout`; serialize writes and isolate heavy reads/checkpoints.",
            "Avoid non-transactional file writes inside SQLite transactions; separate rebuildable "
            "search/cache DBs from authority DBs and use idempotent receipts for side effects.",
        ),
    ),
    "memory-governance": (
        "Tiered Memory Governance (`memory-governance`)",
        (
            "Separate hot index, warm topics, cold archive (soft-delete tombstone), and "
            "deterministic code-authored journals; stamp provenance in the harness, not LLM prose.",
            "Mutate memory via versioned patches + tamper-proof out-of-band history (`Undo`), "
            "constrained tool-less consolidation ops (<=25% loss, archive-first), and stale-read "
            "re-add guards.",
        ),
    ),
}

_PROFILE_BULLETS_ZH: dict[str, tuple[str, tuple[str, ...]]] = {
    "core": (
        "核心工程与验证纪律（`core`）",
        (
            "任务开始与任何 commit/amend/tag/push 前先读 `RULES.md`；严禁提交密钥、"
            "`.env*`（`.env.example` 除外）、运行库或非公开内容。",
            "在边界显式校验并 fail-closed；优先复用 Norma 基础原语；注释只写 *why* 不复述代码，"
            "严禁文件级全局 lint/type 屏蔽。",
            "迭代期先跑变更定向检查，交接前跑一次全量门禁；同根因连败 2 次立即熔断排查，"
            "如实区分 `passed` / `failed` / `skipped` / `never-run`。",
        ),
    ),
    "testing": (
        "确定性反脆弱测试（`testing`）",
        (
            "默认测试 100% 离线确定（loopback、可注入时钟、独立 fake），调用真实入口并用硬编码预期"
            "确保回退修复时必然失败。",
            "禁止生产函数当 oracle、仅测 mock/常量清单、塞入 `*ForTests()` 后门、遗留 `.only` "
            "以及无注释 `setTimeout`/wall-clock 轮询断言。",
        ),
    ),
    "supply-chain-ci": (
        "依赖供应链与 CI 基线（`supply-chain-ci`）",
        (
            "保持 `.npmrc`（`ignore-scripts=true`、>=72h 冷却）或锁文件/脚本守卫完整；"
            "脚本与 CI 严禁裸跑 `npx` / `pnpm dlx` / `bunx` / `uvx`。",
            "CI 强制最小 `permissions`、`concurrency`、全 Job `timeout-minutes`、"
            "`persist-credentials: false` 与版本钉扎；临时漏洞豁免登记在带过期日的"
            "`dependency-security-exceptions.json`。",
        ),
    ),
    "persistence-sqlite": (
        "SQLite 持久化契约（`persistence-sqlite`）",
        (
            "统一开启 `WAL`、`synchronous=NORMAL`、`foreign_keys=ON`、`temp_store=MEMORY` "
            "与显式 `busy_timeout`；单写序列化并隔离重读与旁路 Checkpoint。",
            "避免在 SQLite 事务内做非事务文件写；可重建检索缓存库与权威库分离，"
            "副作用操作使用幂等回执并显式暴露不确定写错误。",
        ),
    ),
    "memory-governance": (
        "分层记忆治理契约（`memory-governance`）",
        (
            "区分热索引、温主题、冷归档（`tombstone` 软删不硬删）与纯代码确定性台账；"
            "证据与来源由宿主盖章而非模型自述。",
            "采用版本化增量 Patch + 域外防篡改历史（`Undo`）、无工具受控整理 Ops"
            "（单次流失 <=25%、先归档后精简）与并发防复活守卫。",
        ),
    ),
}


@dataclass(frozen=True, slots=True)
class AgentSpecFinding:
    """Single compliance finding from auditing a managed ``AGENTS.md`` block."""

    severity: str  # "error" | "warn"
    scope: str
    message: str


def normalize_profiles(raw_profiles: list[str] | tuple[str, ...] | None) -> list[str]:
    """Validate and deduplicate profile names while preserving canonical order."""
    if not raw_profiles:
        return list(DEFAULT_PROFILES)
    seen: list[str] = []
    for item in raw_profiles:
        key = item.strip().lower()
        if not key:
            continue
        if key not in KNOWN_PROFILES:
            raise ValueError(
                f"unknown agent-spec profile {item!r} (valid: {', '.join(KNOWN_PROFILES)})"
            )
        if key not in seen:
            seen.append(key)
    if "core" not in seen:
        seen.insert(0, "core")
    return seen


def _body_sha256(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def _render_body(profiles: list[str], docs_lang: str) -> str:
    catalog = _PROFILE_BULLETS_ZH if docs_lang == "zh" else _PROFILE_BULLETS_EN
    lines: list[str] = []
    if docs_lang == "zh":
        lines.append("## Norma 托管统一 Agent 编程规范")
        lines.append("")
        lines.append(
            "> 本区块由 Norma `sync --sync-agent-spec --apply` 自动维护，请勿手工修改；"
            "项目独有规则请写在区块之外。完整专题见 Norma `standards/agent-specs/`。"
        )
    else:
        lines.append("## Norma Managed Agent Baseline")
        lines.append("")
        lines.append(
            "> Managed by Norma (`sync --sync-agent-spec --apply`). Do not hand-edit inside "
            "this block; keep repo-specific rules outside. Full specs: Norma "
            "`standards/agent-specs/`."
        )
    for profile in profiles:
        heading, bullets = catalog[profile]
        lines.append("")
        lines.append(f"### {heading}")
        for bullet in bullets:
            lines.append(f"- {bullet}")
    return "\n".join(lines)


def render_managed_block(
    norma_version: str,
    profiles: list[str] | tuple[str, ...] | None = None,
    *,
    docs_lang: str = "en",
) -> str:
    """Render the deterministic Norma managed block for embedding in ``AGENTS.md``."""
    lang = docs_lang.strip().lower()
    if lang not in SUPPORTED_DOCS_LANGS:
        raise ValueError(f"unsupported docs_lang {docs_lang!r} (choose 'en' or 'zh')")
    ordered = normalize_profiles(profiles)
    body = _render_body(ordered, lang)
    digest = _body_sha256(body)
    meta = (
        f"<!-- norma:meta version={norma_version} "
        f"profiles={','.join(ordered)} lang={lang} sha256={digest} -->"
    )
    return "\n".join([BEGIN_MARKER, meta, "", body, END_MARKER])


def upsert_managed_block(existing_text: str | None, managed_block: str) -> str:
    """Insert or replace the Norma managed block while preserving all repo-specific text."""
    if existing_text is None or not existing_text.strip():
        return (
            "# AGENTS.md\n\n"
            f"{managed_block}\n\n"
            "## Repository-Specific Rules\n\n"
            "Add repository-specific architecture, commands, and module constraints below.\n"
        )

    begin_count = existing_text.count(BEGIN_MARKER)
    end_count = existing_text.count(END_MARKER)
    if begin_count != end_count or begin_count > 1:
        raise ValueError(
            "AGENTS.md has malformed or duplicate Norma managed-block markers; fix markers first"
        )

    if begin_count == 1:
        start = existing_text.index(BEGIN_MARKER)
        end = existing_text.index(END_MARKER)
        if end < start:
            raise ValueError("AGENTS.md has END marker before BEGIN marker")
        after_end = end + len(END_MARKER)
        updated = existing_text[:start] + managed_block + existing_text[after_end:]
        return updated if updated.endswith("\n") else updated + "\n"

    # Existing AGENTS.md has no markers yet: insert directly after the leading H1 heading.
    lines = existing_text.splitlines()
    insert_at = 0
    for idx, line in enumerate(lines):
        if line.startswith("# "):
            insert_at = idx + 1
            break
    prefix = "\n".join(lines[:insert_at]).rstrip("\n")
    suffix = "\n".join(lines[insert_at:]).lstrip("\n")
    parts: list[str] = []
    if prefix:
        parts.append(prefix)
    parts.append(managed_block)
    if suffix:
        parts.append(suffix)
    return "\n\n".join(parts).rstrip("\n") + "\n"


def audit_managed_agents_md(
    repo_root: Path,
    *,
    expected_version: str,
    profiles: list[str],
    docs_lang: str = "en",
    required: bool = False,
) -> list[AgentSpecFinding]:
    """Audit ``AGENTS.md`` managed block integrity, profile alignment, and version drift."""
    findings: list[AgentSpecFinding] = []
    agents_path = repo_root / "AGENTS.md"
    if not agents_path.is_file():
        if required:
            findings.append(
                AgentSpecFinding("error", "agent-spec", "missing AGENTS.md for managed agent spec")
            )
        return findings

    text = agents_path.read_text(encoding="utf-8")
    begin_count = text.count(BEGIN_MARKER)
    end_count = text.count(END_MARKER)
    if begin_count == 0 and end_count == 0:
        if required:
            findings.append(
                AgentSpecFinding(
                    "error",
                    "agent-spec",
                    "AGENTS.md missing Norma managed block "
                    "(run `norma_cli.py sync --sync-agent-spec --apply`)",
                )
            )
        return findings

    if begin_count != 1 or end_count != 1:
        return [
            AgentSpecFinding(
                "error",
                "agent-spec",
                "AGENTS.md has malformed or duplicate Norma managed-block markers",
            )
        ]

    start = text.index(BEGIN_MARKER)
    end = text.index(END_MARKER)
    if end < start:
        return [
            AgentSpecFinding(
                "error",
                "agent-spec",
                "AGENTS.md has Norma END marker before BEGIN marker",
            )
        ]

    inner = text[start + len(BEGIN_MARKER) : end].strip("\n")
    inner_lines = inner.splitlines()
    if not inner_lines:
        return [AgentSpecFinding("error", "agent-spec", "AGENTS.md Norma managed block is empty")]

    meta_match = META_LINE_RE.match(inner_lines[0].strip())
    if not meta_match:
        return [
            AgentSpecFinding(
                "error",
                "agent-spec",
                "AGENTS.md Norma managed block missing valid `<!-- norma:meta ... -->` header",
            )
        ]

    block_version = meta_match.group(1)
    block_profiles = [p for p in meta_match.group(2).split(",") if p]
    block_lang = meta_match.group(3)
    block_sha = meta_match.group(4)

    body = "\n".join(inner_lines[1:]).strip("\n")
    actual_sha = _body_sha256(body)
    if actual_sha != block_sha:
        findings.append(
            AgentSpecFinding(
                "error",
                "agent-spec",
                "AGENTS.md Norma managed block was hand-edited (sha256 mismatch); "
                "move custom rules outside markers and re-run `sync --sync-agent-spec --apply`",
            )
        )

    expected_profiles = normalize_profiles(profiles)
    if block_profiles != expected_profiles:
        findings.append(
            AgentSpecFinding(
                "error",
                "agent-spec",
                f"AGENTS.md managed profiles {block_profiles} drifted from "
                f".norma.toml {expected_profiles}; run `sync --sync-agent-spec --apply`",
            )
        )
    if block_lang != docs_lang:
        findings.append(
            AgentSpecFinding(
                "error",
                "agent-spec",
                f"AGENTS.md managed lang={block_lang!r} drifted from "
                f".norma.toml docs_lang={docs_lang!r}",
            )
        )

    canonical_body = _render_body(expected_profiles, docs_lang)
    if block_version == expected_version and body != canonical_body:
        findings.append(
            AgentSpecFinding(
                "error",
                "agent-spec",
                "AGENTS.md managed block text drifted from current Norma baseline; "
                "run `sync --sync-agent-spec --apply`",
            )
        )
    elif expected_version and block_version != expected_version:
        findings.append(
            AgentSpecFinding(
                "warn",
                "agent-spec",
                f"AGENTS.md managed block tracks Norma {block_version} "
                f"(current: {expected_version}); run `sync --sync-agent-spec --apply`",
            )
        )
    return findings
