"""ArcAI 供应商实现（OpenAI 兼容 images/edits 格式）。

参数从环境变量读取，不硬编码。上游详细错误仅记录在服务端日志，不向客户端透传内部细节。
"""
import asyncio
import base64
import binascii
import io
import logging
from typing import Any, Dict, Optional

import httpx
from PIL import Image

from .. import config
from ..cloth_parse import USER_PROMPT, normalize_cloth, normalize_safety, parse_model_json
from .base import BaseProvider, ProviderError, TransparentResult

logger = logging.getLogger("wardrobe.provider.arcai")

_DEFAULT_TRANSPARENT_PROMPT = (
    "Fashion item only, transparent background, keep the clothing item's category, "
    "silhouette, color, texture and structure unchanged, clean edges, centered product shot."
)
_DEFAULT_NEGATIVE_PROMPT = (
    "multiple clothes, human model, human face, hands, feet, arms, legs, torso, "
    "body parts, portrait, nudity, pornography, adult content, sexual content, "
    "erotic pose, clutter, text, watermark, logo, hanger, rack, background objects, "
    "messy edges, blurry, cropped, low quality"
)
_MIME_TO_FILENAME = {
    "image/jpeg": "input.jpg",
    "image/webp": "input.webp",
    "image/png": "input.png",
}

# 共享连接池：复用 TLS 连接，避免每次调用都重新握手。
# 按事件循环缓存：生产环境只有一个循环；测试里每次 asyncio.run 会拿到新的 client。
_client_slot: Dict[str, Any] = {"loop": None, "client": None}

# 模型声称看不到图片时常见的表述。命中即视为上游未收到图片（解析失败），
# 触发降级而不是把“凭空放行”的结果当真。
_NO_IMAGE_MARKERS = (
    "没有图片", "未提供图片", "无法查看图片", "无法看到图片", "未看到图片", "没有看到图片",
    "无法访问图片", "无法加载图片", "未收到图片", "图片缺失",
    "no image", "image was not provided", "cannot see the image", "can't see the image",
    "unable to view the image", "unable to see the image", "image is not available",
)


def get_http_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _client_slot["client"]
    if client is None or client.is_closed or _client_slot["loop"] is not loop:
        client = httpx.AsyncClient(timeout=config.UPSTREAM_TIMEOUT)
        _client_slot.update(loop=loop, client=client)
    return client


async def close_http_client() -> None:
    client = _client_slot["client"]
    _client_slot.update(loop=None, client=None)
    if client is not None and not client.is_closed:
        await client.aclose()


def _looks_like_no_image(text: Any) -> bool:
    return isinstance(text, str) and any(marker in text.lower() for marker in _NO_IMAGE_MARKERS)


def _has_garment_details(cloth: Any) -> bool:
    return isinstance(cloth, dict) and any(
        isinstance(cloth.get(field), str) and cloth[field].strip()
        for field in ("category", "sub_category", "description")
    )


class ArcAIProvider(BaseProvider):
    name = "arcai"

    def __init__(self):
        if not config.ARCAI_IMAGE_API_KEY:
            raise ProviderError(
                "UPSTREAM_CONFIG", "上游服务配置未就绪", 500
            )

    async def generate_transparent(self, image_bytes: bytes, meta: Dict[str, Any]) -> TransparentResult:
        url = f"{config.ARCAI_BASE_URL.rstrip('/')}/images/edits"
        mime = meta.get("mime", "image/png")
        filename = _MIME_TO_FILENAME.get(mime, "input.png")

        prompt = meta.get("prompt", _DEFAULT_TRANSPARENT_PROMPT)
        negative_prompt = meta.get("negative_prompt", _DEFAULT_NEGATIVE_PROMPT)

        files = {
            "image": (filename, image_bytes, mime),
        }
        data = {
            "model": config.ARCAI_IMAGE_MODEL,
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "background": "transparent",
            "output_format": "png",
            "n": "1",
            "size": meta.get("size", "auto"),
            "quality": meta.get("quality", "auto"),
            "response_format": "b64_json",
        }

        headers = {
            "Authorization": f"Bearer {config.ARCAI_IMAGE_API_KEY}",
        }

        try:
            resp = await get_http_client().post(
                url, files=files, data=data, headers=headers, timeout=config.UPSTREAM_TIMEOUT
            )
        except httpx.TimeoutException:
            raise ProviderError("UPSTREAM_TIMEOUT", "上游生图超时", 504)
        except httpx.RequestError as e:
            logger.warning("Upstream image request error: %s", type(e).__name__)
            raise ProviderError("UPSTREAM_NETWORK", "上游网络异常", 502)

        status = resp.status_code
        if status == 200:
            try:
                body = resp.json()
                b64 = body["data"][0]["b64_json"]
                if not isinstance(b64, str):
                    raise ValueError("upstream image b64_json is not string")
                cleaned_b64 = "".join(b64.split())
                if len(cleaned_b64) > (config.MAX_RESULT_PNG_BYTES * 4 // 3 + 1024):
                    raise ValueError("upstream image exceeds max allowed size")
                raw_bytes = base64.b64decode(cleaned_b64, validate=True)
                if len(raw_bytes) > config.MAX_RESULT_PNG_BYTES:
                    raise ValueError("decoded image exceeds max allowed size")
                png_bytes = _ensure_png_bytes(raw_bytes)
                return TransparentResult(png_bytes=png_bytes, meta={"upstream_model": config.ARCAI_IMAGE_MODEL})
            except (KeyError, IndexError, ValueError, binascii.Error) as e:
                logger.warning("Upstream image parse error: %s", e)
                raise ProviderError("UPSTREAM_PARSE", "上游返回解析失败", 502)

        logger.warning("Upstream image error status=%s detail=%s", status, data_msg(resp))
        if status == 400:
            raise ProviderError("UPSTREAM_400", "上游请求参数被拒绝", 400)
        if status == 429:
            raise ProviderError("UPSTREAM_RATE_LIMIT", "上游服务繁忙，请稍后重试", 429)
        if status >= 500:
            raise ProviderError("UPSTREAM_502", "上游服务暂时不可用", 502)

        raise ProviderError("UPSTREAM_ERROR", "上游生图失败", 502)

    async def analyze_cloth(self, image_ref: str, channel: Optional[Dict[str, Any]] = None) -> dict:
        """一次视觉调用同时完成预检和描述，返回 safety_check 与 cloth。

        image_ref 应为 data:image/...;base64 内联图（见 image_prep）。在实测的
        gemini-4-neon 通道上，直接传 HTTPS URL 可能导致模型未收到图片。
        channel 形如 {"name","api_key","model","base_url"}；缺省时回落到 ARCAI_VISION_*。
        本方法只在上游故障或输出不合规时抛 ProviderError；
        安全拦截属于正常返回数据，不会抛异常，因此降级不会绕过安全判定。
        """
        api_key = (channel or {}).get("api_key") or config.ARCAI_VISION_API_KEY
        model = (channel or {}).get("model") or config.ARCAI_VISION_MODEL
        base_url = ((channel or {}).get("base_url") or config.ARCAI_BASE_URL).rstrip("/")
        channel_name = (channel or {}).get("name", "openai")

        if not model:
            raise ProviderError("UPSTREAM_CONFIG", "视觉服务配置未就绪", 500)
        if not api_key:
            raise ProviderError("UPSTREAM_CONFIG", f"视觉通道 {channel_name} 未配置密钥", 500)
        payload = {
            "model": model,
            "temperature": 0.1,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": USER_PROMPT},
                    {"type": "image_url", "image_url": {"url": image_ref}},
                ],
            }],
        }
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        url = f"{base_url}/chat/completions"
        try:
            resp = await get_http_client().post(
                url, json=payload, headers=headers, timeout=config.UPSTREAM_TIMEOUT
            )
        except httpx.TimeoutException:
            raise ProviderError("UPSTREAM_TIMEOUT", "上游视觉模型超时", 504)
        except httpx.RequestError as e:
            logger.warning("Upstream vision request error channel=%s: %s", channel_name, type(e).__name__)
            raise ProviderError("UPSTREAM_NETWORK", "上游网络异常", 502)
        if resp.status_code != 200:
            logger.warning(
                "Upstream vision error channel=%s model=%s status=%s",
                channel_name, model, resp.status_code,
            )
            raise ProviderError(f"UPSTREAM_{resp.status_code}", "视觉模型调用失败", 502)
        try:
            choice = resp.json()["choices"][0]
            if choice.get("finish_reason") == "content_filter" or (choice.get("message") or {}).get("refusal"):
                return {"safety_check": {"allow": False, "reason": "上游内容安全拦截", "issues": []}, "cloth": {}}
            content = choice["message"]["content"]
            if isinstance(content, list):
                content = "\n".join(item["text"] for item in content if isinstance(item, dict) and isinstance(item.get("text"), str))
            if not isinstance(content, str):
                raise ValueError("upstream vision content is not text")
            parsed = parse_model_json(content)
        except (AttributeError, KeyError, IndexError, TypeError, ValueError) as e:
            logger.warning("Upstream vision parse error: %s", type(e).__name__)
            raise ProviderError("UPSTREAM_PARSE", "视觉结果解析失败", 502) from e
        safety = parsed.get("safety_check") or parsed.get("safetyCheck")
        if not isinstance(safety, dict) or not isinstance(safety.get("allow"), bool):
            raise ProviderError("UPSTREAM_PARSE", "视觉结果缺少安全校验字段", 502)
        cloth = parsed.get("cloth")
        normalized = normalize_safety(safety)
        if not normalized["allow"]:
            # 只有明确缺图且没有安全问题的回复才能降级；有效拒绝优先于衣物字段校验。
            missing = (
                not safety["allow"] and not normalized["issues"]
                and normalize_safety({**safety, "allow": True})["allow"]
                and not _has_garment_details(cloth) and _looks_like_no_image(safety.get("reason"))
            )
            if not missing:
                return {"safety_check": normalized, "cloth": normalize_cloth(cloth if isinstance(cloth, dict) else None)}
        elif _has_garment_details(cloth) and not any(
            _looks_like_no_image(text)
            for text in (safety.get("reason"), cloth.get("description"), cloth.get("sub_category"))
        ):
            return {"safety_check": normalized, "cloth": normalize_cloth(cloth)}
        logger.warning("Upstream vision returned no usable observation channel=%s model=%s", channel_name, model)
        raise ProviderError("UPSTREAM_PARSE", "视觉结果未包含有效的图片识别信息", 502)


def _ensure_png_bytes(raw_bytes: bytes) -> bytes:
    """ArcAI 偶尔忽略 output_format=png 而返回带 alpha 的 WebP，按魔数自动转为 PNG。"""
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        Image.MAX_IMAGE_PIXELS = max(1, config.MAX_DIMENSION * config.MAX_DIMENSION)
        with Image.open(io.BytesIO(raw_bytes)) as img:
            w, h = img.size
            if w <= 0 or h <= 0 or max(w, h) > config.MAX_DIMENSION:
                raise ValueError("upstream webp exceeds max dimension")
            img.load()
            buf = io.BytesIO()
            img.convert("RGBA").save(buf, format="PNG")
            out = buf.getvalue()
            if len(out) > config.MAX_RESULT_PNG_BYTES:
                raise ValueError("converted png exceeds max allowed size")
            return out
    return raw_bytes


def data_msg(resp: httpx.Response) -> str:
    """安全地提取上游错误信息用于服务端日志，不泄露密钥。"""
    try:
        body = resp.json()
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                return str(err.get("message", ""))[:200]
            return str(err)[:200]
        return resp.text[:200]
    except Exception:
        return resp.text[:200]
