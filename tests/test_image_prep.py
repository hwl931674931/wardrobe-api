"""Unit tests for app.image_prep.to_inline_data_uri."""
from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from app.image_prep import ImagePrepError, to_inline_data_uri


def _decode_data_uri(uri: str) -> Image.Image:
    prefix = "data:image/jpeg;base64,"
    assert uri.startswith(prefix)
    raw = base64.b64decode(uri[len(prefix) :])
    return Image.open(io.BytesIO(raw))


def test_to_inline_data_uri_downscales_large_rgb_image():
    buf = io.BytesIO()
    Image.new("RGB", (1600, 800), (40, 120, 200)).save(buf, format="JPEG")
    uri = to_inline_data_uri(buf.getvalue(), max_edge=512, quality=80)
    out = _decode_data_uri(uri)
    assert out.format == "JPEG"
    assert max(out.size) == 512
    assert out.size == (512, 256)


def test_to_inline_data_uri_composites_rgba_transparency_onto_white():
    buf = io.BytesIO()
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    img.save(buf, format="PNG")
    uri = to_inline_data_uri(buf.getvalue(), max_edge=128)
    out = _decode_data_uri(uri).convert("RGB")
    r, g, b = out.getpixel((10, 10))
    assert r >= 250 and g >= 250 and b >= 250


def test_to_inline_data_uri_rejects_empty_and_corrupt_inputs():
    with pytest.raises(ImagePrepError):
        to_inline_data_uri(b"")
    with pytest.raises(ImagePrepError):
        to_inline_data_uri(b"not-a-valid-image-stream")
