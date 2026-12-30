"""Unit & HTTP tests for app.ingest_advisor and POST /v1/wardrobe/ingest-check."""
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
from app.image_fingerprint import compute_dhash
from app.ingest_advisor import build_ingest_diagnostics


def _good_garment_png(color=(50, 95, 145)) -> bytes:
    img = Image.new("RGB", (260, 260), (235, 232, 228))
    draw = ImageDraw.Draw(img)
    draw.rectangle([50, 40, 210, 220], fill=color, outline=(25, 45, 70), width=4)
    draw.line([50, 120, 210, 120], fill=(240, 240, 240), width=3)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _signed_headers(user_hash: str, item_id: str) -> dict[str, str]:
    payload = {
        "user_hash": user_hash,
        "item_id": item_id,
        "exp": int(time.time()) + 120,
        "nonce": f"ingest_{time.time_ns()}",
    }
    b64 = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(config.RELAY_SIGNING_SECRET.encode(), b64.encode(), hashlib.sha256).hexdigest()
    return {"Authorization": f"Bearer {b64}.{sig}", "user_hash": user_hash}


def test_build_ingest_diagnostics_passes_clean_photo_and_flags_duplicate():
    raw = _good_garment_png()
    clean = build_ingest_diagnostics(raw)
    assert clean["should_proceed"] is True
    assert clean["duplicates"] == []
    assert len(clean["dhash"]) == 16
    assert len(clean["dominant_colors"]) >= 1

    dup = build_ingest_diagnostics(raw, existing_hashes=[{"id": "item_old", "title": "旧蓝衣", "dhash": clean["dhash"]}])
    assert dup["should_proceed"] is False
    assert "NEAR_DUPLICATE_FOUND" in dup["advisory_codes"]
    assert dup["duplicates"][0]["id"] == "item_old"


def test_build_ingest_diagnostics_flags_tiny_dark_blurry_photo():
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 10, 10)).save(buf, format="PNG")
    diag = build_ingest_diagnostics(buf.getvalue())
    assert diag["should_proceed"] is False
    assert "LOW_RESOLUTION" in diag["advisory_codes"]
    assert "UNDEREXPOSED" in diag["advisory_codes"]


def test_http_ingest_check_endpoint_auth_and_dedupe(monkeypatch):
    monkeypatch.setattr(config, "RELAY_SIGNING_SECRET", "9f3a8c1e7b2d5046a1c8e3f90b4d6285a7e1c9d3f50284b6e8a0c2d4f613579b")
    raw = _good_garment_png()
    expected_hash = compute_dhash(raw)

    async def fake_download(_url: str):
        return raw, "image/png", "https://example.tcb.qcloud.la/g.png"

    monkeypatch.setattr(main, "download_image_safely", fake_download)
    client = TestClient(main.app)
    user_hash = "a" * 64

    # Unauthenticated rejected
    unauth = client.post("/v1/wardrobe/ingest-check", data={"item_id": "item-1", "image_url": "https://example.tcb.qcloud.la/g.png"})
    assert unauth.status_code == 401

    # Invalid existing_hashes_json rejected cleanly
    bad = client.post(
        "/v1/wardrobe/ingest-check",
        headers=_signed_headers(user_hash, "item-1"),
        data={"item_id": "item-1", "image_url": "https://example.tcb.qcloud.la/g.png", "existing_hashes_json": "{bad"},
    )
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "BAD_HASH_LIST"

    # Valid call detects near-duplicate without touching upstream AI providers
    ok = client.post(
        "/v1/wardrobe/ingest-check",
        headers=_signed_headers(user_hash, "item-1"),
        data={
            "item_id": "item-1",
            "image_url": "https://example.tcb.qcloud.la/g.png",
            "existing_hashes_json": json.dumps([{"id": "g-prev", "title": "蓝衬衫", "dhash": expected_hash}]),
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["dhash"] == expected_hash
    assert body["should_proceed"] is False
    assert body["duplicates"][0]["id"] == "g-prev"
