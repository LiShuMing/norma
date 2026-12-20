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
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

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
        "commands": {
            "manifest": "python3 tools/norma_cli.py manifest --json",
            "doctor": "python3 tools/norma_cli.py doctor --tier primary --strict --json",
            "audit_self": "python3 tools/norma_cli.py audit --json",
            "audit_target": "python3 tools/norma_cli.py audit --target <repo> --json",
            "sync_preview": "python3 tools/norma_cli.py sync --target <repo> --langs python,go",
            "sync_apply": (
                "python3 tools/norma_cli.py sync --target <repo> --langs python,go "
                "--init-governance --write-stamp --apply"
            ),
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
    if cmd == "hygiene":
        return _run_hygiene(remainder)
    if cmd == "version":
        return release.main(remainder)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
