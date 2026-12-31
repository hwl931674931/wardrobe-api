"""Tests for Mini Program relay client API contract compatibility verifier CLI."""
from __future__ import annotations

import json

from app import main
from app.client_sdk_check import (
    REQUIRED_RELAY_CONTRACT,
    main as cli_main,
    verify_app_contract,
    verify_client_contract,
)


def test_verify_app_contract_passes_current_fastapi_app(capsys) -> None:
    report = verify_app_contract(main.app)
    assert report["compatible"] is True
    assert report["verified_count"] == len(REQUIRED_RELAY_CONTRACT)
    assert report["missing_endpoints"] == []
    assert report["missing_auth_headers"] == []

    rc = cli_main([])
    assert rc == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["compatible"] is True


def test_verify_client_contract_flags_missing_route_and_missing_auth_header() -> None:
    broken_schema = {
        "paths": {
            "/v1/wardrobe/precheck": {
                "post": {
                    "parameters": [
                        {"name": "authorization", "in": "header"},
                    ]
                }
            }
        }
    }
    report = verify_client_contract(
        broken_schema,
        required_endpoints=[
            ("POST", "/v1/wardrobe/precheck"),
            ("POST", "/v1/wardrobe/describe"),
        ],
    )
    assert report["compatible"] is False
    assert report["missing_auth_headers"] == ["POST /v1/wardrobe/precheck"]
    assert report["missing_endpoints"] == ["POST /v1/wardrobe/describe"]
