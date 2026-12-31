"""Zero-mutation data-retention policy simulator & privacy-minimization estimator CLI."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
import sqlite3
import sys
import time
from typing import Any

from . import config


@dataclass(frozen=True)
class RetentionPolicy:
    """Retention windows (in days / hours) for SQLite operational tables."""

    task_days: float = 7.0
    audit_days: float = 30.0
    pipeline_days: float = 14.0
    rate_hit_hours: float = 24.0


def inspect_retention_db(
    db_path: str,
    *,
    policy: RetentionPolicy | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Estimate purgeable rows and reclaimable BLOB bytes without mutating the database."""
    pol = policy or RetentionPolicy()
    now = time.time() if now_ts is None else float(now_ts)

    task_cutoff = now - max(0.1, pol.task_days) * 86400.0
    audit_cutoff = now - max(0.1, pol.audit_days) * 86400.0
    pipeline_cutoff = now - max(0.1, pol.pipeline_days) * 86400.0
    rate_cutoff = now - max(0.1, pol.rate_hit_hours) * 3600.0

    result: dict[str, Any] = {
        "db_path": db_path,
        "exists": os.path.isfile(db_path),
        "policy": {
            "task_days": pol.task_days,
            "audit_days": pol.audit_days,
            "pipeline_days": pol.pipeline_days,
            "rate_hit_hours": pol.rate_hit_hours,
        },
        "eligible_rows": {
            "tasks": 0,
            "audit_log": 0,
            "used_nonce": 0,
            "rate_hit": 0,
            "pipeline": 0,
        },
        "reclaimable_blob_bytes": 0,
        "total_eligible_rows": 0,
        "compliant": True,
    }

    if not result["exists"]:
        return result

    try:
        conn = sqlite3.connect(db_path)
        try:
            tables = {
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "tasks" in tables:
                row = conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(LENGTH(result_png)), 0) "
                    "FROM tasks WHERE created_at < ? AND status IN ('succeeded', 'failed')",
                    (task_cutoff,),
                ).fetchone()
                if row:
                    result["eligible_rows"]["tasks"] = int(row[0] or 0)
                    result["reclaimable_blob_bytes"] = int(row[1] or 0)
            if "audit_log" in tables:
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM audit_log WHERE ts < ?", (audit_cutoff,)
                ).fetchone()
                result["eligible_rows"]["audit_log"] = int(cnt[0] or 0) if cnt else 0
            if "used_nonce" in tables:
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM used_nonce WHERE exp < ?", (now,)
                ).fetchone()
                result["eligible_rows"]["used_nonce"] = int(cnt[0] or 0) if cnt else 0
            if "rate_hit" in tables:
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM rate_hit WHERE ts < ?", (rate_cutoff,)
                ).fetchone()
                result["eligible_rows"]["rate_hit"] = int(cnt[0] or 0) if cnt else 0
            if "pipeline" in tables:
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM pipeline WHERE updated_at < ? AND stage IN ('done', 'failed')",
                    (pipeline_cutoff,),
                ).fetchone()
                result["eligible_rows"]["pipeline"] = int(cnt[0] or 0) if cnt else 0
        finally:
            conn.close()
    except sqlite3.Error as exc:
        result["error"] = f"SQLITE_ERROR: {exc}"
        result["compliant"] = False
        return result

    total_eligible = sum(int(v) for v in result["eligible_rows"].values())
    result["total_eligible_rows"] = total_eligible
    result["compliant"] = total_eligible == 0
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Simulate data-retention cleanup across wardrobe-api SQLite tables (read-only)."
    )
    parser.add_argument(
        "--db",
        default=os.path.join(config.DATA_DIR, "wardrobe.db"),
        help="Path to SQLite database",
    )
    parser.add_argument("--task-days", type=float, default=7.0)
    parser.add_argument("--audit-days", type=float, default=30.0)
    parser.add_argument("--pipeline-days", type=float, default=14.0)
    parser.add_argument("--rate-hit-hours", type=float, default=24.0)
    args = parser.parse_args(argv)

    pol = RetentionPolicy(
        task_days=args.task_days,
        audit_days=args.audit_days,
        pipeline_days=args.pipeline_days,
        rate_hit_hours=args.rate_hit_hours,
    )
    report = inspect_retention_db(args.db, policy=pol)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
