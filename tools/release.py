#!/usr/bin/env python3
"""Lockstep SemVer version checker and dry-run-first bumper across all Norma languages.

Synchronizes root ``VERSION`` with:
- ``pyproject.toml``
- ``src/norma/__init__.py``
- ``go/version.go``
- ``rust/Cargo.toml``
- ``typescript/package.json``
- ``typescript/src/version.ts``
- ``standards/versions.toml``

Never runs ``git commit``, ``git tag``, or ``git push`` automatically.
Zero third-party dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_semver(raw: str) -> tuple[int, int, int]:
    """Parse strict ``MAJOR.MINOR.PATCH`` SemVer string."""
    match = SEMVER_RE.match(raw.strip())
    if not match:
        raise ValueError(f"invalid SemVer version: {raw!r} (expected MAJOR.MINOR.PATCH)")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def read_root_version(root: Path = ROOT) -> str:
    """Read and validate the canonical version from root ``VERSION``."""
    raw = (root / "VERSION").read_text(encoding="utf-8").strip()
    parse_semver(raw)
    return raw


def compute_next_version(current: str, spec: str) -> str:
    """Compute the target SemVer from ``major``/``minor``/``patch`` or explicit ``X.Y.Z``."""
    major, minor, patch = parse_semver(current)
    token = spec.strip().lower()
    if token == "major":
        return f"{major + 1}.0.0"
    if token == "minor":
        return f"{major}.{minor + 1}.0"
    if token == "patch":
        return f"{major}.{minor}.{patch + 1}"
    parse_semver(spec.strip())
    return spec.strip()


def read_all_versions(root: Path = ROOT) -> dict[str, str]:
    """Read declared versions from all lockstep Norma manifests and source files."""
    observed: dict[str, str] = {}

    version_file = root / "VERSION"
    observed["VERSION"] = (
        version_file.read_text(encoding="utf-8").strip() if version_file.is_file() else "<missing>"
    )

    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        observed["pyproject.toml"] = str(data.get("project", {}).get("version", "<missing>"))
    else:
        observed["pyproject.toml"] = "<missing>"

    init_py = root / "src" / "norma" / "__init__.py"
    if init_py.is_file():
        m = re.search(r'(?m)^__version__\s*=\s*"([^"]+)"', init_py.read_text(encoding="utf-8"))
        observed["src/norma/__init__.py"] = m.group(1) if m else "<missing>"
    else:
        observed["src/norma/__init__.py"] = "<missing>"

    go_ver = root / "go" / "version.go"
    if go_ver.is_file():
        m = re.search(r'(?m)^const\s+Version\s*=\s*"([^"]+)"', go_ver.read_text(encoding="utf-8"))
        observed["go/version.go"] = m.group(1) if m else "<missing>"
    else:
        observed["go/version.go"] = "<missing>"

    rust_cargo = root / "rust" / "Cargo.toml"
    if rust_cargo.is_file():
        data = tomllib.loads(rust_cargo.read_text(encoding="utf-8"))
        observed["rust/Cargo.toml"] = str(
            data.get("workspace", {}).get("package", {}).get("version", "<missing>")
        )
    else:
        observed["rust/Cargo.toml"] = "<missing>"

    ts_pkg = root / "typescript" / "package.json"
    if ts_pkg.is_file():
        pkg_data = json.loads(ts_pkg.read_text(encoding="utf-8"))
        observed["typescript/package.json"] = str(pkg_data.get("version", "<missing>"))
    else:
        observed["typescript/package.json"] = "<missing>"

    ts_ver = root / "typescript" / "src" / "version.ts"
    if ts_ver.is_file():
        m = re.search(
            r'(?m)^export\s+const\s+VERSION\s*=\s*"([^"]+)";',
            ts_ver.read_text(encoding="utf-8"),
        )
        observed["typescript/src/version.ts"] = m.group(1) if m else "<missing>"
    else:
        observed["typescript/src/version.ts"] = "<missing>"

    std_toml = root / "standards" / "versions.toml"
    if std_toml.is_file():
        data = tomllib.loads(std_toml.read_text(encoding="utf-8"))
        observed["standards/versions.toml"] = str(data.get("norma", {}).get("version", "<missing>"))
    else:
        observed["standards/versions.toml"] = "<missing>"

    return observed


def check_version_parity(root: Path = ROOT) -> list[str]:
    """Return a list of version-drift errors across all lockstep Norma manifests."""
    observed = read_all_versions(root)
    canonical = observed.get("VERSION", "<missing>")
    errors: list[str] = []
    try:
        parse_semver(canonical)
    except ValueError as exc:
        errors.append(f"VERSION: {exc}")
        return errors

    for relpath, found in observed.items():
        if found != canonical:
            errors.append(f"{relpath}: version {found!r} != canonical VERSION {canonical!r}")
    return errors


def _atomic_write_text(path: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=".norma-ver-", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _replace_once(text: str, pattern: str, replacement: str, label: str) -> str:
    updated, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if count != 1:
        raise ValueError(f"failed to locate version pattern in {label}")
    return updated


def bump_version(
    spec: str,
    *,
    root: Path = ROOT,
    apply: bool = False,
) -> dict[str, object]:
    """Plan (and optionally apply) a lockstep SemVer update across all Norma manifests."""
    drift = check_version_parity(root)
    if drift:
        raise ValueError("cannot bump while version drift exists: " + "; ".join(drift))

    current = read_root_version(root)
    target = compute_next_version(current, spec)

    updates: list[tuple[str, str]] = [
        ("VERSION", f"{target}\n"),
        (
            "pyproject.toml",
            _replace_once(
                (root / "pyproject.toml").read_text(encoding="utf-8"),
                r'^version\s*=\s*"[^"]+"',
                f'version = "{target}"',
                "pyproject.toml",
            ),
        ),
        (
            "src/norma/__init__.py",
            _replace_once(
                (root / "src/norma/__init__.py").read_text(encoding="utf-8"),
                r'^__version__\s*=\s*"[^"]+"',
                f'__version__ = "{target}"',
                "src/norma/__init__.py",
            ),
        ),
        (
            "go/version.go",
            _replace_once(
                (root / "go/version.go").read_text(encoding="utf-8"),
                r'^const\s+Version\s*=\s*"[^"]+"',
                f'const Version = "{target}"',
                "go/version.go",
            ),
        ),
        (
            "rust/Cargo.toml",
            _replace_once(
                (root / "rust/Cargo.toml").read_text(encoding="utf-8"),
                r'^version\s*=\s*"[^"]+"',
                f'version = "{target}"',
                "rust/Cargo.toml",
            ),
        ),
        (
            "typescript/package.json",
            _replace_once(
                (root / "typescript/package.json").read_text(encoding="utf-8"),
                r'^(\s*)"version":\s*"[^"]+"',
                rf'\1"version": "{target}"',
                "typescript/package.json",
            ),
        ),
        (
            "typescript/src/version.ts",
            _replace_once(
                (root / "typescript/src/version.ts").read_text(encoding="utf-8"),
                r'^export\s+const\s+VERSION\s*=\s*"[^"]+";',
                f'export const VERSION = "{target}";',
                "typescript/src/version.ts",
            ),
        ),
        (
            "standards/versions.toml",
            _replace_once(
                (root / "standards/versions.toml").read_text(encoding="utf-8"),
                r'^version\s*=\s*"[^"]+"',
                f'version = "{target}"',
                "standards/versions.toml",
            ),
        ),
    ]

    if apply:
        for relpath, content in updates:
            _atomic_write_text(root / relpath, content)

    return {
        "schema_version": 1,
        "dry_run": not apply,
        "from_version": current,
        "to_version": target,
        "git_tag": f"v{target}",
        "go_tag": f"go/v{target}",
        "files": [rel for rel, _ in updates],
        "release_commands": [
            "make check",
            f'git tag -a v{target} -m "Release v{target}"',
            f'git tag -a go/v{target} -m "Release go/v{target}"',
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify lockstep version parity across all manifests (default action)",
    )
    parser.add_argument(
        "--bump",
        default=None,
        help="Compute/apply lockstep SemVer bump: major, minor, patch, or explicit X.Y.Z",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write bumped versions to disk (default is read-only dry-run)",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    args = parser.parse_args(argv)

    if args.bump is not None:
        try:
            report = bump_version(args.bump, root=ROOT, apply=args.apply)
        except ValueError as exc:
            print(f"release: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            mode = "APPLIED" if args.apply else "DRY-RUN"
            print(
                f"[{mode}] Norma version {report['from_version']} -> {report['to_version']} "
                f"(tags: {report['git_tag']}, {report['go_tag']})"
            )
            files = report["files"]
            assert isinstance(files, list)
            for item in files:
                print(f"  - {item}")
        return 0

    observed = read_all_versions(ROOT)
    errors = check_version_parity(ROOT)
    canonical = observed.get("VERSION", "<missing>")
    if args.json:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "version": canonical,
                    "git_tag": f"v{canonical}",
                    "go_tag": f"go/v{canonical}",
                    "ok": not errors,
                    "observed": observed,
                    "errors": errors,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        if errors:
            for err in errors:
                print(f"[ERROR] {err}", file=sys.stderr)
        else:
            print(
                f"Norma lockstep version OK: {canonical} "
                f"(tags: v{canonical}, go/v{canonical}; {len(observed)} files synced)."
            )
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
