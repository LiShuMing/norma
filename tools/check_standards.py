#!/usr/bin/env python3
"""Offline standards & config-alignment auditor for Norma and downstream repositories.

Validates ``standards/versions.toml``, canonical config templates, Norma's multi-language
packages and engineering invariants, and optionally audits any external repository across
all 9 Norma-supported languages (4 primary + 5 reference).
Zero third-party dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSIONS_PATH = ROOT / "standards" / "versions.toml"
TEMPLATES_DIR = ROOT / "standards" / "templates"

REQUIRED_VERSION_KEYS = (
    "python",
    "python_min",
    "ruff",
    "ruff_min",
    "mypy_min",
    "rust_edition",
    "rust_msrv",
    "go",
    "golangci_lint_major",
    "golangci_lint_min",
    "node",
    "node_min",
    "typescript",
    "typescript_min",
    "cpp",
    "c",
    "java",
    "java_min",
    "ocaml",
    "lean4",
)

EXPECTED_TEMPLATES = (
    ".editorconfig",
    ".npmrc",
    "ruff.toml",
    "rustfmt.toml",
    "cargo-lints.toml",
    "cargo-deny.toml",
    "golangci.yml",
    "tsconfig.base.json",
    "pnpm-workspace.template.yaml",
    "dependency-security-exceptions.template.json",
    ".clang-format",
    ".clang-tidy",
    "checkstyle.xml",
    ".ocamlformat",
    ".shellcheckrc",
    "CLAUDE.md",
    "AGENTS.template.md",
    "RULES.template.md",
)

NON_ERASABLE_TS_RE = re.compile(r"(?m)^\s*(?:export\s+)?(?:const\s+)?(?:enum|namespace)\s+\w+")
RUST_UNSAFE_BLOCK_RE = re.compile(r"\bunsafe\s*\{")
VERSION_NUM_RE = re.compile(r"(\d+(?:\.\d+)*)")


def _version_at_least(raw: str, minimum: str) -> bool:
    """Return True if the first numeric version in ``raw`` is semantically >= ``minimum``."""
    m_got = VERSION_NUM_RE.search(raw)
    m_min = VERSION_NUM_RE.search(minimum)
    if not m_got or not m_min:
        return False
    got = tuple(int(part) for part in m_got.group(1).split("."))
    want = tuple(int(part) for part in m_min.group(1).split("."))
    width = max(len(got), len(want))
    return got + (0,) * (width - len(got)) >= want + (0,) * (width - len(want))


@dataclass(frozen=True, slots=True)
class Finding:
    """Single standards compliance finding."""

    severity: str  # "error" | "warn"
    scope: str
    message: str


def load_versions(path: Path = VERSIONS_PATH) -> dict[str, object]:
    """Load the canonical ``standards/versions.toml`` manifest."""
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _import_sibling_tool(root: Path, module_name: str) -> object:
    """Import a sibling module under ``<root>/tools`` without leaking ``sys.path`` edits."""
    tools_dir = str(root / "tools")
    added = False
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
        added = True
    try:
        return __import__(module_name)
    finally:
        if added and tools_dir in sys.path:
            sys.path.remove(tools_dir)


def _as_findings(items: list[object]) -> list[Finding]:
    result: list[Finding] = []
    for item in items:
        severity = getattr(item, "severity", "error")
        scope = getattr(item, "scope", "dependencies")
        message = getattr(item, "message", str(item))
        result.append(Finding(str(severity), str(scope), str(message)))
    return result


def audit_self(root: Path = ROOT) -> list[Finding]:
    """Audit Norma's own standards manifest, templates, packages, and invariants."""
    findings: list[Finding] = []
    manifest_path = root / "standards" / "versions.toml"
    if not manifest_path.is_file():
        return [Finding("error", "standards", "missing standards/versions.toml")]

    manifest = load_versions(manifest_path)
    versions = manifest.get("versions", {})
    if not isinstance(versions, dict):
        return [Finding("error", "standards", "invalid [versions] table")]

    for key in REQUIRED_VERSION_KEYS:
        if key not in versions or not str(versions[key]).strip():
            findings.append(
                Finding("error", "versions.toml", f"missing required version key {key!r}")
            )

    # Validate canonical governance & agent-discovery files at root.
    for req_file in (
        "VERSION",
        "VERSIONING.md",
        "RULES.md",
        "AGENTS.md",
        "CLAUDE.md",
        "llms.txt",
        "STANDARDS.md",
        "FORMATTING.md",
        "ROADMAP.md",
        "Makefile",
        ".editorconfig",
        "rustfmt.toml",
        ".shellcheckrc",
        "skills/norma/SKILL.md",
    ):
        if not (root / req_file).is_file():
            findings.append(Finding("error", "root", f"missing required root file {req_file}"))

    # Enforce lockstep SemVer across VERSION, Python, Go, Rust, TypeScript, and standards.
    sys_path_added = False
    tools_dir = str(root / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
        sys_path_added = True
    try:
        import release as release_mod

        for err in release_mod.check_version_parity(root):
            findings.append(Finding("error", "versioning", err))
    finally:
        if sys_path_added and tools_dir in sys.path:
            sys.path.remove(tools_dir)

    # Validate templates exist and parse cleanly.
    templates_dir = root / "standards" / "templates"
    for name in EXPECTED_TEMPLATES:
        tpl = templates_dir / name
        if not tpl.is_file():
            findings.append(Finding("error", "templates", f"missing template {name}"))
            continue
        _validate_template(tpl, findings)

    # Ensure root configs stay byte-identical to their templates.
    for shared in (".editorconfig", "rustfmt.toml", ".shellcheckrc", "CLAUDE.md"):
        root_file = root / shared
        tpl_file = templates_dir / shared
        if (
            root_file.is_file()
            and tpl_file.is_file()
            and (root_file.read_text(encoding="utf-8") != tpl_file.read_text(encoding="utf-8"))
        ):
            findings.append(
                Finding(
                    "error",
                    "templates",
                    f"root {shared} drifted from standards/templates/{shared}",
                )
            )

    # Ensure every contract schema has a matching golden fixture.
    contracts_dir = root / "contracts"
    fixtures_dir = contracts_dir / "fixtures"
    for schema_file in sorted(contracts_dir.glob("*-v*.schema.json")):
        expected_fixture = fixtures_dir / schema_file.name.replace(".schema.json", ".json")
        if not expected_fixture.is_file():
            findings.append(
                Finding(
                    "error",
                    "contracts",
                    f"missing golden fixture {expected_fixture.relative_to(root)} "
                    f"for {schema_file.name}",
                )
            )
    if not (fixtures_dir / "primitives-v1.json").is_file():
        findings.append(
            Finding("error", "contracts", "missing contracts/fixtures/primitives-v1.json")
        )

    # Validate [dependency_policy] baseline presence.
    dep_policy_raw = manifest.get("dependency_policy")
    if not isinstance(dep_policy_raw, dict):
        findings.append(Finding("error", "versions.toml", "missing [dependency_policy] table"))
    else:
        min_age = dep_policy_raw.get("min_release_age_hours")
        if not isinstance(min_age, int) or isinstance(min_age, bool) or min_age < 24:
            findings.append(
                Finding(
                    "error",
                    "versions.toml",
                    "dependency_policy.min_release_age_hours must be an integer >= 24",
                )
            )

    # Enforce per-language quality invariants on Norma's own source trees.
    findings.extend(audit_python(root, versions))
    findings.extend(_audit_python_module_docstrings(root))
    findings.extend(audit_go(root / "go", versions))
    findings.extend(audit_rust(root / "rust", versions))
    findings.extend(_audit_rust_unsafe_safety_comments(root / "rust"))
    findings.extend(audit_typescript(root / "typescript", versions))
    findings.extend(_audit_typescript_hygiene(root / "typescript"))

    dep_mod = _import_sibling_tool(root, "check_dependencies")
    dep_policy = dep_mod.load_dependency_policy(manifest)  # type: ignore[attr-defined]
    findings.extend(_as_findings(dep_mod.audit_makefile_ephemeral_exec(root, dep_policy)))  # type: ignore[attr-defined]
    findings.extend(_as_findings(dep_mod.audit_dependency_exceptions(root, dep_policy)))  # type: ignore[attr-defined]
    findings.extend(_as_findings(dep_mod.audit_python_dependencies(root)))  # type: ignore[attr-defined]
    findings.extend(_as_findings(dep_mod.audit_go_dependencies(root / "go")))  # type: ignore[attr-defined]
    findings.extend(
        _as_findings(dep_mod.audit_rust_dependencies(root / "rust", repo_root=root))  # type: ignore[attr-defined]
    )
    findings.extend(
        _as_findings(
            dep_mod.audit_node_dependencies(  # type: ignore[attr-defined]
                root / "typescript", versions, dep_policy, repo_root=root
            )
        )
    )
    ci_mod = _import_sibling_tool(root, "check_ci")
    findings.extend(_as_findings(ci_mod.audit_ci_workflows(root)))  # type: ignore[attr-defined]

    spec_mod = _import_sibling_tool(root, "agent_spec")
    specs_dir = root / "standards" / "agent-specs"
    for profile in spec_mod.KNOWN_PROFILES:  # type: ignore[attr-defined]
        spec_file = specs_dir / f"{profile}.md"
        if not spec_file.is_file() or not spec_file.read_text(encoding="utf-8").strip():
            findings.append(
                Finding(
                    "error",
                    "agent-spec",
                    f"missing or empty modular agent spec standards/agent-specs/{profile}.md",
                )
            )
    if not (root / ".github" / "workflows" / "norma-audit.yml").is_file():
        findings.append(
            Finding(
                "error",
                "ci",
                "missing reusable workflow .github/workflows/norma-audit.yml",
            )
        )
    return findings


def _audit_python_module_docstrings(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for subdir in ("src", "tests", "tools"):
        base = root / subdir
        if not base.is_dir():
            continue
        for py_file in sorted(base.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            if not ast.get_docstring(tree):
                findings.append(
                    Finding(
                        "error",
                        "python",
                        f"{py_file.relative_to(root)}: missing top-level module docstring",
                    )
                )
    return findings


def _audit_rust_unsafe_safety_comments(rust_root: Path) -> list[Finding]:
    findings: list[Finding] = []
    if not rust_root.is_dir():
        return findings
    for rs_file in sorted(rust_root.rglob("*.rs")):
        if "target" in rs_file.parts:
            continue
        lines = rs_file.read_text(encoding="utf-8").splitlines()
        for idx, line in enumerate(lines):
            if RUST_UNSAFE_BLOCK_RE.search(line):
                context = "\n".join(lines[max(0, idx - 3) : idx + 1])
                if "// SAFETY:" not in context:
                    findings.append(
                        Finding(
                            "error",
                            "rust",
                            f"{rs_file.relative_to(rust_root)}:{idx + 1}: "
                            "unsafe block missing `// SAFETY:` comment",
                        )
                    )
    return findings


def _audit_typescript_hygiene(ts_root: Path) -> list[Finding]:
    findings: list[Finding] = []
    if not ts_root.is_dir():
        return findings
    for subdir in ("src", "tests"):
        base = ts_root / subdir
        if not base.is_dir():
            continue
        for ts_file in sorted(base.rglob("*.ts")):
            text = ts_file.read_text(encoding="utf-8")
            if not text.lstrip().startswith("/**"):
                findings.append(
                    Finding(
                        "error",
                        "typescript",
                        f"{ts_file.relative_to(ts_root)}: missing top-of-file JSDoc header",
                    )
                )
            if NON_ERASABLE_TS_RE.search(text):
                findings.append(
                    Finding(
                        "error",
                        "typescript",
                        f"{ts_file.relative_to(ts_root)}: non-erasable enum/namespace syntax "
                        "breaks native Node TypeScript execution",
                    )
                )
    return findings


def _validate_template(tpl: Path, findings: list[Finding]) -> None:
    name = tpl.name
    text = tpl.read_text(encoding="utf-8")
    if name == "ruff.toml":
        data = tomllib.loads(text)
        if data.get("target-version") != "py311" or data.get("line-length") != 100:
            findings.append(Finding("error", "templates", "ruff.toml must pin py311 and 100 cols"))
    elif name == "rustfmt.toml":
        data = tomllib.loads(text)
        if data.get("edition") != "2021" or data.get("max_width") != 100:
            findings.append(
                Finding("error", "templates", "rustfmt.toml must pin edition 2021 and 100 cols")
            )
    elif name == "cargo-lints.toml":
        data = tomllib.loads(text)
        clippy = data.get("workspace", {}).get("lints", {}).get("clippy", {})
        if clippy.get("undocumented_unsafe_blocks") != "warn" or clippy.get("dbg_macro") != "warn":
            findings.append(
                Finding("error", "templates", "cargo-lints.toml missing required clippy lints")
            )
    elif name == "cargo-deny.toml":
        data = tomllib.loads(text)
        advisories = data.get("advisories", {})
        bans = data.get("bans", {})
        if not isinstance(advisories, dict) or advisories.get("ignore") != []:
            findings.append(
                Finding("error", "templates", "cargo-deny.toml must set [advisories] ignore = []")
            )
        if not isinstance(bans, dict) or bans.get("wildcards") != "deny":
            findings.append(
                Finding("error", "templates", "cargo-deny.toml must set [bans] wildcards = 'deny'")
            )
    elif name == ".npmrc":
        if "ignore-scripts=true" not in text:
            findings.append(Finding("error", "templates", ".npmrc must set ignore-scripts=true"))
    elif name == "pnpm-workspace.template.yaml":
        if "minimumReleaseAge:" not in text or "ignoreScripts: true" not in text:
            findings.append(
                Finding(
                    "error",
                    "templates",
                    "pnpm-workspace.template.yaml must set minimumReleaseAge and ignoreScripts",
                )
            )
    elif name == "dependency-security-exceptions.template.json":
        cfg = json.loads(text)
        if cfg.get("schema_version") != 1 or cfg.get("exceptions") != []:
            findings.append(
                Finding(
                    "error",
                    "templates",
                    "dependency-security-exceptions.template.json must declare schema_version=1 "
                    "and empty exceptions array",
                )
            )
    elif name == "golangci.yml":
        if 'version: "2"' not in text or "govet" not in text:
            findings.append(Finding("error", "templates", "golangci.yml must use v2 with govet"))
    elif name == "tsconfig.base.json":
        cfg = json.loads(text)
        opts = cfg.get("compilerOptions", {})
        if not opts.get("strict") or not opts.get("noUncheckedIndexedAccess"):
            findings.append(
                Finding("error", "templates", "tsconfig.base.json must enable strict checks")
            )
    elif name == ".clang-format":
        if "ColumnLimit: 100" not in text or "IndentWidth: 4" not in text:
            findings.append(
                Finding("error", "templates", ".clang-format must pin 100 cols and 4-space indent")
            )
    elif name == ".clang-tidy":
        if "Checks:" not in text or "bugprone-use-after-move" not in text:
            findings.append(Finding("error", "templates", ".clang-tidy missing core checks"))
    elif name == "checkstyle.xml":
        tree = ET.parse(tpl)
        if tree.getroot().tag != "module":
            findings.append(Finding("error", "templates", "checkstyle.xml root must be <module>"))
    elif name == ".ocamlformat":
        if "margin = 100" not in text:
            findings.append(Finding("error", "templates", ".ocamlformat must pin margin = 100"))
    elif name == ".shellcheckrc":
        if "shell=bash" not in text:
            findings.append(Finding("error", "templates", ".shellcheckrc must set shell=bash"))
    elif name == ".editorconfig" and "root = true" not in text:
        findings.append(Finding("error", "templates", ".editorconfig must declare root = true"))
    elif name == "RULES.template.md" and "ming.moriarty@gmail.com" not in text:
        findings.append(
            Finding("error", "templates", "RULES.template.md missing canonical commit identity")
        )
    elif name == "AGENTS.template.md" and "RULES.md" not in text:
        findings.append(Finding("error", "templates", "AGENTS.template.md must reference RULES.md"))


def audit_python(target: Path, versions: dict[str, object]) -> list[Finding]:
    """Audit Python configuration (``pyproject.toml`` / ``ruff.toml``) against Norma standards."""
    findings: list[Finding] = []
    pyproject = target / "pyproject.toml"
    ruff_toml = target / "ruff.toml"
    required_rules = {"F", "I", "UP", "B", "SIM", "PLW1510", "PLW1641", "S110", "S112"}

    def _check_ruff_table(cfg: dict[str, object], label: str) -> None:
        if cfg.get("line-length") != 100:
            findings.append(Finding("error", "python", f"{label} line-length must be 100"))
        lint_tbl = cfg.get("lint", {})
        select = set(lint_tbl.get("select", [])) if isinstance(lint_tbl, dict) else set()
        missing_rules = sorted(required_rules - select)
        if missing_rules:
            findings.append(
                Finding("error", "python", f"{label} lint missing rules: {missing_rules}")
            )

    if pyproject.is_file():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        req_py = str(data.get("project", {}).get("requires-python", ""))
        py_min = str(versions.get("python_min", "3.11"))
        if req_py and not _version_at_least(req_py, py_min):
            findings.append(
                Finding(
                    "warn",
                    "python",
                    f"pyproject.toml requires-python={req_py!r} is below baseline {py_min}",
                )
            )
        ruff_cfg = data.get("tool", {}).get("ruff", {})
        if ruff_cfg:
            _check_ruff_table(ruff_cfg, "pyproject.toml [tool.ruff]")
        elif ruff_toml.is_file():
            _check_ruff_table(tomllib.loads(ruff_toml.read_text(encoding="utf-8")), "ruff.toml")
        else:
            findings.append(
                Finding("warn", "python", "no [tool.ruff] in pyproject.toml and no ruff.toml")
            )
    elif ruff_toml.is_file():
        _check_ruff_table(tomllib.loads(ruff_toml.read_text(encoding="utf-8")), "ruff.toml")
    else:
        findings.append(Finding("error", "python", "missing pyproject.toml or ruff.toml"))
    return findings


def audit_go(target: Path, versions: dict[str, object]) -> list[Finding]:
    """Audit Go module manifest and ``.golangci.yml``."""
    findings: list[Finding] = []
    gomod = target / "go.mod"
    if not gomod.is_file():
        return [Finding("error", "go", f"missing go.mod under {target}")]
    text = gomod.read_text(encoding="utf-8")
    expected_go = str(versions.get("go", "1.26.2"))
    match = re.search(r"(?m)^go\s+([0-9]+\.[0-9]+(?:\.[0-9]+)?)\s*$", text)
    if not match:
        findings.append(Finding("error", "go", "go.mod missing `go <version>` directive"))
    elif not _version_at_least(match.group(1), expected_go):
        findings.append(
            Finding("warn", "go", f"go.mod pins Go {match.group(1)} (below baseline {expected_go})")
        )

    lint_cfg = target / ".golangci.yml"
    if not lint_cfg.is_file():
        findings.append(Finding("error", "go", "missing .golangci.yml"))
    else:
        lint_text = lint_cfg.read_text(encoding="utf-8")
        if 'version: "2"' not in lint_text or "govet" not in lint_text:
            findings.append(
                Finding("error", "go", ".golangci.yml must use version 2 and enable govet")
            )
    return findings


def audit_rust(target: Path, versions: dict[str, object]) -> list[Finding]:
    """Audit Cargo manifest edition, MSRV, and clippy/rust lints."""
    findings: list[Finding] = []
    cargo = target / "Cargo.toml"
    if not cargo.is_file():
        return [Finding("error", "rust", f"missing Cargo.toml under {target}")]
    data = tomllib.loads(cargo.read_text(encoding="utf-8"))
    pkg = data.get("workspace", {}).get("package") or data.get("package") or {}
    expected_edition = str(versions.get("rust_edition", "2021"))
    expected_msrv = str(versions.get("rust_msrv", "1.94"))

    if str(pkg.get("edition", "")) != expected_edition:
        findings.append(
            Finding(
                "error",
                "rust",
                f"Cargo.toml edition={pkg.get('edition')!r} (expected {expected_edition!r})",
            )
        )
    if str(pkg.get("rust-version", "")) != expected_msrv:
        findings.append(
            Finding(
                "warn",
                "rust",
                f"Cargo.toml rust-version={pkg.get('rust-version')!r} "
                f"(standard: {expected_msrv!r})",
            )
        )
    clippy = (
        data.get("workspace", {}).get("lints", {}).get("clippy")
        or data.get("lints", {}).get("clippy")
        or {}
    )
    for lint_name in ("undocumented_unsafe_blocks", "dbg_macro"):
        if clippy.get(lint_name) != "warn":
            findings.append(
                Finding("error", "rust", f"Cargo.toml must set clippy.{lint_name} = 'warn'")
            )
    return findings


def audit_typescript(target: Path, versions: dict[str, object]) -> list[Finding]:
    """Audit TypeScript ``package.json`` engine pin and strict ``tsconfig.json``."""
    findings: list[Finding] = []
    pkg_path = target / "package.json"
    tsconfig_path = target / "tsconfig.json"
    if not pkg_path.is_file():
        findings.append(Finding("error", "typescript", f"missing package.json under {target}"))
    else:
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        node_engine = str(pkg.get("engines", {}).get("node", ""))
        node_major = str(versions.get("node", "22"))
        if not node_engine or not _version_at_least(node_engine, node_major):
            findings.append(
                Finding(
                    "error",
                    "typescript",
                    f"package.json engines.node={node_engine!r} must pin Node >={node_major}",
                )
            )
    if not tsconfig_path.is_file():
        findings.append(Finding("error", "typescript", f"missing tsconfig.json under {target}"))
    else:
        cfg = json.loads(tsconfig_path.read_text(encoding="utf-8"))
        opts = cfg.get("compilerOptions", {})
        extends = str(cfg.get("extends", ""))
        if not opts.get("strict") and "tsconfig.base.json" not in extends:
            findings.append(
                Finding(
                    "error",
                    "typescript",
                    "tsconfig.json must set compilerOptions.strict=true "
                    "or extend tsconfig.base.json",
                )
            )
    return findings


def audit_cpp(target: Path) -> list[Finding]:
    """Audit C/C++ formatting and static-analysis config files."""
    findings: list[Finding] = []
    clang_fmt = target / ".clang-format"
    if not clang_fmt.is_file():
        findings.append(Finding("error", "cpp", "missing root .clang-format"))
    else:
        text = clang_fmt.read_text(encoding="utf-8")
        if "ColumnLimit: 100" not in text:
            findings.append(Finding("warn", "cpp", ".clang-format does not pin ColumnLimit: 100"))
    clang_tidy = target / ".clang-tidy"
    if not clang_tidy.is_file():
        findings.append(Finding("warn", "cpp", "missing root .clang-tidy"))
    elif "Checks:" not in clang_tidy.read_text(encoding="utf-8"):
        findings.append(Finding("error", "cpp", ".clang-tidy missing Checks section"))
    return findings


def audit_java(target: Path) -> list[Finding]:
    """Audit Java Checkstyle baseline."""
    findings: list[Finding] = []
    candidates = (target / "checkstyle.xml", target / "java" / "checkstyle.xml")
    found = next((p for p in candidates if p.is_file()), None)
    if found is None:
        return [Finding("error", "java", "missing checkstyle.xml")]
    try:
        tree = ET.parse(found)
    except ET.ParseError as exc:
        return [Finding("error", "java", f"invalid XML in {found.name}: {exc}")]
    if tree.getroot().tag != "module":
        findings.append(Finding("error", "java", "checkstyle.xml root element must be <module>"))
    return findings


def audit_ocaml(target: Path, versions: dict[str, object]) -> list[Finding]:
    """Audit OCaml formatter and compiler version pins."""
    findings: list[Finding] = []
    ocaml_dir = target / "ocaml" if (target / "ocaml").is_dir() else target
    fmt_file = ocaml_dir / ".ocamlformat"
    if not fmt_file.is_file():
        findings.append(Finding("error", "ocaml", "missing .ocamlformat"))
    elif "margin = 100" not in fmt_file.read_text(encoding="utf-8"):
        findings.append(Finding("warn", "ocaml", ".ocamlformat does not pin margin = 100"))
    ver_file = ocaml_dir / ".ocaml-version"
    expected = str(versions.get("ocaml", "5.5.2"))
    if not ver_file.is_file():
        findings.append(Finding("warn", "ocaml", "missing .ocaml-version"))
    elif ver_file.read_text(encoding="utf-8").strip() != expected:
        findings.append(
            Finding(
                "warn",
                "ocaml",
                f".ocaml-version={ver_file.read_text(encoding='utf-8').strip()!r} "
                f"(standard: {expected!r})",
            )
        )
    return findings


def audit_lean4(target: Path, versions: dict[str, object]) -> list[Finding]:
    """Audit Lean 4 toolchain pin and warning-as-error lakefile setting."""
    findings: list[Finding] = []
    lean_dir = target / "lean4" if (target / "lean4").is_dir() else target
    tc_file = lean_dir / "lean-toolchain"
    expected = str(versions.get("lean4", "4.35.0"))
    if not tc_file.is_file():
        findings.append(Finding("error", "lean4", "missing lean-toolchain"))
    elif expected not in tc_file.read_text(encoding="utf-8"):
        findings.append(
            Finding("warn", "lean4", f"lean-toolchain does not reference Lean {expected}")
        )
    lakefile = lean_dir / "lakefile.lean"
    if lakefile.is_file() and "-DwarningAsError=true" not in lakefile.read_text(encoding="utf-8"):
        findings.append(
            Finding("error", "lean4", "lakefile.lean must enable -DwarningAsError=true")
        )
    return findings


def audit_shell(target: Path) -> list[Finding]:
    """Audit ShellCheck config and top-level Bash script hygiene."""
    findings: list[Finding] = []
    rc_file = target / ".shellcheckrc"
    if not rc_file.is_file():
        findings.append(Finding("error", "shell", "missing .shellcheckrc"))
    elif "shell=bash" not in rc_file.read_text(encoding="utf-8"):
        findings.append(Finding("error", "shell", ".shellcheckrc must set shell=bash"))

    for subdir in (target / "tools", target / "scripts", target / "shell"):
        if not subdir.is_dir():
            continue
        for script in sorted(subdir.glob("*.sh")):
            text = script.read_text(encoding="utf-8")
            lines = text.splitlines()
            if not lines or lines[0].strip() != "#!/usr/bin/env bash":
                findings.append(
                    Finding(
                        "warn",
                        "shell",
                        f"{script.relative_to(target)}: expected #!/usr/bin/env bash shebang",
                    )
                )
            if "set -euo pipefail" not in text and not script.name.endswith("-env.sh"):
                findings.append(
                    Finding(
                        "warn",
                        "shell",
                        f"{script.relative_to(target)}: missing `set -euo pipefail`",
                    )
                )
    return findings


def detect_languages(target: Path) -> list[str]:
    """Detect active languages at the root or standard language subdirectories of ``target``."""
    langs: list[str] = []
    if (target / "pyproject.toml").is_file() or (target / "ruff.toml").is_file():
        langs.append("python")
    if (target / "go.mod").is_file() or (target / "go" / "go.mod").is_file():
        langs.append("go")
    if (target / "Cargo.toml").is_file() or (target / "rust" / "Cargo.toml").is_file():
        langs.append("rust")
    if (target / "tsconfig.json").is_file() or (target / "typescript" / "tsconfig.json").is_file():
        langs.append("typescript")
    if (target / ".clang-format").is_file() or (target / "CMakeLists.txt").is_file():
        langs.append("cpp")
    if (target / "checkstyle.xml").is_file() or (target / "java" / "checkstyle.xml").is_file():
        langs.append("java")
    if (target / ".ocamlformat").is_file() or (target / "ocaml" / ".ocamlformat").is_file():
        langs.append("ocaml")
    if (target / "lean-toolchain").is_file() or (target / "lean4" / "lean-toolchain").is_file():
        langs.append("lean4")
    if (target / ".shellcheckrc").is_file():
        langs.append("shell")
    return langs


def audit_target_repo(
    target: Path,
    langs: list[str] | None = None,
    *,
    versions_path: Path = VERSIONS_PATH,
) -> list[Finding]:
    """Audit an external repository against Norma governance and language baselines."""
    manifest = load_versions(versions_path)
    versions = manifest.get("versions", {})
    assert isinstance(versions, dict)

    findings: list[Finding] = []
    for req_file in ("RULES.md", "AGENTS.md", ".editorconfig"):
        if not (target / req_file).is_file():
            findings.append(Finding("error", "governance", f"missing {req_file}"))

    # Inspect optional downstream `.norma.toml` stamp for language list, custom subpaths, and drift.
    stamp_langs: list[str] = []
    stamp_paths: dict[str, Path] = {}
    stamp_profiles: list[str] | None = None
    managed_agents_md = False
    docs_lang = "en"
    exceptions_relpath: str | None = None
    norma_table = manifest.get("norma", {})
    current_ver = (
        str(norma_table.get("version", "")).strip() if isinstance(norma_table, dict) else ""
    )
    spec_mod = _import_sibling_tool(ROOT, "agent_spec")
    stamp_path = target / ".norma.toml"
    aliases = {"ts": "typescript", "py": "python", "c++": "cpp", "sh": "shell"}
    if stamp_path.is_file():
        try:
            stamp = tomllib.loads(stamp_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            findings.append(Finding("error", "stamp", f"invalid .norma.toml: {exc}"))
        else:
            if stamp.get("schema_version") != 1:
                findings.append(Finding("error", "stamp", ".norma.toml schema_version must be 1"))
            raw_stamp_langs = stamp.get("langs", [])
            if isinstance(raw_stamp_langs, list):
                stamp_langs = [str(item) for item in raw_stamp_langs]
            raw_profiles = stamp.get("profiles")
            if raw_profiles is not None:
                if not isinstance(raw_profiles, list):
                    findings.append(
                        Finding("error", "stamp", ".norma.toml `profiles` must be a string list")
                    )
                else:
                    try:
                        stamp_profiles = spec_mod.normalize_profiles(  # type: ignore[attr-defined]
                            [str(p) for p in raw_profiles]
                        )
                    except ValueError as exc:
                        findings.append(Finding("error", "stamp", f".norma.toml {exc}"))
            raw_agent_cfg = stamp.get("agent", {})
            if isinstance(raw_agent_cfg, dict):
                if isinstance(raw_agent_cfg.get("managed_agents_md"), bool):
                    managed_agents_md = raw_agent_cfg["managed_agents_md"]
                raw_lang = raw_agent_cfg.get("docs_lang")
                if raw_lang is not None:
                    cand_lang = str(raw_lang).strip().lower()
                    if cand_lang in spec_mod.SUPPORTED_DOCS_LANGS:  # type: ignore[attr-defined]
                        docs_lang = cand_lang
                    else:
                        findings.append(
                            Finding(
                                "error",
                                "stamp",
                                f".norma.toml [agent].docs_lang={raw_lang!r} must be 'en' or 'zh'",
                            )
                        )
            raw_deps_cfg = stamp.get("dependencies", {})
            if isinstance(raw_deps_cfg, dict) and isinstance(
                raw_deps_cfg.get("exceptions_file"), str
            ):
                exc_candidate = raw_deps_cfg["exceptions_file"].strip()
                if exc_candidate:
                    exceptions_relpath = exc_candidate
            raw_paths = stamp.get("paths", {})
            if isinstance(raw_paths, dict):
                resolved_root = target.resolve()
                for raw_lang, raw_rel in raw_paths.items():
                    norm_lang = aliases.get(str(raw_lang).lower(), str(raw_lang).lower())
                    rel = Path(str(raw_rel))
                    if rel.is_absolute() or ".." in rel.parts:
                        findings.append(
                            Finding(
                                "error",
                                "stamp",
                                f".norma.toml [paths] unsafe relative path {raw_rel!r}",
                            )
                        )
                        continue
                    candidate = (resolved_root / rel).resolve()
                    if candidate == resolved_root or resolved_root in candidate.parents:
                        stamp_paths[norm_lang] = candidate
                    else:
                        findings.append(
                            Finding(
                                "error",
                                "stamp",
                                f".norma.toml [paths] escapes target root: {raw_rel!r}",
                            )
                        )
            stamped_ver = str(stamp.get("norma_version", "")).strip()
            if stamped_ver and current_ver and stamped_ver != current_ver:
                findings.append(
                    Finding(
                        "warn",
                        "stamp",
                        f".norma.toml tracks Norma {stamped_ver} (current: {current_ver}); "
                        "consider syncing templates",
                    )
                )

    findings.extend(
        _as_findings(
            spec_mod.audit_managed_agents_md(  # type: ignore[attr-defined]
                target,
                expected_version=current_ver,
                profiles=stamp_profiles or list(spec_mod.DEFAULT_PROFILES),  # type: ignore[attr-defined]
                docs_lang=docs_lang,
                required=managed_agents_md,
            )
        )
    )

    if langs is not None:
        raw_langs = langs
    else:
        raw_langs = list(
            dict.fromkeys([*stamp_langs, *stamp_paths.keys(), *detect_languages(target)])
        )
    selected = [aliases.get(item.lower(), item.lower()) for item in raw_langs]

    dep_mod = _import_sibling_tool(ROOT, "check_dependencies")
    dep_policy = dep_mod.load_dependency_policy(manifest)  # type: ignore[attr-defined]
    findings.extend(_as_findings(dep_mod.audit_makefile_ephemeral_exec(target, dep_policy)))  # type: ignore[attr-defined]
    findings.extend(
        _as_findings(
            dep_mod.audit_dependency_exceptions(  # type: ignore[attr-defined]
                target, dep_policy, exceptions_relpath=exceptions_relpath
            )
        )
    )
    ci_mod = _import_sibling_tool(ROOT, "check_ci")
    findings.extend(_as_findings(ci_mod.audit_ci_workflows(target)))  # type: ignore[attr-defined]

    for lang in selected:
        if lang == "python":
            py_dir = stamp_paths.get("python", target)
            findings.extend(audit_python(py_dir, versions))
            findings.extend(_as_findings(dep_mod.audit_python_dependencies(py_dir)))  # type: ignore[attr-defined]
        elif lang == "go":
            go_dir = stamp_paths.get(
                "go", target if (target / "go.mod").is_file() else target / "go"
            )
            findings.extend(audit_go(go_dir, versions))
            findings.extend(_as_findings(dep_mod.audit_go_dependencies(go_dir)))  # type: ignore[attr-defined]
        elif lang == "rust":
            rust_dir = stamp_paths.get(
                "rust", target if (target / "Cargo.toml").is_file() else target / "rust"
            )
            findings.extend(audit_rust(rust_dir, versions))
            findings.extend(
                _as_findings(dep_mod.audit_rust_dependencies(rust_dir, repo_root=target))  # type: ignore[attr-defined]
            )
        elif lang == "typescript":
            ts_dir = stamp_paths.get(
                "typescript",
                target if (target / "tsconfig.json").is_file() else target / "typescript",
            )
            findings.extend(audit_typescript(ts_dir, versions))
            findings.extend(
                _as_findings(
                    dep_mod.audit_node_dependencies(  # type: ignore[attr-defined]
                        ts_dir, versions, dep_policy, repo_root=target
                    )
                )
            )
        elif lang == "cpp":
            findings.extend(audit_cpp(stamp_paths.get("cpp", target)))
        elif lang == "java":
            findings.extend(audit_java(stamp_paths.get("java", target)))
        elif lang == "ocaml":
            findings.extend(audit_ocaml(stamp_paths.get("ocaml", target), versions))
        elif lang == "lean4":
            findings.extend(audit_lean4(stamp_paths.get("lean4", target), versions))
        elif lang == "shell":
            findings.extend(audit_shell(stamp_paths.get("shell", target)))
        else:
            findings.append(Finding("error", "cli", f"unknown language {lang!r}"))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        type=Path,
        default=None,
        help="External repository path to audit (default: audit Norma itself)",
    )
    parser.add_argument(
        "--langs",
        default=None,
        help="Comma-separated languages to audit for --target (default: auto-detect)",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Treat warnings as failures (exit code 1)",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    args = parser.parse_args(argv)

    if args.target is None:
        findings = audit_self(ROOT)
        scope_label = str(ROOT)
    else:
        parsed_langs = (
            [item.strip().lower() for item in args.langs.split(",") if item.strip()]
            if args.langs
            else None
        )
        findings = audit_target_repo(args.target.resolve(), parsed_langs)
        scope_label = str(args.target.resolve())

    errors = [f for f in findings if f.severity == "error"]
    warnings = [f for f in findings if f.severity == "warn"]

    if args.json:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "target": scope_label,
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
            print(f"Norma standards checks passed for {scope_label}.")
        else:
            print(
                f"Standards audit finished: {len(errors)} error(s), {len(warnings)} warning(s).",
                file=sys.stderr,
            )

    if errors or (args.strict_warnings and warnings):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
