"""ArcAI 供应商实现（OpenAI 兼容 images/edits 格式）。

参数从环境变量读取，不硬编码。上游详细错误仅记录在服务端日志，不向客户端透传内部细节。
"""
import base64
import json
import logging
from typing import Any, Dict

import httpx

from .. import config
from ..cloth_parse import USER_PROMPT, normalize_cloth, normalize_safety, parse_model_json
from .base import BaseProvider, ProviderError, TransparentResult

logger = logging.getLogger("wardrobe.provider.arcai")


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

        prompt = meta.get(
            "prompt",
            "Remove the background of this clothing item, output a transparent PNG. "
            "Keep the clothing item's category, silhouette, color and structure unchanged. "
            "Do not add a white background, checkerboard, mannequin, hanger or watermark.",
        )

        files = {
            "image": ("input.png", image_bytes, mime),
        }
        data = {
            "model": config.ARCAI_IMAGE_MODEL,
            "prompt": prompt,
            "n": "1",
            "size": meta.get("size", "auto"),
            "quality": meta.get("quality", "auto"),
            "response_format": "b64_json",
        }

        headers = {
            "Authorization": f"Bearer {config.ARCAI_IMAGE_API_KEY}",
        }

        try:
            async with httpx.AsyncClient(timeout=config.UPSTREAM_TIMEOUT) as client:
                resp = await client.post(url, files=files, data=data, headers=headers)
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
                png_bytes = base64.b64decode(cleaned_b64, validate=True)
                if len(png_bytes) > config.MAX_RESULT_PNG_BYTES:
                    raise ValueError("decoded png exceeds max allowed size")
                return TransparentResult(png_bytes=png_bytes, meta={"upstream_model": config.ARCAI_IMAGE_MODEL})
            except (KeyError, IndexError, ValueError, base64.binascii.Error) as e:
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

    async def analyze_cloth(self, image_url: str) -> dict:
        """一次视觉调用同时完成预检和描述，返回 safety_check 与 cloth。"""
        if not config.ARCAI_VISION_MODEL:
            raise ProviderError("UPSTREAM_CONFIG", "视觉服务配置未就绪", 500)
        payload = {
            "model": config.ARCAI_VISION_MODEL,
            "temperature": 0.1,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": USER_PROMPT},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            }],
        }
        headers = {"Authorization": f"Bearer {config.ARCAI_VISION_API_KEY}", "Content-Type": "application/json"}
        url = f"{config.ARCAI_BASE_URL.rstrip('/')}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=config.UPSTREAM_TIMEOUT) as client:
                resp = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException:
            raise ProviderError("UPSTREAM_TIMEOUT", "上游视觉模型超时", 504)
        except httpx.RequestError as e:
            logger.warning("Upstream vision request error: %s", type(e).__name__)
            raise ProviderError("UPSTREAM_NETWORK", "上游网络异常", 502)
        if resp.status_code != 200:
            logger.warning("Upstream vision error status=%s detail=%s", resp.status_code, data_msg(resp))
            raise ProviderError(f"UPSTREAM_{resp.status_code}", "视觉模型调用失败", 502)
        try:
            content = resp.json()["choices"][0]["message"]["content"]
            if isinstance(content, list):
                content = "\n".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
            parsed = parse_model_json(content)
        except (KeyError, IndexError, ValueError, json.JSONDecodeError) as e:
            logger.warning("Upstream vision parse error: %s", e)
            raise ProviderError("UPSTREAM_PARSE", "视觉结果解析失败", 502)
        safety = parsed.get("safety_check") or parsed.get("safetyCheck")
        if not isinstance(safety, dict) or not isinstance(safety.get("allow"), bool):
            raise ProviderError("UPSTREAM_PARSE", "视觉结果缺少安全校验字段", 502)
        return {"safety_check": normalize_safety(safety), "cloth": normalize_cloth(parsed.get("cloth"))}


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
