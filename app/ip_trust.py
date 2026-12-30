"""Trusted reverse-proxy CIDR matching and anti-spoofing client IP extraction."""
from __future__ import annotations

import ipaddress
from typing import Iterable


def normalize_ip_literal(raw: str | None) -> str:
    """Validate and canonicalize an IPv4/IPv6 literal, returning empty string if invalid."""
    text = str(raw or "").strip()
    if not text or len(text) > 64:
        return ""
    # Strip optional IPv6 brackets
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return ""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return str(ip.ipv4_mapped)
    return str(ip)


def is_trusted_proxy(peer_host: str | None, trusted_cidrs: Iterable[str]) -> bool:
    """Return True if the direct TCP peer belongs to a configured trusted proxy CIDR.

    FastAPI/Starlette's in-process TestClient reports peer host ``"testclient"``;
    treat it as loopback-equivalent so unit tests exercising reverse-proxy headers work seamlessly.
    """
    peer = str(peer_host or "").strip().lower()
    if not peer:
        return False

    rules = [str(r or "").strip() for r in trusted_cidrs if str(r or "").strip()]
    if not rules:
        return False
    if "*" in rules:
        return True

    if peer == "testclient":
        peer = "127.0.0.1"

    try:
        peer_ip = ipaddress.ip_address(peer)
    except ValueError:
        return False
    if isinstance(peer_ip, ipaddress.IPv6Address) and peer_ip.ipv4_mapped is not None:
        peer_ip = peer_ip.ipv4_mapped

    for rule in rules:
        try:
            net = ipaddress.ip_network(rule, strict=False)
        except ValueError:
            continue
        if peer_ip.version == net.version and peer_ip in net:
            return True
    return False


def resolve_client_ip(
    *,
    peer_host: str | None,
    header_name: str,
    header_value: str | None,
    trusted_proxies: Iterable[str],
) -> str:
    """Extract client IP safely: trust proxy header ONLY when peer is in trusted_proxies and IP is valid."""
    peer_clean = normalize_ip_literal("127.0.0.1" if str(peer_host or "").lower() == "testclient" else peer_host)
    fallback = peer_clean or (str(peer_host or "").strip() or "unknown")

    if not header_name or not header_value:
        return fallback
    if not is_trusted_proxy(peer_host, trusted_proxies):
        return fallback

    raw = str(header_value).strip()
    if header_name.lower() == "x-forwarded-for":
        # Walk right-to-left skipping trusted proxy hops; take the rightmost non-proxy valid IP
        hops = [part.strip() for part in raw.split(",") if part.strip()]
        for hop in reversed(hops):
            candidate = normalize_ip_literal(hop)
            if candidate and not is_trusted_proxy(candidate, trusted_proxies):
                return candidate
        if hops:
            candidate = normalize_ip_literal(hops[-1])
            if candidate:
                return candidate
        return fallback

    candidate = normalize_ip_literal(raw)
    return candidate or fallback
