"""SSRF-guarded, SQLite-cached HTTP fetcher with ETag/Last-Modified revalidation."""

from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import httpcore
import httpx

from norma.core.errors import GuardrailViolationError, ProviderError
from norma.jobs.breaker import CircuitBreaker
from norma.security.net import (
    check_public_ip,
    is_blocked_hostname,
    parse_ip_literal,
    validate_public_http_url,
)
from norma.storage.sqlite import SQLiteBackend
from norma.web.urls import canonicalize_url

_HTTP_CACHE_TABLE = "__norma_http_cache"


class _SsrfGuardedNetworkBackend(httpcore.SyncBackend):
    """Sync backend that resolves DNS once, blocks non-public IPs, and pins the resolved IP."""

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        cleaned_host = host.strip().lower().rstrip(".")
        if not cleaned_host or is_blocked_hostname(cleaned_host):
            raise GuardrailViolationError(f"SSRF guard blocked internal hostname '{cleaned_host}'")
        if "%" in cleaned_host:
            raise GuardrailViolationError(f"SSRF guard blocked zoned IPv6 host '{cleaned_host}'")

        literal_ip = parse_ip_literal(cleaned_host, host)
        if literal_ip is not None:
            check_public_ip(literal_ip, host)
            resolved_ips = [str(literal_ip)]
        else:
            try:
                infos = socket.getaddrinfo(cleaned_host, port, type=socket.SOCK_STREAM)
            except TimeoutError as exc:
                raise httpcore.ConnectTimeout(str(exc)) from exc
            except OSError as exc:
                raise httpcore.ConnectError(str(exc)) from exc
            if not infos:
                raise httpcore.ConnectError(f"DNS resolution returned no addresses for '{host}'")

            resolved_ips = []
            seen: set[str] = set()
            for _family, _socktype, _proto, _canonname, sockaddr in infos:
                raw_ip = str(sockaddr[0])
                if "%" in raw_ip:
                    raise GuardrailViolationError(
                        f"SSRF guard blocked zoned IP '{raw_ip}' resolved for '{host}'"
                    )
                ip_obj = ipaddress.ip_address(raw_ip)
                check_public_ip(ip_obj, host)
                ip_str = str(ip_obj)
                if ip_str not in seen:
                    seen.add(ip_str)
                    resolved_ips.append(ip_str)

        last_exc: Exception | None = None
        for ip_str in resolved_ips:
            try:
                stream = super().connect_tcp(
                    ip_str,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_exc = exc
                continue
            sock = stream.get_extra_info("socket")
            if isinstance(sock, socket.socket):
                try:
                    peer_ip = str(sock.getpeername()[0])
                    if "%" in peer_ip:
                        raise GuardrailViolationError(
                            f"SSRF guard blocked zoned peer IP '{peer_ip}' for '{host}'"
                        )
                    check_public_ip(ipaddress.ip_address(peer_ip), host)
                except GuardrailViolationError:
                    stream.close()
                    raise
                except OSError:
                    pass
            return stream

        assert last_exc is not None
        raise last_exc


class _SsrfGuardedTransport(httpx.HTTPTransport):
    """HTTPTransport backed by a DNS-pinning SSRF-guarded network backend."""

    def __init__(self) -> None:
        super().__init__(trust_env=False)
        self._pool.close()
        self._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(verify=True, trust_env=False),
            max_connections=100,
            max_keepalive_connections=20,
            keepalive_expiry=5.0,
            network_backend=_SsrfGuardedNetworkBackend(),
        )


@dataclass(frozen=True, slots=True)
class _StreamOutcome:
    status_code: int
    headers: httpx.Headers
    body: bytes


@dataclass(frozen=True, slots=True)
class FetchResult:
    """Result returned by :meth:`CachedHttpFetcher.fetch`."""

    url: str
    canonical_url: str
    status_code: int
    content_type: str
    body: bytes
    etag: str | None = None
    last_modified: str | None = None
    from_cache: bool = False
    revalidated: bool = False

    def text(self, encoding: str = "utf-8") -> str:
        """Decode response body as text."""
        return self.body.decode(encoding, errors="replace")


class CachedHttpFetcher:
    """Pooled ``httpx`` fetcher with SSRF validation, byte caps, and conditional SQLite caching."""

    def __init__(
        self,
        cache_backend: SQLiteBackend | None = None,
        *,
        ttl_seconds: float = 3600.0,
        max_bytes: int = 10 * 1024 * 1024,
        timeout_s: float = 30.0,
        guard_ssrf: bool = True,
        allow_http: bool = False,
        user_agent: str = "norma-fetcher/0.1",
        breaker: CircuitBreaker | None = None,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if max_bytes < 1:
            raise ValueError("max_bytes must be >= 1")
        self._cache = cache_backend
        self._ttl_seconds = max(0.0, ttl_seconds)
        self._max_bytes = max_bytes
        self._guard_ssrf = guard_ssrf
        self._allow_http = allow_http
        self._breaker = breaker
        self._clock = clock
        if self._cache is not None:
            self._ensure_cache_table()
        effective_transport: httpx.BaseTransport | None = transport
        if effective_transport is None and guard_ssrf:
            effective_transport = _SsrfGuardedTransport()
        self._client = httpx.Client(
            timeout=timeout_s,
            headers={"User-Agent": user_agent},
            follow_redirects=False,
            transport=effective_transport,
            trust_env=not guard_ssrf if transport is None else True,
        )

    def _ensure_cache_table(self) -> None:
        assert self._cache is not None
        self._cache.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {_HTTP_CACHE_TABLE} (
                canonical_url TEXT PRIMARY KEY,
                status_code INTEGER NOT NULL,
                content_type TEXT NOT NULL,
                body BLOB NOT NULL,
                etag TEXT,
                last_modified TEXT,
                fetched_at REAL NOT NULL
            )
            """
        )

    def _read_cache(self, canonical_url: str) -> dict[str, Any] | None:
        if self._cache is None:
            return None
        rows = self._cache.query(
            f"SELECT * FROM {_HTTP_CACHE_TABLE} WHERE canonical_url = ?",
            (canonical_url,),
        )
        return rows[0] if rows else None

    def _write_cache(
        self,
        *,
        canonical_url: str,
        status_code: int,
        content_type: str,
        body: bytes,
        etag: str | None,
        last_modified: str | None,
        fetched_at: float,
    ) -> None:
        if self._cache is None:
            return
        with self._cache.transaction() as conn:
            conn.execute(
                f"""
                INSERT OR REPLACE INTO {_HTTP_CACHE_TABLE}(
                    canonical_url, status_code, content_type, body,
                    etag, last_modified, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (canonical_url, status_code, content_type, body, etag, last_modified, fetched_at),
            )

    def _read_bounded_body(self, resp: httpx.Response) -> bytes:
        content_length_raw = resp.headers.get("content-length")
        if content_length_raw is not None:
            try:
                declared_length = int(content_length_raw.strip())
            except ValueError:
                declared_length = -1
            if declared_length > self._max_bytes:
                raise GuardrailViolationError(
                    f"response Content-Length {declared_length} bytes "
                    f"exceeds max_bytes={self._max_bytes}"
                )

        buf = bytearray()
        for chunk in resp.iter_bytes():
            if not chunk:
                continue
            if len(buf) + len(chunk) > self._max_bytes:
                raise GuardrailViolationError(f"response body exceeds max_bytes={self._max_bytes}")
            buf.extend(chunk)
        return bytes(buf)

    def fetch(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        force_refresh: bool = False,
    ) -> FetchResult:
        """Fetch ``url`` using fresh cache or conditional ETag/Last-Modified revalidation."""
        cleaned_url = (
            validate_public_http_url(url, allow_http=self._allow_http)
            if self._guard_ssrf
            else url.strip()
        )
        canonical = canonicalize_url(cleaned_url)
        now = self._clock()
        cached = self._read_cache(canonical)

        if cached is not None and not force_refresh:
            age = now - float(cached["fetched_at"])
            if age <= self._ttl_seconds:
                return FetchResult(
                    url=cleaned_url,
                    canonical_url=canonical,
                    status_code=int(cached["status_code"]),
                    content_type=str(cached["content_type"]),
                    body=bytes(cached["body"]),
                    etag=str(cached["etag"]) if cached["etag"] is not None else None,
                    last_modified=(
                        str(cached["last_modified"])
                        if cached["last_modified"] is not None
                        else None
                    ),
                    from_cache=True,
                    revalidated=False,
                )

        req_headers = dict(headers or {})
        if cached is not None:
            if cached["etag"] is not None:
                req_headers.setdefault("If-None-Match", str(cached["etag"]))
            if cached["last_modified"] is not None:
                req_headers.setdefault("If-Modified-Since", str(cached["last_modified"]))

        def _do_request() -> _StreamOutcome:
            with self._client.stream("GET", cleaned_url, headers=req_headers) as resp:
                status_code = resp.status_code
                resp_headers = resp.headers.copy()
                if status_code >= 500:
                    raise ProviderError(
                        f"HTTP {status_code} fetching '{canonical}'",
                        status_code=status_code,
                        retryable=True,
                    )
                if status_code == 304 and cached is not None:
                    return _StreamOutcome(
                        status_code=status_code,
                        headers=resp_headers,
                        body=b"",
                    )
                if not (200 <= status_code < 300):
                    return _StreamOutcome(
                        status_code=status_code,
                        headers=resp_headers,
                        body=b"",
                    )
                body_bytes = self._read_bounded_body(resp)
                return _StreamOutcome(
                    status_code=status_code,
                    headers=resp_headers,
                    body=body_bytes,
                )

        try:
            outcome = (
                self._breaker.call(_do_request) if self._breaker is not None else _do_request()
            )
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise ProviderError(f"HTTP fetch failed for '{canonical}': {exc}") from exc

        if outcome.status_code == 304 and cached is not None:
            body = bytes(cached["body"])
            status_code = int(cached["status_code"])
            content_type = str(cached["content_type"])
            etag = outcome.headers.get("etag") or (
                str(cached["etag"]) if cached["etag"] is not None else None
            )
            last_mod = outcome.headers.get("last-modified") or (
                str(cached["last_modified"]) if cached["last_modified"] is not None else None
            )
            self._write_cache(
                canonical_url=canonical,
                status_code=status_code,
                content_type=content_type,
                body=body,
                etag=etag,
                last_modified=last_mod,
                fetched_at=now,
            )
            return FetchResult(
                url=cleaned_url,
                canonical_url=canonical,
                status_code=status_code,
                content_type=content_type,
                body=body,
                etag=etag,
                last_modified=last_mod,
                from_cache=True,
                revalidated=True,
            )

        if not (200 <= outcome.status_code < 300):
            raise ProviderError(
                f"HTTP {outcome.status_code} fetching '{canonical}'",
                status_code=outcome.status_code,
            )

        body = outcome.body
        content_type = outcome.headers.get("content-type", "application/octet-stream")
        etag = outcome.headers.get("etag")
        last_mod = outcome.headers.get("last-modified")
        self._write_cache(
            canonical_url=canonical,
            status_code=outcome.status_code,
            content_type=content_type,
            body=body,
            etag=etag,
            last_modified=last_mod,
            fetched_at=now,
        )
        return FetchResult(
            url=cleaned_url,
            canonical_url=canonical,
            status_code=outcome.status_code,
            content_type=content_type,
            body=body,
            etag=etag,
            last_modified=last_mod,
            from_cache=False,
            revalidated=False,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> CachedHttpFetcher:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
