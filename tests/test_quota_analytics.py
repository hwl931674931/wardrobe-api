"""Tests for daily quota utilization auditor and GET /health/quotas endpoint."""
from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from app import config, main
from app.quota_analytics import evaluate_quota_utilization, inspect_daily_quotas


def test_evaluate_quota_utilization_detects_high_saturation_and_masks_hashes() -> None:
    rows = [
        {"user_hash": "a" * 64, "day": "2026-12-31", "used": 20},
        {"user_hash": "b" * 64, "day": "2026-12-31", "used": 17},
        {"user_hash": "c" * 64, "day": "2026-12-31", "used": 5},
        {"user_hash": "d" * 64, "day": "2026-12-30", "used": 20},
    ]
    report = evaluate_quota_utilization(rows, day="2026-12-31", daily_limit=20)
    assert report["active_users"] == 3
    assert report["total_used"] == 42
    assert report["at_cap_users"] == 1
    assert report["near_cap_users"] == 2
    assert report["status"] == "high_saturation"
    assert report["healthy"] is False
    assert report["top_consumers"][0]["user_hash_prefix"] == "aaaaaaaa..."
    assert len(report["top_consumers"][0]["user_hash_prefix"]) < 16
    assert report["recommendations"]


def test_inspect_daily_quotas_reads_sqlite(tmp_path) -> None:
    db = tmp_path / "quota.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE daily_quota (user_hash TEXT, day TEXT, used INTEGER)")
    conn.execute("INSERT INTO daily_quota VALUES (?, ?, ?)", ("f" * 64, "2026-12-31", 4))
    conn.commit()
    conn.close()

    report = inspect_daily_quotas(str(db), day="2026-12-31", daily_limit=20)
    assert report["healthy"] is True
    assert report["active_users"] == 1
    assert report["total_used"] == 4


def test_health_quotas_endpoint_enforces_metrics_token(monkeypatch) -> None:
    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "quota-secret-token")
    client = TestClient(main.app)

    assert client.get("/health/quotas").status_code == 401

    resp = client.get("/health/quotas", headers={"Authorization": "Bearer quota-secret-token"})
    assert resp.status_code == 200
    body = resp.json()
    assert "daily_limit" in body
    assert "active_users" in body
    assert "saturation_pct" in body
