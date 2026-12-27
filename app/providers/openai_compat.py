"""Generic OpenAI-compatible transparent garment & vision provider (zero hardcoded hosts)."""
from __future__ import annotations

import base64
import json
import os
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx

from app.alpha_matte import key_out_studio_background
from app.cloth_parse import normalize_cloth, normalize_safety, parse_model_json
from app.providers.base import BaseProvider, ProviderError, TransparentResult


def _require_https(raw: str, env_name: str) -> str:
    value = str(raw or "").strip().rstrip("/")
    parsed = urlparse(value)
    if not value or parsed.scheme != "https" or not parsed.hostname:
        raise ProviderError("UPSTREAM_CONFIG", f"缺少或非法 HTTPS 配置: {env_name}", 500)
    return value


class OpenAICompatProvider(BaseProvider):
    """Pluggable provider for any OpenAI-compatible /images/edits + /chat/completions gateway."""

    name = "openai_compat"

    def __init__(self, env: Optional[Dict[str, str]] = None) -> None:
        src = os.environ if env is None else env
        self.base_url = _require_https(src.get("OPENAI_COMPAT_BASE_URL", ""), "OPENAI_COMPAT_BASE_URL")
        self.api_key = str(src.get("OPENAI_COMPAT_API_KEY", "") or "").strip()
        if not self.api_key:
            raise ProviderError("UPSTREAM_CONFIG", "缺少 OPENAI_COMPAT_API_KEY", 500)
        self.image_model = str(src.get("OPENAI_COMPAT_IMAGE_MODEL", "") or "").strip()
        if not self.image_model:
            raise ProviderError("UPSTREAM_CONFIG", "缺少 OPENAI_COMPAT_IMAGE_MODEL", 500)
        self.vision_model = str(src.get("OPENAI_COMPAT_VISION_MODEL", "") or "").strip()
        self.auto_matte = str(src.get("OPENAI_COMPAT_AUTO_MATTE", "true")).strip().lower() != "false"
        self.timeout = float(src.get("UPSTREAM_TIMEOUT", "180") or 180)

    async def analyze_cloth(self, image_ref: str, channel: Optional[Dict[str, Any]] = None) -> dict:
        ch = channel or {}
        base_url = _require_https(ch.get("base_url") or self.base_url, "OPENAI_COMPAT_BASE_URL")
        api_key = str(ch.get("api_key") or self.api_key).strip()
        model = str(ch.get("model") or self.vision_model).strip()
        if not api_key or not model:
            raise ProviderError("UPSTREAM_CONFIG", "视觉模型未配置", 500)

        payload = {
            "model": model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Inspect the garment image and return JSON with safety_check and cloth."},
                        {"type": "image_url", "image_url": {"url": image_ref}},
                    ],
                }
            ],
        }
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
            )
        if resp.status_code != 200:
            raise ProviderError(f"UPSTREAM_{resp.status_code}", f"上游返回 {resp.status_code}", 502)
        try:
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = parse_model_json(content) if isinstance(content, str) else content
        except Exception as exc:
            raise ProviderError("UPSTREAM_PARSE", f"视觉响应解析失败: {exc}", 502) from exc
        if not isinstance(parsed, dict):
            raise ProviderError("UPSTREAM_PARSE", "视觉响应不是 JSON 对象", 502)
        return {
            "safety_check": normalize_safety(parsed.get("safety_check")),
            "cloth": normalize_cloth(parsed.get("cloth")),
        }

    async def generate_transparent(self, image_bytes: bytes, meta: Dict[str, Any]) -> TransparentResult:
        prompt = str((meta or {}).get("prompt") or "Clean studio flat-lay garment cutout with transparent background.")
        mime = str((meta or {}).get("mime") or "image/jpeg")
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
            resp = await client.post(
                f"{self.base_url}/images/edits",
                headers={"Authorization": f"Bearer {self.api_key}"},
                data={"model": self.image_model, "prompt": prompt, "response_format": "b64_json", "n": "1"},
                files={"image": ("garment.jpg", image_bytes, mime)},
            )
        if resp.status_code != 200:
            raise ProviderError(f"UPSTREAM_{resp.status_code}", f"生图上游返回 {resp.status_code}", 502)
        try:
            b64 = resp.json()["data"][0]["b64_json"]
            raw_bytes = base64.b64decode("".join(str(b64).split()))
        except Exception as exc:
            raise ProviderError("UPSTREAM_PARSE", f"生图响应缺少有效 b64_json: {exc}", 502) from exc

        png_bytes = key_out_studio_background(raw_bytes, auto_center=True) if self.auto_matte else raw_bytes
        return TransparentResult(png_bytes=png_bytes, meta={"provider": self.name, "model": self.image_model})
