"""HTTP request validation and anti-spoofing client IP helpers extracted from app.main."""
from __future__ import annotations

import re
from typing import Optional

from fastapi import HTTPException, Request

from . import config
from .ip_trust import resolve_client_ip
from .png_check import image_info

TASK_KEY_RE = re.compile(r"^[a-f0-9]{64}$")
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


def client_ip(request: Request) -> str:
    """Read trusted proxy IP header ONLY when the direct peer is in config.TRUSTED_PROXIES."""
    header_name = config.TRUSTED_IP_HEADER
    header_value = request.headers.get(header_name) if header_name else None
    peer_host = request.client.host if request.client else None
    return resolve_client_ip(
        peer_host=peer_host,
        header_name=header_name,
        header_value=header_value,
        trusted_proxies=getattr(config, "TRUSTED_PROXIES", ("127.0.0.1/32", "::1/128")),
    )


def validate_item_id(item_id: str) -> str:
    val = (item_id or "").strip()
    if not SAFE_ID_RE.match(val):
        raise HTTPException(400, detail={"code": "BAD_ITEM_ID", "message": "item_id 格式无效"})
    return val


def validate_user_hash(user_hash: Optional[str]) -> str:
    val = (user_hash or "").strip()
    if not SAFE_ID_RE.match(val):
        raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "凭证无效或已过期"})
    return val


def validate_task_key(key: str) -> str:
    val = (key or "").strip()
    if not TASK_KEY_RE.match(val):
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "任务不存在"})
    return val


def check_image_bytes(content: bytes) -> tuple:
    if len(content) == 0:
        raise HTTPException(400, detail={"code": "EMPTY_FILE", "message": "空文件"})
    if len(content) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(
            413,
            detail={"code": "FILE_TOO_LARGE", "message": f"文件超过 {config.MAX_UPLOAD_BYTES // 1024 // 1024} MB"},
        )
    info = image_info(content)
    if info is None:
        raise HTTPException(400, detail={"code": "BAD_IMAGE", "message": "无法解析的图片"})
    w, h, _, _ = info
    if max(w, h) > config.MAX_DIMENSION:
        raise HTTPException(
            400,
            detail={"code": "DIMENSION_TOO_LARGE", "message": f"图片最长边超过 {config.MAX_DIMENSION}"},
        )
    return info
