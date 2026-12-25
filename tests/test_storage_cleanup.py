"""Unit tests for Storage.cleanup_expired and audit logging."""
from __future__ import annotations

import time

from app.storage import Storage


def test_storage_cleanup_expired_purges_old_rows_and_writes_tombstone(tmp_path):
    store = Storage(db_path=str(tmp_path / "cleanup.db"))
    key = "a" * 64
    store.create_task(key, "user-clean", "item-old", {"attempt_id": "att-old"})
    old_ts = time.time() - 90000
    with store._write_tx():
        store._conn.execute(
            "UPDATE tasks SET status='succeeded', created_at=?, finished_at=?, result_png=? WHERE task_key=?",
            (old_ts, old_ts, b"\x89PNG", key),
        )
        store._conn.execute(
            "INSERT INTO used_nonce (nonce, user_hash, item_id, used_at, exp) VALUES (?, ?, ?, ?, ?)",
            ("old-nonce", "user-clean", "item-old", old_ts, old_ts),
        )

    stats = store.cleanup_expired(ttl=3600)
    assert stats["tasks"] == 1
    assert stats["nonces"] == 1
    assert store.get_task(key) is None

    tombstone = store.get_task_tombstone(key, "user-clean")
    assert tombstone is not None
    assert tombstone["item_id"] == "item-old"


def test_storage_audit_records_sanitized_entry(tmp_path):
    store = Storage(db_path=str(tmp_path / "audit.db"))
    store.audit(
        "generate_submit",
        user_hash="hashed-user",
        item_id="item-1",
        task_key="b" * 64,
        client_ip="127.0.0.1",
        provider="arcai",
        status="queued",
        elapsed_ms=12,
        detail="x" * 700,
    )
    row = store._conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row is not None
    assert row["action"] == "generate_submit"
    assert len(row["detail"]) == 500
