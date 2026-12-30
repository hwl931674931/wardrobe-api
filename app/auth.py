"""HMAC-SHA256 凭证校验（支持双密钥零停机轮换与严格常量时间验签）。

云函数用 RELAY_SIGNING_SECRET 签发短时凭证，FastAPI 只验签，不做微信登录。
凭证内容只含：用户散列、条目 ID、过期时间、随机 nonce。
格式：base64url(json).hmac_sha256_hex。
"""
import base64
import hashlib
import hmac
import json
import time
from typing import Optional

from . import config

MAX_TOKEN_LENGTH = 2048
MIN_NONCE_LENGTH = 16
MAX_NONCE_LENGTH = 128
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _active_relay_secrets() -> tuple[str, ...]:
    secrets: list[str] = []
    primary = str(getattr(config, "RELAY_SIGNING_SECRET", "") or "").strip()
    if primary:
        secrets.append(primary)
    previous = str(getattr(config, "RELAY_SIGNING_SECRET_PREVIOUS", "") or "").strip()
    if previous and previous not in secrets:
        secrets.append(previous)
    return tuple(secrets)


def extract_bearer_token(authorization: Optional[str]) -> str:
    """安全提取 Authorization 头中的 Bearer token。"""
    if not isinstance(authorization, str):
        return ""
    raw = authorization.strip()
    if not raw or len(raw) > MAX_TOKEN_LENGTH + 32:
        return ""
    if raw[:7].lower() == "bearer ":
        return raw[7:].strip()
    return raw


def verify_relay_token(token: str, user_hash: str, item_id: str) -> Optional[dict]:
    """校验 relay 凭证（支持主密钥 + 轮换过渡旧密钥，恒定时间比对）。

    token 格式（云函数签发）：base64url(json).hmac_sha256_hex
    安全顺序：先校验 ASCII / 长度 / 十六进制签名与 HMAC，再解码不可信 JSON 并校验字段与有效期。
    """
    secrets = _active_relay_secrets()
    if not secrets:
        return None
    if not (isinstance(token, str) and isinstance(user_hash, str) and isinstance(item_id, str)):
        return None
    if not token or not user_hash or not item_id or len(token) > MAX_TOKEN_LENGTH:
        return None
    if not (token.isascii() and user_hash.isascii() and item_id.isascii()):
        return None

    try:
        payload_b64, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    if not payload_b64 or len(sig) != 64 or not all(ch in _HEX_CHARS for ch in sig):
        return None

    # 1. 先验签（遍历所有激活密钥，不提前短路以降低侧信道差异），再解析不可信 payload
    sig_lower = sig.lower()
    payload_bytes = payload_b64.encode("ascii")
    matched = False
    for secret in secrets:
        expected = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, sig_lower):
            matched = True
    if not matched:
        return None

    # 2. 解析并严格校验 payload 结构与类型
    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None

    exp = payload.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return None
    now = time.time()
    if now > exp or (exp - now) > config.MAX_TOKEN_TTL:
        return None

    token_user_hash = payload.get("user_hash")
    token_item_id = payload.get("item_id")
    nonce = payload.get("nonce")
    if not (isinstance(token_user_hash, str) and isinstance(token_item_id, str) and isinstance(nonce, str)):
        return None
    if not (token_user_hash.isascii() and token_item_id.isascii() and nonce.isascii()):
        return None
    if not hmac.compare_digest(token_user_hash, user_hash):
        return None
    if not hmac.compare_digest(token_item_id, item_id):
        return None
    if not (MIN_NONCE_LENGTH <= len(nonce) <= MAX_NONCE_LENGTH):
        return None

    return payload


def task_key(user_hash: str, item_id: str) -> str:
    """同一用户、同一衣物条目的任务 key 固定，失败重试不会换成另一张图。"""
    material = f"{user_hash}\n{item_id}".encode("utf-8")
    return hmac.new(config.TASK_SIGNING_SECRET.encode(), material, hashlib.sha256).hexdigest()


def sign_user_hash(openid_hash: str) -> str:
    """用 TASK_SIGNING_SECRET 对用户散列再签名，避免原始 user_hash 进入审计日志。"""
    if not openid_hash:
        return ""
    if not config.TASK_SIGNING_SECRET:
        return openid_hash
    return hmac.new(
        config.TASK_SIGNING_SECRET.encode(), openid_hash.encode(), hashlib.sha256
    ).hexdigest()
