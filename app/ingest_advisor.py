"""Zero-cost pre-cutout garment ingest diagnostics (quality + dominant colors + dHash dedupe)."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .color_extractor import extract_dominant_colors
from .image_fingerprint import compute_dhash, find_near_duplicates
from .image_quality import analyze_image_quality


def build_ingest_diagnostics(
    image_bytes: bytes,
    *,
    existing_hashes: Iterable[Mapping[str, Any]] = (),
    max_duplicate_distance: int = 6,
    min_proceed_score: int = 45,
) -> dict[str, Any]:
    """Run offline quality, dominant color, and near-duplicate checks before paid AI matting."""
    quality = analyze_image_quality(image_bytes)
    dhash = compute_dhash(image_bytes)
    dominant_colors = extract_dominant_colors(image_bytes, top_k=3)
    duplicates = find_near_duplicates(dhash, existing_hashes, max_distance=max_duplicate_distance)

    advisory_codes: list[str] = list(quality.get("warnings") or [])
    if duplicates:
        advisory_codes.insert(0, "NEAR_DUPLICATE_FOUND")

    should_proceed = int(quality.get("score", 0)) >= int(min_proceed_score) and len(duplicates) == 0

    return {
        "dhash": dhash,
        "quality": quality,
        "dominant_colors": dominant_colors,
        "duplicates": duplicates,
        "should_proceed": should_proceed,
        "advisory_codes": advisory_codes,
    }
