"""Unit tests for trusted proxy CIDR enforcement and anti-IP-spoofing."""
from __future__ import annotations

from app.ip_trust import is_trusted_proxy, normalize_ip_literal, resolve_client_ip


def test_untrusted_peer_cannot_spoof_x_real_ip_or_xff():
    # Direct attacker from public IP 203.0.113.99 trying to spoof X-Real-IP
    ip = resolve_client_ip(
        peer_host="203.0.113.99",
        header_name="x-real-ip",
        header_value="198.51.100.7",
        trusted_proxies=("127.0.0.1/32", "::1/128"),
    )
    assert ip == "203.0.113.99"


def test_trusted_loopback_proxy_honors_valid_x_real_ip_and_rejects_garbage_header():
    ip = resolve_client_ip(
        peer_host="127.0.0.1",
        header_name="x-real-ip",
        header_value="198.51.100.7",
        trusted_proxies=("127.0.0.1/32", "::1/128"),
    )
    assert ip == "198.51.100.7"

    # Malicious header injection falls back cleanly to peer IP
    forged = resolve_client_ip(
        peer_host="127.0.0.1",
        header_name="x-real-ip",
        header_value="1.2.3.4\r\nEvil: header",
        trusted_proxies=("127.0.0.1/32",),
    )
    assert forged == "127.0.0.1"


def test_xff_walks_right_to_left_past_internal_proxy_hops():
    ip = resolve_client_ip(
        peer_host="10.0.0.5",
        header_name="x-forwarded-for",
        header_value="8.8.8.8, 198.51.100.22, 10.0.0.9",
        trusted_proxies=("10.0.0.0/8",),
    )
    assert ip == "198.51.100.22"
    assert is_trusted_proxy("::ffff:127.0.0.1", ("127.0.0.1/32",)) is True
    assert normalize_ip_literal("[::1]") == "::1"
    assert normalize_ip_literal("not-an-ip") == ""
