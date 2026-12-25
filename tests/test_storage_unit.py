"""Unit tests for app.storage.Storage SQLite WAL persistence and atomic guards."""
from __future__ import annotations

import time

from app.storage import Storage


def test_storage_task_lifecycle_and_idempotent_enqueue(tmp_path):
    store = Storage(db_path=str(tmp_path / "wardrobe_test.db"))
    meta = {"image_url": "https://api.example.com/v1/item.jpg", "attempt_id": "att-1"}

    key1, status1, created1 = store.enqueue_generation("k" * 64, "u1", "item-1", meta)
    assert key1 == "k" * 64
    assert status1 == "queued"
    assert created1 is True

    # Re-submitting same user+item must be idempotent and never create a duplicate
    key2, status2, created2 = store.enqueue_generation("z" * 64, "u1", "item-1", meta)
    assert key2 == key1
    assert status2 == "queued"
    assert created2 is False

    store.set_processing(key1)
    row = store.get_task(key1)
    assert row is not None
    assert row["status"] == "processing"
    assert row["started_at"] is not None


def test_storage_consume_action_atomic_enforces_replay_rate_and_quota(tmp_path):
    store = Storage(db_path=str(tmp_path / "wardrobe_atomic.db"))
    future_exp = time.time() + 300

    ok, code = store.consume_action_atomic(
        nonce="nonce-1",
        user_hash="user-a",
        item_id="item-1",
        exp=future_exp,
        client_ip="127.0.0.1",
        rate_bucket="vis:user-a",
        rate_limit=2,
        quota_bucket="vis:user-a",
        daily_quota=2,
    )
    assert ok is True and code == ""

    # Replaying identical nonce must be rejected as REPLAY
    ok_rep, code_rep = store.consume_action_atomic(
        nonce="nonce-1",
        user_hash="user-a",
        item_id="item-1",
        exp=future_exp,
        client_ip="127.0.0.1",
        rate_bucket="vis:user-a",
        rate_limit=2,
        quota_bucket="vis:user-a",
        daily_quota=2,
    )
    assert ok_rep is False and code_rep == "REPLAY"

    # Second distinct nonce succeeds
    ok2, _ = store.consume_action_atomic(
        nonce="nonce-2",
        user_hash="user-a",
        item_id="item-2",
        exp=future_exp,
        client_ip="127.0.0.1",
        rate_bucket="vis:user-a",
        rate_limit=2,
        quota_bucket="vis:user-a",
        daily_quota=2,
    )
    assert ok2 is True

    # Third distinct nonce hits rate limit or daily quota
    ok3, code3 = store.consume_action_atomic(
        nonce="nonce-3",
        user_hash="user-a",
        item_id="item-3",
        exp=future_exp,
        client_ip="127.0.0.1",
        rate_bucket="vis:user-a",
        rate_limit=2,
        quota_bucket="vis:user-a",
        daily_quota=2,
    )
    assert ok3 is False
    assert code3 in ("RATE_LIMITED", "DAILY_QUOTA")
