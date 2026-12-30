"""Centralized sliding-window and daily quota decision evaluator with Retry-After hints."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    code: str
    retry_after_sec: int
    remaining: int


def evaluate_rate_decision(
    *,
    window_used: int,
    window_limit: int,
    daily_used: int = 0,
    daily_limit: int = 0,
    window_sec: int = 60,
    seconds_until_midnight: int = 3600,
) -> RateDecision:
    """Evaluate per-window and daily quota bounds into a deterministic RateDecision."""
    if window_limit > 0 and window_used >= window_limit:
        return RateDecision(
            allowed=False,
            code="RATE_LIMITED",
            retry_after_sec=max(1, int(window_sec)),
            remaining=0,
        )
    if daily_limit > 0 and daily_used >= daily_limit:
        return RateDecision(
            allowed=False,
            code="DAILY_QUOTA",
            retry_after_sec=max(60, int(seconds_until_midnight)),
            remaining=0,
        )
    rem_window = max(0, window_limit - window_used) if window_limit > 0 else 999999
    rem_daily = max(0, daily_limit - daily_used) if daily_limit > 0 else 999999
    return RateDecision(
        allowed=True,
        code="OK",
        retry_after_sec=0,
        remaining=min(rem_window, rem_daily),
    )
