#!/usr/bin/env python3
"""Check staged or committed first-party text formatting via Git objects.

Never inspects untracked or private runtime files. Skips pure byte-identical
renames (``R100``), binary blobs, gitlinks, lockfiles, and vendor directories.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
EXCLUDED_PARTS = frozenset(
    {
        "thirdparty",
        "node_modules",
        ".venv",
        "vendor",
        "dist",
        "target",
        "build",
        "__pycache__",
    }
)


def _git(repo: Path | None, *args: str) -> bytes:
    cmd = ["git"]
    if repo is not None:
        cmd.extend(["-C", str(repo)])
    cmd.extend(args)
    return subprocess.check_output(cmd, stderr=subprocess.PIPE)


def _resolve(repo: Path | None, ref: str) -> str:
    if ref == EMPTY_TREE:
        return ref
    return (
        _git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
        .decode()
        .strip()
    )


def excluded(path: str) -> bool:
    """Return True if ``path`` belongs to excluded vendor/generated/lockfile sets."""
    p = PurePosixPath(path)
    return (
        bool(set(p.parts) & EXCLUDED_PARTS)
        or p.suffix in {".ipynb", ".lock"}
        or p.name in {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"}
    )


def _identical_renames(repo: Path | None, revisions: list[str]) -> set[str]:
    out = _git(
        repo,
        "diff",
        "-z",
        "--name-status",
        "-M100%",
        "--diff-filter=R",
        *revisions,
        "--",
    ).decode()
    parts = [part for part in out.split("\0") if part]
    return {parts[i + 2] for i in range(0, len(parts), 3) if parts[i] == "R100"}


def check(
    base: str | None = None,
    head: str | None = None,
    *,
    repo: Path | None = None,
) -> list[str]:
    """Inspect changed text objects in staged index or commit range ``base..head``."""
    if bool(base) != bool(head):
        raise ValueError("--base and --head must be supplied together")
    if base and head:
        revisions = [_resolve(repo, base), _resolve(repo, head)]
        content_ref = revisions[1]
    else:
        revisions = ["--cached"]
        content_ref = ""

    common = ["--no-ext-diff", "--no-textconv", "--no-renames"]
    paths = (
        _git(repo, "diff", *common, "--name-only", "-z", "--diff-filter=ACMT", *revisions, "--")
        .decode()
        .split("\0")
    )
    moved = _identical_renames(repo, revisions)
    entries = (
        _git(repo, "ls-tree", "-r", "-z", content_ref)
        if content_ref
        else _git(repo, "ls-files", "-s", "-z")
    )
    modes: dict[str, str] = {}
    for entry in entries.decode().rstrip("\0").split("\0"):
        if entry:
            metadata, name = entry.split("\t", 1)
            modes[name] = metadata.split()[0]

    errors: list[str] = []
    for path in filter(None, paths):
        if excluded(path) or path in moved:
            continue
        if modes.get(path) == "160000":
            continue
        data = _git(repo, "show", f"{content_ref}:{path}")
        if b"\0" in data:
            continue
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(f"{path}: first-party changed text is not UTF-8")
            continue
        if data and not data.endswith(b"\n"):
            errors.append(f"{path}: missing final newline")
        if PurePosixPath(path).suffix.lower() not in {".bat", ".cmd"} and b"\r" in data:
            errors.append(f"{path}: use LF line endings")

        patch = _git(repo, "diff", *common, "--no-color", "--unified=0", *revisions, "--", path)
        in_hunk = False
        for line in patch.split(b"\n"):
            if line.startswith(b"@@ "):
                in_hunk = True
                continue
            if not in_hunk or not line.startswith(b"+"):
                continue
            added = line[1:].removesuffix(b"\r")
            trailing = added[len(added.rstrip(b" \t")) :]
            hard_break = path.lower().endswith(".md") and trailing == b"  " and bool(added.rstrip())
            if trailing and not hard_break:
                errors.append(f"{path}: added line has trailing whitespace")
            if re.match(rb" +\t", added):
                errors.append(f"{path}: added indentation has spaces before a tab")
    return sorted(set(errors))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=None, help="Target Git repository path")
    parser.add_argument("--base", help="Base commit/tree SHA for range check")
    parser.add_argument("--head", help="Head commit SHA for range check")
    args = parser.parse_args(argv)
    try:
        errors = check(args.base, args.head, repo=args.repo)
    except (ValueError, subprocess.CalledProcessError) as exc:
        print(
            f"Formatting check could not read the requested Git comparison: {exc}",
            file=sys.stderr,
        )
        return 2
    for error in errors:
        print(error, file=sys.stderr)
    if not errors:
        print("Changed first-party text formatting checks passed.")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
