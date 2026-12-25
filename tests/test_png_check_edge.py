"""Edge-case tests for app.png_check on opaque and corrupted byte streams."""
from __future__ import annotations

import io

from PIL import Image

from app.png_check import image_info, is_valid_transparent_png


def test_png_check_rejects_fully_opaque_png_and_jpeg_bytes():
    opaque_buf = io.BytesIO()
    Image.new("RGBA", (32, 32), (100, 120, 140, 255)).save(opaque_buf, format="PNG")
    assert is_valid_transparent_png(opaque_buf.getvalue()) is False

    jpg_buf = io.BytesIO()
    Image.new("RGB", (32, 32), (255, 255, 255)).save(jpg_buf, format="JPEG")
    assert is_valid_transparent_png(jpg_buf.getvalue()) is False
    info = image_info(jpg_buf.getvalue())
    assert info is not None and info[0] == 32 and info[1] == 32


def test_png_check_rejects_empty_and_truncated_data():
    assert is_valid_transparent_png(b"") is False
    assert is_valid_transparent_png(b"\x89PNG\r\n\x1a\n") is False
    assert image_info(b"not-an-image") is None
