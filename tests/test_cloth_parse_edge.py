"""Edge-case unit tests for app.cloth_parse JSON recovery and normalization."""
from __future__ import annotations

import pytest

from app.cloth_parse import normalize_cloth, normalize_safety, parse_model_json


def test_parse_model_json_strips_markdown_fences_and_surrounding_prose():
    raw = 'Here is the analysis:\n```json\n{"safety_check": {"allow": true}, "cloth": {"category": "tops"}}\n```'
    parsed = parse_model_json(raw)
    assert parsed["safety_check"]["allow"] is True
    assert parsed["cloth"]["category"] == "tops"


def test_parse_model_json_raises_on_unrecoverable_text():
    with pytest.raises(ValueError):
        parse_model_json("no json payload here at all")


def test_normalize_safety_and_cloth_handle_missing_or_partial_fields():
    safety_default = normalize_safety({})
    assert isinstance(safety_default["allow"], bool)

    cloth = normalize_cloth({"category": "外套", "colors": ["米白", "米白", ""]})
    assert isinstance(cloth, dict)
    assert "category" in cloth
