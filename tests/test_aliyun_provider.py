"""Unit tests for AliyunDashScopeProvider async submit/poll/matte flow."""
from __future__ import annotations

import asyncio
import io

import httpx
from PIL import Image
import pytest

from app.providers.aliyun_dashscope import AliyunDashScopeProvider
from app.providers.base import ProviderError
from app.providers.registry import PROVIDERS


def _make_studio_png() -> bytes:
    img = Image.new("RGB", (24, 24), (253, 253, 253))
    px = img.load()
    for y in range(6, 18):
        for x in range(6, 18):
            px[x, y] = (70, 95, 130)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_aliyun_provider_registered_and_validates_https():
    assert "aliyun_dashscope" in PROVIDERS
    with pytest.raises(ProviderError):
        AliyunDashScopeProvider({"ALIYUN_IMAGE_BASE_URL": "http://bad.example.com/v1"})


def test_aliyun_provider_submit_poll_download_and_matte(monkeypatch):
    studio_bytes = _make_studio_png()
    step = {"polls": 0}
    orig_client = httpx.AsyncClient

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and req.url.path.endswith("/image-synthesis"):
            assert req.headers["X-DashScope-Async"] == "enable"
            return httpx.Response(200, json={"output": {"task_id": "ali-task-001", "task_status": "PENDING"}})
        if req.method == "GET" and req.url.path.endswith("/ali-task-001"):
            step["polls"] += 1
            if step["polls"] == 1:
                return httpx.Response(200, json={"output": {"task_status": "RUNNING"}})
            return httpx.Response(
                200,
                json={"output": {"task_status": "SUCCEEDED", "results": [{"url": "https://cdn.example.com/out.png"}]}},
            )
        if req.url.host == "cdn.example.com":
            return httpx.Response(200, content=studio_bytes)
        raise AssertionError(f"Unexpected request: {req.method} {req.url}")

    monkeypatch.setattr(
        "app.providers.aliyun_dashscope.httpx.AsyncClient",
        lambda **kw: orig_client(transport=httpx.MockTransport(handler), **kw),
    )

    provider = AliyunDashScopeProvider(
        {
            "ALIYUN_IMAGE_BASE_URL": "https://api.example.com/v1/services/aigc/image2image/image-synthesis",
            "ALIYUN_TASK_BASE_URL": "https://api.example.com/v1/tasks",
            "ALIYUN_API_KEY": "stub-ali-key",
            "ALIYUN_IMAGE_MODEL": "wanx-v1",
            "ALIYUN_POLL_INTERVAL_SEC": "0.01",
            "ALIYUN_MAX_POLLS": "5",
        }
    )
    res = asyncio.run(provider.generate_transparent(studio_bytes, {"mime": "image/png"}))
    assert res.meta["task_id"] == "ali-task-001"
    out = Image.open(io.BytesIO(res.png_bytes)).convert("RGBA")
    assert out.getpixel((0, 0))[3] == 0
    assert out.getpixel((12, 12))[3] == 255
