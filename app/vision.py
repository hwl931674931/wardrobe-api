"""视觉通道降级调度。

按 config.VISION_CHANNELS 的顺序依次尝试视觉调用（由 VISION_FALLBACK_CHAIN 决定，例如 openai -> gemini）。
只在「上游故障」「单通道凭证/限流问题」或「输出无法解析」时降级到下一个通道。

安全约束：
- 图片在本地降采样后以 base64 内联发送，所有通道看到的是同一张图；
  不再把 https 链接交给网关，避免实测 gemini-4-neon 读不到远程图片的问题。
- 安全拦截（safety_check.allow=False）是正常返回数据，不抛异常，因此不会触发降级，
  也不存在通过切换通道绕过内容安全判定的可能。
- 每次降级都记录通道名与错误码，便于排查上游封号/限流。
"""
import asyncio
import logging
from typing import Any, Dict, Tuple

from . import config
from .circuit_breaker import vision_circuit_breaker
from .image_prep import ImagePrepError, to_inline_data_uri
from .metrics import metrics
from .providers.base import BaseProvider, ProviderError

logger = logging.getLogger("wardrobe.vision")

# 允许降级的错误码前缀：
# - 上游 5xx / 超时 / 网络 / 输出解析失败：换通道可能成功
# - 401 / 403 / 429：每个通道的 key 独立，主通道封号或限流时备用通道仍可用
_FALLBACK_PREFIXES = (
    "UPSTREAM_5", "UPSTREAM_TIMEOUT", "UPSTREAM_NETWORK", "UPSTREAM_PARSE",
    "UPSTREAM_401", "UPSTREAM_403", "UPSTREAM_429",
)


def _is_fallbackable(code: str) -> bool:
    """上游故障、单通道凭证/限流问题与输出解析失败才允许换通道；配置类与 400 错误直接失败。"""
    if not code:
        return False
    return any(code.startswith(p) for p in _FALLBACK_PREFIXES)


def _channel_budget(idx: int, total_channels: int, remaining: float, fallback: bool) -> float:
    """首通道拿剩余预算的 VISION_PRIMARY_BUDGET_RATIO，之后的通道平分剩余时间。"""
    if not fallback or total_channels <= 1:
        return remaining
    if idx == 0:
        ratio = min(max(config.VISION_PRIMARY_BUDGET_RATIO, 0.1), 1.0)
        return remaining * ratio
    return remaining / (total_channels - idx)


async def analyze_with_fallback(image_bytes: bytes, provider: BaseProvider) -> Tuple[Dict[str, Any], str]:
    """依次尝试视觉通道，返回 (解析结果, 实际成功的通道名)。

    image_bytes 是已经通过安全下载与尺寸校验的原图；这里统一降采样并转成 data URI。
    provider 由调用方传入，避免在调度层重复实例化供应商。
    所有通道都失败时抛出最后一个通道的 ProviderError。
    """
    channels = config.VISION_CHANNELS
    if not channels:
        raise ProviderError("UPSTREAM_CONFIG", "未配置可用的视觉通道", 500)

    try:
        # Pillow 解码/缩放是 CPU 密集型，放到线程池，避免阻塞事件循环
        image_ref = await asyncio.to_thread(to_inline_data_uri, image_bytes)
    except ImagePrepError as exc:
        logger.warning("Vision image prep failed: %s", exc)
        raise ProviderError("BAD_IMAGE", "无法解析的图片", 400) from exc

    fallback = config.VISION_FALLBACK_ENABLED
    loop = asyncio.get_running_loop()
    deadline = loop.time() + min(config.VISION_TOTAL_BUDGET, config.UPSTREAM_TIMEOUT)
    last_error: ProviderError = ProviderError("UPSTREAM_CONFIG", "视觉服务配置未就绪", 500)

    for idx, channel in enumerate(channels):
        name = channel.get("name", f"ch{idx}")
        is_last = idx == len(channels) - 1
        if fallback and not is_last and not vision_circuit_breaker.allow_request(name):
            metrics.inc("vision_circuit_skip_total")
            logger.warning("Vision channel=%s circuit open; skipping directly to next channel", name)
            continue
        try:
            metrics.inc("vision_requests_total")
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise ProviderError("UPSTREAM_TIMEOUT", "上游视觉模型超时", 504)
            budget = _channel_budget(idx, len(channels), remaining, fallback)
            try:
                result = await asyncio.wait_for(provider.analyze_cloth(image_ref, channel), timeout=budget)
            except asyncio.TimeoutError as exc:
                raise ProviderError("UPSTREAM_TIMEOUT", "上游视觉模型超时", 504) from exc
            vision_circuit_breaker.record_success(name)
            if idx > 0:
                metrics.inc("vision_fallback_total")
                logger.warning("Vision fallback succeeded on channel=%s (attempt %d)", name, idx + 1)
            return result, name
        except ProviderError as e:
            last_error = e
            if _is_fallbackable(e.code):
                vision_circuit_breaker.record_failure(name)
            if not fallback or is_last or not _is_fallbackable(e.code):
                logger.warning("Vision channel=%s failed code=%s; no further fallback", name, e.code)
                raise
            logger.warning("Vision channel=%s failed code=%s; falling back to next channel", name, e.code)

    raise last_error
