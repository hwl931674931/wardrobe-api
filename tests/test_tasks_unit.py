"""Unit tests for app.tasks.TaskStore and precheck reuse helpers."""
from __future__ import annotations

import json
import time

from app import tasks
from app.storage import Storage


def test_task_store_hot_image_cache_and_sqlite_roundtrip(tmp_path, monkeypatch):
    isolated_storage = Storage(db_path=str(tmp_path / "tasks_unit.db"))
    monkeypatch.setattr(tasks, "storage", isolated_storage)
    store = tasks.TaskStore()

    created = store.create("u" * 64, "item-42", b"raw-img-bytes", {"image_url": "https://api.example.com/v1/a.jpg"})
    assert created.status == "queued"

    fetched = store.get(created.key)
    assert fetched is not None
    assert fetched.item_id == "item-42"
    assert fetched.status == "queued"

    assert store.take_image(created.key) == b"raw-img-bytes"
    assert store.take_image(created.key) is None

    store.remember_image(created.key, b"second-bytes")
    assert store.take_image(created.key) == b"second-bytes"


def test_try_reuse_precheck_respects_url_match_and_safety_flag(tmp_path, monkeypatch):
    isolated_storage = Storage(db_path=str(tmp_path / "precheck_reuse.db"))
    monkeypatch.setattr(tasks, "storage", isolated_storage)

    url = "https://api.example.com/v1/coat.jpg"
    payload = {"safety_check": {"allow": True}, "cloth": {"category": "outers"}}
    isolated_storage.save_pipeline("user-1", "item-1", image_url=url, precheck=json.dumps(payload), error_code=None)

    reused = tasks._try_reuse_precheck("user-1", "item-1", url)
    assert reused is not None
    assert reused["cloth"]["category"] == "outers"

    # Different URL must not reuse cached precheck
    assert tasks._try_reuse_precheck("user-1", "item-1", "https://api.example.com/v1/other.jpg") is None

    # Rejected precheck must not be reused
    rejected = {"safety_check": {"allow": False}, "cloth": {}}
    isolated_storage.save_pipeline("user-1", "item-2", image_url=url, precheck=json.dumps(rejected), error_code="SAFETY_REJECTED")
    assert tasks._try_reuse_precheck("user-1", "item-2", url) is None

    # Expired precheck (> TTL) must not be reused
    with isolated_storage._write_tx():
        isolated_storage._conn.execute(
            "UPDATE pipeline SET updated_at=? WHERE user_hash=? AND item_id=?",
            (time.time() - 3600, "user-1", "item-1"),
        )
    assert tasks._try_reuse_precheck("user-1", "item-1", url) is None
