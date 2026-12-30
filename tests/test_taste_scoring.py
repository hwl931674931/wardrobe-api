"""Unit & HTTP tests for app.taste_scoring and POST /v1/wardrobe/taste-rank."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from fastapi.testclient import TestClient

from app import config, main
from app.taste_scoring import rank_outfit_candidates, update_taste_weights


def _signed_headers(user_hash: str, item_id: str) -> dict[str, str]:
    payload = {
        "user_hash": user_hash,
        "item_id": item_id,
        "exp": int(time.time()) + 120,
        "nonce": f"taste_{time.time_ns()}",
    }
    b64 = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(config.RELAY_SIGNING_SECRET.encode(), b64.encode(), hashlib.sha256).hexdigest()
    return {"Authorization": f"Bearer {b64}.{sig}", "user_hash": user_hash}


def test_update_taste_weights_and_rank_candidates():
    liked = {"id": "top-1", "colors": ["米色"], "styles": ["极简通勤"]}
    avoided = {"id": "top-2", "colors": ["荧光黄"], "styles": ["街头"]}

    p = update_taste_weights(None, event_type="wear_confirm", items=[liked], scene_id="commute")
    p = update_taste_weights(p, event_type="batch_skip", items=[avoided], scene_id="commute")
    assert p["total_events"] == 2
    assert p["color_weights"]["米色"] == 3.0
    assert p["color_weights"]["荧光黄"] == -2.0

    ranked = rank_outfit_candidates(
        p,
        [
            {"id": "cand-avoid", "base_score": 82, "items": [avoided]},
            {"id": "cand-like", "base_score": 78, "items": [liked]},
        ],
        scene_id="commute",
    )
    assert [c["id"] for c in ranked] == ["cand-like", "cand-avoid"]
    assert ranked[0]["taste_boost"] > 0
    assert "米色" in ranked[0]["reason"]


def test_http_taste_rank_endpoint(monkeypatch):
    monkeypatch.setattr(config, "RELAY_SIGNING_SECRET", "9f3a8c1e7b2d5046a1c8e3f90b4d6285a7e1c9d3f50284b6e8a0c2d4f613579b")
    client = TestClient(main.app)
    user_hash = "b" * 64

    unauth = client.post("/v1/wardrobe/taste-rank", json={"candidates": []})
    assert unauth.status_code == 401

    resp = client.post(
        "/v1/wardrobe/taste-rank",
        headers=_signed_headers(user_hash, "taste-rank"),
        json={
            "scene_id": "commute",
            "profile": {
                "total_events": 3,
                "color_weights": {"白色": 9.0, "亮红": -4.0},
                "style_weights": {"极简": 6.0},
            },
            "candidates": [
                {"id": "c1", "base_score": 80, "items": [{"id": "x1", "colors": ["亮红"]}]},
                {"id": "c2", "base_score": 76, "items": [{"id": "x2", "colors": ["白色"], "styles": ["极简"]}]},
            ],
        },
    )
    assert resp.status_code == 200
    ranked = resp.json()["ranked"]
    assert ranked[0]["id"] == "c2"
    assert ranked[0]["final_score"] > ranked[1]["final_score"]
