"""Unit & HTTP tests for app.batch_ingest and POST /v1/wardrobe/batch-ingest-check."""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import time

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import config, main


def _garment_png(color=(45, 90, 140), stripe=False) -> bytes:
    img = Image.new("RGB", (240, 240), (238, 235, 230))
    draw = ImageDraw.Draw(img)
    if stripe:
        # Distinct asymmetric vertical-stripe & diagonal silhouette so dHash is far (>20 bits) on all Pillow versions.
        for x in range(16, 224, 24):
            draw.rectangle([x, 20, x + 10, 220], fill=color)
        draw.polygon([(20, 20), (220, 120), (20, 220)], fill=(25, 35, 50))
    else:
        draw.rectangle([48, 36, 192, 204], fill=color, outline=(25, 35, 50), width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _signed_headers(user_hash: str, item_id: str) -> dict[str, str]:
    payload = {
        "user_hash": user_hash,
        "item_id": item_id,
        "exp": int(time.time()) + 120,
        "nonce": f"batch_{time.time_ns()}",
    }
    b64 = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(config.RELAY_SIGNING_SECRET.encode(), b64.encode(), hashlib.sha256).hexdigest()
    return {"Authorization": f"Bearer {b64}.{sig}", "user_hash": user_hash}


def test_http_batch_ingest_check_dedupes_intra_batch_and_validates_bounds(monkeypatch):
    monkeypatch.setattr(config, "RELAY_SIGNING_SECRET", "9f3a8c1e7b2d5046a1c8e3f90b4d6285a7e1c9d3f50284b6e8a0c2d4f613579b")
    img_a = _garment_png((45, 90, 140), stripe=False)
    img_b = _garment_png((140, 60, 50), stripe=True)

    async def fake_download(url: str):
        if "b.png" in url:
            return img_b, "image/png", url
        if "broken" in url:
            raise RuntimeError("network fail")
        return img_a, "image/png", url

    monkeypatch.setattr(main, "download_image_safely", fake_download)
    client = TestClient(main.app)
    user_hash = "c" * 64

    # Unauthenticated rejected
    assert client.post("/v1/wardrobe/batch-ingest-check", json={"items": []}).status_code == 401

    # Empty batch rejected
    empty = client.post(
        "/v1/wardrobe/batch-ingest-check",
        headers=_signed_headers(user_hash, "batch-ingest"),
        json={"items": []},
    )
    assert empty.status_code == 400

    # Intra-batch duplicate (a1 vs a2) + unique b1 + download error
    resp = client.post(
        "/v1/wardrobe/batch-ingest-check",
        headers=_signed_headers(user_hash, "batch-ingest"),
        json={
            "items": [
                {"item_id": "a1", "image_url": "https://example.tcb.qcloud.la/a1.png"},
                {"item_id": "a2", "image_url": "https://example.tcb.qcloud.la/a2.png"},
                {"item_id": "b1", "image_url": "https://example.tcb.qcloud.la/b.png"},
                {"item_id": "err1", "image_url": "https://example.tcb.qcloud.la/broken.png"},
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["summary"] == {"total": 4, "proceed_count": 2, "duplicate_count": 1, "error_count": 1}
    assert body["results"][0]["should_proceed"] is True
    assert body["results"][1]["should_proceed"] is False
    assert body["results"][1]["duplicates"][0]["id"] == "a1"
    assert body["results"][2]["should_proceed"] is True
    assert body["results"][3]["ok"] is False
