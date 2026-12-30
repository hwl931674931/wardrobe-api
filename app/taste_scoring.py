"""Stateless server-side aesthetic preference scoring & outfit candidate re-ranking."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

_WEIGHT_MIN = -20.0
_WEIGHT_MAX = 40.0

EVENT_WEIGHTS: dict[str, float] = {
    "wear_confirm": 3.0,
    "slot_keep": 1.0,
    "slot_replace_out": -1.0,
    "slot_replace_in": 1.5,
    "batch_skip": -2.0,
}


def _clamp(val: float) -> float:
    return round(max(_WEIGHT_MIN, min(_WEIGHT_MAX, float(val))), 2)


def _as_str_list(raw: Any) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(x).strip() for x in raw if str(x or "").strip()]
    if isinstance(raw, str) and raw.strip():
        return [s.strip() for s in raw.replace("、", ",").split(",") if s.strip()]
    return []


def update_taste_weights(
    profile: Mapping[str, Any] | None,
    *,
    event_type: str,
    items: Iterable[Mapping[str, Any]] = (),
    scene_id: str = "",
) -> dict[str, Any]:
    """Return a new taste profile updated by an implicit user feedback event."""
    src = profile if isinstance(profile, Mapping) else {}
    color_w: dict[str, float] = {str(k): float(v) for k, v in (src.get("color_weights") or {}).items()}
    style_w: dict[str, float] = {str(k): float(v) for k, v in (src.get("style_weights") or {}).items()}
    item_w: dict[str, float] = {str(k): float(v) for k, v in (src.get("item_weights") or {}).items()}
    scene_w: dict[str, float] = {str(k): float(v) for k, v in (src.get("scene_weights") or {}).items()}
    total_events = max(0, int(src.get("total_events") or 0))

    delta = EVENT_WEIGHTS.get(str(event_type or "").strip())
    if delta is None:
        return {
            "total_events": total_events,
            "color_weights": color_w,
            "style_weights": style_w,
            "item_weights": item_w,
            "scene_weights": scene_w,
        }

    for item in items:
        if not isinstance(item, Mapping):
            continue
        item_id = str(item.get("id") or "").strip()
        if item_id:
            item_w[item_id] = _clamp(item_w.get(item_id, 0.0) + delta)
        for color in _as_str_list(item.get("colors")):
            color_w[color] = _clamp(color_w.get(color, 0.0) + delta)
        for style in _as_str_list(item.get("styles")):
            style_w[style] = _clamp(style_w.get(style, 0.0) + delta)

    clean_scene = str(scene_id or "").strip()
    if clean_scene and delta > 0:
        scene_w[clean_scene] = _clamp(scene_w.get(clean_scene, 0.0) + delta * 0.5)

    return {
        "total_events": total_events + 1,
        "color_weights": color_w,
        "style_weights": style_w,
        "item_weights": item_w,
        "scene_weights": scene_w,
    }


def score_candidate_outfit(
    profile: Mapping[str, Any] | None,
    candidate: Mapping[str, Any],
    *,
    scene_id: str = "",
) -> dict[str, Any]:
    """Score one outfit candidate against learned preference weights with explainable reason."""
    src = profile if isinstance(profile, Mapping) else {}
    raw_cw = src.get("color_weights")
    raw_sw = src.get("style_weights")
    raw_iw = src.get("item_weights")
    raw_scw = src.get("scene_weights")
    color_w: Mapping[str, Any] = raw_cw if isinstance(raw_cw, Mapping) else {}
    style_w: Mapping[str, Any] = raw_sw if isinstance(raw_sw, Mapping) else {}
    item_w: Mapping[str, Any] = raw_iw if isinstance(raw_iw, Mapping) else {}
    scene_w: Mapping[str, Any] = raw_scw if isinstance(raw_scw, Mapping) else {}

    base_score = float(candidate.get("base_score", 75.0))
    items = [it for it in (candidate.get("items") or []) if isinstance(it, Mapping)]
    if not items or int(src.get("total_events") or 0) <= 0:
        return {
            "id": str(candidate.get("id") or ""),
            "base_score": round(base_score, 1),
            "taste_boost": 0.0,
            "final_score": round(max(0.0, min(100.0, base_score)), 1),
            "reason": "均衡百搭推荐",
        }

    item_boosts: list[float] = []
    best_color = ""
    best_color_val = 0.0
    best_style = ""
    best_style_val = 0.0

    for item in items:
        raw = 0.0
        item_id = str(item.get("id") or "").strip()
        if item_id and item_id in item_w:
            raw += float(item_w[item_id]) * 0.8
        for c in _as_str_list(item.get("colors")):
            w = float(color_w.get(c, 0.0))
            raw += w * 0.55
            if w > best_color_val:
                best_color_val = w
                best_color = c
        for s in _as_str_list(item.get("styles")):
            w = float(style_w.get(s, 0.0))
            raw += w * 0.65
            if w > best_style_val:
                best_style_val = w
                best_style = s
        if scene_id and scene_id in scene_w:
            raw += min(4.0, float(scene_w[scene_id]) * 0.15)
        item_boosts.append(max(-15.0, min(25.0, raw)))

    avg_boost = round(sum(item_boosts) / len(item_boosts), 1)
    final_score = round(max(0.0, min(100.0, base_score + avg_boost)), 1)
    if best_color:
        reason = f"契合偏好色系：{best_color}"
    elif best_style:
        reason = f"契合偏好风格：{best_style}"
    elif avg_boost < -2.0:
        reason = "探索新色系组合"
    else:
        reason = "均衡百搭推荐"

    return {
        "id": str(candidate.get("id") or ""),
        "base_score": round(base_score, 1),
        "taste_boost": avg_boost,
        "final_score": final_score,
        "reason": reason,
    }


def rank_outfit_candidates(
    profile: Mapping[str, Any] | None,
    candidates: Iterable[Mapping[str, Any]],
    *,
    scene_id: str = "",
) -> list[dict[str, Any]]:
    """Re-rank candidate outfits descending by personalized final_score."""
    scored = [
        (idx, score_candidate_outfit(profile, cand, scene_id=scene_id))
        for idx, cand in enumerate(candidates)
        if isinstance(cand, Mapping)
    ]
    scored.sort(key=lambda pair: (-pair[1]["final_score"], pair[0]))
    return [entry for _, entry in scored]
