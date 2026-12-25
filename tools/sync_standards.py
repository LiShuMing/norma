#!/usr/bin/env python3
"""Safe dry-run-first template synchronizer for adopting Norma standards in any repository.

Copies selected baseline configuration files from ``standards/templates/`` into a target
repository using atomic temp-file writes. Defaults to ``--dry-run`` (read-only preview);
pass ``--apply`` to write changes. Never overwrites existing ``RULES.md`` or ``AGENTS.md``.
Zero third-party dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_DIR = ROOT / "standards" / "templates"

# Mapping of language key -> tuple of (template_name, destination_relpath).
LANG_TEMPLATES: dict[str, tuple[tuple[str, str], ...]] = {
    "base": (
        (".editorconfig", ".editorconfig"),
        ("CLAUDE.md", "CLAUDE.md"),
    ),
    "python": (("ruff.toml", "ruff.toml"),),
    "rust": (("rustfmt.toml", "rustfmt.toml"),),
    "go": (("golangci.yml", ".golangci.yml"),),
    "typescript": (("tsconfig.base.json", "tsconfig.base.json"),),
    "cpp": (
        (".clang-format", ".clang-format"),
        (".clang-tidy", ".clang-tidy"),
    ),
    "java": (("checkstyle.xml", "checkstyle.xml"),),
    "ocaml": ((".ocamlformat", ".ocamlformat"),),
    "shell": ((".shellcheckrc", ".shellcheckrc"),),
}

GOVERNANCE_TEMPLATES: tuple[tuple[str, str], ...] = (
    ("RULES.template.md", "RULES.md"),
    ("AGENTS.template.md", "AGENTS.md"),
)

SUPPLY_CHAIN_TEMPLATES: dict[str, tuple[tuple[str, str], ...]] = {
    "typescript": ((".npmrc", ".npmrc"),),
    "rust": (("cargo-deny.toml", "cargo-deny.toml"),),
}

LANG_ALIASES = {"ts": "typescript", "py": "python", "c++": "cpp", "sh": "shell"}


@dataclass(frozen=True, slots=True)
class SyncAction:
    """Planned or applied file action for one standard template."""

    template: str
    destination: str
    action: str  # "create" | "update" | "unchanged" | "skip_existing"
    applied: bool


def _atomic_write_bytes(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".norma-sync-", dir=dest.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _import_agent_spec(root: Path = ROOT) -> object:
    tools_dir = str(root / "tools")
    added = False
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
        added = True
    try:
        return __import__("agent_spec")
    finally:
        if added and tools_dir in sys.path:
            sys.path.remove(tools_dir)


def _render_norma_stamp(
    version: str,
    langs: list[str],
    paths: dict[str, str] | None = None,
    *,
    profiles: list[str] | None = None,
    managed_agents_md: bool = False,
    docs_lang: str = "en",
    skip_templates: list[str] | None = None,
    exceptions_file: str | None = None,
) -> bytes:
    langs_literal = ", ".join(f'"{lang}"' for lang in langs)
    lines = [
        "# Declarative Norma standards tracking stamp.",
        "# Audited automatically by `norma_cli.py audit --target <repo>`.",
        "schema_version = 1",
        f'norma_version = "{version}"',
        f"langs = [{langs_literal}]",
    ]
    if profiles:
        prof_literal = ", ".join(f'"{p}"' for p in profiles)
        lines.append(f"profiles = [{prof_literal}]")
    if managed_agents_md:
        lines.append("")
        lines.append("[agent]")
        lines.append("managed_agents_md = true")
        lines.append(f'docs_lang = "{docs_lang}"')
    if skip_templates:
        skip_literal = ", ".join(f'"{item}"' for item in sorted(set(skip_templates)))
        lines.append("")
        lines.append("[sync]")
        lines.append(f"skip_templates = [{skip_literal}]")
    if exceptions_file:
        lines.append("")
        lines.append("[dependencies]")
        lines.append(f'exceptions_file = "{exceptions_file}"')
    if paths:
        lines.append("")
        lines.append("[paths]")
        for lang_key in sorted(paths):
            lines.append(f'{lang_key} = "{paths[lang_key]}"')
    return ("\n".join(lines) + "\n").encode("utf-8")


def plan_and_sync(
    target: Path,
    langs: list[str],
    *,
    init_governance: bool = False,
    init_supply_chain: bool = False,
    sync_agent_spec: bool = False,
    profiles: list[str] | None = None,
    docs_lang: str = "en",
    skip_templates: list[str] | None = None,
    write_stamp: bool = False,
    lang_paths: dict[str, str] | None = None,
    apply: bool = False,
    templates_dir: Path = TEMPLATES_DIR,
) -> list[SyncAction]:
    """Compute (and optionally apply) template sync actions into ``target``."""
    if not target.is_dir():
        raise ValueError(f"target directory does not exist: {target}")

    # Preserve existing `.norma.toml` [sync].skip_templates and [dependencies].exceptions_file.
    existing_skip: list[str] = []
    existing_exceptions_file: str | None = None
    stamp_dest = target / ".norma.toml"
    if stamp_dest.is_file():
        try:
            existing_stamp = tomllib.loads(stamp_dest.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError:
            existing_stamp = {}
        sync_tbl = existing_stamp.get("sync")
        if isinstance(sync_tbl, dict) and isinstance(sync_tbl.get("skip_templates"), list):
            existing_skip = [str(x).strip() for x in sync_tbl["skip_templates"] if str(x).strip()]
        deps_tbl = existing_stamp.get("dependencies")
        if isinstance(deps_tbl, dict) and isinstance(deps_tbl.get("exceptions_file"), str):
            cand = deps_tbl["exceptions_file"].strip()
            if cand:
                existing_exceptions_file = cand

    effective_skip = sorted(
        set(existing_skip) | {item.strip() for item in (skip_templates or []) if item.strip()}
    )
    skip_set = set(effective_skip)

    spec_mod = _import_agent_spec(templates_dir.parents[1])
    resolved_profiles: list[str] | None = None
    if profiles is not None or sync_agent_spec:
        resolved_profiles = spec_mod.normalize_profiles(profiles)  # type: ignore[attr-defined]

    normalized: list[str] = ["base"]
    for raw in langs:
        key = LANG_ALIASES.get(raw.strip().lower(), raw.strip().lower())
        if not key or key == "lean4":
            continue
        if key not in LANG_TEMPLATES:
            raise ValueError(f"unsupported language for template sync: {raw!r}")
        if key not in normalized:
            normalized.append(key)

    pairs: list[tuple[str, str, bool]] = []  # (tpl, rel_dest, create_only)
    for lang in normalized:
        for tpl_name, rel_dest in LANG_TEMPLATES[lang]:
            if rel_dest in skip_set or tpl_name in skip_set:
                continue
            pairs.append((tpl_name, rel_dest, False))
    if init_governance:
        for tpl_name, rel_dest in GOVERNANCE_TEMPLATES:
            if sync_agent_spec and rel_dest == "AGENTS.md":
                continue
            if rel_dest in skip_set or tpl_name in skip_set:
                continue
            pairs.append((tpl_name, rel_dest, True))
    if init_supply_chain:
        for lang in normalized:
            for tpl_name, rel_dest in SUPPLY_CHAIN_TEMPLATES.get(lang, ()):
                if rel_dest in skip_set or tpl_name in skip_set:
                    continue
                pairs.append((tpl_name, rel_dest, True))

    actions: list[SyncAction] = []
    for tpl_name, rel_dest, create_only in pairs:
        src = templates_dir / tpl_name
        if not src.is_file():
            raise FileNotFoundError(f"missing Norma template: {src}")
        desired = src.read_bytes()
        dest = target / rel_dest

        if dest.is_file():
            if create_only:
                actions.append(SyncAction(tpl_name, rel_dest, "skip_existing", False))
                continue
            if dest.read_bytes() == desired:
                actions.append(SyncAction(tpl_name, rel_dest, "unchanged", False))
                continue
            if apply:
                _atomic_write_bytes(dest, desired)
            actions.append(SyncAction(tpl_name, rel_dest, "update", apply))
        else:
            if apply:
                _atomic_write_bytes(dest, desired)
            actions.append(SyncAction(tpl_name, rel_dest, "create", apply))

    root_ver_file = templates_dir.parents[1] / "VERSION"
    norma_version = (
        root_ver_file.read_text(encoding="utf-8").strip() if root_ver_file.is_file() else "0.0.0"
    )

    if sync_agent_spec:
        agents_dest = target / "AGENTS.md"
        existing_agents = agents_dest.read_text(encoding="utf-8") if agents_dest.is_file() else None
        managed_block = spec_mod.render_managed_block(  # type: ignore[attr-defined]
            norma_version,
            resolved_profiles,
            docs_lang=docs_lang,
        )
        desired_agents = spec_mod.upsert_managed_block(existing_agents, managed_block)  # type: ignore[attr-defined]
        desired_bytes = desired_agents.encode("utf-8")
        if agents_dest.is_file():
            if agents_dest.read_bytes() == desired_bytes:
                actions.append(SyncAction("agent-spec", "AGENTS.md", "unchanged", False))
            else:
                if apply:
                    _atomic_write_bytes(agents_dest, desired_bytes)
                actions.append(SyncAction("agent-spec", "AGENTS.md", "update", apply))
        else:
            if apply:
                _atomic_write_bytes(agents_dest, desired_bytes)
            actions.append(SyncAction("agent-spec", "AGENTS.md", "create", apply))

    if write_stamp:
        tracked_langs = [lang for lang in normalized if lang != "base"]
        stamp_bytes = _render_norma_stamp(
            norma_version,
            tracked_langs,
            lang_paths,
            profiles=resolved_profiles,
            managed_agents_md=sync_agent_spec,
            docs_lang=docs_lang,
            skip_templates=effective_skip or None,
            exceptions_file=existing_exceptions_file,
        )
        stamp_dest = target / ".norma.toml"
        if stamp_dest.is_file():
            if stamp_dest.read_bytes() == stamp_bytes:
                actions.append(SyncAction(".norma.toml", ".norma.toml", "unchanged", False))
            else:
                if apply:
                    _atomic_write_bytes(stamp_dest, stamp_bytes)
                actions.append(SyncAction(".norma.toml", ".norma.toml", "update", apply))
        else:
            if apply:
                _atomic_write_bytes(stamp_dest, stamp_bytes)
            actions.append(SyncAction(".norma.toml", ".norma.toml", "create", apply))

    return actions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True, help="Destination repository path")
    parser.add_argument(
        "--langs",
        default="python",
        help="Comma-separated languages (python,rust,go,ts,cpp,java,ocaml,shell)",
    )
    parser.add_argument(
        "--init-governance",
        action="store_true",
        help="Also create missing RULES.md and AGENTS.md (never overwrites existing files)",
    )
    parser.add_argument(
        "--init-supply-chain",
        action="store_true",
        help="Also create missing supply-chain baselines (.npmrc / cargo-deny.toml)",
    )
    parser.add_argument(
        "--sync-agent-spec",
        action="store_true",
        help="Idempotently upsert the Norma managed block into AGENTS.md (preserves repo rules)",
    )
    parser.add_argument(
        "--profiles",
        default=None,
        help="Comma-separated agent-spec profiles (e.g. core,testing,supply-chain-ci)",
    )
    parser.add_argument(
        "--docs-lang",
        choices=("en", "zh"),
        default="en",
        help="Language for managed AGENTS.md block (default: en)",
    )
    parser.add_argument(
        "--skip-template",
        action="append",
        default=[],
        help="Template destination to skip during sync (recorded in .norma.toml [sync])",
    )
    parser.add_argument(
        "--write-stamp",
        action="store_true",
        help="Write/update declarative .norma.toml tracking Norma version and languages",
    )
    parser.add_argument(
        "--path",
        action="append",
        default=[],
        help="Optional nested language subpath for .norma.toml [paths], e.g. --path go=llm-wiki",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write changes to disk (default is read-only dry-run)",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    args = parser.parse_args(argv)

    langs = [item.strip() for item in args.langs.split(",") if item.strip()]
    lang_paths: dict[str, str] = {}
    for entry in args.path:
        if "=" not in entry:
            print(
                f"sync-standards: invalid --path {entry!r} (expected lang=subdir)", file=sys.stderr
            )
            return 2
        k, v = entry.split("=", 1)
        lang_key = LANG_ALIASES.get(k.strip().lower(), k.strip().lower())
        lang_paths[lang_key] = v.strip()
    parsed_profiles = (
        [item.strip() for item in args.profiles.split(",") if item.strip()]
        if args.profiles
        else None
    )
    try:
        actions = plan_and_sync(
            args.target.resolve(),
            langs,
            init_governance=args.init_governance,
            init_supply_chain=args.init_supply_chain,
            sync_agent_spec=args.sync_agent_spec,
            profiles=parsed_profiles,
            docs_lang=args.docs_lang,
            skip_templates=args.skip_template or None,
            write_stamp=args.write_stamp,
            lang_paths=lang_paths or None,
            apply=args.apply,
        )
    except (ValueError, FileNotFoundError, OSError) as exc:
        print(f"sync-standards: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "target": str(args.target.resolve()),
                    "dry_run": not args.apply,
                    "actions": [asdict(a) for a in actions],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        mode = "APPLIED" if args.apply else "DRY-RUN"
        for a in actions:
            print(f"[{mode}] {a.action:<13} {a.destination} <- standards/templates/{a.template}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
