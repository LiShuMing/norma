# Formatting & Diff Hygiene Policy

Use the nearest committed language formatter configuration. Uniform hygiene rules do not
require forcing one formatter across every language.

## Formatter Precedence

1. The module's committed formatter / package manifest and local `AGENTS.md` / `RULES.md`.
2. Existing style of the edited file when the module has no formatter configuration.
3. The conservative editing defaults in [.editorconfig](.editorconfig).

Per-language baselines are pinned in [standards/versions.toml](standards/versions.toml) and
[standards/templates/](standards/templates/):

- **Python**: `ruff format --check` + `ruff check` (100 columns, 4 spaces, double quotes, LF).
- **Rust**: `cargo fmt --all -- --check` (`rustfmt.toml`, Edition 2021, 100 columns, 4 spaces).
- **Go**: `gofmt -l .` (preserve tabs, zero diff) + `go vet ./...` + `golangci-lint run`.
- **TypeScript / JS**: `.editorconfig` (2 spaces, UTF-8, LF) + strict `tsc --noEmit`.
- **C / C++**: single root `.clang-format` (Google base, 100 columns, 4 spaces, left `*`) + `.clang-tidy`.
- **Java**: `.editorconfig` (4 spaces, 100 columns) + `checkstyle.xml`.
- **OCaml**: `.ocamlformat` (`profile = default`, `margin = 100`).
- **Lean 4**: standard 2-space layout, `-DwarningAsError=true`.
- **Shell / Make**: `.shellcheckrc` (`shellcheck -S warning`), `bash -n`, preserve Make recipe tabs.

## Lightweight Diff Enforcement

Run the zero-dependency Git-object formatting checker on staged changes or any commit range:

```bash
python3 tools/check_formatting.py
python3 tools/check_formatting.py --base <base-commit> --head <head-commit>
```

Rules enforced by `tools/check_formatting.py`:

- Reads only staged/committed Git objects — never untracked local or private runtime files.
- Checks added lines for trailing whitespace (preserving Markdown two-space hard breaks)
  and spaces-before-tab indentation.
- Checks changed first-party text files for valid UTF-8, final newline, and LF endings
  (allowing CRLF in `.bat`/`.cmd`).
- Skips pure byte-identical renames (`git mv`, scored `R100`), binary blobs, gitlinks,
  lockfiles, notebooks, and generated/vendor directories (`thirdparty`, `vendor`,
  `node_modules`, `.venv`, `dist`, `target`, `build`, `__pycache__`).
- Do not bulk-reformat third-party, vendor, or historical archive files solely for style.
