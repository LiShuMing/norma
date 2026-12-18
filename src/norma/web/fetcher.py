"""SSRF-guarded, SQLite-cached HTTP fetcher with ETag/Last-Modified revalidation."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import httpx

from norma.core.errors import GuardrailViolationError, ProviderError
from norma.jobs.breaker import CircuitBreaker
from norma.security.net import validate_public_http_url
from norma.storage.sqlite import SQLiteBackend
from norma.web.urls import canonicalize_url

_HTTP_CACHE_TABLE = "__norma_http_cache"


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
        self._client = httpx.Client(
            timeout=timeout_s,
            headers={"User-Agent": user_agent},
            follow_redirects=False,
            transport=transport,
        )
        if self._cache is not None:
            self._ensure_cache_table()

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

    def _read_cache(self, canonical_url: str) -> dict[str, object] | None:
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

    def fetch(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        force_refresh: bool = False,
    ) -> FetchResult:
        """Fetch ``url`` using fresh cache or conditional ETag/Last-Modified revalidation."""
        if self._guard_ssrf:
            validate_public_http_url(url, allow_http=self._allow_http)
        canonical = canonicalize_url(url)
        now = self._clock()
        cached = self._read_cache(canonical)

        if cached is not None and not force_refresh:
            age = now - float(cached["fetched_at"])  # type: ignore[arg-type]
            if age <= self._ttl_seconds:
                return FetchResult(
                    url=url,
                    canonical_url=canonical,
                    status_code=int(cached["status_code"]),  # type: ignore[arg-type]
                    content_type=str(cached["content_type"]),
                    body=bytes(cached["body"]),  # type: ignore[arg-type]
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

        def _do_request() -> httpx.Response:
            return self._client.get(url, headers=req_headers)

        try:
            resp = self._breaker.call(_do_request) if self._breaker is not None else _do_request()
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP fetch failed for '{canonical}': {exc}") from exc

        if resp.status_code == 304 and cached is not None:
            body = bytes(cached["body"])  # type: ignore[arg-type]
            status_code = int(cached["status_code"])  # type: ignore[arg-type]
            content_type = str(cached["content_type"])
            etag = resp.headers.get("etag") or (
                str(cached["etag"]) if cached["etag"] is not None else None
            )
            last_mod = resp.headers.get("last-modified") or (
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
                url=url,
                canonical_url=canonical,
                status_code=status_code,
                content_type=content_type,
                body=body,
                etag=etag,
                last_modified=last_mod,
                from_cache=True,
                revalidated=True,
            )

        if resp.status_code >= 400:
            raise ProviderError(f"HTTP {resp.status_code} fetching '{canonical}'")

        body = resp.content
        if len(body) > self._max_bytes:
            raise GuardrailViolationError(
                f"response body {len(body)} bytes exceeds max_bytes={self._max_bytes}"
            )

        content_type = resp.headers.get("content-type", "application/octet-stream")
        etag = resp.headers.get("etag")
        last_mod = resp.headers.get("last-modified")
        self._write_cache(
            canonical_url=canonical,
            status_code=resp.status_code,
            content_type=content_type,
            body=body,
            etag=etag,
            last_modified=last_mod,
            fetched_at=now,
        )
        return FetchResult(
            url=url,
            canonical_url=canonical,
            status_code=resp.status_code,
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
