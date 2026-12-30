"""AI upstream usage cost & duplicate/resume savings estimator for self-hosted operators."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import sqlite3
from typing import Any

DEFAULT_IMAGE_GEN_USD = 0.04
DEFAULT_VISION_USD = 0.003


def estimate_usage_cost(
    events: Iterable[Mapping[str, Any]],
    *,
    image_gen_usd: float = DEFAULT_IMAGE_GEN_USD,
    vision_usd: float = DEFAULT_VISION_USD,
) -> dict[str, Any]:
    """Summarize AI spend and estimated savings from audit events."""
    img_rate = max(0.0, float(image_gen_usd))
    vis_rate = max(0.0, float(vision_usd))

    counts = {
        "generate": 0,
        "precheck": 0,
        "describe": 0,
        "ingest_advisory": 0,
        "resume_reused": 0,
        "other": 0,
    }

    for ev in events:
        if not isinstance(ev, Mapping):
            continue
        action = str(ev.get("action") or "").strip().lower()
        status = str(ev.get("status") or "").strip().lower()
        if action in ("generate", "create_task", "recreate"):
            counts["generate"] += 1
        elif action == "precheck":
            counts["precheck"] += 1
        elif action == "describe":
            counts["describe"] += 1
        elif action == "ingest_check" and status == "advisory":
            counts["ingest_advisory"] += 1
        elif action == "resume" and status in ("succeeded", "done", "reused", "ok"):
            counts["resume_reused"] += 1
        else:
            counts["other"] += 1

    image_spend = round(counts["generate"] * img_rate, 4)
    vision_spend = round((counts["precheck"] + counts["describe"]) * vis_rate, 4)
    total_spend = round(image_spend + vision_spend, 4)
    avoided_generations = counts["ingest_advisory"] + counts["resume_reused"]
    estimated_savings = round(avoided_generations * img_rate, 4)
    gross_potential = total_spend + estimated_savings
    savings_pct = round((estimated_savings / gross_potential) * 100.0, 1) if gross_potential > 0 else 0.0

    return {
        "counts": counts,
        "unit_rates_usd": {
            "image_gen": img_rate,
            "vision": vis_rate,
        },
        "estimated_spend_usd": {
            "image_gen": image_spend,
            "vision": vision_spend,
            "total": total_spend,
        },
        "estimated_savings_usd": estimated_savings,
        "avoided_generations": avoided_generations,
        "savings_pct": savings_pct,
    }


def summarize_db_cost(
    db_path: str,
    *,
    limit: int = 1000,
    image_gen_usd: float = DEFAULT_IMAGE_GEN_USD,
    vision_usd: float = DEFAULT_VISION_USD,
) -> dict[str, Any]:
    """Read recent audit_log entries from SQLite and return cost & savings summary."""
    events: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT action, status FROM audit_log ORDER BY ts DESC LIMIT ?",
                (max(1, min(10000, int(limit))),),
            ).fetchall()
            events = [{"action": r["action"], "status": r["status"]} for r in rows]
        finally:
            conn.close()
    except sqlite3.Error:
        events = []
    return estimate_usage_cost(events, image_gen_usd=image_gen_usd, vision_usd=vision_usd)
