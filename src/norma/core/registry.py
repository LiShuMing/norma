"""Backend registry with built-in registration and stdlib entry_points discovery."""

from __future__ import annotations

from collections.abc import Callable
from importlib import metadata as importlib_metadata
from typing import Any, cast
from urllib.parse import urlparse

from norma.core.errors import BackendNotFoundError

BackendFactory = Callable[..., Any]

DEFAULT_ENTRY_POINT_GROUP = "norma.backends"


def extract_scheme(uri_or_scheme: str) -> str:
    """Extract normalized backend scheme from a URI or plain backend name."""
    raw = uri_or_scheme.strip()
    if not raw:
        raise BackendNotFoundError("backend URI or scheme must be non-empty")
    if "://" in raw:
        scheme = urlparse(raw).scheme.lower()
        if not scheme:
            raise BackendNotFoundError(f"invalid backend URI: {uri_or_scheme!r}")
        return scheme
    return raw.lower()


class BackendRegistry:
    """Registry mapping backend schemes to factory callables.

    Built-in backends register explicitly in code. External packages installed via
    standard ``pip install`` / ``uv add`` can expose factories under the
    ``[project.entry-points."norma.backends"]`` group without modifying Norma core.
    """

    def __init__(self, *, entry_point_group: str = DEFAULT_ENTRY_POINT_GROUP) -> None:
        self._entry_point_group = entry_point_group
        self._factories: dict[str, BackendFactory] = {}

    def register(
        self,
        scheme: str,
        factory: BackendFactory,
        *,
        overwrite: bool = False,
    ) -> None:
        """Register a backend factory under a normalized scheme name."""
        key = extract_scheme(scheme)
        if key in self._factories and not overwrite:
            raise ValueError(f"backend scheme '{key}' is already registered")
        self._factories[key] = factory

    def unregister(self, scheme: str) -> bool:
        """Remove a registered scheme; return True if it existed."""
        return self._factories.pop(extract_scheme(scheme), None) is not None

    def _discover_entry_points(self) -> dict[str, Any]:
        eps = importlib_metadata.entry_points()
        selected = eps.select(group=self._entry_point_group)
        return {ep.name.lower(): ep for ep in selected}

    def list_schemes(self) -> list[str]:
        """List all registered built-in and discovered entry-point schemes."""
        names = set(self._factories.keys())
        names.update(self._discover_entry_points().keys())
        return sorted(names)

    def resolve(self, uri_or_scheme: str) -> BackendFactory:
        """Resolve a factory callable from built-ins first, then stdlib entry points."""
        key = extract_scheme(uri_or_scheme)
        if key in self._factories:
            return self._factories[key]
        discovered = self._discover_entry_points()
        if key in discovered:
            factory = discovered[key].load()
            if not callable(factory):
                raise BackendNotFoundError(f"entry point '{key}' did not resolve to a callable")
            return cast(BackendFactory, factory)
        available = ", ".join(self.list_schemes()) or "<none>"
        raise BackendNotFoundError(
            f"no backend registered for scheme '{key}' (available: {available})"
        )

    def open(self, uri_or_scheme: str, /, **kwargs: Any) -> Any:
        """Resolve and instantiate a backend for the given URI or scheme."""
        factory = self.resolve(uri_or_scheme)
        return factory(uri_or_scheme, **kwargs)


default_registry = BackendRegistry()
