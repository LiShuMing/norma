#!/usr/bin/env python3
"""Unified, agent-friendly, zero-dependency CLI for Norma standards and libraries.

Provides a single deterministic entry point with ``--json`` support on every subcommand:
- ``manifest``: Machine-readable catalog of versions, packages, contracts, templates, and commands.
- ``doctor``: Multi-language toolchain audit against ``standards/versions.toml``.
- ``audit``: Self-audit or 9-language standards compliance audit on any target repository.
- ``sync``: Dry-run-first template sync and ``.norma.toml`` version stamp writer.
- ``hygiene``: Combined Git-object formatting + credential/hygiene scan.
- ``version``: Lockstep SemVer check and dry-run-first multi-language version bumper.
- ``snippet``: Ready-to-paste dependency and import snippets for Python, Go, Rust, and TypeScript.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tomllib
from dataclasses import asdict
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import agent_spec  # noqa: E402
import check_formatting  # noqa: E402
import check_repo_hygiene  # noqa: E402
import check_standards  # noqa: E402
import check_toolchains  # noqa: E402
import release  # noqa: E402
import sync_standards  # noqa: E402

REPO_URL = "https://github.com/LiShuMing/norma"


def build_manifest(root: Path = ROOT) -> dict[str, object]:
    """Dynamically assemble Norma's machine-readable capability catalog from repo files."""
    version = release.read_root_version(root)
    std_data = check_standards.load_versions(root / "standards" / "versions.toml")
    versions = std_data.get("versions", {})
    policy = std_data.get("policy", {})

    py_pkg_root = root / "src" / "norma"
    python_modules = sorted(
        p.name for p in py_pkg_root.iterdir() if p.is_dir() and (p / "__init__.py").is_file()
    )
    go_root = root / "go"
    go_packages = sorted(p.name for p in go_root.iterdir() if p.is_dir() and any(p.glob("*.go")))
    rust_src = root / "rust" / "crates" / "norma-core" / "src"
    rust_modules = sorted(p.stem for p in rust_src.glob("*.rs") if p.stem != "lib")
    ts_src = root / "typescript" / "src"
    ts_modules = sorted(p.stem for p in ts_src.glob("*.ts") if p.stem != "index")
    contracts = sorted(p.name for p in (root / "contracts").glob("*-v*.schema.json"))
    fixtures = sorted(p.name for p in (root / "contracts" / "fixtures").glob("*.json"))
    templates = sorted(p.name for p in (root / "standards" / "templates").iterdir() if p.is_file())
    specs_dir = root / "standards" / "agent-specs"
    agent_specs = (
        sorted(p.name for p in specs_dir.glob("*.md") if p.is_file()) if specs_dir.is_dir() else []
    )

    return {
        "schema_version": 1,
        "name": "norma",
        "repository": REPO_URL,
        "version": version,
        "git_tag": f"v{version}",
        "go_tag": f"go/v{version}",
        "entry_points": {
            "agent_sitemap": "llms.txt",
            "agent_guide": "AGENTS.md",
            "agent_skill": "skills/norma/SKILL.md",
            "mandatory_rules": "RULES.md",
            "standards": "STANDARDS.md",
            "versioning": "VERSIONING.md",
            "versions_toml": "standards/versions.toml",
            "cli": "tools/norma_cli.py",
        },
        "policy": policy,
        "toolchain_versions": versions,
        "libraries": {
            "python": {
                "path": "src/norma",
                "install": f'uv pip install "norma @ git+{REPO_URL}.git@v{version}"',
                "modules": python_modules,
            },
            "go": {
                "path": "go",
                "module": "github.com/LiShuMing/norma/go",
                "tag": f"go/v{version}",
                "packages": go_packages,
            },
            "rust": {
                "path": "rust/crates/norma-core",
                "crate": "norma-core",
                "tag": f"v{version}",
                "modules": rust_modules,
            },
            "typescript": {
                "path": "typescript",
                "package": "@norma/core",
                "runtime": "node >=22.18 (zero node_modules)",
                "modules": ts_modules,
            },
        },
        "contracts": contracts,
        "fixtures": fixtures,
        "templates": templates,
        "agent_profiles": list(agent_spec.KNOWN_PROFILES),
        "agent_specs": agent_specs,
        "reusable_workflow": f"LiShuMing/norma/.github/workflows/norma-audit.yml@v{version}",
        "commands": {
            "manifest": "python3 tools/norma_cli.py manifest --json",
            "doctor": "python3 tools/norma_cli.py doctor --tier primary --strict --json",
            "audit_self": "python3 tools/norma_cli.py audit --json",
            "audit_target": "python3 tools/norma_cli.py audit --target <repo> --json",
            "sync_preview": "python3 tools/norma_cli.py sync --target <repo> --langs python,go",
            "sync_apply": (
                "python3 tools/norma_cli.py sync --target <repo> --langs python,go "
                "--init-governance --init-supply-chain --sync-agent-spec --write-stamp --apply"
            ),
            "fleet_audit": "python3 tools/norma_cli.py fleet audit --config <fleet.toml> --json",
            "fleet_sync": "python3 tools/norma_cli.py fleet sync --config <fleet.toml> --json",
            "hygiene": "python3 tools/norma_cli.py hygiene --repo <repo> --json",
            "version_check": "python3 tools/norma_cli.py version --check --json",
            "snippet": "python3 tools/norma_cli.py snippet --lang python",
        },
    }


def build_snippet(lang: str, *, source: str = "git", root: Path = ROOT) -> dict[str, str]:
    """Return copy-pasteable dependency and import snippets pinned to current ``VERSION``."""
    ver = release.read_root_version(root)
    aliases = {"py": "python", "ts": "typescript"}
    key = aliases.get(lang.strip().lower(), lang.strip().lower())

    if key == "python":
        dep = (
            f'uv pip install -e "{root}"'
            if source == "local"
            else f'uv pip install "norma @ git+{REPO_URL}.git@v{ver}"'
        )
        code = (
            "from norma.blobs import ContentAddressedBlobStore, Envelope\n"
            "from norma.jobs import CircuitBreaker\n"
            "from norma.retrieval import fuse_channels\n"
            "from norma.security import Redactor, validate_public_http_url\n"
            "from norma.web import canonicalize_url\n"
        )
    elif key == "go":
        dep = (
            f"go mod edit -require=github.com/LiShuMing/norma/go@v{ver} "
            f"-replace=github.com/LiShuMing/norma/go={root / 'go'}"
            if source == "local"
            else f"go get github.com/LiShuMing/norma/go@v{ver}  # requires git tag go/v{ver}"
        )
        code = (
            "import (\n"
            '    "github.com/LiShuMing/norma/go/blobs"\n'
            '    "github.com/LiShuMing/norma/go/contracts"\n'
            '    "github.com/LiShuMing/norma/go/eval"\n'
            '    "github.com/LiShuMing/norma/go/jobs"\n'
            '    "github.com/LiShuMing/norma/go/retrieval"\n'
            '    "github.com/LiShuMing/norma/go/security"\n'
            '    "github.com/LiShuMing/norma/go/web"\n'
            ")\n"
        )
    elif key == "rust":
        dep = (
            f'norma-core = {{ path = "{root / "rust" / "crates" / "norma-core"}" }}'
            if source == "local"
            else f'norma-core = {{ git = "{REPO_URL}.git", tag = "v{ver}" }}'
        )
        code = (
            "use norma_core::blobs::{ContentAddressedBlobStore, Envelope};\n"
            "use norma_core::jobs::CircuitBreaker;\n"
            "use norma_core::retrieval::fuse_channels;\n"
            "use norma_core::security::{Redactor, validate_public_http_url};\n"
            "use norma_core::web::canonicalize_url;\n"
        )
    elif key == "typescript":
        dep = (
            f"// Node >=22.18 native TypeScript import (zero node_modules)\n"
            f"// Path: {root / 'typescript' / 'src' / 'index.ts'}"
            if source == "local"
            else f"// Vendor or submodule {REPO_URL}.git at tag v{ver} (typescript/src/index.ts)"
        )
        code = (
            "import {\n"
            "  canonicalizeUrl,\n"
            "  CircuitBreaker,\n"
            "  ContentAddressedBlobStore,\n"
            "  fuseChannels,\n"
            "  Redactor,\n"
            "  validatePublicHttpUrl,\n"
            '} from "./path/to/norma/typescript/src/index.ts";\n'
        )
    else:
        raise ValueError(f"unsupported snippet language: {lang!r} (choose python, go, rust, ts)")

    return {
        "lang": key,
        "version": ver,
        "source": source,
        "dependency": dep,
        "usage": code,
    }


def _run_hygiene(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="norma_cli.py hygiene")
    parser.add_argument("--repo", type=Path, default=None, help="Target Git repository path")
    parser.add_argument("--base", default=None, help="Base commit/tree SHA")
    parser.add_argument("--head", default=None, help="Head commit SHA")
    parser.add_argument("--allow-large", action="store_true", help="Skip blob size limit check")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    args = parser.parse_args(argv)

    try:
        fmt_errors = check_formatting.check(args.base, args.head, repo=args.repo)
        hyg_errors = check_repo_hygiene.check(
            args.base,
            args.head,
            repo=args.repo,
            allow_large=True if args.allow_large else None,
        )
    except (ValueError, subprocess.CalledProcessError) as exc:
        print(f"hygiene: {exc}", file=sys.stderr)
        return 2

    ok = not fmt_errors and not hyg_errors
    if args.json:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "ok": ok,
                    "formatting_errors": fmt_errors,
                    "hygiene_errors": hyg_errors,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        for err in fmt_errors:
            print(f"[FORMAT] {err}", file=sys.stderr)
        for err in hyg_errors:
            print(f"[HYGIENE] {err}", file=sys.stderr)
        if ok:
            print("Norma formatting and repository hygiene checks passed.")
    return 0 if ok else 1


def _load_fleet_repos(config_path: Path) -> list[Path]:
    data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1:
        raise ValueError("fleet config schema_version must be 1")
    raw_repos = data.get("repos")
    if not isinstance(raw_repos, list) or not all(
        isinstance(r, str) and r.strip() for r in raw_repos
    ):
        raise ValueError("fleet config 'repos' must be a list of non-empty paths")
    return [Path(r).expanduser().resolve() for r in raw_repos]


def _run_fleet(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="norma_cli.py fleet")
    parser.add_argument("action", choices=("audit", "sync"), help="Fleet action")
    parser.add_argument(
        "--config",
        type=Path,
        required=True,
        help="Path to local fleet.toml listing target repositories (kept outside Norma)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply sync changes across fleet repos (sync only; default is dry-run)",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Fail fleet audit on warnings as well as errors",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    args = parser.parse_args(argv)

    try:
        repos = _load_fleet_repos(args.config.expanduser().resolve())
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        print(f"fleet: {exc}", file=sys.stderr)
        return 2

    results: list[dict[str, object]] = []
    has_failure = False

    for repo in repos:
        if not repo.is_dir():
            has_failure = True
            results.append({"repo": str(repo), "ok": False, "error": "directory not found"})
            continue

        if args.action == "audit":
            findings = check_standards.audit_target_repo(repo)
            errs = [f for f in findings if f.severity == "error"]
            warns = [f for f in findings if f.severity == "warn"]
            ok = not errs and not (args.strict_warnings and warns)
            if not ok:
                has_failure = True
            results.append(
                {
                    "repo": str(repo),
                    "ok": ok,
                    "errors": len(errs),
                    "warnings": len(warns),
                    "findings": [asdict(f) for f in findings],
                }
            )
        else:
            stamp_path = repo / ".norma.toml"
            stamp: dict[str, object] = {}
            if stamp_path.is_file():
                try:
                    stamp = tomllib.loads(stamp_path.read_text(encoding="utf-8"))
                except tomllib.TOMLDecodeError as exc:
                    has_failure = True
                    results.append({"repo": str(repo), "ok": False, "error": str(exc)})
                    continue
            raw_langs = stamp.get("langs")
            langs = (
                [str(x) for x in raw_langs]
                if isinstance(raw_langs, list) and raw_langs
                else check_standards.detect_languages(repo)
            )
            raw_profiles = stamp.get("profiles")
            profiles = [str(x) for x in raw_profiles] if isinstance(raw_profiles, list) else None
            agent_cfg = stamp.get("agent")
            managed = (
                bool(agent_cfg.get("managed_agents_md", False))
                if isinstance(agent_cfg, dict)
                else False
            )
            docs_lang = (
                str(agent_cfg.get("docs_lang", "en")) if isinstance(agent_cfg, dict) else "en"
            )
            raw_paths = stamp.get("paths")
            lang_paths = (
                {str(k): str(v) for k, v in raw_paths.items()}
                if isinstance(raw_paths, dict) and raw_paths
                else None
            )
            try:
                actions = sync_standards.plan_and_sync(
                    repo,
                    langs,
                    sync_agent_spec=managed,
                    profiles=profiles,
                    docs_lang=docs_lang,
                    write_stamp=stamp_path.is_file(),
                    lang_paths=lang_paths,
                    apply=args.apply,
                )
            except (ValueError, FileNotFoundError, OSError) as exc:
                has_failure = True
                results.append({"repo": str(repo), "ok": False, "error": str(exc)})
            else:
                results.append(
                    {
                        "repo": str(repo),
                        "ok": True,
                        "dry_run": not args.apply,
                        "actions": [asdict(a) for a in actions],
                    }
                )

    if args.json:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "action": args.action,
                    "ok": not has_failure,
                    "repos": results,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        for item in results:
            status = "OK" if item.get("ok") else "FAIL"
            print(f"[{status}] {item['repo']}")
    return 1 if has_failure else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="norma_cli.py",
        description="Unified zero-dependency CLI for Norma standards and multi-language libraries.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_manifest = sub.add_parser("manifest", help="Print machine-readable Norma capability catalog")
    p_manifest.add_argument("--json", action="store_true", help="Emit JSON output (default)")

    p_snippet = sub.add_parser("snippet", help="Print dependency & import snippet for a language")
    p_snippet.add_argument("--lang", required=True, help="Target language (python, go, rust, ts)")
    p_snippet.add_argument(
        "--source",
        choices=("git", "local"),
        default="git",
        help="Generate Git tag pin or local checkout path snippet (default: git)",
    )
    p_snippet.add_argument("--json", action="store_true", help="Emit JSON output")

    # Pass-through subcommands keep all flags of their underlying zero-dep scripts.
    for name, help_text in (
        ("doctor", "Audit host multi-language toolchains"),
        ("audit", "Audit Norma itself or any --target repository"),
        ("sync", "Dry-run-first template sync into --target repository"),
        ("fleet", "Audit or sync multiple repositories from a local fleet.toml"),
        ("hygiene", "Run combined Git formatting and secret/hygiene checks"),
        ("version", "Check or bump lockstep SemVer across all languages"),
    ):
        sub.add_parser(name, help=help_text, add_help=False)

    args, remainder = parser.parse_known_args(argv)
    cmd = str(args.command)

    if cmd == "manifest":
        payload = build_manifest(ROOT)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    if cmd == "snippet":
        try:
            snip = build_snippet(args.lang, source=args.source, root=ROOT)
        except ValueError as exc:
            print(f"snippet: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(snip, indent=2, ensure_ascii=False))
        else:
            print(f"# Norma {snip['version']} ({snip['lang']} / {snip['source']})")
            print(snip["dependency"])
            print()
            print(snip["usage"], end="")
        return 0
    if cmd == "doctor":
        return check_toolchains.main(remainder)
    if cmd == "audit":
        return check_standards.main(remainder)
    if cmd == "sync":
        return sync_standards.main(remainder)
    if cmd == "fleet":
        return _run_fleet(remainder)
    if cmd == "hygiene":
        return _run_hygiene(remainder)
    if cmd == "version":
        return release.main(remainder)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
