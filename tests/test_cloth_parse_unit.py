"""Focused unit tests for app.cloth_parse normalization and fail-closed safety."""
from __future__ import annotations

from app.cloth_parse import normalize_cloth, normalize_safety, parse_model_json


def test_normalize_safety_fails_closed_on_missing_or_ambiguous_input():
    assert normalize_safety(None)["allow"] is False
    assert normalize_safety({})["allow"] is False
    assert normalize_safety({"allow": False})["allow"] is False
    assert normalize_safety({"allow": "false"})["allow"] is False
    assert normalize_safety({"allow": True})["allow"] is True


def test_normalize_cloth_handles_categories_and_markdown_fenced_json():
    parsed = parse_model_json('```json\n{"safety_check":{"allow":true},"cloth":{"category":"外套","sub_category":"风衣","colors":["卡其"]}}\n```')
    assert parsed["safety_check"]["allow"] is True
    cloth = normalize_cloth(parsed["cloth"])
    assert cloth["category"] == "外套"
    assert cloth["sub_category"] == "风衣"
    assert isinstance(cloth["temperature"], list)
