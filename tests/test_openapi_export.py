"""Unit tests for app.openapi_export offline schema export and /v1/* auth surface audit."""
from __future__ import annotations

from app.main import app
from app.openapi_export import audit_openapi_security_surface, export_openapi_schema


def test_openapi_export_audits_all_v1_routes_declare_auth_and_user_hash():
    schema = export_openapi_schema(app)
    assert schema.get("openapi", "").startswith("3.")
    assert "paths" in schema

    audit = audit_openapi_security_surface(schema)
    assert audit["ok"] is True, f"Unexpected OpenAPI security findings: {audit['findings']}"
    assert audit["v1_route_count"] >= 9
    assert audit["findings"] == []


def test_audit_openapi_security_surface_catches_unauthenticated_v1_route():
    fake = {
        "paths": {
            "/v1/wardrobe/leaky": {
                "post": {
                    "parameters": [{"name": "authorization", "in": "header"}]
                }
            }
        }
    }
    audit = audit_openapi_security_surface(fake)
    assert audit["ok"] is False
    assert any("user_hash" in f for f in audit["findings"])
