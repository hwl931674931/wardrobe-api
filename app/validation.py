"""Pure input and identifier validation helpers for wardrobe-api."""
from __future__ import annotations

import re
from urllib.parse import urlparse

_TASK_KEY_RE = re.compile(r"^[a-f0-9]{64}$")
_ITEM_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_ATTEMPT_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_USER_HASH_RE = re.compile(r"^[a-f0-9]{64}$")


def is_valid_task_key(value: str) -> bool:
    return bool(_TASK_KEY_RE.fullmatch(str(value or "").strip()))


def is_valid_item_id(value: str) -> bool:
    return bool(_ITEM_ID_RE.fullmatch(str(value or "").strip()))


def is_valid_attempt_id(value: str) -> bool:
    return bool(_ATTEMPT_ID_RE.fullmatch(str(value or "").strip()))


def is_valid_user_hash(value: str) -> bool:
    return bool(_USER_HASH_RE.fullmatch(str(value or "").strip()))


def is_valid_https_origin(value: str) -> bool:
    raw = str(value or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    return parsed.scheme == "https" and bool(parsed.hostname) and parsed.path in ("", "/") and not parsed.query
