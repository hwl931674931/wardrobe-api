"""任务管理：SQLite 持久化状态 + 内存热缓存原图 + 后台 worker。

安全加固要点：
- 任务执行时先执行安全预检与描述，校验 safety_check.allow 为 True 后才允许生图与交付，
  防止客户端跳过 /v1/wardrobe/precheck 直接调用生图接口绕过内容安全。
- 若复跑时已有结果图但安全预检不通过，立即清除结果图（keep_png=False）。
- 内部异常仅记入服务端日志，不向客户端透传原始异常栈或依赖信息。
- 审计日志中的 user_hash 经过 sign_user_hash 脱敏（配置 TASK_SIGNING_SECRET 时）。
"""
import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Set

from fastapi import HTTPException

from . import config
from .auth import sign_user_hash, task_key
from .png_check import is_valid_transparent_png
from .providers.base import BaseProvider, ProviderError, TransparentResult
from .providers.registry import get_provider
from .rate_limit import global_concurrency
from .redis_store import redis_coordinator
from .storage import storage
from .url_guard import download_image_safely, validate_image_url
from .vision import analyze_with_fallback

logger = logging.getLogger("wardrobe.tasks")
_BACKGROUND_TASKS: Set[asyncio.Task[Any]] = set()
_PRECHECK_REUSE_TTL = 600.0


def _try_reuse_precheck(user_hash: str, item_id: str, safe_url: str) -> Optional[Dict[str, Any]]:
    """若同用户同条目同 URL 在短时间内刚通过 /precheck，复用其完整解析结果，避免重复扣视觉费用。"""
    pipe = storage.get_pipeline(user_hash, item_id)
    if not pipe or pipe.get("image_url") != safe_url or pipe.get("error_code"):
        return None
    updated_at = pipe.get("updated_at") or 0
    if (time.time() - updated_at) > _PRECHECK_REUSE_TTL:
        return None
    raw_precheck = pipe.get("precheck")
    if not raw_precheck:
        return None
    try:
        parsed = json.loads(raw_precheck)
    except Exception:
        return None
    if (
        isinstance(parsed, dict)
        and isinstance(parsed.get("safety_check"), dict)
        and parsed["safety_check"].get("allow") is True
        and isinstance(parsed.get("cloth"), dict)
    ):
        return parsed
    return None


@dataclass
class Task:
    key: str
    user_hash: str
    item_id: str
    status: str  # queued / processing / succeeded / failed
    created_at: float
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    elapsed: float = 0.0
    result_png: Optional[bytes] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)


class TaskStore:
    """SQLite 持久化 + 内存热缓存原图。"""

    def __init__(self):
        self._images: Dict[str, bytes] = {}

    def create(self, user_hash: str, item_id: str, image_bytes: bytes,
               meta: Dict[str, Any]) -> Task:
        key = task_key(user_hash, item_id)
        t = Task(
            key=key, user_hash=user_hash, item_id=item_id,
            status="queued", created_at=time.time(), meta=meta,
        )
        self._images[key] = image_bytes
        if redis_coordinator.enabled:
            redis_coordinator.set_task_image(key, image_bytes)
        storage.create_task(key, user_hash, item_id, meta)
        return t

    def get(self, key: str) -> Optional[Task]:
        row = storage.get_task(key)
        if row is None:
            return None
        return Task(
            key=row["task_key"],
            user_hash=row["user_hash"],
            item_id=row["item_id"],
            status=row["status"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            elapsed=row["elapsed"] or 0.0,
            result_png=bytes(row["result_png"]) if row["result_png"] is not None else None,
            error_code=row["error_code"],
            error_message=row["error_message"],
            meta=json.loads(row["result_json"]) if row["result_json"] else {},
        )

    def remember_image(self, key: str, image_bytes: bytes) -> None:
        self._images[key] = image_bytes
        if redis_coordinator.enabled:
            redis_coordinator.set_task_image(key, image_bytes)

    def take_image(self, key: str) -> Optional[bytes]:
        local = self._images.pop(key, None)
        if local is not None:
            if redis_coordinator.enabled:
                redis_coordinator.pop_task_image(key)
            return local
        if redis_coordinator.enabled:
            return redis_coordinator.pop_task_image(key)
        return None

    def cleanup_expired(self):
        return storage.cleanup_expired(config.TASK_TTL)


task_store = TaskStore()


async def run_task(key: str):
    """后台 worker：先校验安全预检 -> 再生成透明图 -> 校验透明 PNG -> 写状态与审计。"""
    _row = storage.get_task(key)
    user_hash = _row["user_hash"] if _row else ""
    audit_user = sign_user_hash(user_hash)
    item_id = _row["item_id"] if _row else ""

    image_bytes = task_store.take_image(key)
    existing = storage.get_task(key)
    if image_bytes is None and not (existing and existing["result_png"]):
        storage.set_failed(key, "TASK_LOST", "原图已丢失（服务可能重启），请重新创建任务", 0.0, keep_png=False)
        storage.audit("task_lost", task_key=key, user_hash=audit_user, item_id=item_id,
                      status="failed", error_code="TASK_LOST")
        return

    t0 = time.time()
    storage.set_processing(key)

    def make_provider() -> BaseProvider:
        try:
            return get_provider(config.PROVIDER)
        except Exception as exc:
            logger.exception("Provider init failed for task=%s", key)
            raise ProviderError("PROVIDER_CONFIG", "上游服务配置异常", 500) from exc

    provider = None
    await global_concurrency.acquire()
    try:
        try:
            row = storage.get_task(key)
            source_meta = json.loads(row["meta"]) if row and row["meta"] else {}
            image_url = (source_meta.get("image_url") or "").strip()
            if not image_url:
                raise ProviderError("NO_SOURCE_URL", "缺少原图地址，无法完成安全预检与描述", 400)

            described = source_meta.get("vision_result")
            if described is None:
                try:
                    safe_url = await validate_image_url(image_url)
                except HTTPException:
                    raise ProviderError("BAD_IMAGE_URL", "原图地址不可访问", 400)
                described = _try_reuse_precheck(user_hash, item_id, safe_url)
            vision_channel = "cached"
            if described is None:
                provider = make_provider()
                vision_bytes = image_bytes
                if vision_bytes is None:
                    # 补跑描述时内存原图可能已释放：重新走 SSRF 防护的安全下载
                    try:
                        vision_bytes, _, _ = await download_image_safely(safe_url)
                    except HTTPException:
                        raise ProviderError("BAD_IMAGE_URL", "原图地址不可访问", 400)
                described, vision_channel = await analyze_with_fallback(vision_bytes, provider)
            safety = described.get("safety_check") or {}
            if not safety.get("allow", False):
                elapsed = time.time() - t0
                storage.set_failed(key, "SAFETY_REJECTED", "图片未通过内容安全校验", elapsed, keep_png=False)
                storage.save_pipeline(
                    user_hash, item_id,
                    stage="failed",
                    precheck=json.dumps(safety, ensure_ascii=False),
                    error_code="SAFETY_REJECTED",
                )
                storage.audit("task_rejected", task_key=key, user_hash=audit_user, item_id=item_id,
                              provider=config.PROVIDER, status="rejected",
                              error_code="SAFETY_REJECTED", elapsed_ms=int(elapsed * 1000))
                return

            if not source_meta.get("vision_result"):
                source_meta["vision_result"] = described
                storage.save_task_vision(key, source_meta)

            existing_result_png = row["result_png"] if row else None
            if existing_result_png is not None:
                png_bytes = bytes(existing_result_png)
            else:
                if image_bytes is None:
                    raise ProviderError("TASK_LOST", "原图已丢失（服务可能重启），请重新创建任务", 500)
                provider = provider or make_provider()
                charge_error = storage.claim_generation_charge(key, user_hash)
                if charge_error:
                    raise ProviderError(charge_error, "暂时无法提交生图", 429)
                try:
                    result: TransparentResult = await provider.generate_transparent(
                        image_bytes, {"mime": source_meta.get("mime", "image/png")}
                    )
                except ProviderError as exc:
                    if exc.code in ("UPSTREAM_TIMEOUT", "UPSTREAM_NETWORK", "UPSTREAM_502"):
                        raise ProviderError("GENERATION_UNCERTAIN", "上游接单状态未知，请勿重复提交", 502) from exc
                    raise
                except Exception as exc:
                    raise ProviderError("GENERATION_UNCERTAIN", "上游接单状态未知，请勿重复提交", 502) from exc
                png_bytes = result.png_bytes

            if not is_valid_transparent_png(png_bytes):
                elapsed = time.time() - t0
                storage.set_failed(key, "INVALID_RESULT", "生成的透明图校验未通过", elapsed)
                storage.audit("task_failed", task_key=key, user_hash=audit_user, item_id=item_id,
                              provider=config.PROVIDER, status="failed",
                              error_code="INVALID_RESULT", elapsed_ms=int(elapsed * 1000))
                return
            if existing_result_png is None:
                storage.save_generated_png(key, png_bytes)

            elapsed = time.time() - t0
            storage.save_pipeline(
                user_hash, item_id,
                stage="done",
                task_key=key,
                precheck=json.dumps(safety, ensure_ascii=False),
                describe=json.dumps(described, ensure_ascii=False),
                error_code=None,
            )
            storage.set_succeeded(key, png_bytes, elapsed, described)
            storage.audit("task_succeeded", task_key=key, user_hash=audit_user,
                          item_id=item_id, provider=config.PROVIDER,
                          status="succeeded", elapsed_ms=int(elapsed * 1000),
                          detail=f"vision_channel={vision_channel}")
        except ProviderError as e:
            elapsed = time.time() - t0
            storage.set_failed(key, e.code, e.message, elapsed, keep_png=True)
            storage.audit("task_failed", task_key=key, user_hash=audit_user, item_id=item_id,
                          provider=config.PROVIDER, status="failed",
                          error_code=e.code, elapsed_ms=int(elapsed * 1000))
        except Exception:
            elapsed = time.time() - t0
            logger.exception("Unexpected error in run_task task=%s", key)
            storage.set_failed(key, "INTERNAL", "任务处理失败，请稍后重试", elapsed, keep_png=True)
            storage.audit("task_failed", task_key=key, user_hash=audit_user, item_id=item_id,
                          provider=config.PROVIDER, status="failed",
                          error_code="INTERNAL", elapsed_ms=int(elapsed * 1000))
    finally:
        global_concurrency.release()


def schedule(key: str):
    """调度后台任务并保持强引用，避免任务在事件循环中被 GC 回收。"""
    task = asyncio.create_task(run_task(key))
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return task
