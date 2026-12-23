"""Regression tests for Domain 3 (Security SSRF/Redaction & Web Fetcher/URLs)."""

from __future__ import annotations

import http.server
import io
import logging
import socket
import threading
import time
import unittest
from collections.abc import Iterator
from unittest.mock import patch

import httpx

from norma.core import CircuitOpenError, GuardrailViolationError, ProviderError
from norma.jobs.breaker import CircuitBreaker
from norma.security import RedactingLogFilter, Redactor, validate_public_http_url
from norma.storage import SQLiteBackend
from norma.web import CachedHttpFetcher, canonicalize_url


class _ManualClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _ChunkedStream(httpx.SyncByteStream):
    """Test byte stream that records how many bytes were pulled by the caller."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.bytes_yielded = 0
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self._chunks:
            self.bytes_yielded += len(chunk)
            yield chunk

    def close(self) -> None:
        self.closed = True


class TestBug3FetcherCircuitBreaker(unittest.TestCase):
    def test_consecutive_5xx_opens_breaker_and_fast_fails(self) -> None:
        clock = _ManualClock(100.0)
        breaker = CircuitBreaker(
            "upstream-5xx",
            failure_threshold=2,
            recovery_timeout_s=30.0,
            clock=clock,
        )
        hits = 0

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal hits
            hits += 1
            return httpx.Response(503, content=b"service unavailable")

        with CachedHttpFetcher(
            breaker=breaker,
            transport=httpx.MockTransport(handler),
        ) as fetcher:
            with self.assertRaises(ProviderError) as ctx1:
                fetcher.fetch("https://example.com/resource")
            self.assertEqual(ctx1.exception.status_code, 503)
            self.assertTrue(ctx1.exception.retryable)
            self.assertEqual(breaker.state, "closed")
            self.assertEqual(breaker.consecutive_failures, 1)

            with self.assertRaises(ProviderError):
                fetcher.fetch("https://example.com/resource")
            self.assertEqual(breaker.state, "open")
            self.assertEqual(breaker.consecutive_failures, 2)
            self.assertEqual(hits, 2)

            with self.assertRaises(CircuitOpenError):
                fetcher.fetch("https://example.com/resource")
            self.assertEqual(hits, 2)

    def test_mixed_transport_error_and_503_accumulates_failures(self) -> None:
        breaker = CircuitBreaker("upstream-mixed", failure_threshold=2, recovery_timeout_s=30.0)
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise httpx.ConnectError("connection refused", request=request)
            return httpx.Response(503, content=b"unavailable")

        with CachedHttpFetcher(
            breaker=breaker,
            transport=httpx.MockTransport(handler),
        ) as fetcher:
            with self.assertRaises(ProviderError):
                fetcher.fetch("https://example.com/mixed")
            self.assertEqual(breaker.consecutive_failures, 1)
            self.assertEqual(breaker.state, "closed")

            with self.assertRaises(ProviderError):
                fetcher.fetch("https://example.com/mixed")
            self.assertEqual(breaker.consecutive_failures, 2)
            self.assertEqual(breaker.state, "open")

    def test_half_open_500_probe_reopens_breaker(self) -> None:
        clock = _ManualClock(100.0)
        breaker = CircuitBreaker(
            "upstream-half-open",
            failure_threshold=1,
            recovery_timeout_s=10.0,
            clock=clock,
        )
        hits = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal hits
            hits += 1
            if hits == 1:
                raise httpx.ConnectError("down", request=request)
            return httpx.Response(500, content=b"boom")

        with CachedHttpFetcher(
            breaker=breaker,
            transport=httpx.MockTransport(handler),
        ) as fetcher:
            with self.assertRaises(ProviderError):
                fetcher.fetch("https://example.com/probe")
            self.assertEqual(breaker.state, "open")

            clock.advance(11.0)
            self.assertEqual(breaker.state, "half_open")

            with self.assertRaises(ProviderError):
                fetcher.fetch("https://example.com/probe")
            self.assertEqual(breaker.state, "open")
            self.assertEqual(hits, 2)

            with self.assertRaises(CircuitOpenError):
                fetcher.fetch("https://example.com/probe")
            self.assertEqual(hits, 2)

    def test_4xx_client_error_does_not_trip_breaker(self) -> None:
        breaker = CircuitBreaker("upstream-4xx", failure_threshold=1, recovery_timeout_s=30.0)

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, content=b"not found")

        with CachedHttpFetcher(
            breaker=breaker,
            transport=httpx.MockTransport(handler),
        ) as fetcher:
            with self.assertRaises(ProviderError) as ctx:
                fetcher.fetch("https://example.com/missing")
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertEqual(breaker.state, "closed")
            self.assertEqual(breaker.consecutive_failures, 0)


class TestBug29SsrfAndDnsPinning(unittest.TestCase):
    def test_validate_public_http_url_blocks_alt_ipv4_ranges_and_edge_cases(self) -> None:
        blocked = [
            ("https://0x7f000001/", False),
            ("https://2130706433/", False),
            ("https://0177.0.0.1/", False),
            ("https://127.1/", False),
            ("http://0x7f.0.0.1/", True),
            ("http://0xa9fea9fe/latest", True),
            ("https://0x/", False),
            ("https://0178.0.0.1/", False),
            ("https://1.2.3.4.5/", False),
            ("https://foo.123/", False),
            ("https://localhost../api", False),
            ("https://svc.internal../api", False),
            ("https://127.0.0.1../api", False),
            ("https://0x7f000001../api", False),
            ("https://[fe80::1%25eth0]/", False),
            ("https://[::1%25lo]/", False),
            ("https://::1/api", False),
            ("https://localhost /api", False),
            ("https:// 127.0.0.1/api", False),
            ("https://example.com/path\ninjected", False),
            ("https://example.com:99999/path", False),
            ("https://0.0.0.1/", False),
            ("https://192.0.0.1/", False),
            ("https://192.0.2.1/", False),
            ("https://198.18.0.1/", False),
            ("https://198.51.100.1/", False),
            ("https://203.0.113.1/", False),
            ("https://224.0.0.1/", False),
            ("https://240.0.0.1/", False),
            ("https://255.255.255.255/", False),
            ("https://[64:ff9b::127.0.0.1]/", False),
            ("https://[64:ff9b:1::1]/", False),
            ("https://[::127.0.0.1]/", False),
            ("https://[::ffff:127.0.0.1]/", False),
            ("https://[2001:db8::1]/", False),
        ]
        for url, allow_http in blocked:
            with self.subTest(url=url), self.assertRaises(GuardrailViolationError):
                validate_public_http_url(url, allow_http=allow_http)

        # Public controls remain allowed.
        self.assertEqual(
            validate_public_http_url("https://93.184.216.34/"),
            "https://93.184.216.34/",
        )
        self.assertEqual(
            validate_public_http_url("https://[2606:2800:220:1:248:1893:25c8:1946]/"),
            "https://[2606:2800:220:1:248:1893:25c8:1946]/",
        )
        self.assertEqual(
            validate_public_http_url("https://[::ffff:93.184.216.34]/"),
            "https://[::ffff:93.184.216.34]/",
        )

    def test_fetcher_blocks_alt_ipv4_and_dns_rebinding_against_loopback_server(self) -> None:
        loopback_hits = 0

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                nonlocal loopback_hits
                loopback_hits += 1
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"INTERNAL_LOOPBACK_BODY")

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with CachedHttpFetcher(guard_ssrf=True, allow_http=True) as fetcher:
                for alt in (
                    f"http://127.1:{port}/secret",
                    f"http://2130706433:{port}/secret",
                    f"http://0x7f000001:{port}/secret",
                    f"http://0x7f.0.0.1:{port}/secret",
                    f"http://0177.0.0.1:{port}/secret",
                ):
                    with self.subTest(url=alt), self.assertRaises(GuardrailViolationError):
                        fetcher.fetch(alt)

                # Simulate DNS resolution returning loopback 127.0.0.1 for a public hostname.
                fake_addrinfo = [
                    (
                        socket.AF_INET,
                        socket.SOCK_STREAM,
                        socket.IPPROTO_TCP,
                        "",
                        ("127.0.0.1", port),
                    )
                ]
                with (
                    patch("socket.getaddrinfo", return_value=fake_addrinfo),
                    self.assertRaises(GuardrailViolationError),
                ):
                    fetcher.fetch(f"http://rebind.example.com:{port}/secret")

            self.assertEqual(loopback_hits, 0)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2.0)


class TestBug31RedactingLogFilterAndPemPerf(unittest.TestCase):
    def _make_logger(self) -> tuple[logging.Logger, io.StringIO]:
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter("%(levelname)s:%(message)s"))
        handler.addFilter(RedactingLogFilter())
        logger = logging.getLogger(f"norma.test.redaction.{id(stream)}")
        logger.handlers.clear()
        logger.propagate = False
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        return logger, stream

    def test_log_filter_prevents_format_crash_and_scrubs_all_vectors(self) -> None:
        logger, stream = self._make_logger()
        stderr_buf = io.StringIO()
        with patch("sys.stderr", stderr_buf):
            logger.info("password=%s", "dummy_pw_123")
            logger.info("endpoint=https://alice:%s@example.com/api", "dummy_url_pw")
            logger.info("Bearer %s", "tok_dummy_secret_12345")
            logger.info("Basic %s", "ZHVtbXk6dGVzdDEyMzQ=")
            logger.info("Bearer %(tok)s", {"tok": "tok_mapping_dummy_999"})
            logger.error("Upstream failed: %s", ValueError("Authorization: Bearer tok_exc_12345"))
            payload_dict = {"api_key": "dummy_dict_secret_999", "ok": "yes"}
            logger.info("user=%s payload=%s", "alice", payload_dict)
            logger.info("headers=%s", ["Bearer tok_list_dummy_12345"])
            logger.error(ValueError("Bearer tok_nonstring_msg_12345"))
            try:
                raise RuntimeError("Authorization: Bearer tok_traceback_dummy_12345")
            except RuntimeError:
                logger.exception("Request failed")

        output = stream.getvalue()
        self.assertEqual(stderr_buf.getvalue(), "")
        self.assertEqual(payload_dict["api_key"], "dummy_dict_secret_999")  # input not mutated
        self.assertIn("INFO:password=[REDACTED]", output)
        self.assertIn("INFO:endpoint=https://alice:[REDACTED]@example.com/api", output)
        self.assertIn("INFO:Bearer [REDACTED]", output)
        self.assertIn("INFO:Basic [REDACTED]", output)
        self.assertIn("ERROR:Request failed", output)
        for secret in (
            "dummy_pw_123",
            "dummy_url_pw",
            "tok_dummy_secret_12345",
            "ZHVtbXk6dGVzdDEyMzQ=",
            "tok_mapping_dummy_999",
            "tok_exc_12345",
            "dummy_dict_secret_999",
            "tok_list_dummy_12345",
            "tok_nonstring_msg_12345",
            "tok_traceback_dummy_12345",
        ):
            self.assertNotIn(secret, output)

    def test_pem_redaction_is_linear_time_and_preserves_certificates(self) -> None:
        redactor = Redactor()

        # Combined TLS bundle: preserve CERTIFICATE, redact PRIVATE KEY.
        bundle = (
            "-----BEGIN CERTIFICATE-----\nCERT_DATA\n-----END CERTIFICATE-----\n"
            "-----BEGIN PRIVATE KEY-----\nDUMMY_KEY_BODY\n-----END PRIVATE KEY-----"
        )
        scrubbed = redactor.redact_text(bundle)
        self.assertIn("CERT_DATA", scrubbed)
        self.assertNotIn("DUMMY_KEY_BODY", scrubbed)
        self.assertIn("[REDACTED:PRIVATE_KEY]", scrubbed)

        # Unclosed BEGIN PRIVATE KEY + END CERTIFICATE + real PRIVATE KEY must not leak key.
        malformed = (
            "warn: -----BEGIN PRIVATE KEY-----\n"
            "-----BEGIN CERTIFICATE-----\nCERT\n-----END CERTIFICATE-----\n"
            "-----BEGIN PRIVATE KEY-----\nDUMMY_KEY_LEAK\n-----END PRIVATE KEY-----"
        )
        self.assertNotIn("DUMMY_KEY_LEAK", redactor.redact_text(malformed))

        # O(n) check on 4000 repeated unclosed BEGIN headers (with and without END CERTIFICATE).
        for suffix in ("", "\n-----END CERTIFICATE-----"):
            payload = ("-----BEGIN PRIVATE KEY-----" * 4000) + suffix
            t0 = time.perf_counter()
            out = redactor.redact_text(payload)
            elapsed = time.perf_counter() - t0
            self.assertEqual(out, payload)
            self.assertLess(elapsed, 0.5, f"PEM redaction took {elapsed:.3f}s (possible ReDoS)")


class TestBug32StreamingMaxBytesAndStatusCaching(unittest.TestCase):
    def test_content_length_rejects_without_reading_stream(self) -> None:
        stream = _ChunkedStream([b"a" * 65536] * 64)

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Length": str(65536 * 64)},
                stream=stream,
            )

        with (
            CachedHttpFetcher(
                max_bytes=1024,
                transport=httpx.MockTransport(handler),
            ) as fetcher,
            self.assertRaises(GuardrailViolationError),
        ):
            fetcher.fetch("https://example.com/huge-cl")
        self.assertEqual(stream.bytes_yielded, 0)
        self.assertTrue(stream.closed)

    def test_chunked_stream_aborts_early_when_exceeding_max_bytes(self) -> None:
        stream = _ChunkedStream([b"b" * 2048] * 100)

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, stream=stream)

        with (
            CachedHttpFetcher(
                max_bytes=1024,
                transport=httpx.MockTransport(handler),
            ) as fetcher,
            self.assertRaises(GuardrailViolationError),
        ):
            fetcher.fetch("https://example.com/huge-chunked")
        self.assertEqual(stream.bytes_yielded, 2048)
        self.assertTrue(stream.closed)

    def test_unsolicited_304_and_3xx_redirects_are_rejected_and_not_cached(self) -> None:
        mode = "304"

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/u304":
                if mode == "304":
                    return httpx.Response(304, headers={"ETag": '"bogus"'})
                return httpx.Response(200, content=b"recovered", headers={"ETag": '"ok"'})
            return httpx.Response(302, headers={"Location": "/dest"}, content=b"moved")

        with (
            SQLiteBackend(":memory:") as db,
            CachedHttpFetcher(db, transport=httpx.MockTransport(handler)) as fetcher,
        ):
            with self.assertRaises(ProviderError) as ctx304:
                fetcher.fetch("https://example.com/u304")
            self.assertEqual(ctx304.exception.status_code, 304)

            mode = "200"
            recovered = fetcher.fetch("https://example.com/u304")
            self.assertEqual(recovered.status_code, 200)
            self.assertEqual(recovered.body, b"recovered")
            self.assertFalse(recovered.from_cache)

            with self.assertRaises(ProviderError) as ctx302:
                fetcher.fetch("https://example.com/moved")
            self.assertEqual(ctx302.exception.status_code, 302)
            rows = db.query("SELECT * FROM __norma_http_cache WHERE canonical_url LIKE '%/moved%'")
            self.assertEqual(rows, [])

    def test_whitespace_padded_urls_use_cleaned_url_without_poisoning_cache(self) -> None:
        seen_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_urls.append(str(request.url))
            return httpx.Response(200, content=f"path={request.url.path}".encode())

        with (
            SQLiteBackend(":memory:") as db,
            CachedHttpFetcher(db, transport=httpx.MockTransport(handler)) as fetcher,
        ):
            r_lead = fetcher.fetch(" https://example.com/lead")
            self.assertEqual(r_lead.body, b"path=/lead")

            r_nl = fetcher.fetch("https://example.com/nl\n")
            self.assertEqual(r_nl.body, b"path=/nl")

            r_trail = fetcher.fetch("https://example.com/page ")
            self.assertEqual(r_trail.body, b"path=/page")

            r_clean = fetcher.fetch("https://example.com/page")
            self.assertTrue(r_clean.from_cache)
            self.assertEqual(r_clean.body, b"path=/page")

        self.assertEqual(
            seen_urls,
            [
                "https://example.com/lead",
                "https://example.com/nl",
                "https://example.com/page",
            ],
        )


class TestBug41CanonicalizeUrlParity(unittest.TestCase):
    def test_canonicalize_url_preserves_percent2f_userinfo_and_rejects_bad_ports(self) -> None:
        self.assertEqual(
            canonicalize_url("https://example.com/projects/group%2Frepo/issues"),
            "https://example.com/projects/group%2Frepo/issues",
        )
        self.assertEqual(
            canonicalize_url("https://example.com/items/foo%2F"),
            "https://example.com/items/foo%2F",
        )
        self.assertEqual(
            canonicalize_url("https://example.com../path"),
            "https://example.com/path",
        )
        self.assertEqual(
            canonicalize_url("https://example.com/search?a=~tilde&b=a*b"),
            "https://example.com/search?a=~tilde&b=a%2Ab",
        )
        self.assertEqual(
            canonicalize_url("https://example.com/a/b/../c"),
            "https://example.com/a/b/../c",
        )
        self.assertEqual(
            canonicalize_url("https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path"),
            "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path",
        )
        self.assertEqual(
            canonicalize_url("https://:secret@example.com/path"),
            "https://:secret@example.com/path",
        )
        self.assertEqual(
            canonicalize_url("https://user:@example.com/path"),
            "https://user:@example.com/path",
        )
        for bad in (
            "https://[::1]:notaport/path",
            "https://[::1]garbage/path",
            "https://example.com:99999/path",
            "https://[::1]:99999/path",
            "https://.../path",
        ):
            with self.subTest(url=bad), self.assertRaises(ValueError):
                canonicalize_url(bad)

    def test_fetcher_does_not_collide_password_only_userinfo_cache_keys(self) -> None:
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if request.url.password == "secret":
                return httpx.Response(200, content=b"AUTH_BODY")
            return httpx.Response(200, content=b"PUBLIC_BODY")

        with (
            SQLiteBackend(":memory:") as db,
            CachedHttpFetcher(
                db,
                guard_ssrf=False,
                transport=httpx.MockTransport(handler),
            ) as fetcher,
        ):
            r_auth = fetcher.fetch("https://:secret@example.com/resource")
            r_anon = fetcher.fetch("https://example.com/resource")
            self.assertEqual(r_auth.canonical_url, "https://:secret@example.com/resource")
            self.assertEqual(r_auth.body, b"AUTH_BODY")
            self.assertEqual(r_anon.canonical_url, "https://example.com/resource")
            self.assertFalse(r_anon.from_cache)
            self.assertEqual(r_anon.body, b"PUBLIC_BODY")
            self.assertEqual(calls, 2)


if __name__ == "__main__":
    unittest.main()
