"""SQLite WAL checkpoint, expired row pruning, and storage size maintenance CLI."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from typing import Any


def inspect_db_stats(db_path: str) -> dict[str, Any]:
    """Return non-secret table row counts and file sizes for a wardrobe-api SQLite DB."""
    if not os.path.exists(db_path):
        return {"exists": False, "size_bytes": 0, "tables": {}}

    size_bytes = os.path.getsize(db_path)
    wal_path = f"{db_path}-wal"
    wal_bytes = os.path.getsize(wal_path) if os.path.exists(wal_path) else 0

    tables: dict[str, int] = {}
    conn = sqlite3.connect(db_path)
    try:
        names = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        for tbl in sorted(names):
            cur = conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()
            tables[tbl] = int(cur[0]) if cur else 0
    finally:
        conn.close()

    return {
        "exists": True,
        "size_bytes": size_bytes,
        "wal_bytes": wal_bytes,
        "tables": tables,
    }


def run_maintenance(
    db_path: str,
    *,
    audit_retention_days: int = 30,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Prune expired nonces and old audit rows, then truncate the WAL file safely."""
    if not os.path.exists(db_path):
        return {"ok": False, "error": "DB_NOT_FOUND", "pruned": {}}

    now = time.time() if now_ts is None else float(now_ts)
    audit_cutoff = now - max(1, int(audit_retention_days)) * 86400.0
    before = inspect_db_stats(db_path)
    pruned: dict[str, int] = {}

    conn = sqlite3.connect(db_path)
    try:
        existing_tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "used_nonces" in existing_tables:
            cur = conn.execute("DELETE FROM used_nonces WHERE exp < ?", (now,))
            pruned["used_nonces"] = max(0, int(cur.rowcount or 0))
        if "audit_log" in existing_tables:
            cur = conn.execute("DELETE FROM audit_log WHERE ts < ?", (audit_cutoff,))
            pruned["audit_log"] = max(0, int(cur.rowcount or 0))
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA optimize")
    finally:
        conn.close()

    after = inspect_db_stats(db_path)
    return {
        "ok": True,
        "pruned": pruned,
        "before_size_bytes": before["size_bytes"] + before.get("wal_bytes", 0),
        "after_size_bytes": after["size_bytes"] + after.get("wal_bytes", 0),
        "tables_after": after["tables"],
    }


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    args = list(sys.argv[1:] if argv is None else argv)
    db_path = "/app/data/wardrobe.db"
    days = 30
    for idx, arg in enumerate(args):
        if arg == "--db" and idx + 1 < len(args):
            db_path = args[idx + 1]
        elif arg == "--audit-days" and idx + 1 < len(args):
            days = int(args[idx + 1])
    report = run_maintenance(db_path, audit_retention_days=days)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
