"""Pure Pillow pre-flight image quality diagnostics (resolution, exposure, sharpness)."""
from __future__ import annotations

import io
from typing import Any

from PIL import Image, ImageFilter, ImageStat


def analyze_image_quality(
    image_bytes: bytes,
    *,
    min_edge: int = 128,
    min_luma: float = 32.0,
    max_luma: float = 242.0,
    min_sharpness: float = 6.0,
) -> dict[str, Any]:
    """Evaluate garment photo resolution, luminance balance, and edge sharpness."""
    try:
        with Image.open(io.BytesIO(image_bytes)) as src:
            src.load()
            width, height = src.size
            gray = src.convert("L")
    except Exception as exc:
        raise ValueError("UNREADABLE_IMAGE") from exc

    luma_stat = ImageStat.Stat(gray)
    mean_luma = round(float(luma_stat.mean[0]), 2)

    edges = gray.filter(ImageFilter.FIND_EDGES)
    edge_stat = ImageStat.Stat(edges)
    sharpness = round(float(edge_stat.stddev[0]), 2)

    warnings: list[str] = []
    score = 100

    if min(width, height) < min_edge:
        warnings.append("LOW_RESOLUTION")
        score -= 35
    if mean_luma < min_luma:
        warnings.append("UNDEREXPOSED")
        score -= 25
    elif mean_luma > max_luma:
        warnings.append("OVEREXPOSED")
        score -= 20
    if sharpness < min_sharpness:
        warnings.append("LOW_SHARPNESS")
        score -= 25

    score = max(0, min(100, score))
    return {
        "ok": len(warnings) == 0,
        "score": score,
        "width": width,
        "height": height,
        "mean_luma": mean_luma,
        "sharpness": sharpness,
        "warnings": warnings,
    }
