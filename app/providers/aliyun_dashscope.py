"""Pluggable Aliyun DashScope async image-to-image provider for wardrobe-api (zero hardcoded hosts)."""
from __future__ import annotations

import asyncio
import base64
import os
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx

from app.alpha_matte import key_out_studio_background
from app.cloth_parse import normalize_cloth, normalize_safety, parse_model_json
from app.providers.base import BaseProvider, ProviderError, TransparentResult


def _require_https_url(raw: str, env_name: str) -> str:
    value = str(raw or "").strip().rstrip("/")
    parsed = urlparse(value)
    if not value or parsed.scheme != "https" or not parsed.hostname:
        raise ProviderError("UPSTREAM_CONFIG", f"缺少或非法 HTTPS 配置: {env_name}", 500)
    return value


class AliyunDashScopeProvider(BaseProvider):
    """Calls Aliyun DashScope async image synthesis + optional studio background matting."""

    name = "aliyun_dashscope"

    def __init__(self, env: Optional[Dict[str, str]] = None) -> None:
        src = os.environ if env is None else env
        self.image_endpoint = _require_https_url(src.get("ALIYUN_IMAGE_BASE_URL", ""), "ALIYUN_IMAGE_BASE_URL")
        self.task_base_url = _require_https_url(src.get("ALIYUN_TASK_BASE_URL", ""), "ALIYUN_TASK_BASE_URL")
        self.api_key = str(src.get("ALIYUN_API_KEY", "") or "").strip()
        if not self.api_key:
            raise ProviderError("UPSTREAM_CONFIG", "缺少 ALIYUN_API_KEY", 500)
        self.image_model = str(src.get("ALIYUN_IMAGE_MODEL", "") or "").strip()
        if not self.image_model:
            raise ProviderError("UPSTREAM_CONFIG", "缺少 ALIYUN_IMAGE_MODEL", 500)
        self.vision_base_url = str(src.get("ALIYUN_VISION_BASE_URL", "") or "").strip().rstrip("/")
        self.vision_model = str(src.get("ALIYUN_VISION_MODEL", "") or "").strip()
        self.poll_interval = max(0.05, float(src.get("ALIYUN_POLL_INTERVAL_SEC", "2.0") or 2.0))
        self.max_polls = max(1, int(src.get("ALIYUN_MAX_POLLS", "60") or 60))
        self.auto_matte = str(src.get("ALIYUN_AUTO_MATTE", "true")).strip().lower() != "false"
        self.timeout = float(src.get("UPSTREAM_TIMEOUT", "60") or 60)

    async def analyze_cloth(self, image_ref: str, channel: Optional[Dict[str, Any]] = None) -> dict:
        ch = channel or {}
        base_url = _require_https_url(ch.get("base_url") or self.vision_base_url, "ALIYUN_VISION_BASE_URL")
        api_key = str(ch.get("api_key") or self.api_key).strip()
        model = str(ch.get("model") or self.vision_model).strip()
        if not api_key or not model:
            raise ProviderError("UPSTREAM_CONFIG", "阿里云视觉模型未配置", 500)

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
            raise ProviderError(f"UPSTREAM_{resp.status_code}", f"视觉上游返回 {resp.status_code}", 502)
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
        mime = str((meta or {}).get("mime") or "image/jpeg")
        prompt = str((meta or {}).get("prompt") or "将衣物提取为纯白干净背景平铺展示图，保持版型与颜色不变。")
        source_url = str((meta or {}).get("source_url") or "").strip()
        if not source_url.startswith("https://"):
            source_url = f"data:{mime};base64,{base64.b64encode(image_bytes).decode('ascii')}"

        submit_body = {
            "model": self.image_model,
            "input": {"function": "stylization_all", "prompt": prompt, "base_image_url": source_url},
            "parameters": {"n": 1, "size": "1024*1024"},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-DashScope-Async": "enable",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
            sub = await client.post(self.image_endpoint, headers=headers, json=submit_body)
            if sub.status_code != 200:
                raise ProviderError(f"UPSTREAM_{sub.status_code}", f"提交失败: {sub.status_code}", 502)
            task_id = str(((sub.json().get("output") or {}).get("task_id")) or "").strip()
            if not task_id:
                raise ProviderError("UPSTREAM_PARSE", "未返回 task_id", 502)

            result_url = ""
            for _ in range(self.max_polls):
                poll = await client.get(
                    f"{self.task_base_url}/{task_id}",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
                if poll.status_code != 200:
                    raise ProviderError(f"UPSTREAM_{poll.status_code}", f"查询失败: {poll.status_code}", 502)
                output = poll.json().get("output") or {}
                status = str(output.get("task_status") or "").upper()
                if status == "SUCCEEDED":
                    results = output.get("results") or []
                    result_url = str((results[0].get("url") if results else output.get("image_url")) or "").strip()
                    break
                if status in ("FAILED", "CANCELED", "CANCELLED", "UNKNOWN"):
                    raise ProviderError("UPSTREAM_TASK_FAILED", str(output.get("message") or status), 502)
                await asyncio.sleep(self.poll_interval)

            if not result_url.startswith("https://"):
                raise ProviderError("UPSTREAM_TIMEOUT", "阿里云任务超时或未返回有效 HTTPS 图片地址", 504)

            img_resp = await client.get(result_url)
            if img_resp.status_code != 200:
                raise ProviderError(f"UPSTREAM_{img_resp.status_code}", "结果图下载失败", 502)
            raw_bytes = img_resp.content

        png_bytes = key_out_studio_background(raw_bytes, auto_center=True) if self.auto_matte else raw_bytes
        return TransparentResult(png_bytes=png_bytes, meta={"provider": self.name, "task_id": task_id})
