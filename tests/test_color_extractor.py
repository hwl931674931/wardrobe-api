"""Unit tests for app.color_extractor dominant foreground color extraction."""
from __future__ import annotations

import io

from PIL import Image

from app.color_extractor import classify_rgb_name, extract_dominant_colors


def test_classify_rgb_name_covers_common_wardrobe_colors():
    assert classify_rgb_name(15, 15, 15)[1] == "black"
    assert classify_rgb_name(245, 245, 245)[1] == "white"
    assert classify_rgb_name(240, 226, 200)[1] == "cream"
    assert classify_rgb_name(25, 50, 105)[1] == "navy"
    assert classify_rgb_name(110, 30, 45)[1] == "burgundy"


def test_extract_dominant_colors_ignores_transparent_background():
    img = Image.new("RGBA", (64, 64), (255, 255, 255, 0))
    px = img.load()
    assert px is not None
    # Draw navy coat foreground (majority) + cream collar (minority)
    for y in range(12, 56):
        for x in range(12, 52):
            px[x, y] = (24, 48, 100, 255)
    for y in range(12, 20):
        for x in range(24, 40):
            px[x, y] = (240, 228, 202, 255)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    colors = extract_dominant_colors(buf.getvalue(), top_k=2)

    assert len(colors) == 2
    assert colors[0]["en"] == "navy"
    assert colors[0]["ratio"] > 0.8
    assert colors[1]["en"] == "cream"
    assert colors[0]["hex"].startswith("#")


def test_extract_dominant_colors_returns_empty_for_fully_transparent_image():
    img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    assert extract_dominant_colors(buf.getvalue()) == []
