"""Unit & HTTP tests for app.queue_inspector and GET /health/queue."""
from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from app import config, main
from app.queue_inspector import inspect_task_queue, summarize_queue_rows


def test_summarize_queue_rows_detects_stuck_processing_and_failure_rate():
    now = 1_800_000_000.0
    rows = [
        {"status": "queued", "created_at": now - 10},
        {"status": "processing", "created_at": now - 500, "started_at": now - 450},
        {"status": "succeeded", "created_at": now - 200},
        {"status": "failed", "created_at": now - 100},
    ]
    summary = summarize_queue_rows(rows, now_ts=now, stuck_threshold_sec=300.0)
    assert summary["backlog"] == 2
    assert summary["stuck_processing_count"] == 1
    assert summary["healthy"] is False
    assert summary["recent_failure_rate_pct"] == 25.0


def test_inspect_task_queue_reads_sqlite_and_http_endpoint_enforces_token(tmp_path, monkeypatch):
    db_file = str(tmp_path / "q.db")
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE tasks (status TEXT, created_at REAL, started_at REAL, finished_at REAL)")
    now = 1_800_000_000.0
    conn.execute("INSERT INTO tasks VALUES ('succeeded', ?, ?, ?)", (now - 30, now - 28, now - 5))
    conn.commit()
    conn.close()

    res = inspect_task_queue(db_file, now_ts=now)
    assert res["healthy"] is True
    assert res["counts"]["succeeded"] == 1

    client = TestClient(main.app)
    monkeypatch.setattr(config, "METRICS_ENABLED", False)
    assert client.get("/health/queue").status_code == 404

    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "q-tok")
    assert client.get("/health/queue").status_code == 401
    ok = client.get("/health/queue", headers={"Authorization": "Bearer q-tok"})
    assert ok.status_code == 200
    assert "backlog" in ok.json()
