"""Domain-routed CompositeStore for isolating heterogeneous storage workloads."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class CompositeStore:
    """Routes logical storage domains to dedicated backend instances.

    For example, an application can route ``core`` and ``memory`` to a primary
    transactional store while isolating high-volume ``traces`` or ``llm_cache``
    into a separate local SQLite file or analytical store.
    """

    def __init__(
        self,
        default: Any,
        domains: Mapping[str, Any] | None = None,
    ) -> None:
        self._default = default
        self._domains: dict[str, Any] = dict(domains or {})

    @property
    def default(self) -> Any:
        """Return the fallback backend used for unmapped domains."""
        return self._default

    def bind(self, domain: str, backend: Any) -> None:
        """Bind a logical domain name to a dedicated backend."""
        name = domain.strip()
        if not name:
            raise ValueError("domain name must be non-empty")
        self._domains[name] = backend

    def for_domain(self, domain: str) -> Any:
        """Return the backend bound to ``domain``, or fall back to ``default``."""
        return self._domains.get(domain, self._default)

    def domains(self) -> dict[str, Any]:
        """Return a shallow copy of explicit domain bindings."""
        return dict(self._domains)

    def close_all(self) -> None:
        """Close every distinct backend instance managed by this composite store."""
        seen: set[int] = set()
        first_error: BaseException | None = None
        for backend in [self._default, *self._domains.values()]:
            obj_id = id(backend)
            if obj_id in seen:
                continue
            seen.add(obj_id)
            close_fn = getattr(backend, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except BaseException as exc:
                    if first_error is None:
                        first_error = exc
        if first_error is not None:
            raise first_error

    def __enter__(self) -> CompositeStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close_all()
