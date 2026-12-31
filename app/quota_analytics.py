"""Daily quota saturation and heavy-user utilization inspector over SQLite daily_quota."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import datetime
import sqlite3
from typing import Any


def _mask_user_hash(user_hash: str) -> str:
    clean = str(user_hash or "").strip()
    if len(clean) <= 8:
        return clean or "anon"
    return f"{clean[:8]}..."


def evaluate_quota_utilization(
    rows: Iterable[Mapping[str, Any]],
    *,
    day: str | None = None,
    daily_limit: int = 20,
    near_limit_ratio: float = 0.8,
) -> dict[str, Any]:
    """Compute daily quota saturation, near-cap user counts, and masked top consumers."""
    target_day = day or datetime.date.today().isoformat()
    limit = max(1, int(daily_limit))
    near_threshold = max(1, int(round(limit * max(0.1, min(1.0, float(near_limit_ratio))))))

    day_entries: list[tuple[str, int]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        row_day = str(row.get("day") or "").strip()
        if row_day and row_day != target_day:
            continue
        used = max(0, int(row.get("used") or 0))
        user_hash = str(row.get("user_hash") or "").strip()
        day_entries.append((user_hash, used))

    active_users = len(day_entries)
    total_used = sum(used for _, used in day_entries)
    at_cap_users = sum(1 for _, used in day_entries if used >= limit)
    near_cap_users = sum(1 for _, used in day_entries if used >= near_threshold)
    avg_used = round(total_used / active_users, 2) if active_users > 0 else 0.0
    max_used = max((used for _, used in day_entries), default=0)

    saturation_pct = (
        round((near_cap_users / active_users) * 100.0, 1)
        if active_users > 0
        else 0.0
    )

    top_users = [
        {
            "user_hash_prefix": _mask_user_hash(uh),
            "used": used,
            "utilization_pct": round(min(999.0, (used / limit) * 100.0), 1),
        }
        for uh, used in sorted(day_entries, key=lambda pair: pair[1], reverse=True)[:5]
    ]

    status = "high_saturation" if (at_cap_users > 0 and saturation_pct >= 25.0) else "healthy"
    recommendations: list[str] = []
    if status == "high_saturation":
        recommendations.append(
            "Consider raising DAILY_QUOTA or assigning heavy tenants to the 'pro' tier via TENANT_TIER_OVERRIDES."
        )
    elif at_cap_users > 0:
        recommendations.append(
            "Some users hit daily quota; monitor /health/cost-summary and consider tier overrides."
        )

    return {
        "day": target_day,
        "status": status,
        "healthy": status == "healthy",
        "daily_limit": limit,
        "active_users": active_users,
        "total_used": total_used,
        "avg_used_per_user": avg_used,
        "max_used_per_user": max_used,
        "near_cap_users": near_cap_users,
        "at_cap_users": at_cap_users,
        "saturation_pct": saturation_pct,
        "top_consumers": top_users,
        "recommendations": recommendations,
    }


def inspect_daily_quotas(
    db_path: str,
    *,
    day: str | None = None,
    daily_limit: int = 20,
) -> dict[str, Any]:
    """Query SQLite daily_quota for the requested UTC/local ISO day and summarize saturation."""
    target_day = day or datetime.date.today().isoformat()
    rows: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            fetched = conn.execute(
                "SELECT user_hash, day, used FROM daily_quota WHERE day = ? ORDER BY used DESC LIMIT 5000",
                (target_day,),
            ).fetchall()
            rows = [dict(r) for r in fetched]
        finally:
            conn.close()
    except sqlite3.Error:
        rows = []
    return evaluate_quota_utilization(rows, day=target_day, daily_limit=daily_limit)
