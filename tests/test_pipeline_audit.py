"""Tests for garment pipeline stage-funnel auditor and GET /health/pipeline."""
from __future__ import annotations

import sqlite3
import time

from fastapi.testclient import TestClient

from app import config, main
from app.pipeline_audit import evaluate_pipeline_funnel, inspect_pipeline_funnel


def test_evaluate_pipeline_funnel_computes_conversion_and_detects_stalls() -> None:
    now = 1_700_000_000.0
    rows = [
        {"stage": "done", "error_code": None, "updated_at": now - 60},
        {"stage": "done", "error_code": None, "updated_at": now - 120},
        {"stage": "failed", "error_code": "SAFETY_REJECTED", "updated_at": now - 180},
        {"stage": "generate", "error_code": None, "updated_at": now - 3600},
    ]
    report = evaluate_pipeline_funnel(rows, now_ts=now, stale_stage_sec=1800)
    assert report["healthy"] is False
    assert report["status"] == "stalled"
    assert report["stalled_count"] == 1
    assert report["in_progress"] == 1
    assert report["completion_rate_pct"] == 66.7
    assert report["top_error_codes"][0] == {"code": "SAFETY_REJECTED", "count": 1}


def test_evaluate_pipeline_funnel_flags_elevated_failure_rate() -> None:
    now = 1_700_000_000.0
    rows = [
        {"stage": "done", "error_code": None, "updated_at": now - 10},
        {"stage": "failed", "error_code": "UPSTREAM_TIMEOUT", "updated_at": now - 20},
        {"stage": "failed", "error_code": "UPSTREAM_TIMEOUT", "updated_at": now - 30},
        {"stage": "failed", "error_code": "UPSTREAM_TIMEOUT", "updated_at": now - 40},
        {"stage": "failed", "error_code": "BAD_IMAGE", "updated_at": now - 50},
    ]
    report = evaluate_pipeline_funnel(rows, now_ts=now, max_failure_rate_pct=20.0)
    assert report["status"] == "elevated_failures"
    assert report["failure_rate_pct"] == 80.0
    assert report["top_error_codes"][0]["code"] == "UPSTREAM_TIMEOUT"


def test_inspect_pipeline_funnel_reads_sqlite_and_endpoint_enforces_token(tmp_path, monkeypatch) -> None:
    db = tmp_path / "pipe.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE pipeline (stage TEXT, error_code TEXT, updated_at REAL)")
    now = time.time()
    conn.execute("INSERT INTO pipeline VALUES ('done', NULL, ?)", (now - 10,))
    conn.commit()
    conn.close()

    report = inspect_pipeline_funnel(str(db), now_ts=now)
    assert report["healthy"] is True
    assert report["stages"]["done"] == 1

    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "pipe-secret-token")
    client = TestClient(main.app)
    assert client.get("/health/pipeline").status_code == 401
    ok = client.get("/health/pipeline", headers={"Authorization": "Bearer pipe-secret-token"})
    assert ok.status_code == 200
    assert "completion_rate_pct" in ok.json()
