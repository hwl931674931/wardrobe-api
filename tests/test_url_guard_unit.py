"""Focused SSRF unit tests for app.url_guard."""
from __future__ import annotations

import asyncio

from fastapi import HTTPException
import pytest

from app import url_guard
from app.url_guard import validate_image_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://cdn.example.com/a.png",
        "ftp://cdn.example.com/a.png",
        "https://localhost/a.png",
        "https://127.0.0.1/a.png",
        "https://192.168.1.10/a.png",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/a.png",
        "https://user:pass@cdn.example.com/a.png",
        "https://cdn.example.com:8443/a.png",
    ],
)
def test_validate_image_url_rejects_ssrf_and_non_standard_targets(bad_url: str, monkeypatch):
    monkeypatch.setattr(url_guard, "_resolve_host_ips", lambda host, port: ["127.0.0.1"])
    with pytest.raises(HTTPException) as exc:
        asyncio.run(validate_image_url(bad_url))
    assert exc.value.status_code == 400
