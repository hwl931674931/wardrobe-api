"""Pure quota policy and Retry-After calculation helpers."""
from __future__ import annotations

import math
from typing import Any


def evaluate_daily_quota(used_today: int, daily_limit: int) -> dict[str, Any]:
    limit = max(0, int(daily_limit))
    used = max(0, int(used_today))
    if limit == 0:
        return {"allowed": True, "unlimited": True, "used": used, "remaining": None}
    remaining = max(0, limit - used)
    return {
        "allowed": used < limit,
        "unlimited": False,
        "used": used,
        "limit": limit,
        "remaining": remaining,
    }


def compute_retry_after_seconds(window_seconds: float, oldest_hit_age_seconds: float) -> int:
    remaining = float(window_seconds) - max(0.0, float(oldest_hit_age_seconds))
    return max(1, int(math.ceil(remaining)))
