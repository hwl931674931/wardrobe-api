"""Audit log error-code distribution and Top-N failure root-cause analyzer CLI."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import json
import sqlite3
import sys
from typing import Any


def summarize_error_codes(
    rows: Iterable[Mapping[str, Any]],
    *,
    top_n: int = 10,
) -> dict[str, Any]:
    """Aggregate failure counts and percentages by error_code across audit rows."""
    total = 0
    failed = 0
    counts: dict[str, int] = {}

    for row in rows:
        if not isinstance(row, Mapping):
            continue
        total += 1
        status = str(row.get("status") or "").strip().lower()
        code = str(row.get("error_code") or "").strip().upper()
        is_fail = bool(code) or status in ("failed", "error", "rejected", "blocked")
        if is_fail:
            failed += 1
            bucket = code or (status.upper() if status else "UNKNOWN_ERROR")
            counts[bucket] = counts.get(bucket, 0) + 1

    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[: max(1, int(top_n))]
    top_errors = [
        {
            "code": code,
            "count": count,
            "share_of_failures_pct": round((count / failed) * 100.0, 1) if failed > 0 else 0.0,
        }
        for code, count in ranked
    ]

    return {
        "total_events": total,
        "failed_events": failed,
        "failure_rate_pct": round((failed / total) * 100.0, 2) if total > 0 else 0.0,
        "top_errors": top_errors,
    }


def analyze_db_errors(db_path: str, *, limit: int = 2000, top_n: int = 10) -> dict[str, Any]:
    """Query recent audit_log entries from SQLite and return Top-N error code breakdown."""
    rows: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            fetched = conn.execute(
                "SELECT status, error_code FROM audit_log ORDER BY ts DESC LIMIT ?",
                (max(1, min(20000, int(limit))),),
            ).fetchall()
            rows = [dict(r) for r in fetched]
        finally:
            conn.close()
    except sqlite3.Error:
        rows = []
    return summarize_error_codes(rows, top_n=top_n)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    args = list(sys.argv[1:] if argv is None else argv)
    db_path = "/app/data/wardrobe.db"
    for idx, arg in enumerate(args):
        if arg == "--db" and idx + 1 < len(args):
            db_path = args[idx + 1]
    print(json.dumps(analyze_db_errors(db_path), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
