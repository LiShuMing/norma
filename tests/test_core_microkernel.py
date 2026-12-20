"""Unit tests for the zero-dependency Norma microkernel."""

from __future__ import annotations

import math
import unittest
from dataclasses import dataclass
from unittest.mock import patch

from norma.core import (
    BackendNotFoundError,
    BackendRegistry,
    CompositeStore,
    Dialect,
    MigrationSpec,
    StorageCapabilities,
    UnsupportedCapabilityError,
    VectorValidationError,
    extract_scheme,
    normalize_unit_vector,
)


@dataclass
class _FakeEntryPoint:
    name: str
    group: str
    target: object

    def load(self) -> object:
        return self.target


class _FakeEntryPoints:
    def __init__(self, items: list[_FakeEntryPoint]) -> None:
        self._items = items

    def select(self, *, group: str) -> list[_FakeEntryPoint]:
        return [ep for ep in self._items if ep.group == group]


class _Closable:
    def __init__(self, label: str) -> None:
        self.label = label
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


class TestMicrokernel(unittest.TestCase):
    def test_capabilities_require_fails_closed(self) -> None:
        caps = StorageCapabilities(
            backend_name="demo",
            dialect=Dialect.SQLITE,
            supports_fts=True,
            supports_rls=False,
        )
        caps.require("supports_fts")
        with self.assertRaises(UnsupportedCapabilityError) as ctx:
            caps.require("supports_rls", detail="single-node sqlite")
        self.assertEqual(ctx.exception.backend, "demo")
        self.assertEqual(ctx.exception.capability, "supports_rls")

    def test_normalize_unit_vector_rejects_invalid_inputs(self) -> None:
        unit = normalize_unit_vector([3.0, 4.0])
        self.assertAlmostEqual(unit[0], 0.6)
        self.assertAlmostEqual(unit[1], 0.8)
        for bad in ([], [0.0, 0.0], [math.nan, 1.0], [math.inf], [True, 1.0]):
            with self.assertRaises(VectorValidationError):
                normalize_unit_vector(bad)  # type: ignore[arg-type]

    def test_migration_spec_computes_deterministic_checksum(self) -> None:
        m1 = MigrationSpec(version=1, name="init", sql="CREATE TABLE t(id INT);")
        m2 = MigrationSpec(version=1, name="init", sql="CREATE TABLE t(id INT);")
        self.assertEqual(m1.checksum, m2.checksum)
        self.assertEqual(len(m1.checksum), 64)

    def test_registry_builtin_and_entry_point_discovery(self) -> None:
        reg = BackendRegistry(entry_point_group="norma.test.backends")
        reg.register("sqlite", lambda uri, **kw: ("sqlite", uri, kw))
        self.assertEqual(extract_scheme("SQLite:///tmp/a.db"), "sqlite")
        self.assertEqual(
            reg.open("sqlite:///tmp/a.db", readonly=True),
            ("sqlite", "sqlite:///tmp/a.db", {"readonly": True}),
        )

        ep = _FakeEntryPoint(
            name="duckdb",
            group="norma.test.backends",
            target=lambda uri, **kw: ("duckdb", uri, kw),
        )
        with patch(
            "norma.core.registry.importlib_metadata.entry_points",
            return_value=_FakeEntryPoints([ep]),
        ):
            self.assertEqual(reg.list_schemes(), ["duckdb", "sqlite"])
            self.assertEqual(reg.open("duckdb:///a.duckdb"), ("duckdb", "duckdb:///a.duckdb", {}))
            with self.assertRaises(BackendNotFoundError):
                reg.open("unknown://foo")

    def test_composite_store_routing_and_deduplicated_close(self) -> None:
        default_store = _Closable("default")
        trace_store = _Closable("traces")
        with CompositeStore(default_store, {"traces": trace_store, "cache": default_store}) as cs:
            self.assertIs(cs.for_domain("core"), default_store)
            self.assertIs(cs.for_domain("traces"), trace_store)
            self.assertIs(cs.for_domain("cache"), default_store)
        self.assertEqual(default_store.closed, 1)
        self.assertEqual(trace_store.closed, 1)

    def test_composite_store_close_all_closes_remaining_backends_on_error(self) -> None:
        class _FailingClosable(_Closable):
            def close(self) -> None:
                super().close()
                raise RuntimeError("close failed")

        bad_default = _FailingClosable("default")
        good_domain = _Closable("traces")
        cs = CompositeStore(bad_default, {"traces": good_domain})
        with self.assertRaises(RuntimeError):
            cs.close_all()
        self.assertEqual(bad_default.closed, 1)
        self.assertEqual(good_domain.closed, 1)


if __name__ == "__main__":
    unittest.main()
