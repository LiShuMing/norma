"""Network and SSRF validation guards for outbound HTTP fetchers."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

from norma.core.errors import GuardrailViolationError

_BLOCKED_HOSTS: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata.google.internal",
    }
)


def _check_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address, url: str) -> None:
    if (
        not addr.is_global
        or addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        raise GuardrailViolationError(f"SSRF guard blocked non-public IP '{addr}' in URL: {url!r}")


def validate_public_http_url(url: str, *, allow_http: bool = False) -> str:
    """Validate that ``url`` is an external HTTP(S) URL without credentials or internal hosts.

    Raises :class:`GuardrailViolationError` on non-HTTP schemes, embedded userinfo,
    localhost/internal hostnames, or non-public IP literals (RFC1918, loopback, link-local).
    """
    cleaned = url.strip()
    if not cleaned:
        raise GuardrailViolationError("URL must be non-empty")
    parsed = urlparse(cleaned)
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if parsed.scheme.lower() not in allowed_schemes:
        raise GuardrailViolationError(
            f"URL scheme '{parsed.scheme}' not permitted (allowed: {sorted(allowed_schemes)})"
        )
    if parsed.username is not None or parsed.password is not None:
        raise GuardrailViolationError("URLs with embedded credentials are not permitted")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise GuardrailViolationError(f"URL is missing a hostname: {url!r}")
    if host in _BLOCKED_HOSTS or host.endswith((".localhost", ".local", ".internal")):
        raise GuardrailViolationError(f"SSRF guard blocked internal hostname '{host}'")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return cleaned

    _check_ip(ip, cleaned)
    return cleaned
