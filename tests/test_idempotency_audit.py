"""Tests for idempotency store auditor and GET /health/idempotency endpoint."""
from __future__ import annotations

import sqlite3
import time

from fastapi.testclient import TestClient

from app import config, main
from app.idempotency_audit import evaluate_idempotency_health, inspect_idempotency_store


def test_evaluate_idempotency_health_healthy_and_retry_hotspots() -> None:
    now = 1_700_000_000.0
    healthy = evaluate_idempotency_health(
        nonces=[{"exp": now + 60}, {"exp": now - 10}],
        tombstones=[{"error_code": "SAFETY_REJECTED"}],
        attempts=[{"task_key": "tk1"}, {"task_key": "tk2"}],
        now_ts=now,
    )
    assert healthy["healthy"] is True
    assert healthy["status"] == "healthy"
    assert healthy["nonces"] == {"active": 1, "expired": 1, "total": 2}
    assert healthy["tombstones"]["by_error_code"]["SAFETY_REJECTED"] == 1

    retries = evaluate_idempotency_health(
        nonces=[],
        tombstones=[],
        attempts=[{"task_key": "tk_hot"}, {"task_key": "tk_hot"}, {"task_key": "tk_hot"}],
        now_ts=now,
        hotspot_attempt_threshold=3,
    )
    assert retries["healthy"] is False
    assert retries["status"] == "elevated_retries"
    assert retries["attempts"]["hotspot_tasks"] == 1
    assert retries["attempts"]["max_attempts_per_task"] == 3


def test_evaluate_idempotency_health_flags_expired_nonce_backlog() -> None:
    now = 1_700_000_000.0
    expired = [{"exp": now - 100} for _ in range(10)]
    report = evaluate_idempotency_health(
        nonces=expired,
        tombstones=[],
        attempts=[],
        now_ts=now,
        expired_nonce_warn_threshold=5,
    )
    assert report["healthy"] is False
    assert report["status"] == "needs_prune"
    assert any("storage_maintenance" in tip for tip in report["recommendations"])


def test_inspect_idempotency_store_reads_sqlite(tmp_path) -> None:
    db = tmp_path / "idem.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE used_nonce (nonce TEXT PRIMARY KEY, user_hash TEXT, item_id TEXT, used_at REAL, exp REAL);
        CREATE TABLE task_tombstones (user_hash TEXT, item_id TEXT, task_key TEXT, error_code TEXT, attempt_id TEXT);
        CREATE TABLE task_attempts (task_key TEXT, attempt_id TEXT);
        """
    )
    now = time.time()
    conn.execute("INSERT INTO used_nonce VALUES ('n1', 'u1', 'i1', ?, ?)", (now, now + 300))
    conn.execute("INSERT INTO task_tombstones VALUES ('u1', 'i1', 'tk1', 'GENERATION_UNCERTAIN', 'a1')")
    conn.execute("INSERT INTO task_attempts VALUES ('tk1', 'a1')")
    conn.commit()
    conn.close()

    report = inspect_idempotency_store(str(db), now_ts=now)
    assert report["healthy"] is True
    assert report["nonces"]["active"] == 1
    assert report["tombstones"]["total"] == 1
    assert report["attempts"]["total"] == 1


def test_health_idempotency_endpoint_enforces_token(monkeypatch) -> None:
    monkeypatch.setattr(config, "METRICS_ENABLED", True)
    monkeypatch.setattr(config, "METRICS_TOKEN", "idem-secret-token")
    client = TestClient(main.app)

    assert client.get("/health/idempotency").status_code == 401

    resp = client.get("/health/idempotency", headers={"Authorization": "Bearer idem-secret-token"})
    assert resp.status_code == 200
    body = resp.json()
    assert "nonces" in body
    assert "tombstones" in body
    assert "attempts" in body
