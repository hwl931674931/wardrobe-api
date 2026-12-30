"""Unit tests for app.error_analytics SQLite audit error-code aggregator."""
from __future__ import annotations

import sqlite3

from app.error_analytics import analyze_db_errors, summarize_error_codes


def test_summarize_error_codes_ranks_top_failures():
    rows = [
        {"status": "succeeded", "error_code": ""},
        {"status": "failed", "error_code": "SAFETY_REJECTED"},
        {"status": "failed", "error_code": "SAFETY_REJECTED"},
        {"status": "failed", "error_code": "RATE_LIMITED"},
        {"status": "rejected", "error_code": ""},
    ]
    res = summarize_error_codes(rows, top_n=2)
    assert res["total_events"] == 5
    assert res["failed_events"] == 4
    assert res["failure_rate_pct"] == 80.0
    assert res["top_errors"][0]["code"] == "SAFETY_REJECTED"
    assert res["top_errors"][0]["count"] == 2
    assert res["top_errors"][0]["share_of_failures_pct"] == 50.0


def test_analyze_db_errors_reads_sqlite_safely(tmp_path):
    db_file = str(tmp_path / "err.db")
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE audit_log (ts REAL, status TEXT, error_code TEXT)")
    conn.execute("INSERT INTO audit_log VALUES (1.0, 'succeeded', '')")
    conn.execute("INSERT INTO audit_log VALUES (2.0, 'failed', 'SSRF_BLOCKED')")
    conn.commit()
    conn.close()

    res = analyze_db_errors(db_file)
    assert res["total_events"] == 2
    assert res["failed_events"] == 1
    assert res["top_errors"][0]["code"] == "SSRF_BLOCKED"
