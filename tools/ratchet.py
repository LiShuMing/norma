#!/usr/bin/env python3
"""Zero-dependency monotonic debt ratchet engine for Norma and downstream repositories.

Prevents regressions while paying down existing technical debt:
- ``entry`` baselines list one allowed identifier/path per line.
- ``count`` baselines list ``<count> <path> [# optional rationale]`` per line.
- ``--prune`` shrinks or removes entries that were fixed and NEVER adds new allowances.
- Once a baseline reaches zero items, callers should promote it to a strict check.

Zero third-party dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

COUNT_LINE_RE = re.compile(r"^(\d+)\s+(\S+)(?:\s+(#.*))?$")


@dataclass(frozen=True, slots=True)
class RatchetResult:
    """Outcome of checking or pruning a monotonic baseline."""

    ok: bool
    regressions: tuple[str, ...]
    stale: tuple[str, ...]
    pruned: bool
    remaining_items: int
    can_promote_to_strict: bool


def _atomic_write_text(dest: Path, text: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".norma-ratchet-", dir=dest.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _extract_header_comments(text: str) -> list[str]:
    header: list[str] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            header.append(raw)
        else:
            break
    return header


def parse_entry_baseline(text: str) -> list[str]:
    """Parse non-empty, non-comment lines from an entry ratchet baseline."""
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def parse_count_baseline(text: str) -> dict[str, tuple[int, str]]:
    """Parse ``<count> <path> [# note]`` rows into ``{path: (allowed_count, note)}``."""
    parsed: dict[str, tuple[int, str]] = {}
    for line_no, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = COUNT_LINE_RE.match(stripped)
        if not match:
            raise ValueError(f"malformed count ratchet row at line {line_no}: {raw!r}")
        count = int(match.group(1))
        key = match.group(2)
        note = (match.group(3) or "").strip()
        if key in parsed:
            raise ValueError(f"duplicate count ratchet entry at line {line_no}: {key!r}")
        parsed[key] = (count, note)
    return parsed


def check_entry_ratchet(
    baseline_path: Path,
    current_entries: list[str] | set[str],
    *,
    prune: bool = False,
) -> RatchetResult:
    """Verify ``current_entries`` does not introduce items absent from ``baseline_path``."""
    raw_text = baseline_path.read_text(encoding="utf-8") if baseline_path.is_file() else ""
    allowed_list = parse_entry_baseline(raw_text)
    allowed_set = set(allowed_list)
    current_set = {item.strip() for item in current_entries if item.strip()}

    regressions = tuple(sorted(current_set - allowed_set))
    stale = tuple(sorted(allowed_set - current_set))

    pruned = False
    remaining = sorted(allowed_set)
    if prune and not regressions and stale:
        remaining = sorted(allowed_set & current_set)
        header = _extract_header_comments(raw_text)
        body = [*header, *remaining]
        content = ("\n".join(body).rstrip("\n") + "\n") if body else ""
        _atomic_write_text(baseline_path, content)
        pruned = True

    return RatchetResult(
        ok=len(regressions) == 0,
        regressions=regressions,
        stale=stale,
        pruned=pruned,
        remaining_items=len(remaining),
        can_promote_to_strict=len(remaining) == 0 and len(regressions) == 0,
    )


def check_count_ratchet(
    baseline_path: Path,
    current_counts: dict[str, int],
    *,
    prune: bool = False,
) -> RatchetResult:
    """Verify no path exceeds its baseline count; optionally prune reduced/zero counts."""
    raw_text = baseline_path.read_text(encoding="utf-8") if baseline_path.is_file() else ""
    allowed = parse_count_baseline(raw_text)
    positive_current = {k: v for k, v in current_counts.items() if v > 0}

    regressions: list[str] = []
    stale: list[str] = []

    for key, count in sorted(positive_current.items()):
        if key not in allowed:
            regressions.append(f"{key}: new violation count={count} (baseline: 0)")
        elif count > allowed[key][0]:
            regressions.append(f"{key}: grew from {allowed[key][0]} to {count}")

    for key, (max_count, _) in sorted(allowed.items()):
        cur = positive_current.get(key, 0)
        if cur < max_count:
            stale.append(f"{key}: reduced from {max_count} to {cur}")

    pruned = False
    next_rows: dict[str, tuple[int, str]] = dict(allowed)
    if prune and not regressions and stale:
        next_rows = {}
        for key, (_, note) in sorted(allowed.items()):
            cur = positive_current.get(key, 0)
            if cur > 0:
                next_rows[key] = (cur, note)
        header = _extract_header_comments(raw_text)
        rendered = [
            f"{cnt} {key}" + (f" {note}" if note else "")
            for key, (cnt, note) in sorted(next_rows.items())
        ]
        body = [*header, *rendered]
        content = ("\n".join(body).rstrip("\n") + "\n") if body else ""
        _atomic_write_text(baseline_path, content)
        pruned = True

    return RatchetResult(
        ok=len(regressions) == 0,
        regressions=tuple(regressions),
        stale=tuple(stale),
        pruned=pruned,
        remaining_items=len(next_rows),
        can_promote_to_strict=len(next_rows) == 0 and len(regressions) == 0,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("entry", "count"),
        required=True,
        help="Ratchet baseline format",
    )
    parser.add_argument("--baseline", type=Path, required=True, help="Baseline file path")
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="JSON file with observations (list for entry, object for count; default stdin)",
    )
    parser.add_argument(
        "--prune",
        action="store_true",
        help="Shrink baseline by dropping fixed items (never adds new allowances)",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    args = parser.parse_args(argv)

    raw_obs = args.input.read_text(encoding="utf-8") if args.input is not None else sys.stdin.read()
    try:
        observed = json.loads(raw_obs)
        if args.mode == "entry":
            if not isinstance(observed, list) or not all(isinstance(x, str) for x in observed):
                raise ValueError("entry mode expects a JSON array of strings")
            result = check_entry_ratchet(args.baseline, observed, prune=args.prune)
        else:
            if not isinstance(observed, dict) or not all(
                isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
                for k, v in observed.items()
            ):
                raise ValueError("count mode expects a JSON object mapping paths to integer counts")
            result = check_count_ratchet(args.baseline, observed, prune=args.prune)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ratchet: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"schema_version": 1, **asdict(result)}, indent=2, ensure_ascii=False))
    else:
        for reg in result.regressions:
            print(f"[REGRESSION] {reg}", file=sys.stderr)
        for st in result.stale:
            print(f"[STALE] {st}", file=sys.stderr)
        if result.ok:
            suffix = (
                " (baseline empty: ready for strict check)" if result.can_promote_to_strict else ""
            )
            print(f"Ratchet OK: {result.remaining_items} item(s) remaining{suffix}.")
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
