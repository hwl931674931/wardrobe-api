"""Privacy-safe sanitized audit log exporter (`python -m app.audit_export`)."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import sys
from typing import Any


def mask_ip(ip_addr: str | None) -> str:
    raw = str(ip_addr or "").strip()
    if not raw:
        return ""
    if "." in raw:
        parts = raw.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.{parts[2]}.0"
    if ":" in raw:
        return raw.split(":")[0] + "::"
    return "masked"


def export_audit_rows(
    db_path: str,
    *,
    fmt: str = "jsonl",
    limit: int = 200,
) -> str:
    """Export recent audit_log entries from SQLite with client IPs privacy-masked."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT ts, action, user_hash, item_id, task_key, client_ip, provider, status, error_code, elapsed_ms "
            "FROM audit_log ORDER BY ts DESC LIMIT ?",
            (max(1, min(5000, int(limit))),),
        ).fetchall()
    finally:
        conn.close()

    sanitized: list[dict[str, Any]] = []
    for row in rows:
        sanitized.append(
            {
                "ts": row["ts"],
                "action": row["action"] or "",
                "user_hash": (row["user_hash"] or "")[:12],
                "item_id": row["item_id"] or "",
                "task_key": (row["task_key"] or "")[:12],
                "client_ip": mask_ip(row["client_ip"]),
                "provider": row["provider"] or "",
                "status": row["status"] or "",
                "error_code": row["error_code"] or "",
                "elapsed_ms": row["elapsed_ms"] or 0,
            }
        )

    if str(fmt).strip().lower() == "csv":
        buf = io.StringIO()
        fields = ["ts", "action", "user_hash", "item_id", "task_key", "client_ip", "provider", "status", "error_code", "elapsed_ms"]
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        writer.writerows(sanitized)
        return buf.getvalue()

    return "\n".join(json.dumps(item, ensure_ascii=False) for item in sanitized) + ("\n" if sanitized else "")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    db_path = "/app/data/wardrobe.db"
    fmt = "jsonl"
    limit = 200
    for idx, arg in enumerate(args):
        if arg == "--db" and idx + 1 < len(args):
            db_path = args[idx + 1]
        elif arg == "--format" and idx + 1 < len(args):
            fmt = args[idx + 1]
        elif arg == "--limit" and idx + 1 < len(args):
            limit = int(args[idx + 1])
    print(export_audit_rows(db_path, fmt=fmt, limit=limit), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
