"""Zero-network local performance benchmark for core wardrobe-api CPU pipelines."""
from __future__ import annotations

import io
import time
from typing import Any

from PIL import Image, ImageDraw

from .alpha_matte import key_out_studio_background
from .color_extractor import extract_dominant_colors
from .image_fingerprint import compute_dhash
from .image_quality import analyze_image_quality
from .taste_scoring import rank_outfit_candidates


def _make_sample_garment_png(size: int = 256) -> bytes:
    img = Image.new("RGB", (size, size), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    pad = size // 5
    draw.rectangle([pad, pad, size - pad, size - pad], fill=(55, 92, 138))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _bench(name: str, iterations: int, fn) -> dict[str, Any]:
    samples: list[float] = []
    for _ in range(max(1, iterations)):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    samples.sort()
    avg_ms = round(sum(samples) / len(samples), 3)
    p95_ms = round(samples[min(len(samples) - 1, int(len(samples) * 0.95))], 3)
    return {"name": name, "iterations": len(samples), "avg_ms": avg_ms, "p95_ms": p95_ms}


def run_local_benchmarks(iterations: int = 10) -> list[dict[str, Any]]:
    raw = _make_sample_garment_png(256)
    profile = {"total_events": 8, "color_weights": {"白色": 9.0, "蓝色": 6.0}, "style_weights": {"极简": 6.0}}
    candidates = [
        {"id": f"c-{i}", "base_score": 78, "items": [{"id": f"g-{i}", "colors": ["白色", "蓝色"], "styles": ["极简"]}]}
        for i in range(15)
    ]
    return [
        _bench("compute_dhash(256px)", iterations, lambda: compute_dhash(raw)),
        _bench("analyze_image_quality(256px)", iterations, lambda: analyze_image_quality(raw)),
        _bench("extract_dominant_colors(256px)", iterations, lambda: extract_dominant_colors(raw)),
        _bench("alpha_matte(256px)", max(2, iterations // 2), lambda: key_out_studio_background(raw)),
        _bench("rank_outfit_candidates(15)", iterations, lambda: rank_outfit_candidates(profile, candidates)),
    ]


if __name__ == "__main__":  # pragma: no cover
    for row in run_local_benchmarks():
        print(f"{row['name']:32s} avg={row['avg_ms']:7.3f}ms  p95={row['p95_ms']:7.3f}ms")
