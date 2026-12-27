"""Unit tests for v1.2.0 alpha matte feathering, despill, and studio auto-centering."""
from __future__ import annotations

import io

from PIL import Image

from app.alpha_matte import center_and_pad_image, key_out_studio_background
from app.png_check import is_valid_transparent_png


def test_alpha_matte_feathers_and_despills_edge_halo():
    # White background (255,255,255), dark navy core (20,30,60),
    # plus a 1px anti-aliased fringe pixel around the core that sits in (tol, tol*1.65)
    img = Image.new("RGB", (32, 32), (255, 255, 255))
    px = img.load()
    for y in range(8, 24):
        for x in range(8, 24):
            px[x, y] = (20, 30, 60)
    # Place a light-gray fringe pixel at distance ~38 from white (between tol=28 and 28*1.65=46.2)
    px[8, 12] = (233, 233, 233)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    out_bytes = key_out_studio_background(buf.getvalue(), tolerance=28, feather=True, despill=True)
    out = Image.open(io.BytesIO(out_bytes)).convert("RGBA")

    fringe = out.getpixel((8, 12))
    # Soft feathering produces semi-transparent alpha (strictly between 0 and 255)
    assert 0 < fringe[3] < 255
    # Despill darkens the bright white halo spill below the original 233 channel value
    assert fringe[0] < 233
    # Solid interior remains fully opaque
    assert out.getpixel((15, 15))[3] == 255


def test_center_and_pad_image_centers_off_center_garment():
    # Small garment tucked into the top-left corner of a 100x100 transparent canvas
    img = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    px = img.load()
    for y in range(4, 24):
        for x in range(4, 24):
            px[x, y] = (50, 90, 140, 255)

    centered = center_and_pad_image(img, padding_ratio=0.10)
    assert centered.size == (100, 100)
    # Center pixel is now opaque garment, corners remain transparent
    assert centered.getpixel((50, 50))[3] == 255
    assert centered.getpixel((0, 0))[3] == 0
    assert centered.getpixel((99, 99))[3] == 0

    bbox = centered.getchannel("A").getbbox()
    assert bbox is not None
    left, top, right, bottom = bbox
    # Roughly symmetric padding (~10px on all sides)
    assert abs(left - (100 - right)) <= 2
    assert abs(top - (100 - bottom)) <= 2


def test_key_out_studio_background_with_auto_center_produces_valid_png():
    img = Image.new("RGB", (80, 80), (250, 250, 250))
    px = img.load()
    for y in range(10, 34):
        for x in range(42, 66):
            px[x, y] = (45, 70, 105)
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    result = key_out_studio_background(buf.getvalue(), tolerance=28, auto_center=True, padding_ratio=0.10)
    assert is_valid_transparent_png(result) is True
    out = Image.open(io.BytesIO(result)).convert("RGBA")
    assert out.size == (80, 80)
    assert out.getpixel((40, 40))[3] == 255
    assert out.getpixel((0, 0))[3] == 0
