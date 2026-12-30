"""Unit tests for app.storage_maintenance SQLite WAL checkpoint & pruning CLI."""
from __future__ import annotations

import sqlite3

from app.storage_maintenance import inspect_db_stats, run_maintenance


def test_run_maintenance_prunes_expired_nonces_and_old_audit_rows(tmp_path):
    db_file = str(tmp_path / "wardrobe.db")
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE used_nonces (nonce TEXT PRIMARY KEY, exp REAL)")
    conn.execute("CREATE TABLE audit_log (id INTEGER PRIMARY KEY, ts REAL, action TEXT)")
    now = 1_800_000_000.0
    conn.execute("INSERT INTO used_nonces VALUES ('old-1', ?)", (now - 100.0,))
    conn.execute("INSERT INTO used_nonces VALUES ('fresh-1', ?)", (now + 300.0,))
    conn.execute("INSERT INTO audit_log (ts, action) VALUES (?, 'generate')", (now - 45 * 86400.0,))
    conn.execute("INSERT INTO audit_log (ts, action) VALUES (?, 'precheck')", (now - 2 * 86400.0,))
    conn.commit()
    conn.close()

    before = inspect_db_stats(db_file)
    assert before["exists"] is True
    assert before["tables"]["used_nonces"] == 2
    assert before["tables"]["audit_log"] == 2

    res = run_maintenance(db_file, audit_retention_days=30, now_ts=now)
    assert res["ok"] is True
    assert res["pruned"]["used_nonces"] == 1
    assert res["pruned"]["audit_log"] == 1
    assert res["tables_after"]["used_nonces"] == 1
    assert res["tables_after"]["audit_log"] == 1


def test_run_maintenance_handles_missing_db(tmp_path):
    missing = str(tmp_path / "nope.db")
    assert inspect_db_stats(missing)["exists"] is False
    res = run_maintenance(missing)
    assert res["ok"] is False
    assert res["error"] == "DB_NOT_FOUND"
