"""Unit tests for AuthFailureGuard brute-force temporary IP banning."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import config, main
from app.abuse_guard import AuthFailureGuard, auth_failure_guard


def test_auth_failure_guard_bans_after_threshold_and_expires_cleanly():
    now = [100.0]
    guard = AuthFailureGuard(threshold=3, window_sec=60, ban_sec=120, clock=lambda: now[0])

    assert guard.retry_after_if_banned("198.51.100.5") == 0
    assert guard.record_failure("198.51.100.5") is False
    assert guard.record_failure("198.51.100.5") is False
    assert guard.record_failure("198.51.100.5") is True

    assert guard.retry_after_if_banned("198.51.100.5") == 120
    assert guard.retry_after_if_banned("198.51.100.6") == 0

    now[0] += 121.0
    assert guard.retry_after_if_banned("198.51.100.5") == 0


def test_middleware_temporarily_bans_ip_after_repeated_401_probes(monkeypatch):
    monkeypatch.setattr(config, "AUTH_FAIL_BAN_THRESHOLD", 3)
    monkeypatch.setattr(config, "AUTH_FAIL_BAN_SEC", 60)
    auth_failure_guard.reset()

    client = TestClient(main.app)
    headers = {"X-Real-IP": "198.51.100.88", "user_hash": "a" * 64, "Authorization": "Bearer bad.token"}
    for _ in range(3):
        r = client.post("/v1/wardrobe/precheck", data={"item_id": "item-1", "image_url": "https://example.com/a.png"}, headers=headers)
        assert r.status_code == 401

    banned = client.post("/v1/wardrobe/precheck", data={"item_id": "item-1", "image_url": "https://example.com/a.png"}, headers=headers)
    assert banned.status_code == 429
    assert banned.json()["detail"]["code"] == "AUTH_TEMP_BANNED"
    assert int(banned.headers["Retry-After"]) >= 1
