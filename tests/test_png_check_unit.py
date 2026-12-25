"""Focused unit tests for app.png_check transparency validation."""
from __future__ import annotations

import io

from PIL import Image

from app.png_check import image_info, is_valid_transparent_png


def test_png_check_distinguishes_valid_cutout_opaque_and_empty_png():
    # Valid RGBA cutout
    cutout = Image.new("RGBA", (24, 24), (0, 0, 0, 0))
    px = cutout.load()
    for y in range(6, 18):
        for x in range(6, 18):
            px[x, y] = (100, 120, 140, 255)
    buf = io.BytesIO()
    cutout.save(buf, format="PNG")
    assert is_valid_transparent_png(buf.getvalue()) is True
    info = image_info(buf.getvalue())
    assert info[0] == 24
    assert info[1] == 24

    # Fully opaque RGB PNG must be rejected
    opaque = Image.new("RGB", (24, 24), (255, 255, 255))
    buf2 = io.BytesIO()
    opaque.save(buf2, format="PNG")
    assert is_valid_transparent_png(buf2.getvalue()) is False

    # Corrupted bytes must be rejected
    assert is_valid_transparent_png(b"not-a-png") is False
