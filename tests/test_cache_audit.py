"""Tests for task cache efficiency auditor and GET /health/cache endpoint."""
from __future__ import annotations

import sqlite3
import time

from fastapi.testclient import TestClient

from app import config, main
from app.cache_audit import evaluate_cache_efficiency, inspect_task_cache


def test_evaluate_cache_efficiency_healthy_and_reuse_metrics() -> None:
    now = 1_700_000_000.0
    rows = [
        {
            "user_hash": "u1",
            "item_id": "item-a",
            "status": "succeeded",
            "created_at": now - 120,
            "finished_at": now - 100,
            "result_bytes": 40_000,
            "meta": '{"dhash": "abcd1234"}',
        },
        {
            "user_hash": "u1",
            "item_id": "item-a",
            "status": "succeeded",
            "created_at": now - 60,
            "finished_at": now - 50,
            "result_bytes": 60_000,
            "meta": '{"dhash": "abcd1234"}',
        },
    ]
    report = evaluate_cache_efficiency(rows, now_ts=now, download_ttl_sec=3600)
    assert report["healthy"] is True
    assert report["status"] == "healthy"
    assert report["cached_blob_count"] == 2
    assert report["total_blob_bytes"] == 100_000
    assert report["avg_blob_bytes"] == 50_000
    assert report["expired_blob_count"] == 0
    assert report["repeat_item_tasks"] == 1
    assert report["duplicate_source_fingerprints"] == 1
    assert any("ingest-check" in tip for tip in report["recommendations"])


def test_evaluate_cache_efficiency_flags_bloated_expired_blobs() -> None:
    now = 1_700_000_000.0
    rows = [
        {
            "user_hash": f"u{i}",
            "item_id": f"item-{i}",
            "status": "succeeded",
            "created_at": now - 7200,
            "finished_at": now - 7100,
            "result_bytes": 50_000,
            "meta": "{}",
        }
        for i in range(5)
    ]
    report = evaluate_cache_efficiency(
        rows,
        now_ts=now,
        download_ttl_sec=3600,
        expired_bloat_threshold=3,
    )
    assert report["healthy"] is False
    assert report["status"] == "bloated"
    assert report["expired_blob_count"] == 5
    assert report["reclaimable_blob_bytes"] == 250_000
    assert report["reclaimable_ratio_pct"] == 100.0


def test_inspect_task_cache_reads_sqlite(tmp_path) -> None:
    db = tmp_path / "cache.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE tasks (task_key TEXT PRIMARY KEY, user_hash TEXT, item_id TEXT, "
        "status TEXT, created_at REAL, finished_at REAL, result_png BLOB, meta TEXT)"
    )
    now = time.time()
    conn.execute(
        "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("tk1", "u1", "i1", "succeeded", now - 50, now - 40, b"\x89PNG" + b"0" * 96, "{}"),
    )
    conn.commit()
    conn.close()

    report = inspect_task_cache(str(db), now_ts=now, download_ttl_sec=3600)
    assert report["total_tasks"] == 1
    assert report["total_blob_bytes"] == 100
    assert report["healthy"] is True


def test_health_cache_endpoint_respects_metrics_token(monkeypatch) -> None:
    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "cache-secret-token")
    client = TestClient(main.app)

    unauth = client.get("/health/cache")
    assert unauth.status_code == 401

    ok = client.get("/health/cache", headers={"Authorization": "Bearer cache-secret-token"})
    assert ok.status_code == 200
    body = ok.json()
    assert "status" in body
    assert "total_blob_bytes" in body
    assert "reclaimable_blob_bytes" in body
