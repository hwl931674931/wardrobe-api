"""Tests for read-only data-retention policy simulator CLI."""
from __future__ import annotations

import json
import sqlite3

from app.retention_policy import RetentionPolicy, inspect_retention_db, main as cli_main
from app.storage import Storage


def test_inspect_retention_db_identifies_expired_rows_without_mutating(tmp_path, capsys) -> None:
    db_path = tmp_path / "retention.db"
    Storage(str(db_path))

    now = 1_700_000_000.0
    old_ts = now - 40 * 86400.0
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO tasks (task_key, user_hash, item_id, status, created_at, result_png, meta) "
        "VALUES ('tk_old', 'u1', 'i1', 'succeeded', ?, ?, '{}')",
        (old_ts, b"\x89PNG" + b"1" * 196),
    )
    conn.execute(
        "INSERT INTO audit_log (ts, action, status) VALUES (?, 'describe', 'ok')",
        (old_ts,),
    )
    conn.execute(
        "INSERT INTO used_nonce (nonce, user_hash, item_id, used_at, exp) VALUES ('n1', 'u1', 'i1', ?, ?)",
        (old_ts, now - 10.0),
    )
    conn.execute(
        "INSERT INTO rate_hit (user_hash, ts) VALUES ('u1', ?)",
        (now - 48 * 3600.0,),
    )
    conn.execute(
        "INSERT INTO pipeline (user_hash, item_id, image_url, stage, updated_at) "
        "VALUES ('u1', 'i1', 'https://example.com/a.jpg', 'done', ?)",
        (old_ts,),
    )
    conn.commit()
    conn.close()

    report = inspect_retention_db(
        str(db_path),
        policy=RetentionPolicy(task_days=7, audit_days=30, pipeline_days=14, rate_hit_hours=24),
        now_ts=now,
    )
    assert report["compliant"] is False
    assert report["eligible_rows"]["tasks"] == 1
    assert report["eligible_rows"]["audit_log"] == 1
    assert report["eligible_rows"]["used_nonce"] == 1
    assert report["eligible_rows"]["rate_hit"] == 1
    assert report["eligible_rows"]["pipeline"] == 1
    assert report["reclaimable_blob_bytes"] == 200
    assert report["total_eligible_rows"] == 5

    # Verify CLI runs cleanly and leaves DB untouched (dry-run)
    rc = cli_main(["--db", str(db_path)])
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["exists"] is True

    conn_check = sqlite3.connect(db_path)
    remaining = conn_check.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    conn_check.close()
    assert remaining == 1
