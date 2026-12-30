"""Zero-network vision circuit-breaker & multi-channel failover drill CLI."""
from __future__ import annotations

import json
from typing import Any

from .circuit_breaker import ChannelCircuitBreaker


def run_failover_drill(
    *,
    failure_threshold: int = 3,
    cooldown_seconds: float = 60.0,
) -> dict[str, Any]:
    """Simulate primary channel outage -> OPEN -> fallback routing -> HALF_OPEN recovery."""
    now = [1000.0]

    def clock() -> float:
        return now[0]

    cb = ChannelCircuitBreaker(
        failure_threshold=failure_threshold,
        cooldown_seconds=cooldown_seconds,
        clock=clock,
    )
    timeline: list[dict[str, Any]] = []

    for step in range(1, failure_threshold + 1):
        st = cb.record_failure("openai")
        timeline.append({"step": f"primary_fail_{step}", "openai_state": st, "allow_openai": cb.allow_request("openai")})

    fallback_active = (not cb.allow_request("openai")) and cb.allow_request("gemini")
    timeline.append({"step": "failover_to_gemini", "fallback_active": fallback_active})

    now[0] += cooldown_seconds + 1.0
    half_open_state = cb.state("openai")
    timeline.append({"step": "cooldown_elapsed", "openai_state": half_open_state, "allow_openai": cb.allow_request("openai")})

    cb.record_success("openai")
    recovered_state = cb.state("openai")
    timeline.append({"step": "primary_recovered", "openai_state": recovered_state})

    passed = fallback_active and half_open_state == "half_open" and recovered_state == "closed"
    return {
        "ok": passed,
        "failure_threshold": failure_threshold,
        "cooldown_seconds": cooldown_seconds,
        "fallback_verified": fallback_active,
        "half_open_verified": half_open_state == "half_open",
        "recovery_verified": recovered_state == "closed",
        "timeline": timeline,
    }


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    _ = argv
    report = run_failover_drill()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
