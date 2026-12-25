"""Unit tests for app.alpha_matte border flood-fill matting."""
from __future__ import annotations

import io

from PIL import Image

from app.alpha_matte import key_out_studio_background
from app.png_check import is_valid_transparent_png


def test_key_out_studio_background_converts_white_studio_image_to_valid_transparent_png():
    img = Image.new("RGB", (32, 32), (255, 255, 255))
    px = img.load()
    for y in range(8, 24):
        for x in range(8, 24):
            px[x, y] = (40, 75, 115)
    # Interior white logo pixel must survive border flood-fill
    px[16, 16] = (255, 255, 255)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    result_bytes = key_out_studio_background(buf.getvalue(), tolerance=28)

    assert is_valid_transparent_png(result_bytes) is True

    out = Image.open(io.BytesIO(result_bytes)).convert("RGBA")
    assert out.getpixel((0, 0))[3] == 0
    assert out.getpixel((12, 12))[3] == 255
    assert out.getpixel((16, 16))[3] == 255
