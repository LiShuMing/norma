#!/usr/bin/env python3
"""Offline dependency supply-chain & security-exception auditor for Norma.

Validates Node/TypeScript, Python, Rust, and Go dependency manifests, lockfiles,
lifecycle-script guards, release-age cooldowns, runtime pin alignment, ephemeral
package execution bans, and time-bound SHA-256-verified vulnerability exception ledgers.
Zero third-party dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSIONS_PATH = ROOT / "standards" / "versions.toml"

VERSION_NUM_RE = re.compile(r"(\d+(?:\.\d+)*)")
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PACKAGE_MANAGER_RE = re.compile(
    r"^(npm|pnpm|yarn|bun)@(\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?)(?:\+[A-Za-z0-9._-]+)?$"
)
ADVISORY_ID_RE = re.compile(
    r"^(?:GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}"
    r"|CVE-\d{4}-\d{4,7}"
    r"|RUSTSEC-\d{4}-\d{4}"
    r"|PYSEC-\d{4}-\d{1,6}"
    r"|GO-\d{4}-\d{4})$",
    re.IGNORECASE,
)
EPHEMERAL_EXEC_RE = re.compile(
    r"(?:^|[;&|(\s])(?:npx(?!\s+--no-install\b)|pnpm\s+dlx|yarn\s+dlx|bunx|uvx)\b"
)
FLOATING_NODE_SPECS = frozenset({"", "*", "latest", "next", "canary", "alpha", "beta", "x", "X"})
LOCAL_NODE_PREFIXES = ("workspace:", "file:", "link:", "portal:", "catalog:")
EXCEPTION_ALLOWED_KEYS = frozenset(
    {"workspace", "package", "version", "advisory", "owner", "reason", "expires", "patch"}
)
PATCH_ALLOWED_KEYS = frozenset({"path", "sha256"})
PY_REQ_SPEC_RE = re.compile(r"(?:===|==|~=|!=|<=|>=|<|>|@)")


@dataclass(frozen=True, slots=True)
class DependencyFinding:
    """Single offline dependency supply-chain compliance finding."""

    severity: str  # "error" | "warn"
    scope: str
    message: str


@dataclass(frozen=True, slots=True)
class DependencyPolicy:
    """Policy parameters loaded from ``standards/versions.toml [dependency_policy]``."""

    min_release_age_hours: int = 72
    require_ignore_scripts: bool = True
    forbid_ephemeral_exec: bool = True
    max_exception_days: int = 180
    exceptions_file: str = "dependency-security-exceptions.json"


def load_dependency_policy(manifest: dict[str, object]) -> DependencyPolicy:
    """Extract :class:`DependencyPolicy` from a parsed ``standards/versions.toml`` dict."""
    raw = manifest.get("dependency_policy")
    if not isinstance(raw, dict):
        return DependencyPolicy()

    def _int_opt(key: str, default: int) -> int:
        val = raw.get(key, default)
        return val if isinstance(val, int) and not isinstance(val, bool) and val >= 0 else default

    def _bool_opt(key: str, default: bool) -> bool:
        val = raw.get(key, default)
        return val if isinstance(val, bool) else default

    exc_file = raw.get("exceptions_file", "dependency-security-exceptions.json")
    exc_name = (
        exc_file.strip()
        if isinstance(exc_file, str) and exc_file.strip()
        else "dependency-security-exceptions.json"
    )
    return DependencyPolicy(
        min_release_age_hours=_int_opt("min_release_age_hours", 72),
        require_ignore_scripts=_bool_opt("require_ignore_scripts", True),
        forbid_ephemeral_exec=_bool_opt("forbid_ephemeral_exec", True),
        max_exception_days=_int_opt("max_exception_days", 180),
        exceptions_file=exc_name,
    )


def _version_tuple(raw: str) -> tuple[int, ...] | None:
    match = VERSION_NUM_RE.search(raw)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _version_at_least(raw: str, minimum: str) -> bool:
    got = _version_tuple(raw)
    want = _version_tuple(minimum)
    if got is None or want is None:
        return False
    width = max(len(got), len(want))
    return got + (0,) * (width - len(got)) >= want + (0,) * (width - len(want))


def _major_version(raw: str) -> int | None:
    parts = _version_tuple(raw)
    return parts[0] if parts else None


def _parse_npmrc(path: Path) -> dict[str, str]:
    """Parse key=value pairs from an ``.npmrc`` file, ignoring comments."""
    parsed: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        parsed[key.strip().lower()] = value.strip().strip('"').strip("'").lower()
    return parsed


def _candidate_dirs(primary: Path, repo_root: Path | None) -> list[Path]:
    dirs = [primary.resolve()]
    if repo_root is not None:
        resolved_root = repo_root.resolve()
        if resolved_root not in dirs:
            dirs.append(resolved_root)
    return dirs


def _has_cli_ignore_scripts(pkg: dict[str, object], dirs: list[Path]) -> bool:
    scripts = pkg.get("scripts")
    if isinstance(scripts, dict):
        for cmd in scripts.values():
            if isinstance(cmd, str) and "--ignore-scripts" in cmd:
                return True
    for directory in dirs:
        makefile = directory / "Makefile"
        if makefile.is_file() and "--ignore-scripts" in makefile.read_text(encoding="utf-8"):
            return True
    return False


def _audit_package_lock_parity(
    pkg: dict[str, object],
    lock_path: Path,
    findings: list[DependencyFinding],
) -> None:
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        findings.append(
            DependencyFinding("error", "dependencies", f"invalid {lock_path.name}: {exc}")
        )
        return
    if not isinstance(lock, dict):
        findings.append(
            DependencyFinding(
                "error",
                "dependencies",
                f"{lock_path.name} root must be a JSON object",
            )
        )
        return
    packages = lock.get("packages")
    if not isinstance(packages, dict):
        return
    root_importer = packages.get("")
    if not isinstance(root_importer, dict):
        return

    for section in ("dependencies", "devDependencies", "optionalDependencies"):
        declared = pkg.get(section)
        if not isinstance(declared, dict) or not declared:
            continue
        locked_section = root_importer.get(section)
        locked_map = locked_section if isinstance(locked_section, dict) else {}
        for name, spec in declared.items():
            if not isinstance(name, str) or not isinstance(spec, str):
                continue
            locked_spec = locked_map.get(name)
            if locked_spec != spec:
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"package-lock.json drifted from package.json for {section}.{name}: "
                        f"manifest={spec!r}, lockfile={locked_spec!r}",
                    )
                )


def _check_release_age_cooldown(
    dirs: list[Path],
    npmrc_entries: dict[str, str],
    policy: DependencyPolicy,
    findings: list[DependencyFinding],
) -> None:
    min_hours = policy.min_release_age_hours
    min_minutes = min_hours * 60
    min_days = min_hours / 24.0
    found_any = False

    # pnpm `.npmrc` uses minutes (`minimum-release-age`); npm uses days (`min-release-age`).
    if "minimum-release-age" in npmrc_entries:
        found_any = True
        raw_val = npmrc_entries["minimum-release-age"]
        if not raw_val.isdigit() or int(raw_val) < min_minutes:
            findings.append(
                DependencyFinding(
                    "warn",
                    "dependencies",
                    f".npmrc minimum-release-age={raw_val!r} is below baseline "
                    f"{min_minutes} min ({min_hours}h)",
                )
            )
    if "min-release-age" in npmrc_entries:
        found_any = True
        raw_val = npmrc_entries["min-release-age"]
        try:
            days_val = float(raw_val)
        except ValueError:
            days_val = -1.0
        if days_val < min_days:
            findings.append(
                DependencyFinding(
                    "warn",
                    "dependencies",
                    f".npmrc min-release-age={raw_val!r} is below baseline "
                    f"{min_days:g} day(s) ({min_hours}h)",
                )
            )

    for directory in dirs:
        pnpm_ws = directory / "pnpm-workspace.yaml"
        if pnpm_ws.is_file():
            text = pnpm_ws.read_text(encoding="utf-8")
            match = re.search(r"(?m)^\s*minimumReleaseAge\s*:\s*(\d+)\s*$", text)
            if match:
                found_any = True
                mins = int(match.group(1))
                if mins < min_minutes:
                    findings.append(
                        DependencyFinding(
                            "warn",
                            "dependencies",
                            f"pnpm-workspace.yaml minimumReleaseAge={mins} is below baseline "
                            f"{min_minutes} min ({min_hours}h)",
                        )
                    )

        dependabot = directory / ".github" / "dependabot.yml"
        if dependabot.is_file():
            text = dependabot.read_text(encoding="utf-8")
            if re.search(r"(?m)^\s*cooldown\s*:", text):
                found_any = True
                days_match = re.search(r"(?m)^\s*default-days\s*:\s*(\d+)\s*$", text)
                if days_match and int(days_match.group(1)) < min_days:
                    findings.append(
                        DependencyFinding(
                            "warn",
                            "dependencies",
                            f".github/dependabot.yml cooldown default-days="
                            f"{days_match.group(1)} is below baseline {min_days:g} day(s)",
                        )
                    )

    if not found_any and min_hours > 0:
        findings.append(
            DependencyFinding(
                "warn",
                "dependencies",
                f"no dependency release-age cooldown configured (baseline: >={min_hours}h via "
                f"pnpm minimumReleaseAge: {min_minutes}, .npmrc min-release-age={min_days:g}, "
                "or .github/dependabot.yml cooldown)",
            )
        )


def audit_node_dependencies(
    ts_dir: Path,
    versions: dict[str, object],
    policy: DependencyPolicy,
    *,
    repo_root: Path | None = None,
) -> list[DependencyFinding]:
    """Audit Node/TypeScript dependency pinning, lockfile parity, scripts, and cooldowns."""
    findings: list[DependencyFinding] = []
    pkg_path = ts_dir / "package.json"
    if not pkg_path.is_file():
        return findings

    try:
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [DependencyFinding("error", "dependencies", f"invalid package.json: {exc}")]
    if not isinstance(pkg, dict):
        return [DependencyFinding("error", "dependencies", "package.json root must be an object")]

    dirs = _candidate_dirs(ts_dir, repo_root)
    dep_sections = ("dependencies", "devDependencies", "optionalDependencies")
    has_external_deps = False

    # 1. Check declared dependency specifiers for floating wildcards or unsafe URLs.
    for section in dep_sections:
        entries = pkg.get(section)
        if not isinstance(entries, dict):
            continue
        for name, raw_spec in entries.items():
            if not isinstance(name, str) or not isinstance(raw_spec, str):
                continue
            spec = raw_spec.strip()
            if spec.startswith(LOCAL_NODE_PREFIXES):
                continue
            has_external_deps = True
            if spec.lower() in FLOATING_NODE_SPECS:
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"package.json {section}.{name}={raw_spec!r} "
                        "uses an unpinned floating range",
                    )
                )
            elif spec.startswith("http://") or spec.startswith("git+http://"):
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"package.json {section}.{name}={raw_spec!r} uses insecure plaintext HTTP",
                    )
                )
            elif spec.startswith(("git+https://", "git+ssh://", "github:")) and "#" not in spec:
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"package.json {section}.{name}={raw_spec!r} "
                        "git dependency must pin #tag or #sha",
                    )
                )

    # 2. Forbid unpinned ephemeral execution (`npx`, `pnpm dlx`, `yarn dlx`, `bunx`, `uvx`).
    if policy.forbid_ephemeral_exec:
        scripts = pkg.get("scripts")
        if isinstance(scripts, dict):
            for script_name, cmd in scripts.items():
                if not isinstance(cmd, str):
                    continue
                match = EPHEMERAL_EXEC_RE.search(cmd)
                if match:
                    findings.append(
                        DependencyFinding(
                            "error",
                            "dependencies",
                            f"package.json scripts.{script_name} invokes ephemeral "
                            f"{match.group(0).strip()!r}; lock tool in devDependencies "
                            "or an isolated audit workspace",
                        )
                    )

    # 3. Runtime pin alignment: engines.node vs .node-version vs @types/node vs typescript_min.
    engines = pkg.get("engines")
    node_engine = str(engines.get("node", "")) if isinstance(engines, dict) else ""
    engine_major = _major_version(node_engine) if node_engine else None
    node_min = str(versions.get("node_min", "22.18"))
    if node_engine and not _version_at_least(node_engine, node_min):
        findings.append(
            DependencyFinding(
                "warn",
                "dependencies",
                f"package.json engines.node={node_engine!r} is below baseline {node_min}",
            )
        )

    for directory in dirs:
        nv_file = directory / ".node-version"
        if nv_file.is_file():
            nv_raw = nv_file.read_text(encoding="utf-8").strip()
            if nv_raw:
                if not _version_at_least(nv_raw, node_min):
                    findings.append(
                        DependencyFinding(
                            "error",
                            "dependencies",
                            f".node-version={nv_raw!r} is below Norma baseline {node_min}",
                        )
                    )
                nv_major = _major_version(nv_raw)
                if engine_major is not None and nv_major is not None and nv_major != engine_major:
                    findings.append(
                        DependencyFinding(
                            "error",
                            "dependencies",
                            f".node-version major ({nv_major}) does not match "
                            f"package.json engines.node major ({engine_major})",
                        )
                    )
            break

    all_deps: dict[str, str] = {}
    for section in ("dependencies", "devDependencies"):
        entries = pkg.get(section)
        if isinstance(entries, dict):
            for name, spec in entries.items():
                if isinstance(name, str) and isinstance(spec, str):
                    all_deps[name] = spec

    if "@types/node" in all_deps and engine_major is not None:
        types_major = _major_version(all_deps["@types/node"])
        if types_major is not None and types_major != engine_major:
            findings.append(
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"@types/node ({all_deps['@types/node']!r}) major {types_major} does not "
                    f"match engines.node major {engine_major}",
                )
            )

    ts_min = str(versions.get("typescript_min", "5.8"))
    if "typescript" in all_deps and not _version_at_least(all_deps["typescript"], ts_min):
        findings.append(
            DependencyFinding(
                "warn",
                "dependencies",
                f"package.json typescript={all_deps['typescript']!r} is below baseline {ts_min}",
            )
        )

    # Zero-dependency packages (such as `@norma/core`) need no lockfile, .npmrc, or cooldown.
    if not has_external_deps:
        return findings

    # 4. Lockfile presence, packageManager pin alignment, and package-lock.json parity.
    lock_candidates = {
        "npm": "package-lock.json",
        "pnpm": "pnpm-lock.yaml",
        "yarn": "yarn.lock",
        "bun": "bun.lock",
    }
    present_locks: dict[str, Path] = {}
    for pm, filename in lock_candidates.items():
        for directory in dirs:
            candidate = directory / filename
            if candidate.is_file():
                present_locks[pm] = candidate
                break
    for directory in dirs:
        if (directory / "bun.lockb").is_file() and "bun" not in present_locks:
            present_locks["bun"] = directory / "bun.lockb"
            break

    if not present_locks:
        findings.append(
            DependencyFinding(
                "error",
                "dependencies",
                "package.json declares external dependencies without a committed lockfile",
            )
        )

    pm_raw = pkg.get("packageManager")
    if not isinstance(pm_raw, str) or not pm_raw.strip():
        findings.append(
            DependencyFinding(
                "warn",
                "dependencies",
                'package.json declares external dependencies without pinning "packageManager"',
            )
        )
    else:
        pm_match = PACKAGE_MANAGER_RE.match(pm_raw.strip())
        if not pm_match:
            findings.append(
                DependencyFinding(
                    "error",
                    "dependencies",
                    f'package.json packageManager={pm_raw!r} must pin exact "<pm>@<semver>"',
                )
            )
        else:
            pm_name = pm_match.group(1)
            expected_lock = lock_candidates[pm_name]
            if present_locks and pm_name not in present_locks:
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"packageManager={pm_raw!r} expects {expected_lock}, "
                        f"found {[p.name for p in present_locks.values()]}",
                    )
                )

    local_npm_lock = ts_dir / "package-lock.json"
    if local_npm_lock.is_file():
        _audit_package_lock_parity(pkg, local_npm_lock, findings)

    # 5. Lifecycle install-script guard (.npmrc ignore-scripts=true or pnpm-workspace.yaml).
    npmrc_entries: dict[str, str] = {}
    for directory in reversed(dirs):  # repo_root first, ts_dir overrides
        npmrc_path = directory / ".npmrc"
        if npmrc_path.is_file():
            npmrc_entries.update(_parse_npmrc(npmrc_path))

    if npmrc_entries.get("ignore-scripts") == "false":
        findings.append(
            DependencyFinding(
                "error",
                "dependencies",
                ".npmrc explicitly sets ignore-scripts=false, allowing third-party install scripts",
            )
        )

    has_npmrc_guard = npmrc_entries.get("ignore-scripts") == "true"
    has_pnpm_guard = False
    for directory in dirs:
        pnpm_ws = directory / "pnpm-workspace.yaml"
        if pnpm_ws.is_file():
            ws_text = pnpm_ws.read_text(encoding="utf-8")
            if re.search(
                r"(?m)^\s*(?:ignoreScripts\s*:\s*true|allowBuilds\s*:|onlyBuiltDependencies\s*:)",
                ws_text,
            ):
                has_pnpm_guard = True
                break

    if policy.require_ignore_scripts and not (has_npmrc_guard or has_pnpm_guard):
        if _has_cli_ignore_scripts(pkg, dirs):
            findings.append(
                DependencyFinding(
                    "warn",
                    "dependencies",
                    "install scripts pass --ignore-scripts, but repo lacks .npmrc "
                    "`ignore-scripts=true` (or pnpm-workspace.yaml allowBuilds) "
                    "to guard manual installs",
                )
            )
        else:
            findings.append(
                DependencyFinding(
                    "warn",
                    "dependencies",
                    "external Node dependencies lack .npmrc `ignore-scripts=true` "
                    "(or pnpm-workspace.yaml allowBuilds) to block lifecycle scripts",
                )
            )

    # 6. Release-age cooldown guard.
    _check_release_age_cooldown(dirs, npmrc_entries, policy, findings)
    return findings


def audit_makefile_ephemeral_exec(
    repo_root: Path,
    policy: DependencyPolicy,
) -> list[DependencyFinding]:
    """Flag unpinned ephemeral CLI execution (``npx``/``dlx``/``uvx``) inside root ``Makefile``."""
    findings: list[DependencyFinding] = []
    if not policy.forbid_ephemeral_exec:
        return findings
    makefile = repo_root / "Makefile"
    if not makefile.is_file():
        return findings

    for line_no, raw_line in enumerate(makefile.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw_line.startswith("\t"):
            continue
        recipe = raw_line.lstrip("\t ").lstrip("@-")
        if recipe.startswith("#") or recipe.startswith("echo "):
            continue
        match = EPHEMERAL_EXEC_RE.search(recipe)
        if match:
            findings.append(
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"Makefile:{line_no} invokes ephemeral {match.group(0).strip()!r}; "
                    "pin tool in lockfile instead",
                )
            )
    return findings


def audit_python_dependencies(py_dir: Path) -> list[DependencyFinding]:
    """Audit ``pyproject.toml`` dependency specifiers for wildcards, HTTP URLs, and bounds."""
    findings: list[DependencyFinding] = []
    pyproject = py_dir / "pyproject.toml"
    if not pyproject.is_file():
        return findings
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return findings

    project = data.get("project")
    if not isinstance(project, dict):
        return findings

    def _inspect_req(raw_req: str, label: str, *, require_bound: bool) -> None:
        req = raw_req.strip()
        if not req:
            return
        if "http://" in req or "git+http://" in req:
            findings.append(
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"pyproject.toml {label} {req!r} uses insecure plaintext HTTP",
                )
            )
        if re.search(r"==\s*\*", req) or req == "*":
            findings.append(
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"pyproject.toml {label} {req!r} uses wildcard version",
                )
            )
        if "git+https://" in req or "git+ssh://" in req:
            after_proto = req.split("://", 1)[1]
            if "@" not in after_proto:
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"pyproject.toml {label} {req!r} git URL must pin @tag or @sha",
                    )
                )
        elif require_bound and not PY_REQ_SPEC_RE.search(req):
            findings.append(
                DependencyFinding(
                    "warn",
                    "dependencies",
                    f"pyproject.toml {label} {req!r} declares no version constraint",
                )
            )

    deps = project.get("dependencies")
    if isinstance(deps, list):
        for item in deps:
            if isinstance(item, str):
                _inspect_req(item, "[project].dependencies", require_bound=True)

    opt_deps = project.get("optional-dependencies")
    if isinstance(opt_deps, dict):
        for group, items in opt_deps.items():
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, str):
                    _inspect_req(
                        item,
                        f"[project.optional-dependencies].{group}",
                        require_bound=False,
                    )
    return findings


def audit_rust_dependencies(
    rust_dir: Path,
    *,
    repo_root: Path | None = None,
) -> list[DependencyFinding]:
    """Audit Cargo manifests for wildcards, lockfile presence, and ``cargo-deny`` hygiene."""
    findings: list[DependencyFinding] = []
    cargo = rust_dir / "Cargo.toml"
    if not cargo.is_file():
        return findings
    try:
        data = tomllib.loads(cargo.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return findings

    has_external = False

    def _scan_table(tbl: object, label: str) -> None:
        nonlocal has_external
        if not isinstance(tbl, dict):
            return
        for crate, spec in tbl.items():
            if isinstance(spec, str):
                has_external = True
                if spec.strip() == "*":
                    findings.append(
                        DependencyFinding(
                            "error",
                            "dependencies",
                            f"Cargo.toml {label}.{crate} uses forbidden wildcard '*'",
                        )
                    )
            elif isinstance(spec, dict):
                if "path" in spec and "version" not in spec and "git" not in spec:
                    continue
                if spec.get("workspace") is True:
                    continue
                has_external = True
                ver = spec.get("version")
                if isinstance(ver, str) and ver.strip() == "*":
                    findings.append(
                        DependencyFinding(
                            "error",
                            "dependencies",
                            f"Cargo.toml {label}.{crate} uses forbidden wildcard '*'",
                        )
                    )
                git_url = spec.get("git")
                if isinstance(git_url, str):
                    if git_url.startswith("http://"):
                        findings.append(
                            DependencyFinding(
                                "error",
                                "dependencies",
                                f"Cargo.toml {label}.{crate} uses insecure plaintext HTTP git URL",
                            )
                        )
                    if not any(k in spec for k in ("rev", "tag")):
                        findings.append(
                            DependencyFinding(
                                "error",
                                "dependencies",
                                f"Cargo.toml {label}.{crate} git dependency must pin rev or tag",
                            )
                        )

    _scan_table(data.get("dependencies"), "dependencies")
    _scan_table(data.get("dev-dependencies"), "dev-dependencies")
    _scan_table(data.get("build-dependencies"), "build-dependencies")
    workspace = data.get("workspace")
    if isinstance(workspace, dict):
        _scan_table(workspace.get("dependencies"), "workspace.dependencies")

    if not has_external:
        return findings

    dirs = _candidate_dirs(rust_dir, repo_root)
    if not any((d / "Cargo.lock").is_file() for d in dirs):
        findings.append(
            DependencyFinding(
                "warn",
                "dependencies",
                "Cargo.toml declares external crates without a committed Cargo.lock",
            )
        )

    deny_candidates = [
        *(d / name for d in dirs for name in ("deny.toml", "cargo-deny.toml")),
        *(d / "config" / name for d in dirs for name in ("deny.toml", "cargo-deny.toml")),
    ]
    deny_file = next((p for p in deny_candidates if p.is_file()), None)
    if deny_file is None:
        findings.append(
            DependencyFinding(
                "warn",
                "dependencies",
                "external Rust crates declared without cargo-deny.toml / deny.toml policy",
            )
        )
    else:
        try:
            deny_cfg = tomllib.loads(deny_file.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            findings.append(
                DependencyFinding("error", "dependencies", f"invalid {deny_file.name}: {exc}")
            )
        else:
            advisories = deny_cfg.get("advisories")
            if isinstance(advisories, dict):
                ignored = advisories.get("ignore")
                if isinstance(ignored, list) and ignored:
                    findings.append(
                        DependencyFinding(
                            "warn",
                            "dependencies",
                            f"{deny_file.name} [advisories].ignore lists {len(ignored)} item(s); "
                            "track time-bound exemptions in dependency-security-exceptions.json",
                        )
                    )
    return findings


def audit_go_dependencies(go_dir: Path) -> list[DependencyFinding]:
    """Audit ``go.mod`` to verify external module requirements have a committed ``go.sum``."""
    findings: list[DependencyFinding] = []
    gomod = go_dir / "go.mod"
    if not gomod.is_file():
        return findings

    text = gomod.read_text(encoding="utf-8")
    in_require_block = False
    has_require = False
    for raw_line in text.splitlines():
        line = raw_line.split("//", 1)[0].strip()
        if not line:
            continue
        if line.startswith("require ("):
            in_require_block = True
            continue
        if in_require_block:
            if line == ")":
                in_require_block = False
                continue
            has_require = True
            break
        if line.startswith("require "):
            has_require = True
            break

    if has_require and not (go_dir / "go.sum").is_file():
        findings.append(
            DependencyFinding(
                "error",
                "dependencies",
                "go.mod declares external modules without a committed go.sum",
            )
        )
    return findings


def _resolve_safe_subpath(repo_root: Path, rel_raw: str) -> Path | None:
    rel = Path(rel_raw)
    if rel.is_absolute() or ".." in rel.parts:
        return None
    resolved_root = repo_root.resolve()
    candidate = (resolved_root / rel).resolve()
    if candidate == resolved_root or resolved_root in candidate.parents:
        return candidate
    return None


def audit_dependency_exceptions(
    repo_root: Path,
    policy: DependencyPolicy,
    *,
    exceptions_relpath: str | None = None,
    today: date | None = None,
) -> list[DependencyFinding]:
    """Validate structured vulnerability exceptions: schema, expiry, and patch SHA-256."""
    findings: list[DependencyFinding] = []
    today_date = today or date.today()

    exc_path: Path | None = None
    if exceptions_relpath is not None:
        resolved = _resolve_safe_subpath(repo_root, exceptions_relpath)
        if resolved is None:
            return [
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"unsafe exceptions_file path escaping repository root: {exceptions_relpath!r}",
                )
            ]
        if not resolved.is_file():
            return [
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"configured dependency exceptions file not found: {exceptions_relpath!r}",
                )
            ]
        exc_path = resolved
    else:
        for candidate in (
            repo_root / policy.exceptions_file,
            repo_root / "config" / policy.exceptions_file,
        ):
            if candidate.is_file():
                exc_path = candidate
                break

    if exc_path is None:
        return findings

    try:
        payload = json.loads(exc_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [DependencyFinding("error", "dependencies", f"invalid {exc_path.name}: {exc}")]

    if not isinstance(payload, dict):
        return [
            DependencyFinding(
                "error",
                "dependencies",
                f"{exc_path.name} must be a JSON object with schema_version=1 and exceptions=[]",
            )
        ]
    if payload.get("schema_version") != 1:
        findings.append(
            DependencyFinding(
                "error",
                "dependencies",
                f"{exc_path.name} schema_version must be 1",
            )
        )
    entries = payload.get("exceptions")
    if not isinstance(entries, list):
        findings.append(
            DependencyFinding(
                "error",
                "dependencies",
                f"{exc_path.name} field 'exceptions' must be a JSON array",
            )
        )
        return findings

    for idx, entry in enumerate(entries):
        prefix = f"{exc_path.name}[{idx}]"
        if not isinstance(entry, dict):
            findings.append(
                DependencyFinding("error", "dependencies", f"{prefix}: entry must be an object")
            )
            continue
        unknown = sorted(set(entry.keys()) - EXCEPTION_ALLOWED_KEYS)
        if unknown:
            findings.append(
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"{prefix}: unknown field(s) {unknown}",
                )
            )
        required_keys = (
            "workspace",
            "package",
            "version",
            "advisory",
            "owner",
            "reason",
            "expires",
        )
        for req_key in required_keys:
            val = entry.get(req_key)
            if not isinstance(val, str) or not val.strip():
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"{prefix}: missing required non-empty string {req_key!r}",
                    )
                )

        pkg_name = str(entry.get("package", "")).strip()
        pkg_ver = str(entry.get("version", "")).strip()
        advisory = str(entry.get("advisory", "")).strip()
        reason = str(entry.get("reason", "")).strip()
        expires_raw = str(entry.get("expires", "")).strip()

        if pkg_ver and pkg_ver.lower() in FLOATING_NODE_SPECS:
            findings.append(
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"{prefix}: version {pkg_ver!r} must pin an exact version, not a wildcard",
                )
            )
        if advisory and not ADVISORY_ID_RE.match(advisory):
            findings.append(
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"{prefix}: advisory {advisory!r} is not a recognized "
                    "GHSA/CVE/RUSTSEC/PYSEC/GO ID",
                )
            )
        if reason and len(reason) < 10:
            findings.append(
                DependencyFinding(
                    "error",
                    "dependencies",
                    f"{prefix}: reason must explain mitigation/upgrade plan (>=10 chars)",
                )
            )

        if expires_raw:
            if not ISO_DATE_RE.match(expires_raw):
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"{prefix}: expires {expires_raw!r} must use YYYY-MM-DD format",
                    )
                )
            else:
                try:
                    exp_date = date.fromisoformat(expires_raw)
                except ValueError:
                    findings.append(
                        DependencyFinding(
                            "error",
                            "dependencies",
                            f"{prefix}: expires {expires_raw!r} is not a valid calendar date",
                        )
                    )
                else:
                    if exp_date < today_date:
                        findings.append(
                            DependencyFinding(
                                "error",
                                "dependencies",
                                f"{prefix}: expired exception for {pkg_name}@{pkg_ver} "
                                f"({advisory}, expired {expires_raw})",
                            )
                        )
                    elif (exp_date - today_date).days > policy.max_exception_days:
                        findings.append(
                            DependencyFinding(
                                "warn",
                                "dependencies",
                                f"{prefix}: exception expires in {(exp_date - today_date).days}d "
                                f"(exceeds {policy.max_exception_days}d policy)",
                            )
                        )

        patch = entry.get("patch")
        if patch is not None:
            if not isinstance(patch, dict):
                findings.append(
                    DependencyFinding("error", "dependencies", f"{prefix}: patch must be an object")
                )
                continue
            unknown_patch = sorted(set(patch.keys()) - PATCH_ALLOWED_KEYS)
            if unknown_patch:
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"{prefix}: patch has unknown field(s) {unknown_patch}",
                    )
                )
            patch_rel = patch.get("path")
            patch_sha = patch.get("sha256")
            if not isinstance(patch_rel, str) or not patch_rel.strip():
                findings.append(
                    DependencyFinding(
                        "error", "dependencies", f"{prefix}: patch.path must be a non-empty string"
                    )
                )
                continue
            if not isinstance(patch_sha, str) or not SHA256_HEX_RE.match(patch_sha):
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"{prefix}: patch.sha256 must be a 64-char lowercase hex SHA-256",
                    )
                )
                continue
            patch_path = _resolve_safe_subpath(repo_root, patch_rel)
            if patch_path is None:
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"{prefix}: patch.path escapes repository root: {patch_rel!r}",
                    )
                )
                continue
            if not patch_path.is_file():
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"{prefix}: patch file not found: {patch_rel!r}",
                    )
                )
                continue
            actual_sha = hashlib.sha256(patch_path.read_bytes()).hexdigest()
            if actual_sha != patch_sha:
                findings.append(
                    DependencyFinding(
                        "error",
                        "dependencies",
                        f"{prefix}: patch.sha256 mismatch for {patch_rel!r} "
                        f"(expected {patch_sha}, got {actual_sha})",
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

    with VERSIONS_PATH.open("rb") as fh:
        manifest = tomllib.load(fh)
    versions = manifest.get("versions", {})
    assert isinstance(versions, dict)
    policy = load_dependency_policy(manifest)

    target = args.target.resolve()
    findings: list[DependencyFinding] = []
    findings.extend(audit_makefile_ephemeral_exec(target, policy))
    findings.extend(audit_dependency_exceptions(target, policy))
    if (target / "package.json").is_file():
        findings.extend(audit_node_dependencies(target, versions, policy, repo_root=target))
    if (target / "pyproject.toml").is_file():
        findings.extend(audit_python_dependencies(target))
    if (target / "Cargo.toml").is_file():
        findings.extend(audit_rust_dependencies(target, repo_root=target))
    if (target / "go.mod").is_file():
        findings.extend(audit_go_dependencies(target))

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
            print(f"Norma dependency supply-chain checks passed for {target}.")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
