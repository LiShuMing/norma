#!/usr/bin/env python3
"""Cross-language toolchain doctor driven by ``standards/versions.toml``.

Non-destructive and 100% Python 3.11+ standard-library only. Never reads
``$HOME/.env`` or prints secret values.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSIONS_PATH = ROOT / "standards" / "versions.toml"
VERSION_RE = re.compile(r"(\d+\.\d+(?:\.\d+)?)")


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Declarative specification for one checked compiler, runtime, or linter."""

    name: str
    lang: str
    tier: str  # "core" | "primary" | "reference"
    level: str  # "required" | "recommended" | "optional"
    version_cmd: tuple[str, ...]
    min_version: str | None = None
    binary: str = ""
    install_hint: str = ""


@dataclass(frozen=True, slots=True)
class ToolStatus:
    """Observed host status of a single toolchain executable."""

    name: str
    lang: str
    tier: str
    level: str
    status: str  # "ok" | "warn" | "missing" | "activate"
    found_path: str
    detected_version: str
    min_version: str
    note: str
    install_hint: str


def parse_version_tuple(raw: str) -> tuple[int, ...] | None:
    """Extract the first numeric dotted version tuple from ``raw``."""
    match = VERSION_RE.search(raw)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def version_at_least(detected: str, minimum: str) -> bool:
    """Return True when ``detected`` is semantically >= ``minimum``."""
    got = parse_version_tuple(detected)
    want = parse_version_tuple(minimum)
    if got is None or want is None:
        return True
    width = max(len(got), len(want))
    got_padded = got + (0,) * (width - len(got))
    want_padded = want + (0,) * (width - len(want))
    return got_padded >= want_padded


def load_versions(manifest_path: Path = VERSIONS_PATH) -> dict[str, object]:
    """Load the ``[versions]`` table from ``standards/versions.toml``."""
    with manifest_path.open("rb") as fh:
        data = tomllib.load(fh)
    versions = data.get("versions", {})
    if not isinstance(versions, dict):
        raise ValueError(f"invalid [versions] section in {manifest_path}")
    return versions


def build_tool_specs(versions: dict[str, object]) -> list[ToolSpec]:
    """Construct the canonical multi-language toolchain catalog."""
    py_min = str(versions.get("python_min", "3.11"))
    ruff_min = str(versions.get("ruff_min", "0.17.0"))
    mypy_min = str(versions.get("mypy_min", "1.13"))
    rust_msrv = str(versions.get("rust_msrv", "1.94"))
    go_ver = str(versions.get("go", "1.26.2"))
    golangci_min = str(versions.get("golangci_lint_min", "2.0.0"))
    node_min = str(versions.get("node_min", "22.18"))
    ts_min = str(versions.get("typescript_min", "5.8"))
    cmake_min = str(versions.get("cmake_min", "3.22"))
    java_min = str(versions.get("java_min", "17"))
    ocaml_ver = str(versions.get("ocaml", "5.5.2"))
    dune_min = str(versions.get("dune_min", "3.20"))
    lean_ver = str(versions.get("lean4", "4.35.0"))
    shellcheck_min = str(versions.get("shellcheck_min", "0.9.0"))

    return [
        # Core repo tools
        ToolSpec("git", "core", "core", "required", ("git", "--version"), "2.29"),
        ToolSpec("make", "core", "core", "required", ("make", "--version")),
        ToolSpec("bash", "core", "core", "required", ("bash", "--version"), "4.0"),
        # Primary: Python
        ToolSpec("python3", "python", "primary", "required", ("python3", "--version"), py_min),
        ToolSpec("uv", "python", "primary", "recommended", ("uv", "--version")),
        ToolSpec("ruff", "python", "primary", "required", ("ruff", "--version"), ruff_min),
        ToolSpec("mypy", "python", "primary", "recommended", ("mypy", "--version"), mypy_min),
        ToolSpec("pytest", "python", "primary", "recommended", ("pytest", "--version")),
        # Primary: Rust
        ToolSpec("rustc", "rust", "primary", "required", ("rustc", "--version"), rust_msrv),
        ToolSpec("cargo", "rust", "primary", "required", ("cargo", "--version")),
        ToolSpec("rustfmt", "rust", "primary", "required", ("rustfmt", "--version")),
        ToolSpec(
            "clippy",
            "rust",
            "primary",
            "required",
            ("cargo", "clippy", "--version"),
            binary="cargo",
        ),
        # Primary: Go
        ToolSpec("go", "go", "primary", "required", ("go", "version"), go_ver),
        ToolSpec("gofmt", "go", "primary", "required", ("gofmt", "-h")),
        ToolSpec(
            "golangci-lint",
            "go",
            "primary",
            "recommended",
            ("golangci-lint", "--version"),
            golangci_min,
        ),
        # Primary: TypeScript / Node
        ToolSpec("node", "typescript", "primary", "required", ("node", "--version"), node_min),
        ToolSpec("tsc", "typescript", "primary", "required", ("tsc", "--version"), ts_min),
        # Reference: C/C++, Java, OCaml, Lean 4, Shell
        ToolSpec("g++", "cpp", "reference", "optional", ("g++", "--version"), "9.0"),
        ToolSpec("cmake", "cpp", "reference", "optional", ("cmake", "--version"), cmake_min),
        ToolSpec("clang-format", "cpp", "reference", "optional", ("clang-format", "--version")),
        ToolSpec("javac", "java", "reference", "optional", ("javac", "-version"), java_min),
        ToolSpec("ocaml", "ocaml", "reference", "optional", ("ocaml", "-version"), ocaml_ver),
        ToolSpec("dune", "ocaml", "reference", "optional", ("dune", "--version"), dune_min),
        ToolSpec("lean", "lean4", "reference", "optional", ("lean", "--version"), lean_ver),
        ToolSpec("lake", "lean4", "reference", "optional", ("lake", "--version")),
        ToolSpec(
            "shellcheck",
            "shell",
            "reference",
            "recommended",
            ("shellcheck", "--version"),
            shellcheck_min,
        ),
    ]


def _extra_search_dirs(env: dict[str, str], repo_root: Path) -> list[Path]:
    home = Path(env.get("HOME", str(Path.home())))
    candidates = [
        repo_root / ".venv" / "bin",
        home / ".local" / "bin",
        home / ".ENVS" / "bin",
        home / ".local" / "opt" / "jdk-21" / "bin",
        home / ".local" / "opt" / "jdk-17" / "bin",
        home / "go-sdk" / "bin",
        Path("/opt/rust/bin"),
        Path("/usr/local/bin"),
    ]
    return [d for d in candidates if d.is_dir()]


def _run_version(cmd: tuple[str, ...], *, env: dict[str, str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            list(cmd),
            capture_output=True,
            text=True,
            check=False,
            timeout=8,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if cmd[0] == "gofmt":
        return 0, "installed"
    if proc.returncode != 0:
        return proc.returncode, lines[0] if lines else f"exit {proc.returncode}"
    for line in lines:
        if VERSION_RE.search(line):
            return 0, line
    return 0, lines[0] if lines else "ok"


def check_tool(
    spec: ToolSpec,
    *,
    env: dict[str, str],
    extra_dirs: list[Path],
) -> ToolStatus:
    """Inspect a single tool on PATH and well-known user-local directories."""
    bin_name = spec.binary or spec.name
    current_path = env.get("PATH", "")
    found = shutil.which(bin_name, path=current_path)
    needs_activation = False
    probe_env = env

    if found is None and extra_dirs:
        extra_path = os.pathsep.join(str(d) for d in extra_dirs)
        found = shutil.which(bin_name, path=extra_path)
        if found is not None:
            needs_activation = True
            probe_env = {**env, "PATH": f"{extra_path}{os.pathsep}{current_path}"}

    if found is None:
        return ToolStatus(
            name=spec.name,
            lang=spec.lang,
            tier=spec.tier,
            level=spec.level,
            status="missing",
            found_path="-",
            detected_version="-",
            min_version=spec.min_version or "-",
            note="not found",
            install_hint=spec.install_hint,
        )

    rc, version_line = _run_version(spec.version_cmd, env=probe_env)
    if rc != 0:
        return ToolStatus(
            name=spec.name,
            lang=spec.lang,
            tier=spec.tier,
            level=spec.level,
            status="missing",
            found_path=found,
            detected_version="-",
            min_version=spec.min_version or "-",
            note=f"probe failed: {version_line}",
            install_hint=spec.install_hint,
        )

    if spec.min_version and not version_at_least(version_line, spec.min_version):
        return ToolStatus(
            name=spec.name,
            lang=spec.lang,
            tier=spec.tier,
            level=spec.level,
            status="warn",
            found_path=found,
            detected_version=version_line,
            min_version=spec.min_version,
            note=f"below min {spec.min_version}",
            install_hint=spec.install_hint,
        )

    return ToolStatus(
        name=spec.name,
        lang=spec.lang,
        tier=spec.tier,
        level=spec.level,
        status="activate" if needs_activation else "ok",
        found_path=found,
        detected_version=version_line,
        min_version=spec.min_version or "-",
        note="found outside active PATH" if needs_activation else "",
        install_hint=spec.install_hint,
    )


def _normalize_langs(raw: str | None) -> set[str] | None:
    if not raw:
        return None
    aliases = {"ts": "typescript", "py": "python", "c++": "cpp", "sh": "shell"}
    selected: set[str] = set()
    for part in raw.split(","):
        token = part.strip().lower()
        if token:
            selected.add(aliases.get(token, token))
    return selected


def run_doctor(
    *,
    tier: str = "all",
    langs: set[str] | None = None,
    manifest_path: Path = VERSIONS_PATH,
    repo_root: Path = ROOT,
) -> list[ToolStatus]:
    """Execute toolchain probes filtered by ``tier`` and/or ``langs``."""
    versions = load_versions(manifest_path)
    specs = build_tool_specs(versions)
    env = dict(os.environ)
    extra_dirs = _extra_search_dirs(env, repo_root)

    selected: list[ToolSpec] = []
    for spec in specs:
        if tier != "all" and spec.tier not in {"core", tier}:
            continue
        if langs is not None and spec.lang not in (langs | {"core"}):
            continue
        selected.append(spec)
    return [check_tool(spec, env=env, extra_dirs=extra_dirs) for spec in selected]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tier",
        choices=("all", "primary", "reference"),
        default="all",
        help="Filter toolchains by language tier (default: all)",
    )
    parser.add_argument(
        "--lang",
        default=None,
        help="Comma-separated language filter (e.g. python,go,rust,ts)",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any required tool is missing or below minimum version",
    )
    args = parser.parse_args(argv)

    statuses = run_doctor(tier=args.tier, langs=_normalize_langs(args.lang))
    required_failures = [
        item for item in statuses if item.level == "required" and item.status in {"missing", "warn"}
    ]

    if args.json:
        payload = {
            "schema_version": 1,
            "tier": args.tier,
            "required_failures": len(required_failures),
            "tools": [asdict(item) for item in statuses],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"{'TOOL':<15} {'LANG':<11} {'LEVEL':<11} {'STATUS':<9} {'MIN':<8} DETECTED")
        print("-" * 88)
        for item in statuses:
            ver = item.detected_version[:42]
            suffix = f" ({item.note})" if item.note else ""
            print(
                f"{item.name:<15} {item.lang:<11} {item.level:<11} "
                f"{item.status:<9} {item.min_version:<8} {ver}{suffix}"
            )

    if args.strict and required_failures:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
