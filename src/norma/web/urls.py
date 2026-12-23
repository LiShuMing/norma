"""Deterministic URL canonicalization and tracking-parameter stripping."""

from __future__ import annotations

from collections.abc import Set as AbstractSet
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

DEFAULT_TRACKING_PARAMS: frozenset[str] = frozenset(
    {
        "fbclid",
        "gclid",
        "igshid",
        "mc_cid",
        "mc_eid",
        "ref",
        "ref_src",
        "spm",
    }
)


def canonicalize_url(
    url: str,
    *,
    strip_fragments: bool = True,
    strip_tracking_params: bool = True,
    extra_drop_params: AbstractSet[str] = frozenset(),
    strip_www: bool = False,
    preserve_trailing_slash: bool = False,
) -> str:
    """Normalize an HTTP(S) URL for deduplication, provenance, and HTTP cache keys.

    - Lowercases scheme and host (optionally stripping leading ``www.`` when ``strip_www=True``).
    - Strips default ports (``:80`` for http, ``:443`` for https).
    - Normalizes empty paths to ``/`` and strips redundant trailing slashes on non-root paths
      unless ``preserve_trailing_slash=True``.
    - Removes common tracking query parameters (``utm_*``, ``fbclid``, ``gclid``, etc.)
      and sorts remaining parameters deterministically.
    """
    raw = url.strip()
    if not raw:
        raise ValueError("URL must be non-empty")
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if not scheme or not parts.hostname:
        raise ValueError(f"invalid URL: {url!r}")

    host = parts.hostname.lower().rstrip(".")
    if not host:
        raise ValueError(f"invalid URL: {url!r}")
    if strip_www and host.startswith("www.") and len(host) > 4:
        host = host[4:]
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = host if (port is None or default_port) else f"{host}:{port}"
    if parts.username or parts.password is not None:
        user = parts.username or ""
        userinfo = f"{user}:{parts.password}" if parts.password is not None else user
        netloc = f"{userinfo}@{netloc}"

    path = parts.path or "/"
    if len(path) > 1 and not preserve_trailing_slash:
        path = path.rstrip("/") or "/"

    drop_exact = {p.lower() for p in extra_drop_params}
    if strip_tracking_params:
        drop_exact |= DEFAULT_TRACKING_PARAMS

    kept_params: list[tuple[str, str]] = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        low = key.lower()
        if strip_tracking_params and low.startswith("utm_"):
            continue
        if low in drop_exact:
            continue
        kept_params.append((key, value))
    kept_params.sort(key=lambda pair: (pair[0], pair[1]))
    query = urlencode(kept_params, doseq=True)
    fragment = "" if strip_fragments else parts.fragment
    return urlunsplit((scheme, netloc, path, query, fragment))
