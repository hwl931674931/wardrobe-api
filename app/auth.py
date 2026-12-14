"""HMAC-SHA256 凭证校验。

云函数用 RELAY_SIGNING_SECRET 签发 5 分钟凭证，FastAPI 只验签，不做微信登录。
凭证内容只含：用户散列、条目 ID、过期时间、随机 nonce。
格式：由云函数侧约定，base64url(json).hmac_sha256_hex。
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


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def extract_bearer_token(authorization: Optional[str]) -> str:
    """安全提取 Authorization 头中的 Bearer token。"""
    if not isinstance(authorization, str):
        return ""
    raw = authorization.strip()
    if not raw:
        return ""
    if raw[:7].lower() == "bearer ":
        return raw[7:].strip()
    return raw


def verify_relay_token(token: str, user_hash: str, item_id: str) -> Optional[dict]:
    """校验 relay 凭证。

    token 格式（云函数签发）：base64url(json).hmac_sha256_hex
    安全顺序：先校验格式与 HMAC 签名，再解码 JSON 并严格校验各字段类型与有效期。
    """
    if not config.RELAY_SIGNING_SECRET:
        return None
    if not (isinstance(token, str) and isinstance(user_hash, str) and isinstance(item_id, str)):
        return None
    if not token or not user_hash or not item_id or len(token) > MAX_TOKEN_LENGTH:
        return None

    try:
        payload_b64, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    if not payload_b64 or len(sig) != 64:
        return None

    # 1. 先验签，再解析不可信 payload
    expected = hmac.new(
        config.RELAY_SIGNING_SECRET.encode(), payload_b64.encode(), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, sig.lower()):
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
