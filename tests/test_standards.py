"""Tests for Norma multi-language standards, templates, toolchain doctor, and hygiene guards."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"


def _load_tool(name: str) -> ModuleType:
    mod_name = f"norma_tool_{name}"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    path = TOOLS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        stderr=subprocess.PIPE,
        text=True,
    )


class TestStandardsAndTools(unittest.TestCase):
    def test_self_standards_audit_passes_cleanly(self) -> None:
        mod = _load_tool("check_standards")
        findings = mod.audit_self(REPO_ROOT)
        errors = [f for f in findings if f.severity == "error"]
        self.assertEqual(errors, [], f"unexpected standards errors: {errors}")

    def test_external_repo_audit_detects_missing_governance_and_config_drift(self) -> None:
        mod = _load_tool("check_standards")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "go.mod").write_text("module example.com/demo\n\ngo 1.25.0\n", encoding="utf-8")
            findings = mod.audit_target_repo(repo)
            messages = [f.message for f in findings]
            self.assertTrue(any("RULES.md" in m for m in messages))
            self.assertTrue(any(".golangci.yml" in m for m in messages))
            self.assertTrue(any("1.25.0" in m for m in messages))

    def test_reference_language_audits_and_template_sync_lifecycle(self) -> None:
        check_mod = _load_tool("check_standards")
        sync_mod = _load_tool("sync_standards")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            # Dry-run writes nothing.
            dry = sync_mod.plan_and_sync(
                repo,
                ["python", "rust", "go", "ts", "cpp", "java", "ocaml", "shell"],
                init_governance=True,
                apply=False,
            )
            self.assertTrue(all(not a.applied for a in dry))
            self.assertFalse((repo / ".editorconfig").exists())

            # Apply creates all baseline configs and starter governance docs.
            applied = sync_mod.plan_and_sync(
                repo,
                ["python", "rust", "go", "ts", "cpp", "java", "ocaml", "shell"],
                init_governance=True,
                apply=True,
            )
            self.assertTrue(any(a.action == "create" and a.applied for a in applied))
            self.assertTrue((repo / "RULES.md").is_file())
            self.assertTrue((repo / "AGENTS.md").is_file())

            # Second sync is strictly idempotent and never overwrites RULES.md / AGENTS.md.
            (repo / "RULES.md").write_text("# Custom rules\n", encoding="utf-8")
            second = sync_mod.plan_and_sync(
                repo,
                ["python", "cpp", "java", "ocaml", "shell"],
                init_governance=True,
                apply=True,
            )
            self.assertEqual((repo / "RULES.md").read_text(encoding="utf-8"), "# Custom rules\n")
            self.assertTrue(
                all(a.action in {"unchanged", "skip_existing"} and not a.applied for a in second)
            )

            # Audit reference languages directly against the synced target repo.
            (repo / "lean4").mkdir()
            (repo / "lean4" / "lean-toolchain").write_text(
                "leanprover/lean4:v4.35.0\n",
                encoding="utf-8",
            )
            (repo / "lean4" / "lakefile.lean").write_text(
                'lean_lib Demo where moreLeanArgs := #["-DwarningAsError=true"]\n',
                encoding="utf-8",
            )
            findings = check_mod.audit_target_repo(
                repo,
                ["python", "cpp", "java", "ocaml", "lean4", "shell"],
            )
            errors = [f for f in findings if f.severity == "error"]
            self.assertEqual(errors, [], f"unexpected reference-lang audit errors: {errors}")

    def test_toolchain_version_comparison_and_doctor(self) -> None:
        mod = _load_tool("check_toolchains")
        self.assertTrue(mod.version_at_least("Python 3.13.13", "3.11"))
        self.assertTrue(mod.version_at_least("go1.26.2", "1.26.2"))
        self.assertFalse(mod.version_at_least("rustc 1.80.0", "1.94"))
        statuses = mod.run_doctor(tier="primary")
        names = {s.name for s in statuses}
        self.assertTrue({"git", "python3", "ruff", "rustc", "go", "node"}.issubset(names))

    def test_formatting_and_hygiene_guards_on_temp_git_repo(self) -> None:
        fmt_mod = _load_tool("check_formatting")
        hyg_mod = _load_tool("check_repo_hygiene")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")
            _git(repo, "config", "user.name", "Test User")
            _git(repo, "config", "user.email", "test@example.com")

            clean_file = repo / "hello.py"
            clean_file.write_text('"""Hello."""\n', encoding="utf-8")
            _git(repo, "add", "hello.py")
            self.assertEqual(fmt_mod.check(repo=repo), [])
            self.assertEqual(hyg_mod.check(repo=repo), [])

            bad_fmt = repo / "trailing.txt"
            bad_fmt.write_bytes(b"line with spaces   \r\nno newline")
            _git(repo, "add", "trailing.txt")
            fmt_errors = fmt_mod.check(repo=repo)
            self.assertTrue(any("LF line endings" in e for e in fmt_errors))
            self.assertTrue(any("missing final newline" in e for e in fmt_errors))
            self.assertTrue(any("trailing whitespace" in e for e in fmt_errors))

            secret_file = repo / ".env"
            secret_file.write_text("TOKEN=1\n", encoding="utf-8")
            fake_cred = repo / "leak.txt"
            fake_cred.write_text("key=" + "AKIA" + "0123456789ABCDEF\n", encoding="utf-8")
            _git(repo, "add", ".env", "leak.txt")
            hyg_errors = hyg_mod.check(repo=repo)
            self.assertTrue(any(".env" in e for e in hyg_errors))
            self.assertTrue(any("AWS access key ID" in e for e in hyg_errors))

    def test_lockstep_release_version_parity_and_bump_in_temp_copy(self) -> None:
        rel_mod = _load_tool("release")
        self.assertEqual(rel_mod.check_version_parity(REPO_ROOT), [])
        self.assertEqual(rel_mod.compute_next_version("0.2.0", "patch"), "0.2.1")
        self.assertEqual(rel_mod.compute_next_version("0.2.0", "minor"), "0.3.0")
        self.assertEqual(rel_mod.compute_next_version("0.2.0", "major"), "1.0.0")
        self.assertEqual(rel_mod.compute_next_version("0.2.0", "1.4.2"), "1.4.2")

        versioned_files = (
            "VERSION",
            "pyproject.toml",
            "src/norma/__init__.py",
            "go/version.go",
            "rust/Cargo.toml",
            "typescript/package.json",
            "typescript/src/version.ts",
            "standards/versions.toml",
        )
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp)
            for rel in versioned_files:
                dest = clone / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(REPO_ROOT / rel, dest)

            dry = rel_mod.bump_version("minor", root=clone, apply=False)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(rel_mod.read_root_version(clone), rel_mod.read_root_version(REPO_ROOT))

            applied = rel_mod.bump_version("minor", root=clone, apply=True)
            self.assertFalse(applied["dry_run"])
            self.assertEqual(rel_mod.read_root_version(clone), applied["to_version"])
            self.assertEqual(rel_mod.check_version_parity(clone), [])

    def test_downstream_stamp_drift_and_unified_agent_cli(self) -> None:
        check_mod = _load_tool("check_standards")
        sync_mod = _load_tool("sync_standards")
        cli_mod = _load_tool("norma_cli")

        manifest = cli_mod.build_manifest(REPO_ROOT)
        self.assertEqual(manifest["version"], (REPO_ROOT / "VERSION").read_text("utf-8").strip())
        self.assertIn("python", manifest["libraries"])
        self.assertIn("go", manifest["libraries"])
        self.assertIn("rust", manifest["libraries"])
        self.assertIn("typescript", manifest["libraries"])

        for lang in ("python", "go", "rust", "ts"):
            snip = cli_mod.build_snippet(lang, source="git", root=REPO_ROOT)
            self.assertEqual(snip["version"], manifest["version"])
            self.assertTrue(snip["dependency"])
            self.assertTrue(snip["usage"])

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            sync_mod.plan_and_sync(
                repo,
                ["python"],
                init_governance=True,
                write_stamp=True,
                apply=True,
            )
            stamp_file = repo / ".norma.toml"
            self.assertTrue(stamp_file.is_file())
            self.assertEqual(
                [f for f in check_mod.audit_target_repo(repo) if f.severity == "error"],
                [],
            )

            # Simulate an older synced Norma version to verify drift warning.
            stamp_file.write_text(
                'schema_version = 1\nnorma_version = "0.0.1"\nlangs = ["python"]\n',
                encoding="utf-8",
            )
            findings = check_mod.audit_target_repo(repo)
            self.assertTrue(any(f.severity == "warn" and "0.0.1" in f.message for f in findings))

            # Newer language pins (>= baseline) and nested [paths] must pass cleanly.
            nested_go = repo / "services" / "worker"
            nested_go.mkdir(parents=True)
            (nested_go / "go.mod").write_text(
                "module example.com/w\n\ngo 1.27.4\n", encoding="utf-8"
            )
            (nested_go / ".golangci.yml").write_text(
                'version: "2"\nlinters:\n  enable:\n    - govet\n',
                encoding="utf-8",
            )
            (repo / "package.json").write_text(
                '{"name":"demo","engines":{"node":">=24.0.0"}}\n',
                encoding="utf-8",
            )
            (repo / "tsconfig.json").write_text(
                '{"compilerOptions":{"strict":true}}\n',
                encoding="utf-8",
            )
            stamp_file.write_text(
                "schema_version = 1\n"
                f'norma_version = "{manifest["version"]}"\n'
                'langs = ["python", "go", "typescript"]\n\n'
                '[paths]\ngo = "services/worker"\n',
                encoding="utf-8",
            )
            nested_findings = check_mod.audit_target_repo(repo)
            self.assertEqual(nested_findings, [], f"unexpected findings: {nested_findings}")

        # Smoke test CLI JSON output directly as an external agent invokes it.
        out = subprocess.check_output(
            [sys.executable, str(TOOLS_DIR / "norma_cli.py"), "manifest", "--json"],
            text=True,
        )
        parsed = json.loads(out)
        self.assertEqual(parsed["name"], "norma")
        self.assertEqual(parsed["git_tag"], f"v{manifest['version']}")
        self.assertEqual(parsed["go_tag"], f"go/v{manifest['version']}")


if __name__ == "__main__":
    unittest.main()
