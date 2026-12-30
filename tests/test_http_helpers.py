"""Unit tests for app.http_helpers validators and image size/dimension guards."""
from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image

from app import config, http_helpers


def test_validate_identifiers_accept_valid_and_reject_malformed():
    assert http_helpers.validate_item_id(" item_01.a-b ") == "item_01.a-b"
    with pytest.raises(HTTPException) as exc:
        http_helpers.validate_item_id("../escape")
    assert exc.value.status_code == 400

    assert http_helpers.validate_user_hash("abc123") == "abc123"
    with pytest.raises(HTTPException) as exc2:
        http_helpers.validate_user_hash("bad user!")
    assert exc2.value.status_code == 401

    good_key = "a" * 64
    assert http_helpers.validate_task_key(good_key) == good_key
    with pytest.raises(HTTPException) as exc3:
        http_helpers.validate_task_key("not-a-sha256")
    assert exc3.value.status_code == 404


def test_client_ip_prefers_trusted_header(monkeypatch):
    monkeypatch.setattr(config, "TRUSTED_PROXIES", ("10.0.0.0/8",))
    monkeypatch.setattr(config, "TRUSTED_IP_HEADER", "x-real-ip")
    req = SimpleNamespace(headers={"x-real-ip": "203.0.113.9"}, client=SimpleNamespace(host="10.0.0.1"))
    assert http_helpers.client_ip(req) == "203.0.113.9"

    monkeypatch.setattr(config, "TRUSTED_IP_HEADER", "x-forwarded-for")
    req2 = SimpleNamespace(headers={"x-forwarded-for": "1.1.1.1, 198.51.100.7"}, client=SimpleNamespace(host="10.0.0.1"))
    assert http_helpers.client_ip(req2) == "198.51.100.7"

    # Untrusted direct caller cannot spoof X-Real-IP under default loopback-only TRUSTED_PROXIES.
    monkeypatch.setattr(config, "TRUSTED_PROXIES", ("127.0.0.1/32", "::1/128"))
    monkeypatch.setattr(config, "TRUSTED_IP_HEADER", "x-real-ip")
    spoof = SimpleNamespace(headers={"x-real-ip": "203.0.113.9"}, client=SimpleNamespace(host="198.51.100.44"))
    assert http_helpers.client_ip(spoof) == "198.51.100.44"


def test_check_image_bytes_validates_empty_corrupt_and_valid_png():
    with pytest.raises(HTTPException) as exc_empty:
        http_helpers.check_image_bytes(b"")
    assert exc_empty.value.status_code == 400

    with pytest.raises(HTTPException) as exc_bad:
        http_helpers.check_image_bytes(b"corrupt")
    assert exc_bad.value.status_code == 400

    buf = io.BytesIO()
    Image.new("RGBA", (64, 48), (10, 20, 30, 255)).save(buf, format="PNG")
    info = http_helpers.check_image_bytes(buf.getvalue())
    assert info[0] == 64 and info[1] == 48
