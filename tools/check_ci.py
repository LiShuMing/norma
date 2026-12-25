#!/usr/bin/env python3
"""Offline GitHub Actions CI hygiene & supply-chain auditor for Norma.

Inspects ``.github/workflows/*.yml|*.yaml`` for least-privilege permissions,
concurrency cancellation, mandatory per-job ``timeout-minutes``, checkout
``persist-credentials: false``, floating action refs / tool versions,
install-script safety, and ephemeral remote execution bans.
Zero third-party dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FLOATING_ACTION_REF_RE = re.compile(
    r"uses\s*:\s*['\"]?([A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+)@(main|master|HEAD|latest)['\"]?(?:\s|$|#)"
)
CHECKOUT_ACTION_RE = re.compile(r"uses\s*:\s*['\"]?actions/checkout@[^\s'\"]+")
EPHEMERAL_EXEC_RE = re.compile(
    r"(?:^|[;&|(\s])(?:npx(?!\s+--no-install\b)|pnpm\s+dlx|yarn\s+dlx|bunx|uvx)\b"
)
NPM_INSTALL_RE = re.compile(r"(?:^|[;&|(\s])npm\s+(?:install|i|ci)\b")
PR_TARGET_HEAD_RE = re.compile(r"github\.event\.pull_request\.head\.(?:sha|ref)")
MAX_RECOMMENDED_TIMEOUT_MINUTES = 60


@dataclass(frozen=True, slots=True)
class CiFinding:
    """Single offline CI workflow hygiene finding."""

    severity: str  # "error" | "warn"
    scope: str
    message: str


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _strip_inline_comment(line: str) -> str:
    in_quote: str | None = None
    for idx, ch in enumerate(line):
        if in_quote is not None:
            if ch == in_quote:
                in_quote = None
        elif ch in ("'", '"'):
            in_quote = ch
        elif ch == "#" and (idx == 0 or line[idx - 1].isspace()):
            return line[:idx]
    return line


def _extract_top_level_blocks(lines: list[str]) -> dict[str, list[tuple[int, str]]]:
    """Group workflow lines by top-level (indent 0) YAML key."""
    blocks: dict[str, list[tuple[int, str]]] = {}
    current_key: str | None = None
    for line_no, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = _indent_of(raw)
        if indent == 0 and ":" in stripped and not stripped.startswith("-"):
            key = stripped.split(":", 1)[0].strip().strip("'\"")
            current_key = key
            blocks.setdefault(key, []).append((line_no, raw))
        elif current_key is not None:
            blocks[current_key].append((line_no, raw))
    return blocks


def _extract_jobs(
    jobs_block: list[tuple[int, str]],
) -> dict[str, list[tuple[int, str]]]:
    """Extract individual job line blocks under the top-level ``jobs:`` mapping."""
    jobs: dict[str, list[tuple[int, str]]] = {}
    if len(jobs_block) <= 1:
        return jobs
    job_indent: int | None = None
    current_job: str | None = None
    for line_no, raw in jobs_block[1:]:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = _indent_of(raw)
        if job_indent is None:
            job_indent = indent
        if indent == job_indent and ":" in stripped and not stripped.startswith("-"):
            job_name = stripped.split(":", 1)[0].strip().strip("'\"")
            current_job = job_name
            jobs.setdefault(job_name, []).append((line_no, raw))
        elif current_job is not None:
            jobs[current_job].append((line_no, raw))
    return jobs


def _audit_checkout_steps(
    rel_name: str,
    lines: list[str],
    findings: list[CiFinding],
) -> None:
    """Verify every ``actions/checkout`` step sets ``persist-credentials: false``."""
    total = len(lines)
    for idx, raw in enumerate(lines):
        if not CHECKOUT_ACTION_RE.search(_strip_inline_comment(raw)):
            continue
        step_indent = _indent_of(raw)
        # Step item starts with `- ` or aligns with sibling keys under the same step.
        is_list_item = raw.lstrip().startswith("-")
        base_indent = step_indent if is_list_item else max(0, step_indent - 2)
        has_persist_false = False
        for look in range(idx + 1, total):
            nxt = lines[look]
            nxt_stripped = nxt.strip()
            if not nxt_stripped or nxt_stripped.startswith("#"):
                continue
            nxt_indent = _indent_of(nxt)
            if nxt_indent < base_indent:
                break
            if nxt_indent == base_indent and nxt_stripped.startswith("-"):
                break
            if nxt_indent == step_indent and nxt_stripped.startswith("-"):
                break
            clean = _strip_inline_comment(nxt).strip()
            if re.match(r"^persist-credentials\s*:\s*false\s*$", clean):
                has_persist_false = True
                break
        if not has_persist_false:
            findings.append(
                CiFinding(
                    "warn",
                    "ci",
                    f"{rel_name}:{idx + 1}: actions/checkout missing `persist-credentials: false`",
                )
            )


def _audit_run_commands(
    rel_name: str,
    lines: list[str],
    *,
    repo_has_npmrc_ignore_scripts: bool,
    findings: list[CiFinding],
) -> None:
    """Inspect shell lines under ``run:`` steps for ephemeral exec and unsafe npm installs."""
    in_run_block = False
    run_block_indent = 0
    for line_no, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = _indent_of(raw)
        if in_run_block:
            if indent <= run_block_indent:
                in_run_block = False
            else:
                _check_shell_line(
                    rel_name,
                    line_no,
                    stripped,
                    repo_has_npmrc_ignore_scripts=repo_has_npmrc_ignore_scripts,
                    findings=findings,
                )
                continue

        clean = _strip_inline_comment(raw)
        run_match = re.match(r"^\s*(?:-\s+)?run\s*:\s*(.*)$", clean)
        if not run_match:
            continue
        rhs = run_match.group(1).strip()
        if rhs in ("|", "|-", "|+", ">", ">-", ">+"):
            in_run_block = True
            run_block_indent = indent
        elif rhs:
            _check_shell_line(
                rel_name,
                line_no,
                rhs,
                repo_has_npmrc_ignore_scripts=repo_has_npmrc_ignore_scripts,
                findings=findings,
            )


def _check_shell_line(
    rel_name: str,
    line_no: int,
    cmd: str,
    *,
    repo_has_npmrc_ignore_scripts: bool,
    findings: list[CiFinding],
) -> None:
    if cmd.startswith("#") or cmd.startswith("echo "):
        return
    eph = EPHEMERAL_EXEC_RE.search(cmd)
    if eph:
        findings.append(
            CiFinding(
                "error",
                "ci",
                f"{rel_name}:{line_no}: workflow invokes ephemeral {eph.group(0).strip()!r}; "
                "pin tool versions instead",
            )
        )
    if NPM_INSTALL_RE.search(cmd) and "--ignore-scripts" not in cmd:
        is_global = bool(re.search(r"(?:\s|^)(?:-g|--global)(?:\s|$)", cmd))
        if is_global or not repo_has_npmrc_ignore_scripts:
            findings.append(
                CiFinding(
                    "warn",
                    "ci",
                    f"{rel_name}:{line_no}: npm install/ci should pass `--ignore-scripts` "
                    "(or pin version + `--ignore-scripts` for global installs)",
                )
            )


def audit_workflow_file(
    wf_path: Path,
    repo_root: Path,
    *,
    repo_has_npmrc_ignore_scripts: bool = False,
) -> list[CiFinding]:
    """Audit a single GitHub Actions workflow YAML file offline."""
    findings: list[CiFinding] = []
    rel_name = str(wf_path.relative_to(repo_root))
    text = wf_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    blocks = _extract_top_level_blocks(lines)

    on_block = blocks.get("on", [])
    on_text = "\n".join(line for _, line in on_block)
    has_pr_or_push = bool(re.search(r"\b(?:push|pull_request)\b", on_text))
    has_pr_target = bool(re.search(r"\bpull_request_target\b", on_text))

    if has_pr_target and PR_TARGET_HEAD_RE.search(text):
        findings.append(
            CiFinding(
                "error",
                "ci",
                f"{rel_name}: pull_request_target workflow checks out untrusted PR head ref/SHA",
            )
        )

    has_top_permissions = "permissions" in blocks
    if has_pr_or_push and "concurrency" not in blocks:
        findings.append(
            CiFinding(
                "warn",
                "ci",
                f"{rel_name}: missing top-level `concurrency` block to cancel stale runs",
            )
        )

    jobs = _extract_jobs(blocks.get("jobs", []))
    jobs_without_perms: list[str] = []
    for job_name, job_lines in jobs.items():
        job_text = "\n".join(_strip_inline_comment(line) for _, line in job_lines)
        # Reusable workflow calls (`uses: ./.github/workflows/...`) manage timeouts in callee.
        is_reusable_call = bool(re.search(r"(?m)^\s{4}uses\s*:", job_text))
        if not has_top_permissions and not re.search(r"(?m)^\s+permissions\s*:", job_text):
            jobs_without_perms.append(job_name)
        if not is_reusable_call:
            tm_match = re.search(r"(?m)^\s+timeout-minutes\s*:\s*(\d+)\s*$", job_text)
            if not tm_match:
                findings.append(
                    CiFinding(
                        "error",
                        "ci",
                        f"{rel_name}: job {job_name!r} missing required `timeout-minutes`",
                    )
                )
            elif int(tm_match.group(1)) > MAX_RECOMMENDED_TIMEOUT_MINUTES:
                findings.append(
                    CiFinding(
                        "warn",
                        "ci",
                        f"{rel_name}: job {job_name!r} timeout-minutes={tm_match.group(1)} "
                        f"exceeds {MAX_RECOMMENDED_TIMEOUT_MINUTES}m recommendation",
                    )
                )

    if not has_top_permissions and jobs_without_perms:
        findings.append(
            CiFinding(
                "warn",
                "ci",
                f"{rel_name}: missing explicit `permissions` (least privilege, e.g. "
                "`permissions: {{ contents: read }}`)",
            )
        )

    for line_no, raw in enumerate(lines, start=1):
        clean = _strip_inline_comment(raw)
        ref_match = FLOATING_ACTION_REF_RE.search(clean)
        if ref_match:
            findings.append(
                CiFinding(
                    "error",
                    "ci",
                    f"{rel_name}:{line_no}: floating action ref "
                    f"{ref_match.group(1)}@{ref_match.group(2)}; pin a version tag or commit SHA",
                )
            )
        if re.match(r"^\s+version\s*:\s*['\"]?latest['\"]?\s*$", clean):
            findings.append(
                CiFinding(
                    "warn",
                    "ci",
                    f"{rel_name}:{line_no}: floating `version: latest` drifts CI results; "
                    "pin a major or exact version",
                )
            )

    _audit_checkout_steps(rel_name, lines, findings)
    _audit_run_commands(
        rel_name,
        lines,
        repo_has_npmrc_ignore_scripts=repo_has_npmrc_ignore_scripts,
        findings=findings,
    )
    return findings


def audit_ci_workflows(repo_root: Path) -> list[CiFinding]:
    """Audit all GitHub Actions workflow files under ``<repo_root>/.github/workflows``."""
    wf_dir = repo_root / ".github" / "workflows"
    if not wf_dir.is_dir():
        return []
    npmrc_path = repo_root / ".npmrc"
    repo_has_ignore_scripts = False
    if npmrc_path.is_file():
        npmrc_text = npmrc_path.read_text(encoding="utf-8")
        repo_has_ignore_scripts = bool(
            re.search(r"(?mi)^\s*ignore-scripts\s*=\s*true\s*$", npmrc_text)
        )

    findings: list[CiFinding] = []
    workflow_files = sorted(
        p for p in wf_dir.iterdir() if p.is_file() and p.suffix.lower() in {".yml", ".yaml"}
    )
    for wf_path in workflow_files:
        findings.extend(
            audit_workflow_file(
                wf_path,
                repo_root,
                repo_has_npmrc_ignore_scripts=repo_has_ignore_scripts,
            )
        )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        type=Path,
        default=ROOT,
        help="Repository root to audit (default: Norma itself)",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    args = parser.parse_args(argv)

    target = args.target.resolve()
    findings = audit_ci_workflows(target)
    errors = [f for f in findings if f.severity == "error"]
    warnings = [f for f in findings if f.severity == "warn"]

    if args.json:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "target": str(target),
                    "errors": len(errors),
                    "warnings": len(warnings),
                    "findings": [asdict(f) for f in findings],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        for f in findings:
            print(f"[{f.severity.upper()}] ({f.scope}) {f.message}", file=sys.stderr)
        if not findings:
            print(f"Norma CI workflow checks passed for {target}.")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
