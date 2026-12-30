"""Unit tests for magic-byte sniffing and hardened SSRF IP/URL blocking."""
from __future__ import annotations

import asyncio

from fastapi import HTTPException
import pytest

from app.file_signature import detect_image_magic, is_safe_image_mime
from app.url_guard import _is_public_ip, validate_image_url


def test_detect_image_magic_and_safe_mime_block_html_svg_pdf():
    assert detect_image_magic(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8) == "PNG"
    assert detect_image_magic(b"\xff\xd8\xff\xe0" + b"\x00" * 12) == "JPEG"
    assert detect_image_magic(b"RIFF\x10\x00\x00\x00WEBPxxxx") == "WEBP"
    assert detect_image_magic(b"<html><body>xss</body></html>") is None
    assert detect_image_magic(b"<svg xmlns='http://www.w3.org/2000/svg'/>") is None

    assert is_safe_image_mime("image/png") is True
    assert is_safe_image_mime("image/jpeg; charset=binary") is True
    assert is_safe_image_mime("text/html; charset=utf-8") is False
    assert is_safe_image_mime("image/svg+xml") is False
    assert is_safe_image_mime("application/pdf") is False


@pytest.mark.parametrize(
    "blocked_ip",
    [
        "100.64.0.1",          # CGNAT RFC 6598
        "169.254.169.254",     # Cloud IMDS
        "192.0.0.1",           # IETF reserved
        "198.18.0.1",          # Benchmarking
        "64:ff9b::1",          # NAT64
        "2002:c000:201::1",    # 6to4
        "fd00:ec2::254",       # AWS IPv6 IMDS
        "::ffff:100.64.1.2",   # IPv4-mapped CGNAT
    ],
)
def test_ssrf_blocks_cgnat_imds_and_ipv6_transition_addresses(blocked_ip):
    assert _is_public_ip(blocked_ip) is False


def test_validate_image_url_rejects_backslash_and_control_chars():
    with pytest.raises(HTTPException) as exc:
        asyncio.run(validate_image_url("https://example.com\\@127.0.0.1/a.png"))
    assert exc.value.status_code == 400
