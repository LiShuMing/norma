"""Single-flight bounded polling loop for background ingestion or sync tasks."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PollSummary:
    """Summary returned when :meth:`BoundedPoller.run` finishes."""

    ticks: int
    succeeded: int
    failed: int
    stopped_by_error_limit: bool
    skipped: int = 0


class BoundedPoller:
    """Runs a periodic callback with single-flight locking, stop control, and error backoff."""

    def __init__(
        self,
        callback: Callable[[], None],
        *,
        interval_s: float = 1.0,
        max_consecutive_errors: int = 5,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        if not math.isfinite(interval_s):
            raise ValueError("interval_s must be finite")
        self._callback = callback
        self._interval_s = max(0.0, interval_s)
        self._max_consecutive_errors = max(1, max_consecutive_errors)
        self._sleep = sleep_fn
        self._lock = threading.Lock()
        self._stop_event = threading.Event()

    def stop(self) -> None:
        """Signal the poller loop to exit after the current tick."""
        self._stop_event.set()

    def run_once(self) -> bool:
        """Execute a single tick if no other tick is currently in flight."""
        if not self._lock.acquire(blocking=False):
            return False
        try:
            self._callback()
            return True
        finally:
            self._lock.release()

    def run(self, *, max_ticks: int | None = None) -> PollSummary:
        """Run up to ``max_ticks`` (or until stopped or consecutive error limit is reached)."""
        ticks = 0
        succeeded = 0
        failed = 0
        skipped = 0
        consecutive_errors = 0
        stopped_by_error = False

        while not self._stop_event.is_set():
            if max_ticks is not None and ticks >= max_ticks:
                break
            ticks += 1
            try:
                executed = self.run_once()
                if executed:
                    succeeded += 1
                    consecutive_errors = 0
                else:
                    skipped += 1
            except Exception:
                failed += 1
                consecutive_errors += 1
                if consecutive_errors >= self._max_consecutive_errors:
                    stopped_by_error = True
                    break
            if self._stop_event.is_set():
                break
            if max_ticks is None or ticks < max_ticks:
                if self._sleep is None or self._sleep is time.sleep:
                    if self._stop_event.wait(self._interval_s):
                        break
                else:
                    self._sleep(self._interval_s)

        return PollSummary(
            ticks=ticks,
            succeeded=succeeded,
            failed=failed,
            stopped_by_error_limit=stopped_by_error,
            skipped=skipped,
        )
