"""Batch zero-cost pre-cutout ingest screening with intra-batch perceptual dHash deduplication."""
from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Any

from .ingest_advisor import build_ingest_diagnostics

MAX_BATCH_ITEMS = 20

Downloader = Callable[[str], Awaitable[tuple[bytes, str, str]]]
ImageChecker = Callable[[bytes], Any]


async def evaluate_batch_ingest(
    entries: Iterable[Mapping[str, Any]],
    *,
    downloader: Downloader,
    image_checker: ImageChecker,
    existing_hashes: Iterable[Mapping[str, Any]] = (),
    max_duplicate_distance: int = 6,
) -> dict[str, Any]:
    """Screen a batch of garment image URLs offline against both existing and intra-batch dHashes."""
    seen_hashes: list[dict[str, Any]] = [
        dict(item) for item in existing_hashes if isinstance(item, Mapping)
    ]
    results: list[dict[str, Any]] = []
    proceed_count = 0
    duplicate_count = 0
    error_count = 0

    for idx, entry in enumerate(entries):
        if idx >= MAX_BATCH_ITEMS:
            break
        item_id = str(entry.get("item_id") or f"batch-{idx + 1}").strip()[:64]
        image_url = str(entry.get("image_url") or "").strip()
        if not image_url:
            error_count += 1
            results.append({"item_id": item_id, "ok": False, "error": "MISSING_IMAGE_URL", "should_proceed": False})
            continue
        try:
            content, _, _ = await downloader(image_url)
            image_checker(content)
            diag = build_ingest_diagnostics(
                content,
                existing_hashes=seen_hashes,
                max_duplicate_distance=max_duplicate_distance,
            )
            if diag["duplicates"]:
                duplicate_count += 1
            if diag["should_proceed"]:
                proceed_count += 1
                seen_hashes.append({"id": item_id, "title": item_id, "dhash": diag["dhash"]})
            results.append({"item_id": item_id, "ok": True, **diag})
        except Exception as exc:
            error_count += 1
            code = getattr(exc, "detail", None)
            err_code = code.get("code") if isinstance(code, dict) else type(exc).__name__
            results.append(
                {
                    "item_id": item_id,
                    "ok": False,
                    "error": str(err_code or "INGEST_CHECK_FAILED"),
                    "should_proceed": False,
                }
            )

    return {
        "results": results,
        "summary": {
            "total": len(results),
            "proceed_count": proceed_count,
            "duplicate_count": duplicate_count,
            "error_count": error_count,
        },
    }
