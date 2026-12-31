"""Mini Program & relay client backward-compatible API contract verifier CLI."""
from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
import json
import sys
from typing import Any

from fastapi import FastAPI

REQUIRED_RELAY_CONTRACT: tuple[tuple[str, str], ...] = (
    ("POST", "/v1/wardrobe/precheck"),
    ("POST", "/v1/wardrobe/describe"),
    ("POST", "/v1/wardrobe/transparent-tasks"),
    ("POST", "/v1/wardrobe/transparent-tasks/recreate"),
    ("GET", "/v1/wardrobe/transparent-tasks/{task_key}"),
    ("GET", "/v1/wardrobe/transparent-tasks/{task_key}/download"),
    ("POST", "/v1/wardrobe/items/{item_id}/resume"),
    ("POST", "/v1/wardrobe/ingest-check"),
    ("POST", "/v1/wardrobe/batch-ingest-check"),
    ("POST", "/v1/wardrobe/taste-rank"),
)


def verify_client_contract(
    openapi_schema: Mapping[str, Any],
    *,
    required_endpoints: Sequence[tuple[str, str]] = REQUIRED_RELAY_CONTRACT,
) -> dict[str, Any]:
    """Check that every expected Mini Program relay endpoint & auth header exists."""
    raw_paths = openapi_schema.get("paths")
    paths: Mapping[str, Any] = raw_paths if isinstance(raw_paths, Mapping) else {}

    missing_endpoints: list[str] = []
    missing_auth_headers: list[str] = []
    verified_endpoints: list[str] = []

    for method, path in required_endpoints:
        method_lower = method.lower()
        route_spec = paths.get(path)
        if not isinstance(route_spec, Mapping) or method_lower not in route_spec:
            missing_endpoints.append(f"{method} {path}")
            continue

        op_spec = route_spec.get(method_lower)
        params = op_spec.get("parameters", []) if isinstance(op_spec, Mapping) else []
        header_names = {
            str(p.get("name") or "").lower()
            for p in params
            if isinstance(p, Mapping) and str(p.get("in") or "").lower() == "header"
        }
        if "authorization" not in header_names or "user_hash" not in header_names:
            missing_auth_headers.append(f"{method} {path}")
        else:
            verified_endpoints.append(f"{method} {path}")

    compatible = len(missing_endpoints) == 0 and len(missing_auth_headers) == 0
    return {
        "compatible": compatible,
        "required_count": len(required_endpoints),
        "verified_count": len(verified_endpoints),
        "missing_endpoints": missing_endpoints,
        "missing_auth_headers": missing_auth_headers,
    }


def verify_app_contract(app: FastAPI) -> dict[str, Any]:
    """Generate OpenAPI schema from FastAPI app and validate relay contract."""
    return verify_client_contract(app.openapi())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify Mini Program relay API contract compatibility against wardrobe-api OpenAPI schema."
    )
    parser.parse_args(argv)

    from .main import app

    report = verify_app_contract(app)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["compatible"] else 1


if __name__ == "__main__":
    sys.exit(main())
