# Norma Agent Spec: Dependency Supply Chain & CI Contract (`supply-chain-ci`)

Offline-verifiable rules enforced by `tools/check_dependencies.py` and `tools/check_ci.py`.

## Dependency Supply Chain

- **Prefer zero external dependencies** in core libraries by leveraging language standard
  libraries (e.g. Node 22+ `node:sqlite`, Python stdlib, Go stdlib).
- **Block lifecycle scripts by default**: repositories with external Node dependencies must
  set `ignore-scripts=true` in `.npmrc` (or explicit `allowBuilds` in `pnpm-workspace.yaml`).
- **Release cooldown >= 72h**: enforce a minimum 3-day release age (`min-release-age=3`,
  `minimumReleaseAge: 4320`, or Dependabot `cooldown.default-days: 3`).
- **No ephemeral remote execution**: forbid bare `npx`, `pnpm dlx`, `yarn dlx`, `bunx`,
  and `uvx` in scripts, Makefiles, and CI (lock tools in devDependencies or isolated workspaces).
- **Manifest & lockfile parity**: pin exact `packageManager`, commit lockfiles (`package-lock.json`,
  `pnpm-lock.yaml`, `Cargo.lock`, `go.sum`), forbid wildcards (`*`/`latest`) and plaintext HTTP.
- **Time-bound security exceptions**: never use indefinite `ignore`; record temporary exemptions
  in `dependency-security-exceptions.json` with `owner`, `reason`, `expires` (<=180d), and
  verified `patch.sha256` when patched locally.

## CI Workflow Hygiene

- Declare least-privilege `permissions` (default `contents: read`) and `concurrency` cancellation.
- Set explicit `timeout-minutes` on every job and `persist-credentials: false` on every checkout.
- Pin action versions/SHAs and tool versions (never `@main`/`@master` or `version: latest`).
- Route heavy CI jobs by changed paths on PRs while failing closed to full checks on `main`/tags.
