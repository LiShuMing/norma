.PHONY: help manifest doctor standards version-check hygiene fmt-diff test test-python test-go test-rust test-ts lint fmt fmt-check check

PYTHON := $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)
RUFF := $(shell if [ -x .venv/bin/ruff ]; then echo .venv/bin/ruff; else echo ruff; fi)
MYPY := $(shell if [ -x .venv/bin/mypy ]; then echo .venv/bin/mypy; else echo mypy; fi)
PYTEST := $(shell if [ -x .venv/bin/pytest ]; then echo .venv/bin/pytest; else echo pytest; fi)

help:
	@echo "Norma multi-language targets:"
	@echo "  make manifest      Print machine-readable Norma capability JSON"
	@echo "  make doctor        Audit host toolchains against standards/versions.toml"
	@echo "  make standards     Verify standards/versions.toml, templates, versions, and invariants"
	@echo "  make version-check Verify lockstep SemVer parity across all languages"
	@echo "  make test          Run Python, Go (-race), Rust, and TypeScript test suites"
	@echo "  make lint          Run all language formatters, linters, and static typechecks"
	@echo "  make fmt           Auto-format Python, Go, and Rust sources"
	@echo "  make hygiene       Run staged Git formatting and repo-hygiene guards"
	@echo "  make check         Run standards + version-check + lint + all-language tests"

manifest:
	$(PYTHON) tools/norma_cli.py manifest --json

doctor:
	$(PYTHON) tools/norma_cli.py doctor --tier primary

standards:
	$(PYTHON) tools/norma_cli.py audit

version-check:
	$(PYTHON) tools/norma_cli.py version --check

hygiene:
	$(PYTHON) tools/norma_cli.py hygiene

fmt:
	$(RUFF) format src tests tools
	$(MAKE) -C go fmt
	$(MAKE) -C rust fmt

fmt-check:
	$(RUFF) format --check src tests tools
	$(MAKE) -C go fmt-check
	$(MAKE) -C rust fmt-check

lint: fmt-check
	$(RUFF) check src tests tools
	$(MYPY) src tools
	$(MAKE) -C go lint
	$(MAKE) -C rust lint
	$(MAKE) -C typescript typecheck

test-python:
	$(PYTEST) -v

test-go:
	$(MAKE) -C go test

test-rust:
	$(MAKE) -C rust test

test-ts:
	$(MAKE) -C typescript test

test: test-python test-go test-rust test-ts

check: standards version-check lint test
