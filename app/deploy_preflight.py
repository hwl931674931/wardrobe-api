"""Unified production deployment preflight CLI (`python -m app.deploy_preflight`)."""
from __future__ import annotations

from collections.abc import Mapping
import json
import sys
from typing import Any

from fastapi import FastAPI

from .bench_local import run_local_benchmarks
from .readiness import evaluate_readiness
from .security_report import generate_security_report


def run_deploy_preflight(
    app: FastAPI,
    env: Mapping[str, str] | None = None,
    *,
    include_bench: bool = False,
) -> dict[str, Any]:
    """Run readiness, security compliance, and optional CPU micro-benchmarks before rollout."""
    readiness = evaluate_readiness(env)
    security = generate_security_report(app, env)
    benchmarks = run_local_benchmarks(iterations=2) if include_bench else []

    ready_to_deploy = bool(readiness.get("ready")) and bool(security.get("doctor_ok")) and bool(security.get("openapi_auth_ok"))
    verdict = "READY" if ready_to_deploy else "BLOCKED"

    return {
        "verdict": verdict,
        "ready_to_deploy": ready_to_deploy,
        "version": str(readiness.get("version") or "1.6.0"),
        "security_grade": str(security.get("grade") or "C"),
        "provider": str(readiness.get("provider") or "arcai"),
        "v1_route_count": int(security.get("v1_route_count") or 0),
        "warning_count": int(security.get("warning_count") or 0),
        "warnings": list(security.get("warnings") or []),
        "checks": dict(readiness.get("checks") or {}),
        "benchmarks": benchmarks,
    }


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    from app.main import app as fastapi_app

    args = list(sys.argv[1:] if argv is None else argv)
    include_bench = "--with-bench" in args
    as_json = "--json" in args
    report = run_deploy_preflight(fastapi_app, include_bench=include_bench)
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"Deploy Preflight: {report['verdict']} | v{report['version']} | "
            f"Grade {report['security_grade']} | Warnings={report['warning_count']}"
        )
        for w in report["warnings"]:
            print(f"  WARN: {w}")
        for b in report["benchmarks"]:
            print(f"  BENCH {b['name']}: avg={b['avg_ms']}ms p95={b['p95_ms']}ms")
    return 0 if report["ready_to_deploy"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
