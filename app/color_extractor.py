"""Pure Pillow dominant foreground color extraction for transparent garment PNGs."""
from __future__ import annotations

from collections import Counter
import colorsys
import io
from typing import Any

from PIL import Image


def classify_rgb_name(r: int, g: int, b: int) -> tuple[str, str]:
    """Map an RGB triplet to a clean Chinese + English wardrobe color label."""
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    hue_deg = h * 360.0

    if v <= 0.20:
        return ("黑色", "black")
    if s <= 0.14:
        if v >= 0.88:
            return ("白色", "white")
        if v >= 0.65:
            return ("浅灰", "light_gray")
        return ("深灰", "charcoal")
    if 22.0 <= hue_deg <= 50.0 and s <= 0.42 and v >= 0.72:
        return ("米白", "cream")
    if 15.0 <= hue_deg <= 45.0 and v < 0.72:
        return ("焦糖棕", "brown")
    if hue_deg < 15.0 or hue_deg >= 340.0:
        if v < 0.55:
            return ("酒红", "burgundy")
        return ("粉色", "pink") if s < 0.45 and v > 0.75 else ("红色", "red")
    if 15.0 <= hue_deg < 45.0:
        return ("暖橘", "orange")
    if 45.0 <= hue_deg < 72.0:
        return ("暖黄", "yellow")
    if 72.0 <= hue_deg < 165.0:
        return ("橄榄绿", "olive") if v < 0.55 else ("绿色", "green")
    if 165.0 <= hue_deg < 255.0:
        return ("藏青", "navy") if v < 0.50 else ("蓝色", "blue")
    return ("紫色", "purple")


def extract_dominant_colors(
    image_bytes: bytes,
    top_k: int = 3,
    alpha_threshold: int = 128,
) -> list[dict[str, Any]]:
    """Extract top foreground dominant colors from a garment image (ignoring transparent background)."""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    img.thumbnail((96, 96))
    pixels = list(img.getdata())

    buckets: Counter[tuple[int, int, int]] = Counter()
    total = 0
    for r, g, b, a in pixels:
        if a < alpha_threshold:
            continue
        # Quantize to 16-step bins for stable dominant color clustering
        qr = min(255, (r // 16) * 16 + 8)
        qg = min(255, (g // 16) * 16 + 8)
        qb = min(255, (b // 16) * 16 + 8)
        buckets[(qr, qg, qb)] += 1
        total += 1

    if total == 0:
        return []

    results: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    limit = max(1, min(6, int(top_k)))
    for (r, g, b), count in buckets.most_common(limit * 3):
        cn_name, en_name = classify_rgb_name(r, g, b)
        if cn_name in seen_labels:
            continue
        seen_labels.add(cn_name)
        results.append(
            {
                "hex": f"#{r:02x}{g:02x}{b:02x}",
                "name": cn_name,
                "en": en_name,
                "ratio": round(count / total, 3),
            }
        )
        if len(results) >= limit:
            break
    return results
