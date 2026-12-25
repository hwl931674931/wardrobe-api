"""Pure Pillow border flood-fill alpha matting for solid studio-background garment images."""
from __future__ import annotations

from collections import deque
import io
import math

from PIL import Image


def _color_dist(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    return math.sqrt((c1[0] - c2[0]) ** 2 + (c1[1] - c2[1]) ** 2 + (c1[2] - c2[2]) ** 2)


def key_out_studio_background(image_bytes: bytes, tolerance: int = 28) -> bytes:
    """Convert a clean solid-background garment image into a transparent RGBA PNG.

    If corners are already transparent, returns the normalized RGBA PNG unchanged.
    """
    tol = max(8, min(80, int(tolerance)))
    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    w, h = img.size
    px = img.load()

    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    opaque_corners = [px[x, y][:3] for x, y in corners if px[x, y][3] > 8]
    if not opaque_corners:
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()

    bg = (
        round(sum(c[0] for c in opaque_corners) / len(opaque_corners)),
        round(sum(c[1] for c in opaque_corners) / len(opaque_corners)),
        round(sum(c[2] for c in opaque_corners) / len(opaque_corners)),
    )

    visited = [[False] * w for _ in range(h)]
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

    while q:
        cx, cy = q.popleft()
        r, g, b, _ = px[cx, cy]
        px[cx, cy] = (r, g, b, 0)
        if cx > 0:
            try_seed(cx - 1, cy)
        if cx + 1 < w:
            try_seed(cx + 1, cy)
        if cy > 0:
            try_seed(cx, cy - 1)
        if cy + 1 < h:
            try_seed(cx, cy + 1)

    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()
