"""Tests for Norma multi-language standards, templates, toolchain doctor, and hygiene guards."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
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

    def test_dependency_supply_chain_node_checks(self) -> None:
        dep_mod = _load_tool("check_dependencies")
        check_mod = _load_tool("check_standards")
        manifest = check_mod.load_versions(REPO_ROOT / "standards" / "versions.toml")
        versions = manifest["versions"]
        policy = dep_mod.load_dependency_policy(manifest)

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            # Zero-dep package needs no lockfile, .npmrc, or cooldown.
            (repo / "package.json").write_text(
                json.dumps(
                    {
                        "name": "zero-dep",
                        "engines": {"node": ">=22.18.0"},
                        "scripts": {"check": "npx --no-install tsc --noEmit"},
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                dep_mod.audit_node_dependencies(repo, versions, policy, repo_root=repo),
                [],
            )

            # Insecure package with floating specs, ephemeral exec, pin drift, and unsafe .npmrc.
            (repo / "package.json").write_text(
                json.dumps(
                    {
                        "name": "risky-app",
                        "engines": {"node": ">=22.22.0"},
                        "packageManager": "npm@10.9.3",
                        "scripts": {
                            "lint": "npx eslint .",
                            "audit": "pnpm dlx some-tool",
                        },
                        "dependencies": {
                            "foo": "*",
                            "bar": "git+https://github.com/example/bar.git",
                        },
                        "devDependencies": {
                            "@types/node": "20.11.0",
                            "typescript": "^5.6.0",
                        },
                    }
                ),
                encoding="utf-8",
            )
            (repo / ".node-version").write_text("20.10.0\n", encoding="utf-8")
            (repo / ".npmrc").write_text("ignore-scripts=false\n", encoding="utf-8")
            (repo / "Makefile").write_text(
                "check:\n\t@echo 'npx is banned'\n\tpnpm dlx demo\n",
                encoding="utf-8",
            )
            bad = dep_mod.audit_node_dependencies(repo, versions, policy, repo_root=repo)
            bad.extend(dep_mod.audit_makefile_ephemeral_exec(repo, policy))
            msgs = [f.message for f in bad]
            self.assertTrue(any("floating range" in m for m in msgs), msgs)
            self.assertTrue(any("must pin #tag or #sha" in m for m in msgs), msgs)
            self.assertTrue(any("ephemeral" in m and "scripts.lint" in m for m in msgs), msgs)
            self.assertTrue(any("Makefile:3" in m for m in msgs), msgs)
            self.assertFalse(any("Makefile:2" in m for m in msgs), msgs)
            self.assertTrue(any(".node-version" in m for m in msgs), msgs)
            self.assertTrue(any("@types/node" in m for m in msgs), msgs)
            self.assertTrue(any("without a committed lockfile" in m for m in msgs), msgs)
            self.assertTrue(any("ignore-scripts=false" in m for m in msgs), msgs)
            self.assertTrue(any("release-age cooldown" in m for m in msgs), msgs)
            self.assertTrue(any("typescript=" in m for m in msgs), msgs)

            # Drifted package-lock.json root importer fails closed.
            (repo / "package-lock.json").write_text(
                json.dumps(
                    {
                        "name": "risky-app",
                        "lockfileVersion": 3,
                        "packages": {
                            "": {
                                "dependencies": {"foo": "1.0.0"},
                                "devDependencies": {"@types/node": "22.19.19"},
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            drift = dep_mod.audit_node_dependencies(repo, versions, policy, repo_root=repo)
            self.assertTrue(any("package-lock.json drifted" in f.message for f in drift), drift)

        # Clean compliant npm repository passes with zero errors and zero warnings.
        with tempfile.TemporaryDirectory() as tmp:
            clean_npm = Path(tmp)
            (clean_npm / "package.json").write_text(
                json.dumps(
                    {
                        "name": "clean-npm",
                        "engines": {"node": ">=22.22.0"},
                        "packageManager": "npm@10.9.3",
                        "dependencies": {"zod": "4.6.7"},
                        "devDependencies": {"@types/node": "22.19.19", "typescript": "5.9.3"},
                    }
                ),
                encoding="utf-8",
            )
            (clean_npm / "package-lock.json").write_text(
                json.dumps(
                    {
                        "name": "clean-npm",
                        "lockfileVersion": 3,
                        "packages": {
                            "": {
                                "dependencies": {"zod": "4.6.7"},
                                "devDependencies": {
                                    "@types/node": "22.19.19",
                                    "typescript": "5.9.3",
                                },
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            (clean_npm / ".node-version").write_text("22.22.0\n", encoding="utf-8")
            (clean_npm / ".npmrc").write_text(
                "ignore-scripts=true\nmin-release-age=3\n", encoding="utf-8"
            )
            self.assertEqual(
                dep_mod.audit_node_dependencies(clean_npm, versions, policy, repo_root=clean_npm),
                [],
            )

        # Clean compliant pnpm repository passes with zero findings.
        with tempfile.TemporaryDirectory() as tmp:
            clean_pnpm = Path(tmp)
            (clean_pnpm / "package.json").write_text(
                json.dumps(
                    {
                        "name": "clean-pnpm",
                        "engines": {"node": ">=24.0.0"},
                        "packageManager": "pnpm@10.12.0+sha512.abcd",
                        "dependencies": {"ws": "^8.22.0"},
                    }
                ),
                encoding="utf-8",
            )
            (clean_pnpm / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n", encoding="utf-8")
            (clean_pnpm / "pnpm-workspace.yaml").write_text(
                "minimumReleaseAge: 4320\nignoreScripts: true\nallowBuilds: {}\n",
                encoding="utf-8",
            )
            self.assertEqual(
                dep_mod.audit_node_dependencies(clean_pnpm, versions, policy, repo_root=clean_pnpm),
                [],
            )

    def test_dependency_supply_chain_python_rust_go_and_sync(self) -> None:
        dep_mod = _load_tool("check_dependencies")
        sync_mod = _load_tool("sync_standards")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "pyproject.toml").write_text(
                '[project]\nname = "demo"\nversion = "0.1.0"\n'
                'dependencies = ["requests", "foo==*", "bar @ git+https://github.com/a/b.git"]\n',
                encoding="utf-8",
            )
            py_findings = dep_mod.audit_python_dependencies(repo)
            self.assertTrue(any("no version constraint" in f.message for f in py_findings))
            self.assertTrue(any("wildcard" in f.message for f in py_findings))
            self.assertTrue(any("must pin @tag or @sha" in f.message for f in py_findings))

            (repo / "Cargo.toml").write_text(
                '[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n\n'
                '[dependencies]\nserde = "*"\n'
                'helper = { git = "https://github.com/example/helper.git" }\n',
                encoding="utf-8",
            )
            rs_findings = dep_mod.audit_rust_dependencies(repo, repo_root=repo)
            self.assertTrue(any("wildcard" in f.message for f in rs_findings))
            self.assertTrue(any("must pin rev or tag" in f.message for f in rs_findings))
            self.assertTrue(any("cargo-deny.toml" in f.message for f in rs_findings))

            (repo / "go.mod").write_text(
                "module example.com/demo\n\ngo 1.26.2\n\nrequire example.com/dep v1.0.0\n",
                encoding="utf-8",
            )
            go_findings = dep_mod.audit_go_dependencies(repo)
            self.assertTrue(any("go.sum" in f.message for f in go_findings))
            (repo / "go.sum").write_text("example.com/dep v1.0.0 h1:abc=\n", encoding="utf-8")
            self.assertEqual(dep_mod.audit_go_dependencies(repo), [])

            # Sync with --init-supply-chain creates .npmrc and cargo-deny.toml without overwriting.
            sync_mod.plan_and_sync(
                repo,
                ["ts", "rust"],
                init_supply_chain=True,
                apply=True,
            )
            self.assertTrue((repo / ".npmrc").is_file())
            self.assertTrue((repo / "cargo-deny.toml").is_file())
            (repo / ".npmrc").write_text("ignore-scripts=true\n# custom\n", encoding="utf-8")
            rerun = sync_mod.plan_and_sync(
                repo,
                ["ts", "rust"],
                init_supply_chain=True,
                apply=True,
            )
            npmrc_action = next(a for a in rerun if a.destination == ".npmrc")
            self.assertEqual(npmrc_action.action, "skip_existing")
            self.assertIn("# custom", (repo / ".npmrc").read_text(encoding="utf-8"))

    def test_dependency_security_exceptions_ledger_validation(self) -> None:
        dep_mod = _load_tool("check_dependencies")
        policy = dep_mod.DependencyPolicy(max_exception_days=180)
        today = date(2026, 6, 1)

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            patches = repo / "patches"
            patches.mkdir()
            patch_bytes = b"--- a/index.js\n+++ b/index.js\n@@ -1 +1 @@\n-old\n+new\n"
            patch_file = patches / "pkg@1.0.0.patch"
            patch_file.write_bytes(patch_bytes)
            good_sha = hashlib.sha256(patch_bytes).hexdigest()

            exc_file = repo / "dependency-security-exceptions.json"
            exc_file.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "exceptions": [
                            {
                                "workspace": ".",
                                "package": "pkg",
                                "version": "1.0.0",
                                "advisory": "GHSA-aaaa-bbbb-cccc",
                                "owner": "maintainers",
                                "reason": "Backported regex fix until upstream 1.0.1 release",
                                "expires": "2026-09-01",
                                "patch": {"path": "patches/pkg@1.0.0.patch", "sha256": good_sha},
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                dep_mod.audit_dependency_exceptions(repo, policy, today=today),
                [],
            )

            # Test expired, bad patch hash, path traversal, unknown key, and invalid advisory ID.
            exc_file.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "exceptions": [
                            {
                                "workspace": ".",
                                "package": "pkg",
                                "version": "*",
                                "advisory": "NOT-AN-ID",
                                "owner": "maintainers",
                                "reason": "short",
                                "expires": "2026-01-01",
                                "extra_key": True,
                                "patch": {
                                    "path": "patches/pkg@1.0.0.patch",
                                    "sha256": "0" * 64,
                                },
                            },
                            {
                                "workspace": ".",
                                "package": "other",
                                "version": "2.0.0",
                                "advisory": "CVE-2026-12345",
                                "owner": "maintainers",
                                "reason": "Long horizon exception for testing warning threshold",
                                "expires": "2027-06-01",
                                "patch": {
                                    "path": "../outside.patch",
                                    "sha256": good_sha,
                                },
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            bad = dep_mod.audit_dependency_exceptions(repo, policy, today=today)
            msgs = [f.message for f in bad]
            self.assertTrue(any("unknown field" in m for m in msgs), msgs)
            self.assertTrue(any("wildcard" in m for m in msgs), msgs)
            self.assertTrue(any("not a recognized" in m for m in msgs), msgs)
            self.assertTrue(any("reason must explain" in m for m in msgs), msgs)
            self.assertTrue(any("expired exception" in m for m in msgs), msgs)
            self.assertTrue(any("patch.sha256 mismatch" in m for m in msgs), msgs)
            self.assertTrue(any("escapes repository root" in m for m in msgs), msgs)
            self.assertTrue(any("exceeds 180d policy" in m for m in msgs), msgs)

    def test_ci_workflow_hygiene_auditor(self) -> None:
        ci_mod = _load_tool("check_ci")
        # Norma's own hardened CI workflow must pass cleanly with zero findings.
        self.assertEqual(ci_mod.audit_ci_workflows(REPO_ROOT), [])

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            wf_dir = repo / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "bad.yml").write_text(
                "name: Bad CI\n"
                "on:\n"
                "  pull_request:\n"
                "  pull_request_target:\n"
                "jobs:\n"
                "  build:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - uses: actions/checkout@main\n"
                "        with:\n"
                "          ref: ${{ github.event.pull_request.head.sha }}\n"
                "      - uses: golangci/golangci-lint-action@v7\n"
                "        with:\n"
                "          version: latest\n"
                "      - name: Unsafe commands\n"
                "        run: |\n"
                "          npm install -g typescript\n"
                "          npx eslint .\n",
                encoding="utf-8",
            )
            bad = ci_mod.audit_ci_workflows(repo)
            msgs = [f.message for f in bad]
            self.assertTrue(any("pull_request_target" in m for m in msgs), msgs)
            self.assertTrue(any("concurrency" in m for m in msgs), msgs)
            self.assertTrue(any("permissions" in m for m in msgs), msgs)
            self.assertTrue(any("timeout-minutes" in m for m in msgs), msgs)
            self.assertTrue(any("floating action ref" in m for m in msgs), msgs)
            self.assertTrue(any("version: latest" in m for m in msgs), msgs)
            self.assertTrue(any("persist-credentials: false" in m for m in msgs), msgs)
            self.assertTrue(any("--ignore-scripts" in m for m in msgs), msgs)
            self.assertTrue(any("ephemeral" in m for m in msgs), msgs)

    def test_monotonic_ratchet_entry_and_count_modes(self) -> None:
        ratchet_mod = _load_tool("ratchet")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry_file = root / "entry-baseline.txt"
            entry_file.write_text("# Header note\nalpha\nbeta\n", encoding="utf-8")

            # New item fails closed; --prune never adds allowances.
            reg = ratchet_mod.check_entry_ratchet(entry_file, ["alpha", "gamma"], prune=True)
            self.assertFalse(reg.ok)
            self.assertEqual(reg.regressions, ("gamma",))
            self.assertFalse(reg.pruned)
            self.assertEqual(entry_file.read_text(encoding="utf-8"), "# Header note\nalpha\nbeta\n")

            # Removing fixed entries prunes cleanly while preserving comments.
            pruned = ratchet_mod.check_entry_ratchet(entry_file, ["alpha"], prune=True)
            self.assertTrue(pruned.ok)
            self.assertTrue(pruned.pruned)
            self.assertEqual(pruned.stale, ("beta",))
            self.assertEqual(pruned.remaining_items, 1)
            self.assertFalse(pruned.can_promote_to_strict)
            self.assertEqual(entry_file.read_text(encoding="utf-8"), "# Header note\nalpha\n")

            empty = ratchet_mod.check_entry_ratchet(entry_file, [], prune=True)
            self.assertTrue(empty.ok)
            self.assertTrue(empty.can_promote_to_strict)

            # Count mode rejects increases and shrinks fixed counts while retaining reasons.
            count_file = root / "count-baseline.txt"
            count_file.write_text(
                "# Sync fs debt\n3 src/a.ts # legacy migration\n2 src/b.ts\n",
                encoding="utf-8",
            )
            grown = ratchet_mod.check_count_ratchet(count_file, {"src/a.ts": 4, "src/b.ts": 2})
            self.assertFalse(grown.ok)
            self.assertTrue(any("grew from 3 to 4" in r for r in grown.regressions))

            shrunk = ratchet_mod.check_count_ratchet(
                count_file,
                {"src/a.ts": 1, "src/b.ts": 0},
                prune=True,
            )
            self.assertTrue(shrunk.ok)
            self.assertTrue(shrunk.pruned)
            self.assertEqual(shrunk.remaining_items, 1)
            self.assertEqual(
                count_file.read_text(encoding="utf-8"),
                "# Sync fs debt\n1 src/a.ts # legacy migration\n",
            )

    def test_managed_agent_spec_inheritance_tamper_and_drift(self) -> None:
        check_mod = _load_tool("check_standards")
        sync_mod = _load_tool("sync_standards")
        spec_mod = _load_tool("agent_spec")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "RULES.md").write_text("# Rules\n", encoding="utf-8")
            (repo / ".editorconfig").write_text("# custom tab config\n", encoding="utf-8")
            (repo / "AGENTS.md").write_text(
                "# My Engine\n\n## Engine Architecture\nKeep this section verbatim.\n",
                encoding="utf-8",
            )
            (repo / "package.json").write_text(
                '{"name":"engine","engines":{"node":">=22.18.0"}}\n',
                encoding="utf-8",
            )
            (repo / "tsconfig.json").write_text(
                '{"compilerOptions":{"strict":true}}\n',
                encoding="utf-8",
            )

            # Sync managed block with custom profiles and skipped templates.
            actions = sync_mod.plan_and_sync(
                repo,
                ["typescript"],
                sync_agent_spec=True,
                profiles=["core", "testing", "persistence-sqlite"],
                docs_lang="en",
                skip_templates=[".editorconfig", "tsconfig.base.json"],
                write_stamp=True,
                apply=True,
            )
            self.assertTrue(any(a.destination == "AGENTS.md" and a.applied for a in actions))
            # Skipped .editorconfig must stay untouched.
            self.assertEqual(
                (repo / ".editorconfig").read_text(encoding="utf-8"),
                "# custom tab config\n",
            )
            self.assertFalse((repo / "tsconfig.base.json").exists())

            agents_text = (repo / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn(spec_mod.BEGIN_MARKER, agents_text)
            self.assertIn("SQLite Persistence (`persistence-sqlite`)", agents_text)
            self.assertIn("## Engine Architecture\nKeep this section verbatim.", agents_text)

            # Clean repo passes full Norma audit with zero findings.
            self.assertEqual(check_mod.audit_target_repo(repo), [])

            # Re-syncing is strictly idempotent.
            second = sync_mod.plan_and_sync(
                repo,
                ["typescript"],
                sync_agent_spec=True,
                profiles=["core", "testing", "persistence-sqlite"],
                docs_lang="en",
                write_stamp=True,
                apply=True,
            )
            self.assertTrue(all(a.action == "unchanged" and not a.applied for a in second))

            # Hand-editing inside managed block fails closed with sha256 mismatch.
            tampered = agents_text.replace("Two-failure", "One-failure").replace(
                "stop after 2 identical-cause failures",
                "retry forever",
            )
            (repo / "AGENTS.md").write_text(tampered, encoding="utf-8")
            tamper_findings = check_mod.audit_target_repo(repo)
            self.assertTrue(
                any("sha256 mismatch" in f.message for f in tamper_findings),
                tamper_findings,
            )

            # Re-sync repairs managed block while preserving repo-specific section.
            sync_mod.plan_and_sync(
                repo,
                ["typescript"],
                sync_agent_spec=True,
                profiles=["core", "testing", "persistence-sqlite", "memory-governance"],
                docs_lang="zh",
                write_stamp=True,
                apply=True,
            )
            repaired = (repo / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("分层记忆治理契约", repaired)
            self.assertIn("## Engine Architecture\nKeep this section verbatim.", repaired)
            self.assertEqual(check_mod.audit_target_repo(repo), [])

    def test_fleet_audit_and_sync_cli(self) -> None:
        sync_mod = _load_tool("sync_standards")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo_a = base / "repo-a"
            repo_b = base / "repo-b"
            repo_a.mkdir()
            repo_b.mkdir()

            for repo in (repo_a, repo_b):
                (repo / "package.json").write_text(
                    '{"name":"demo","engines":{"node":">=22.18.0"}}\n',
                    encoding="utf-8",
                )
                (repo / "tsconfig.json").write_text(
                    '{"compilerOptions":{"strict":true}}\n',
                    encoding="utf-8",
                )
                sync_mod.plan_and_sync(
                    repo,
                    ["typescript"],
                    init_governance=True,
                    sync_agent_spec=True,
                    profiles=["core", "testing"],
                    write_stamp=True,
                    apply=True,
                )

            # Introduce drift in repo_b's managed block.
            b_agents = (repo_b / "AGENTS.md").read_text(encoding="utf-8")
            (repo_b / "AGENTS.md").write_text(
                b_agents.replace("fail closed", "fail open"),
                encoding="utf-8",
            )

            fleet_cfg = base / "fleet.toml"
            fleet_cfg.write_text(
                f'schema_version = 1\nrepos = ["{repo_a}", "{repo_b}"]\n',
                encoding="utf-8",
            )

            # Fleet audit reports repo_a OK and repo_b failing.
            proc = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "norma_cli.py"),
                    "fleet",
                    "audit",
                    "--config",
                    str(fleet_cfg),
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 1)
            report = json.loads(proc.stdout)
            self.assertFalse(report["ok"])
            self.assertTrue(report["repos"][0]["ok"])
            self.assertFalse(report["repos"][1]["ok"])

            # Fleet sync --apply repairs repo_b using its own .norma.toml settings.
            sync_proc = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "norma_cli.py"),
                    "fleet",
                    "sync",
                    "--config",
                    str(fleet_cfg),
                    "--apply",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(sync_proc.returncode, 0, sync_proc.stderr)

            # Subsequent fleet audit passes cleanly across all repos.
            recheck = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "norma_cli.py"),
                    "fleet",
                    "audit",
                    "--config",
                    str(fleet_cfg),
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(recheck.returncode, 0, recheck.stdout)
            self.assertTrue(json.loads(recheck.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
