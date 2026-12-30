"""Offline OpenAPI 3.1 schema exporter and /v1/* auth-header surface auditor."""
from __future__ import annotations

import json
import sys
from typing import Any

from fastapi import FastAPI


def export_openapi_schema(app: FastAPI) -> dict[str, Any]:
    """Generate the OpenAPI schema dictionary from a FastAPI application without starting uvicorn."""
    return dict(app.openapi())


def audit_openapi_security_surface(schema: dict[str, Any]) -> dict[str, Any]:
    """Verify every /v1/* business endpoint declares authorization and user_hash header parameters."""
    raw_paths = schema.get("paths")
    paths: dict[str, Any] = raw_paths if isinstance(raw_paths, dict) else {}
    v1_routes: list[str] = []
    findings: list[str] = []

    for path_str, methods in sorted(paths.items()):
        if not isinstance(methods, dict):
            continue
        for method, spec in sorted(methods.items()):
            if method.lower() not in ("get", "post", "put", "patch", "delete"):
                continue
            route_key = f"{method.upper()} {path_str}"
            if not path_str.startswith("/v1/"):
                continue
            v1_routes.append(route_key)
            params = spec.get("parameters") if isinstance(spec, dict) else []
            header_names = {
                str(p.get("name") or "").lower()
                for p in (params or [])
                if isinstance(p, dict) and str(p.get("in") or "").lower() == "header"
            }
            if "authorization" not in header_names:
                findings.append(f"{route_key} missing required Authorization header declaration")
            if "user_hash" not in header_names:
                findings.append(f"{route_key} missing required user_hash header declaration")

    return {
        "ok": len(findings) == 0 and len(v1_routes) > 0,
        "v1_route_count": len(v1_routes),
        "v1_routes": v1_routes,
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    from app.main import app as fastapi_app

    args = list(sys.argv[1:] if argv is None else argv)
    schema = export_openapi_schema(fastapi_app)
    if "--audit" in args:
        report = audit_openapi_security_surface(schema)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    print(json.dumps(schema, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
