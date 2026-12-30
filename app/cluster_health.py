"""Non-secret cluster & worker runtime health summary for single/multi-worker deployments."""
from __future__ import annotations

import time
from typing import Any

from . import config
from .circuit_breaker import vision_circuit_breaker
from .redis_store import redis_coordinator

_PROCESS_STARTED_AT = time.monotonic()


def collect_cluster_health(
    *,
    channels: tuple[str, ...] = ("openai", "gemini"),
    started_at: float | None = None,
) -> dict[str, Any]:
    """Return non-secret worker mode, Redis probe state, circuit breaker states, and uptime."""
    t0 = _PROCESS_STARTED_AT if started_at is None else float(started_at)
    uptime_sec = round(max(0.0, time.monotonic() - t0), 1)
    redis_enabled = bool(getattr(redis_coordinator, "enabled", False))
    redis_ok = False
    if redis_enabled:
        ping_fn = getattr(redis_coordinator, "ping", None)
        redis_ok = bool(ping_fn()) if callable(ping_fn) else True

    breaker_states = {ch: vision_circuit_breaker.state(ch) for ch in channels}
    degraded = (redis_enabled and not redis_ok) or all(st == "open" for st in breaker_states.values())

    return {
        "status": "degraded" if degraded else "ok",
        "mode": "multi-worker-redis" if redis_enabled else "single-worker-sqlite",
        "provider": str(getattr(config, "PROVIDER", "arcai") or "arcai"),
        "redis": {
            "enabled": redis_enabled,
            "connected": redis_ok,
        },
        "vision_breakers": breaker_states,
        "uptime_seconds": uptime_sec,
    }
