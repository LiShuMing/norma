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


def is_blocked_hostname(host: str) -> bool:
    """Return ``True`` when a normalized hostname is localhost or an internal suffix."""
    return host in _BLOCKED_HOSTS or host.endswith((".localhost", ".local", ".internal"))


def _check_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address, url: str) -> None:
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            _check_ip(addr.ipv4_mapped, url)
            return
        # Explicitly block IPv4-compatible ::/96 and NAT64 prefixes alongside ipaddress checks.
        packed = addr.packed
        if packed[:12] == b"\x00" * 12:
            raise GuardrailViolationError(
                f"SSRF guard blocked non-public IP '{addr}' in URL: {url!r}"
            )
        if packed[:12] == b"\x00\x64\xff\x9b" + b"\x00" * 8 or packed[:6] == (
            b"\x00\x64\xff\x9b\x00\x01"
        ):
            raise GuardrailViolationError(
                f"SSRF guard blocked non-public IP '{addr}' in URL: {url!r}"
            )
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


def check_public_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address, target: str) -> None:
    """Raise :class:`GuardrailViolationError` if ``addr`` is non-public."""
    _check_ip(addr, target)


def _parse_ipv4_number(part: str) -> tuple[str, int]:
    """Classify and parse a single inet_aton/WHATWG IPv4 number label.

    Returns ``("ok", value)``, ``("invalid", 0)`` for malformed numeric-looking labels
    (such as octal with digits 8/9), or ``("non_numeric", 0)`` for ordinary DNS labels.
    """
    if not part:
        return ("non_numeric", 0)
    low = part.lower()
    if low.startswith("0x"):
        digits = low[2:]
        if not digits:
            return ("ok", 0)
        if all(ch in "0123456789abcdef" for ch in digits):
            return ("ok", int(digits, 16))
        return ("non_numeric", 0)
    if low.startswith("0") and len(low) > 1:
        if all(ch in "01234567" for ch in low):
            return ("ok", int(low, 8))
        if low.isdigit():
            return ("invalid", 0)
        return ("non_numeric", 0)
    if low.isdigit():
        return ("ok", int(low, 10))
    return ("non_numeric", 0)


def parse_ip_literal(
    host: str,
    url: str,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse canonical IPv4/IPv6 or alternative inet_aton/WHATWG IPv4 literals.

    Returns ``None`` for non-numeric DNS hostnames. Raises
    :class:`GuardrailViolationError` when a host looks like an invalid numeric IPv4 literal.
    """
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass

    parts = host.split(".")
    if not parts:
        return None
    last_kind, _ = _parse_ipv4_number(parts[-1])
    if last_kind == "non_numeric":
        return None

    if len(parts) > 4:
        raise GuardrailViolationError(
            f"SSRF guard blocked invalid numeric IPv4 host '{host}' in URL: {url!r}"
        )

    nums: list[int] = []
    for part in parts:
        kind, val = _parse_ipv4_number(part)
        if kind != "ok":
            raise GuardrailViolationError(
                f"SSRF guard blocked invalid numeric IPv4 host '{host}' in URL: {url!r}"
            )
        nums.append(val)

    for val in nums[:-1]:
        if val > 255:
            raise GuardrailViolationError(
                f"SSRF guard blocked invalid numeric IPv4 host '{host}' in URL: {url!r}"
            )

    max_last = 1 << (8 * (5 - len(nums)))
    if nums[-1] >= max_last:
        raise GuardrailViolationError(
            f"SSRF guard blocked invalid numeric IPv4 host '{host}' in URL: {url!r}"
        )

    ipv4_int = nums[-1]
    for idx, val in enumerate(nums[:-1]):
        ipv4_int += val << (8 * (3 - idx))
    return ipaddress.IPv4Address(ipv4_int)


def validate_public_http_url(url: str, *, allow_http: bool = False) -> str:
    """Validate that ``url`` is an external HTTP(S) URL without credentials or internal hosts.

    Raises :class:`GuardrailViolationError` on non-HTTP schemes, embedded userinfo,
    localhost/internal hostnames, or non-public IP literals (RFC1918, loopback, link-local).
    """
    cleaned = url.strip()
    if not cleaned:
        raise GuardrailViolationError("URL must be non-empty")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in cleaned):
        raise GuardrailViolationError(f"URL contains control characters: {url!r}")
    try:
        parsed = urlparse(cleaned)
        _ = parsed.port
    except ValueError as exc:
        raise GuardrailViolationError(f"invalid URL: {url!r}: {exc}") from exc
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if parsed.scheme.lower() not in allowed_schemes:
        raise GuardrailViolationError(
            f"URL scheme '{parsed.scheme}' not permitted (allowed: {sorted(allowed_schemes)})"
        )
    if any(ch.isspace() for ch in parsed.netloc) or "\\" in parsed.netloc:
        raise GuardrailViolationError(f"URL authority contains invalid characters: {url!r}")
    if parsed.username is not None or parsed.password is not None:
        raise GuardrailViolationError("URLs with embedded credentials are not permitted")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise GuardrailViolationError(f"URL is missing a hostname: {url!r}")
    if "%" in host:
        raise GuardrailViolationError(f"SSRF guard blocked zoned IPv6 host '{host}'")
    if is_blocked_hostname(host):
        raise GuardrailViolationError(f"SSRF guard blocked internal hostname '{host}'")

    ip = parse_ip_literal(host, cleaned)
    if ip is None:
        return cleaned

    _check_ip(ip, cleaned)
    return cleaned
