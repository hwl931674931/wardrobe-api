"""Unit tests for app.pipeline_view helpers."""
from __future__ import annotations

import json

from app.pipeline_view import pipeline_view, precheck_passed


def test_precheck_passed_handles_nested_legacy_and_rejected_rows():
    assert precheck_passed(None) is False
    assert precheck_passed({"error_code": "SAFETY_REJECTED", "precheck": '{"allow": true}'}) is False
    assert precheck_passed({"precheck": "not-json"}) is False
    assert precheck_passed({"precheck": json.dumps({"safety_check": {"allow": True}})}) is True
    assert precheck_passed({"precheck": json.dumps({"safety_check": {"allow": False}})}) is False
    assert precheck_passed({"precheck": json.dumps({"allow": True})}) is True


def test_pipeline_view_parses_json_columns_safely():
    row = {
        "item_id": "item-1",
        "stage": "generate",
        "image_url": "https://api.example.com/v1/a.jpg",
        "precheck": json.dumps({"allow": True}),
        "task_key": "k" * 64,
        "describe": json.dumps({"category": "tops"}),
        "error_code": None,
    }
    view = pipeline_view(row)
    assert view["itemId"] == "item-1"
    assert view["precheck"] == {"allow": True}
    assert view["describe"] == {"category": "tops"}
    assert view["errorCode"] is None
