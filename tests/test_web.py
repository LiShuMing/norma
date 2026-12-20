"""Tests for URL canonicalization and conditional-cached SSRF-guarded HTTP fetching."""

from __future__ import annotations

import unittest

import httpx

from norma.core import GuardrailViolationError
from norma.storage import SQLiteBackend
from norma.web import CachedHttpFetcher, canonicalize_url


class _ManualClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestWeb(unittest.TestCase):
    def test_canonicalize_url_normalizes_host_port_and_tracking_params(self) -> None:
        raw = "HTTPS://Example.COM:443/docs/guide/?utm_source=x&b=2&fbclid=abc&a=1#section"
        self.assertEqual(canonicalize_url(raw), "https://example.com/docs/guide?a=1&b=2")
        self.assertEqual(canonicalize_url("https://example.com"), "https://example.com/")
        self.assertEqual(
            canonicalize_url(
                "https://www.Example.COM/docs/?utm_source=x",
                strip_www=True,
                preserve_trailing_slash=True,
            ),
            "https://example.com/docs/",
        )
        # Bare "www." must not become an empty hostname.
        self.assertEqual(
            canonicalize_url("https://www./path", strip_www=True),
            "https://www/path",
        )

    def test_cached_http_fetcher_ttl_etag_revalidation_ssrf_and_size_guard(self) -> None:
        clock = _ManualClock(1000.0)
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if request.url.path == "/huge":
                return httpx.Response(200, content=b"x" * 200)
            if request.headers.get("If-None-Match") == '"v1"':
                return httpx.Response(304, headers={"ETag": '"v1"'})
            return httpx.Response(
                200,
                content=b"hello norma web",
                headers={"Content-Type": "text/plain", "ETag": '"v1"'},
            )

        with (
            SQLiteBackend(":memory:") as db,
            CachedHttpFetcher(
                db,
                ttl_seconds=60.0,
                max_bytes=100,
                transport=httpx.MockTransport(handler),
                clock=clock,
            ) as fetcher,
        ):
            # Initial fetch hits upstream.
            r1 = fetcher.fetch("https://example.com/page?utm_medium=feed&id=1")
            self.assertFalse(r1.from_cache)
            self.assertEqual(r1.text(), "hello norma web")
            self.assertEqual(calls, 1)

            # Equivalent canonical URL within TTL returns cached result with 0 HTTP calls.
            r2 = fetcher.fetch("https://EXAMPLE.com:443/page?id=1&fbclid=xyz")
            self.assertTrue(r2.from_cache)
            self.assertFalse(r2.revalidated)
            self.assertEqual(calls, 1)

            # After TTL expires, sends If-None-Match -> 304 revalidates without re-downloading.
            clock.advance(61.0)
            r3 = fetcher.fetch("https://example.com/page?id=1")
            self.assertTrue(r3.from_cache)
            self.assertTrue(r3.revalidated)
            self.assertEqual(r3.text(), "hello norma web")
            self.assertEqual(calls, 2)

            # SSRF guard blocks localhost/internal IPs before any HTTP call.
            with self.assertRaises(GuardrailViolationError):
                fetcher.fetch("https://127.0.0.1/secret")
            self.assertEqual(calls, 2)

            # Max bytes guard blocks oversized response bodies.
            with self.assertRaises(GuardrailViolationError):
                fetcher.fetch("https://example.com/huge")

    def test_cached_http_fetcher_fails_cleanly_on_closed_cache_backend(self) -> None:
        from norma.core import NormaError

        db = SQLiteBackend(":memory:")
        db.close()
        with self.assertRaises(NormaError):
            CachedHttpFetcher(db)


if __name__ == "__main__":
    unittest.main()
