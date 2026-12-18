"""Web utilities: URL canonicalization and conditional-cached SSRF-guarded HTTP fetcher."""

from norma.web.fetcher import CachedHttpFetcher, FetchResult
from norma.web.urls import DEFAULT_TRACKING_PARAMS, canonicalize_url

__all__ = [
    "CachedHttpFetcher",
    "DEFAULT_TRACKING_PARAMS",
    "FetchResult",
    "canonicalize_url",
]
