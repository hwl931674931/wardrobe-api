"""Deterministic, secret-free service release & API capability manifest CLI."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute

from . import config


def build_release_manifest(app: FastAPI) -> dict[str, Any]:
    """Build a reproducible manifest of API routes, health probes, and security flags."""
    v1_routes: list[str] = []
    health_routes: list[str] = []
    all_routes: list[str] = []

    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        methods = ",".join(sorted(m for m in (route.methods or set()) if m != "HEAD"))
        sig = f"{methods} {route.path}"
        all_routes.append(sig)
        if route.path.startswith("/v1/"):
            v1_routes.append(sig)
        elif route.path.startswith("/health"):
            health_routes.append(sig)

    all_routes.sort()
    v1_routes.sort()
    health_routes.sort()

    route_fingerprint = hashlib.sha256("\n".join(all_routes).encode("utf-8")).hexdigest()

    security_controls = {
        "hmac_key_rotation_ready": bool(getattr(config, "RELAY_SIGNING_SECRET_PREVIOUS", "")),
        "metrics_auth_enforced": bool(str(getattr(config, "METRICS_TOKEN", "") or "").strip()),
        "hsts_enabled": bool(getattr(config, "ENABLE_HSTS", False)),
        "redis_multiworker_configured": bool(
            str(getattr(config, "REDIS_URL", "") or getattr(config, "REDIS_HOST", "") or "").strip()
        ),
        "one_time_download": bool(getattr(config, "ONE_TIME_DOWNLOAD", False)),
    }

    return {
        "service": str(getattr(app, "title", "wardrobe-api")),
        "version": str(getattr(app, "version", "0.0.0")),
        "python_version": platform.python_version(),
        "total_routes": len(all_routes),
        "v1_route_count": len(v1_routes),
        "health_route_count": len(health_routes),
        "route_surface_sha256": route_fingerprint,
        "v1_routes": v1_routes,
        "health_routes": health_routes,
        "security_controls": security_controls,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Emit a reproducible, secret-free API capability manifest for wardrobe-api."
    )
    parser.add_argument(
        "--min-v1-routes",
        type=int,
        default=1,
        help="Fail with exit code 1 if fewer than N /v1/* routes are registered",
    )
    args = parser.parse_args(argv)

    from .main import app

    manifest = build_release_manifest(app)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    if manifest["v1_route_count"] < max(0, int(args.min_v1_routes)):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
