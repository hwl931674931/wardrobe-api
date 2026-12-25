"""Edge-case unit tests for app.alpha_matte studio matting."""
from __future__ import annotations

import io

from PIL import Image

from app.alpha_matte import key_out_studio_background
from app.png_check import is_valid_transparent_png


def test_alpha_matte_preserves_already_transparent_png():
    img = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
    for y in range(20, 60):
        for x in range(20, 60):
            img.putpixel((x, y), (60, 90, 140, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    out = key_out_studio_background(buf.getvalue())
    assert is_valid_transparent_png(out) is True


def test_alpha_matte_removes_off_white_studio_background():
    img = Image.new("RGB", (96, 96), (248, 246, 244))
    for y in range(24, 72):
        for x in range(24, 72):
            img.putpixel((x, y), (45, 70, 110))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    out = key_out_studio_background(buf.getvalue())
    assert is_valid_transparent_png(out) is True
