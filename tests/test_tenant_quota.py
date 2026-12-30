"""Unit tests for app.tenant_quota tiered quota policy engine."""
from __future__ import annotations

from app.tenant_quota import (
    TIER_POLICIES,
    evaluate_tenant_budget,
    get_tier_policy,
    parse_tier_overrides,
)


def test_parse_tier_overrides_and_policy_resolution():
    overrides = parse_tier_overrides("user_a:enterprise, user_b:free, badentry, user_c:invalid")
    assert overrides == {"user_a": "enterprise", "user_b": "free"}

    assert get_tier_policy("user_a", overrides=overrides).tier == "enterprise"
    assert get_tier_policy("user_b", overrides=overrides).tier == "free"
    assert get_tier_policy("user_unknown", default_tier="pro", overrides=overrides).tier == "pro"
    assert get_tier_policy("user_unknown", default_tier="unknown_tier").tier == "pro"


def test_evaluate_tenant_budget_computes_remaining_and_upgrade_recommendation():
    free = TIER_POLICIES["free"]
    near_cap = evaluate_tenant_budget(free, daily_gen_used=18, daily_vision_used=10)
    assert near_cap["daily_gen"]["remaining"] == 2
    assert near_cap["daily_gen"]["usage_pct"] == 90.0
    assert near_cap["upgrade_recommended"] is True

    ent = TIER_POLICIES["enterprise"]
    ent_budget = evaluate_tenant_budget(ent, daily_gen_used=950, daily_vision_used=500)
    assert ent_budget["upgrade_recommended"] is False
    assert ent_budget["daily_gen"]["exhausted"] is False
