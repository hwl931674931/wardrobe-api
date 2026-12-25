"""Unit tests for pluggable OpenAICompatProvider."""
from __future__ import annotations

import asyncio
import base64
import io

import httpx
from PIL import Image
import pytest

from app.providers.base import ProviderError
from app.providers.openai_compat import OpenAICompatProvider
from app.providers.registry import PROVIDERS


def _make_studio_png() -> bytes:
    img = Image.new("RGB", (24, 24), (252, 252, 252))
    px = img.load()
    for y in range(6, 18):
        for x in range(6, 18):
            px[x, y] = (80, 110, 95)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_openai_compat_provider_validates_https_config():
    with pytest.raises(ProviderError):
        OpenAICompatProvider({"OPENAI_COMPAT_BASE_URL": "http://bad.example.com/v1"})
    assert "openai_compat" in PROVIDERS


def test_openai_compat_provider_generate_transparent_and_auto_matte(monkeypatch):
    studio_b64 = base64.b64encode(_make_studio_png()).decode("ascii")
    orig_client = httpx.AsyncClient

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1/images/edits"
        assert req.headers["Authorization"] == "Bearer stub-compat-key"
        return httpx.Response(200, json={"data": [{"b64_json": studio_b64}]})

    monkeypatch.setattr(
        "app.providers.openai_compat.httpx.AsyncClient",
        lambda **kw: orig_client(transport=httpx.MockTransport(handler), **kw),
    )

    provider = OpenAICompatProvider(
        {
            "OPENAI_COMPAT_BASE_URL": "https://api.example.com/v1",
            "OPENAI_COMPAT_API_KEY": "stub-compat-key",
            "OPENAI_COMPAT_IMAGE_MODEL": "image-edit-v1",
        }
    )
    res = asyncio.run(provider.generate_transparent(_make_studio_png(), {"mime": "image/png"}))
    out = Image.open(io.BytesIO(res.png_bytes)).convert("RGBA")
    assert out.getpixel((0, 0))[3] == 0
    assert out.getpixel((12, 12))[3] == 255
