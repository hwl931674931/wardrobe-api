"""Pure Pillow 64-bit perceptual difference hash (dHash) for near-duplicate garment detection."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
import io
import re
from typing import Any

from PIL import Image

_HEX_RE = re.compile(r"^[0-9a-f]+$")


def compute_dhash(image_bytes: bytes, hash_size: int = 8) -> str:
    """Compute a lowercase hex perceptual difference hash (default 64-bit / 16 hex chars)."""
    if hash_size < 4 or hash_size > 16:
        raise ValueError("INVALID_HASH_SIZE")
    try:
        with Image.open(io.BytesIO(image_bytes)) as src:
            src.load()
            gray = src.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    except Exception as exc:
        raise ValueError("UNREADABLE_IMAGE") from exc

    pixels = list(gray.getdata())
    width = hash_size + 1
    bits = 0
    for row in range(hash_size):
        row_offset = row * width
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[row_offset + col] < pixels[row_offset + col + 1] else 0)

    hex_digits = (hash_size * hash_size + 3) // 4
    return f"{bits:0{hex_digits}x}"


def _normalize_hash(value: str) -> str:
    raw = str(value or "").strip().lower()
    if not raw or not _HEX_RE.fullmatch(raw):
        raise ValueError("INVALID_DHASH")
    return raw


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """Return bit-level Hamming distance between two equal-length hex dHashes."""
    a = _normalize_hash(hash_a)
    b = _normalize_hash(hash_b)
    if len(a) != len(b):
        raise ValueError("DHASH_LENGTH_MISMATCH")
    return (int(a, 16) ^ int(b, 16)).bit_count()


def is_near_duplicate(hash_a: str, hash_b: str, *, max_distance: int = 6) -> bool:
    """Return True when two garment images are perceptually near-duplicates."""
    return hamming_distance(hash_a, hash_b) <= max(0, int(max_distance))


def find_near_duplicates(
    target_hash: str,
    candidates: Iterable[Mapping[str, Any]],
    *,
    max_distance: int = 6,
) -> list[dict[str, Any]]:
    """Find and rank candidate garments perceptually close to target_hash."""
    norm_target = _normalize_hash(target_hash)
    total_bits = len(norm_target) * 4
    threshold = max(0, int(max_distance))
    matches: list[dict[str, Any]] = []

    for item in candidates:
        if not isinstance(item, Mapping):
            continue
        cand_hash = str(item.get("dhash") or "").strip().lower()
        if not cand_hash or len(cand_hash) != len(norm_target) or not _HEX_RE.fullmatch(cand_hash):
            continue
        dist = hamming_distance(norm_target, cand_hash)
        if dist <= threshold:
            similarity = round((1.0 - dist / total_bits) * 100.0, 1)
            matches.append(
                {
                    "id": str(item.get("id") or "").strip(),
                    "title": str(item.get("title") or "").strip(),
                    "dhash": cand_hash,
                    "distance": dist,
                    "similarity_pct": similarity,
                }
            )

    matches.sort(key=lambda m: (m["distance"], m["id"]))
    return matches
