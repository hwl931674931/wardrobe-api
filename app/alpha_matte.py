"""Pure Pillow border flood-fill alpha matting with edge feathering, despill, and studio centering."""
from __future__ import annotations

from collections import deque
import io
import math

from typing import Any, cast

from PIL import Image


def _color_dist(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    return math.sqrt((c1[0] - c2[0]) ** 2 + (c1[1] - c2[1]) ** 2 + (c1[2] - c2[2]) ** 2)


def _clamp_u8(val: float) -> int:
    return max(0, min(255, int(round(val))))


def center_and_pad_image(
    img: Image.Image,
    padding_ratio: float = 0.08,
    alpha_threshold: int = 16,
) -> Image.Image:
    """Tightly crop the visible garment and center it with uniform padding on the canvas.

    Preserves the canvas size ``(w, h)`` so downstream aspect ratios remain stable while
    ensuring off-center or tiny garments sit neatly centered in wardrobe cards.
    """
    rgba = img.convert("RGBA")
    w, h = rgba.size
    if w <= 2 or h <= 2:
        return rgba

    alpha = rgba.getchannel("A")
    mask = alpha.point(lambda a: 255 if a >= alpha_threshold else 0)
    bbox = mask.getbbox()
    if not bbox:
        return rgba

    left, top, right, bottom = bbox
    crop_w = right - left
    crop_h = bottom - top
    if crop_w <= 0 or crop_h <= 0:
        return rgba

    pad = max(0.02, min(0.30, float(padding_ratio)))
    avail_w = max(1, int(round(w * (1.0 - 2.0 * pad))))
    avail_h = max(1, int(round(h * (1.0 - 2.0 * pad))))

    scale = min(avail_w / crop_w, avail_h / crop_h)
    target_w = max(1, min(w, int(round(crop_w * scale))))
    target_h = max(1, min(h, int(round(crop_h * scale))))

    cropped = rgba.crop(bbox)
    resampling = getattr(Image, "Resampling", Image).LANCZOS
    resized = cropped.resize((target_w, target_h), resampling)

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    offset_x = (w - target_w) // 2
    offset_y = (h - target_h) // 2
    canvas.paste(resized, (offset_x, offset_y), resized)
    return canvas


def key_out_studio_background(
    image_bytes: bytes,
    tolerance: int = 28,
    *,
    feather: bool = True,
    despill: bool = True,
    auto_center: bool = False,
    padding_ratio: float = 0.08,
) -> bytes:
    """Convert a clean solid-background garment image into a transparent RGBA PNG.

    Steps:
    1. 4-connected border flood-fill from opaque edges matching corner background color.
    2. Optional 1-px soft-edge alpha feathering on boundary pixels touching removed background.
    3. Optional background color despill (de-fringing) to prevent light halos on dark UI themes.
    4. Optional tight auto-crop and uniform centered padding (``auto_center=True``).

    If corners are already transparent, returns the normalized RGBA PNG (optionally centered).
    """
    tol = max(8, min(80, int(tolerance)))
    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    w, h = img.size
    px: Any = img.load()
    assert px is not None

    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    opaque_corners = [cast(tuple[int, int, int], px[x, y][:3]) for x, y in corners if px[x, y][3] > 8]
    if not opaque_corners:
        if auto_center:
            img = center_and_pad_image(img, padding_ratio=padding_ratio)
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()

    bg = (
        round(sum(c[0] for c in opaque_corners) / len(opaque_corners)),
        round(sum(c[1] for c in opaque_corners) / len(opaque_corners)),
        round(sum(c[2] for c in opaque_corners) / len(opaque_corners)),
    )

    visited = [[False] * w for _ in range(h)]
    removed = [[False] * w for _ in range(h)]
    q: deque[tuple[int, int]] = deque()

    def try_seed(x: int, y: int) -> None:
        if visited[y][x]:
            return
        r, g, b, a = px[x, y]
        if a <= 8:
            visited[y][x] = True
            return
        if _color_dist((r, g, b), bg) <= tol:
            visited[y][x] = True
            q.append((x, y))

    for x in range(w):
        try_seed(x, 0)
        try_seed(x, h - 1)
    for y in range(1, h - 1):
        try_seed(0, y)
        try_seed(w - 1, y)

    removed_count = 0
    while q:
        cx, cy = q.popleft()
        r, g, b, _ = px[cx, cy]
        px[cx, cy] = (r, g, b, 0)
        removed[cy][cx] = True
        removed_count += 1
        if cx > 0:
            try_seed(cx - 1, cy)
        if cx + 1 < w:
            try_seed(cx + 1, cy)
        if cy > 0:
            try_seed(cx, cy - 1)
        if cy + 1 < h:
            try_seed(cx, cy + 1)

    if removed_count > 0 and (feather or despill) and w > 2 and h > 2:
        feather_max = tol * 1.65
        edge_updates: list[tuple[int, int, tuple[int, int, int, int]]] = []
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                if removed[y][x]:
                    continue
                touches_bg = (
                    removed[y][x - 1]
                    or removed[y][x + 1]
                    or removed[y - 1][x]
                    or removed[y + 1][x]
                )
                if not touches_bg:
                    continue
                r, g, b, a = px[x, y]
                if a <= 8:
                    continue
                dist = _color_dist((r, g, b), bg)
                if dist >= feather_max:
                    continue

                ratio = max(0.0, min(1.0, (dist - tol) / max(1.0, feather_max - tol)))
                new_a = _clamp_u8(a * ratio) if feather else a
                new_r, new_g, new_b = r, g, b

                if despill and new_a > 0:
                    # Pull semi-transparent fringe pixels away from the studio background halo
                    # by un-blending estimated background spill (ratio = foreground weight).
                    fg_weight = max(0.25, ratio)
                    inv_bg = 1.0 - fg_weight
                    new_r = _clamp_u8((r - inv_bg * bg[0]) / fg_weight)
                    new_g = _clamp_u8((g - inv_bg * bg[1]) / fg_weight)
                    new_b = _clamp_u8((b - inv_bg * bg[2]) / fg_weight)

                edge_updates.append((x, y, (new_r, new_g, new_b, new_a)))

        for x, y, rgba_val in edge_updates:
            px[x, y] = rgba_val

    if auto_center and removed_count > 0:
        img = center_and_pad_image(img, padding_ratio=padding_ratio)

    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()
