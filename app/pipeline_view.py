"""Pipeline state formatting and precheck evaluation helpers extracted from app.main."""
from __future__ import annotations

import json
from typing import Any, Optional


def precheck_passed(row: Optional[dict[str, Any]]) -> bool:
    if not row or row.get("error_code") == "SAFETY_REJECTED":
        return False
    raw = row.get("precheck")
    if not raw:
        return False
    try:
        parsed = json.loads(raw)
    except Exception:
        return False
    if not isinstance(parsed, dict):
        return False
    if isinstance(parsed.get("safety_check"), dict):
        return parsed["safety_check"].get("allow") is True
    return parsed.get("allow") is True


def pipeline_view(row: dict[str, Any]) -> dict[str, Any]:
    def load(value: Optional[str]):
        return json.loads(value) if value else None

    return {
        "itemId": row["item_id"],
        "stage": row["stage"],
        "imageUrl": row["image_url"],
        "precheck": load(row["precheck"]),
        "taskKey": row["task_key"],
        "describe": load(row["describe"]),
        "errorCode": row["error_code"],
    }
