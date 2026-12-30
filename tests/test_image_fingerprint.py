"""Unit tests for app.image_fingerprint perceptual dHash near-duplicate detection."""
from __future__ import annotations

import io

from PIL import Image, ImageDraw
import pytest

from app.image_fingerprint import (
    compute_dhash,
    find_near_duplicates,
    hamming_distance,
    is_near_duplicate,
)


def _draw_shirt_image(size: tuple[int, int] = (240, 240), *, bg=(245, 242, 238), fg=(45, 85, 130), fmt: str = "PNG") -> bytes:
    img = Image.new("RGB", size, bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([size[0] // 4, size[1] // 5, size[0] * 3 // 4, size[1] * 4 // 5], fill=fg)
    draw.rectangle([size[0] // 8, size[1] // 5, size[0] // 4, size[1] // 2], fill=fg)
    draw.rectangle([size[0] * 3 // 4, size[1] // 5, size[0] * 7 // 8, size[1] // 2], fill=fg)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _draw_striped_image(size: tuple[int, int] = (240, 240)) -> bytes:
    img = Image.new("RGB", size, (250, 250, 250))
    draw = ImageDraw.Draw(img)
    for y in range(0, size[1], 16):
        draw.rectangle([0, y, size[0], y + 6], fill=(30, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_compute_dhash_is_stable_across_resize_and_jpeg_reencode():
    png_bytes = _draw_shirt_image((240, 240), fmt="PNG")
    jpg_bytes = _draw_shirt_image((180, 180), fmt="JPEG")
    h1 = compute_dhash(png_bytes)
    h2 = compute_dhash(jpg_bytes)

    assert len(h1) == 16
    assert hamming_distance(h1, h1) == 0
    assert is_near_duplicate(h1, h2, max_distance=6) is True


def test_distinct_garments_are_not_marked_near_duplicate():
    h_shirt = compute_dhash(_draw_shirt_image())
    h_stripes = compute_dhash(_draw_striped_image())
    assert hamming_distance(h_shirt, h_stripes) > 6
    assert is_near_duplicate(h_shirt, h_stripes, max_distance=6) is False


def test_find_near_duplicates_ranks_closest_first_and_skips_bad_entries():
    target = compute_dhash(_draw_shirt_image())
    near = compute_dhash(_draw_shirt_image((160, 160), fmt="JPEG"))
    far = compute_dhash(_draw_striped_image())

    matches = find_near_duplicates(
        target,
        [
            {"id": "far-1", "title": "条纹衫", "dhash": far},
            {"id": "bad-1", "title": "无效", "dhash": "not-hex"},
            {"id": "near-1", "title": "蓝衬衫压缩图", "dhash": near},
            {"id": "exact-1", "title": "蓝衬衫原图", "dhash": target},
        ],
        max_distance=6,
    )
    assert [m["id"] for m in matches] == ["exact-1", "near-1"]
    assert matches[0]["distance"] == 0
    assert matches[0]["similarity_pct"] == 100.0


def test_invalid_inputs_raise_value_error():
    with pytest.raises(ValueError, match="UNREADABLE_IMAGE"):
        compute_dhash(b"not an image")
    with pytest.raises(ValueError, match="INVALID_HASH_SIZE"):
        compute_dhash(_draw_shirt_image(), hash_size=2)
    with pytest.raises(ValueError, match="INVALID_DHASH"):
        hamming_distance("zzzz", "0000")
    with pytest.raises(ValueError, match="DHASH_LENGTH_MISMATCH"):
        hamming_distance("0000", "00000000")
