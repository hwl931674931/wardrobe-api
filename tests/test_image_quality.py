"""Unit tests for app.image_quality pre-flight photo diagnostics."""
from __future__ import annotations

import io

from PIL import Image
import pytest

from app.image_quality import analyze_image_quality


def test_analyze_image_quality_passes_crisp_well_exposed_image():
    img = Image.new("RGB", (256, 256), (210, 205, 200))
    px = img.load()
    assert px is not None
    for y in range(40, 216):
        for x in range(40, 216):
            px[x, y] = (40, 70, 120) if (x + y) % 8 < 4 else (90, 125, 175)
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    report = analyze_image_quality(buf.getvalue())
    assert report["ok"] is True
    assert report["score"] == 100
    assert report["warnings"] == []
    assert report["width"] == 256


def test_analyze_image_quality_flags_tiny_dark_blurry_photo():
    img = Image.new("RGB", (64, 64), (10, 10, 10))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    report = analyze_image_quality(buf.getvalue())
    assert report["ok"] is False
    assert "LOW_RESOLUTION" in report["warnings"]
    assert "UNDEREXPOSED" in report["warnings"]
    assert "LOW_SHARPNESS" in report["warnings"]
    assert report["score"] < 50

    with pytest.raises(ValueError, match="UNREADABLE_IMAGE"):
        analyze_image_quality(b"not-an-image")
