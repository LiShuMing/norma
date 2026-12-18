"""OpenTelemetry-integrated span telemetry with lightweight in-memory sink support."""

from __future__ import annotations

import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

_TRACER = trace.get_tracer("norma")


@dataclass(frozen=True, slots=True)
class SpanRecord:
    """Completed execution span."""

    name: str
    duration_ms: float
    status: str = "ok"
    attributes: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


class TelemetrySink(Protocol):
    """Receives completed span records."""

    def emit(self, span: SpanRecord) -> None: ...


class InMemoryTelemetrySink:
    """In-memory span collector for unit testing and local diagnostics."""

    def __init__(self) -> None:
        self.spans: list[SpanRecord] = []

    def emit(self, span: SpanRecord) -> None:
        self.spans.append(span)


@contextmanager
def trace_span(
    name: str,
    *,
    sink: TelemetrySink | None = None,
    attributes: Mapping[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """Measure a block using OpenTelemetry tracing and optionally emit a :class:`SpanRecord`."""
    attrs: dict[str, Any] = dict(attributes or {})
    start = time.monotonic()
    error_msg: str | None = None
    status = "ok"
    with _TRACER.start_as_current_span(name) as otel_span:
        try:
            yield attrs
        except BaseException as exc:
            status = "error"
            error_msg = f"{type(exc).__name__}: {exc}"
            otel_span.record_exception(exc)
            otel_span.set_status(Status(StatusCode.ERROR, error_msg))
            raise
        finally:
            for key, value in attrs.items():
                if isinstance(value, (bool, str, int, float)):
                    otel_span.set_attribute(key, value)
            if sink is not None:
                sink.emit(
                    SpanRecord(
                        name=name,
                        duration_ms=(time.monotonic() - start) * 1000.0,
                        status=status,
                        attributes=attrs,
                        error=error_msg,
                    )
                )
