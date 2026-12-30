"""Tiered tenant quota policy engine (free / pro / enterprise) for SaaS & commercial deployments."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TierPolicy:
    tier: str
    gen_per_min: int
    vision_per_min: int
    read_per_min: int
    daily_gen_quota: int
    daily_vision_quota: int
    max_batch_items: int


TIER_POLICIES: dict[str, TierPolicy] = {
    "free": TierPolicy(
        tier="free",
        gen_per_min=5,
        vision_per_min=10,
        read_per_min=30,
        daily_gen_quota=20,
        daily_vision_quota=60,
        max_batch_items=5,
    ),
    "pro": TierPolicy(
        tier="pro",
        gen_per_min=20,
        vision_per_min=30,
        read_per_min=60,
        daily_gen_quota=100,
        daily_vision_quota=300,
        max_batch_items=20,
    ),
    "enterprise": TierPolicy(
        tier="enterprise",
        gen_per_min=60,
        vision_per_min=120,
        read_per_min=240,
        daily_gen_quota=1000,
        daily_vision_quota=3000,
        max_batch_items=50,
    ),
}


def parse_tier_overrides(raw: str | None) -> dict[str, str]:
    """Parse comma-separated `user_hash:tier` override strings into a validated dict."""
    overrides: dict[str, str] = {}
    for entry in str(raw or "").split(","):
        pair = entry.strip()
        if ":" not in pair:
            continue
        user_key, tier_raw = pair.split(":", 1)
        clean_user = user_key.strip().lower()
        clean_tier = tier_raw.strip().lower()
        if clean_user and clean_tier in TIER_POLICIES:
            overrides[clean_user] = clean_tier
    return overrides


def get_tier_policy(
    user_hash: str | None = None,
    *,
    default_tier: str = "pro",
    overrides: Mapping[str, str] | None = None,
) -> TierPolicy:
    """Resolve effective TierPolicy for a user_hash with safe fallback to pro."""
    norm_default = str(default_tier or "pro").strip().lower()
    fallback = TIER_POLICIES.get(norm_default, TIER_POLICIES["pro"])
    clean_user = str(user_hash or "").strip().lower()
    if clean_user and overrides and clean_user in overrides:
        chosen = str(overrides[clean_user] or "").strip().lower()
        return TIER_POLICIES.get(chosen, fallback)
    return fallback


def evaluate_tenant_budget(
    policy: TierPolicy,
    *,
    daily_gen_used: int = 0,
    daily_vision_used: int = 0,
) -> dict[str, Any]:
    """Compute remaining daily quotas and upgrade advisory without exposing raw secrets."""
    gen_used = max(0, int(daily_gen_used))
    vis_used = max(0, int(daily_vision_used))
    gen_rem = max(0, policy.daily_gen_quota - gen_used)
    vis_rem = max(0, policy.daily_vision_quota - vis_used)
    gen_pct = round(min(100.0, (gen_used / max(1, policy.daily_gen_quota)) * 100.0), 1)
    vis_pct = round(min(100.0, (vis_used / max(1, policy.daily_vision_quota)) * 100.0), 1)

    return {
        "tier": policy.tier,
        "daily_gen": {
            "limit": policy.daily_gen_quota,
            "used": gen_used,
            "remaining": gen_rem,
            "usage_pct": gen_pct,
            "exhausted": gen_rem == 0,
        },
        "daily_vision": {
            "limit": policy.daily_vision_quota,
            "used": vis_used,
            "remaining": vis_rem,
            "usage_pct": vis_pct,
            "exhausted": vis_rem == 0,
        },
        "max_batch_items": policy.max_batch_items,
        "upgrade_recommended": policy.tier != "enterprise" and (gen_pct >= 85.0 or vis_pct >= 85.0),
    }
