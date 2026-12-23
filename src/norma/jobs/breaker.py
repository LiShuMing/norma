"""Deterministic three-state circuit breaker for external providers and jobs."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Literal, ParamSpec, TypeVar

from norma.core.errors import CircuitOpenError

BreakerState = Literal["closed", "open", "half_open"]
P = ParamSpec("P")
R = TypeVar("R")


class CircuitBreaker:
    """Thread-safe circuit breaker (``closed`` -> ``open`` -> ``half_open`` -> ``closed``)."""

    def __init__(
        self,
        name: str = "default",
        *,
        failure_threshold: int = 3,
        recovery_timeout_s: float = 30.0,
        half_open_max_calls: int = 1,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if not math.isfinite(recovery_timeout_s) or recovery_timeout_s < 0:
            raise ValueError("recovery_timeout_s must be finite and >= 0")
        if half_open_max_calls < 1:
            raise ValueError("half_open_max_calls must be >= 1")
        self.name = name
        self._failure_threshold = failure_threshold
        self._recovery_timeout_s = recovery_timeout_s
        self._half_open_max_calls = half_open_max_calls
        self._clock = clock
        self._lock = threading.Lock()
        self._state: BreakerState = "closed"
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._half_open_in_flight = 0
        self._epoch = 0

    @property
    def state(self) -> BreakerState:
        """Return the effective current breaker state (accounting for recovery timeout)."""
        with self._lock:
            self._maybe_transition_to_half_open()
            return self._state

    @property
    def consecutive_failures(self) -> int:
        """Return the current count of consecutive recorded failures."""
        with self._lock:
            return self._consecutive_failures

    @property
    def failure_threshold(self) -> int:
        """Return the configured consecutive failure threshold that opens the breaker."""
        return self._failure_threshold

    @property
    def recovery_timeout_s(self) -> float:
        """Return the configured open-to-half-open cooldown window in seconds."""
        return self._recovery_timeout_s

    def snapshot(self) -> dict[str, object]:
        """Return a thread-safe health/telemetry snapshot of breaker state and thresholds."""
        with self._lock:
            self._maybe_transition_to_half_open()
            return {
                "name": self.name,
                "state": self._state,
                "failure_count": self._consecutive_failures,
                "failure_threshold": self._failure_threshold,
                "recovery_timeout_s": self._recovery_timeout_s,
            }

    def _maybe_transition_to_half_open(self) -> None:
        if (
            self._state == "open"
            and self._opened_at is not None
            and (self._clock() - self._opened_at) >= self._recovery_timeout_s
        ):
            self._state = "half_open"
            self._half_open_in_flight = 0
            self._epoch += 1

    def _before_call(self) -> tuple[int, bool]:
        with self._lock:
            self._maybe_transition_to_half_open()
            if self._state == "open":
                raise CircuitOpenError(f"circuit breaker '{self.name}' is open")
            if self._state == "half_open":
                if self._half_open_in_flight >= self._half_open_max_calls:
                    raise CircuitOpenError(
                        f"circuit breaker '{self.name}' half-open probe capacity exhausted"
                    )
                self._half_open_in_flight += 1
                return self._epoch, True
            return self._epoch, False

    def _release_half_open_probe(self, admitted_epoch: int, is_half_open: bool) -> None:
        if not is_half_open:
            return
        with self._lock:
            if self._state == "half_open" and self._epoch == admitted_epoch:
                self._half_open_in_flight = max(0, self._half_open_in_flight - 1)

    def _record_success(self, admitted_epoch: int) -> None:
        with self._lock:
            if admitted_epoch != self._epoch:
                return
            was_half_open = self._state == "half_open"
            self._state = "closed"
            self._consecutive_failures = 0
            self._opened_at = None
            self._half_open_in_flight = 0
            if was_half_open:
                self._epoch += 1

    def _record_failure(self, admitted_epoch: int) -> None:
        with self._lock:
            if admitted_epoch != self._epoch:
                return
            self._consecutive_failures += 1
            if self._state == "half_open" or self._consecutive_failures >= self._failure_threshold:
                self._state = "open"
                self._opened_at = self._clock()
                self._half_open_in_flight = 0
                self._epoch += 1

    @contextmanager
    def guard(self) -> Iterator[None]:
        """Protect a code block with the circuit breaker."""
        admitted_epoch, is_half_open = self._before_call()
        try:
            yield
        except Exception:
            self._record_failure(admitted_epoch)
            raise
        except BaseException:
            self._release_half_open_probe(admitted_epoch, is_half_open)
            raise
        else:
            self._record_success(admitted_epoch)

    def call(self, fn: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        """Invoke ``fn`` through the circuit breaker."""
        with self.guard():
            return fn(*args, **kwargs)

    @asynccontextmanager
    async def aguard(self) -> AsyncIterator[None]:
        """Protect an async code block with the circuit breaker."""
        admitted_epoch, is_half_open = self._before_call()
        try:
            yield
        except Exception:
            self._record_failure(admitted_epoch)
            raise
        except BaseException:
            self._release_half_open_probe(admitted_epoch, is_half_open)
            raise
        else:
            self._record_success(admitted_epoch)

    async def acall(
        self,
        fn: Callable[P, Awaitable[R]],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> R:
        """Invoke an async coroutine function through the circuit breaker."""
        async with self.aguard():
            return await fn(*args, **kwargs)

    def reset(self) -> None:
        """Manually reset the breaker to ``closed``."""
        with self._lock:
            self._state = "closed"
            self._consecutive_failures = 0
            self._opened_at = None
            self._half_open_in_flight = 0
            self._epoch += 1
