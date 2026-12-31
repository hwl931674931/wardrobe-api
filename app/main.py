"""FastAPI 入口：衣物透明图中转服务。

安全加固要点：
- 默认关闭 /docs、/redoc、/openapi.json（可通过 ENABLE_DOCS=true 开启）。
- 所有涉及上游 AI 调用的 POST 接口均强制校验 HMAC token、防重放 nonce、用户/IP 限流、日配额与全局并发控制。
- 所有接收 image_url 的接口均强制通过 url_guard 做 SSRF 校验与流式限长下载。
- query/download 严格校验 user_hash 归属一致性，download 强制执行 DOWNLOAD_TTL（默认 10 分钟）。
- 全局附加基础 HTTP 安全响应头；/health 不暴露内部供应商与模型信息。
"""
import asyncio
from contextlib import asynccontextmanager
import hmac
import json
import logging
import re
import time
from typing import Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from . import config
from .abuse_guard import auth_failure_guard
from .auth import extract_bearer_token, sign_user_hash, task_key, verify_relay_token
from .batch_ingest import MAX_BATCH_ITEMS, evaluate_batch_ingest
from .cache_audit import inspect_task_cache
from .cache_headers import compute_etag, etag_matches
from .circuit_breaker import vision_circuit_breaker
from .cluster_health import collect_cluster_health
from .cost_estimator import summarize_db_cost
from .http_helpers import (
    check_image_bytes as _check_image_bytes,
    client_ip as _client_ip,
    validate_item_id as _validate_item_id,
    validate_task_key as _validate_task_key,
    validate_user_hash as _validate_user_hash,
)
from .idempotency_audit import inspect_idempotency_store
from .ingest_advisor import build_ingest_diagnostics
from .latency_budget import evaluate_latency_budgets
from .logging_config import bind_request_id, configure_logging, unbind_request_id
from .metrics import metrics
from .pipeline_audit import inspect_pipeline_funnel
from .pipeline_view import pipeline_view as _pipeline_view, precheck_passed as _precheck_passed
from .png_check import is_valid_transparent_png
from .providers.arcai import close_http_client
from .providers.base import ProviderError
from .providers.registry import get_provider
from .provider_metrics import provider_metrics
from .provider_sla import evaluate_provider_sla
from .queue_inspector import inspect_task_queue
from .quota_analytics import inspect_daily_quotas
from .rate_limit import global_concurrency
from .redis_store import redis_coordinator
from .request_id import sanitize_or_create_request_id
from .security_headers import apply_security_headers, content_length_exceeds_limit
from .shutdown import shutdown_coordinator
from .slo_evaluator import evaluate_service_slo
from .taste_scoring import rank_outfit_candidates
from .storage import storage
from .tasks import schedule, task_store
from .url_guard import download_image_safely
from .vision import analyze_with_fallback

logger = logging.getLogger("wardrobe.main")
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
_TASK_KEY_RE = re.compile(r"^[a-f0-9]{64}$")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_UPLOAD_CHUNK_SIZE = 65536


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    configure_logging(config.LOG_FORMAT, config.LOG_LEVEL)
    if not config.ALLOWED_IMAGE_HOSTS:
        logger.warning("ALLOWED_IMAGE_HOSTS is empty; consider restricting image hosts in production.")

    async def _loop():
        while True:
            await asyncio.sleep(3600)
            try:
                task_store.cleanup_expired()
            except Exception:
                logger.exception("Periodic cleanup_expired failed")

    storage.recover_interrupted_tasks()
    cleanup_task = asyncio.create_task(_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        await shutdown_coordinator.drain(timeout=10.0)
        await close_http_client()


if redis_coordinator.enabled:
    vision_circuit_breaker.set_redis_backend(redis_coordinator)

app = FastAPI(
    title="饭饭OOTD 透明图中转",
    version="1.7.0",
    docs_url="/docs" if config.ENABLE_DOCS else None,
    redoc_url="/redoc" if config.ENABLE_DOCS else None,
    openapi_url="/openapi.json" if config.ENABLE_DOCS else None,
    lifespan=_lifespan,
)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    req_id = sanitize_or_create_request_id(request.headers.get("x-request-id"))
    request.state.request_id = req_id
    ctx_token = bind_request_id(req_id)
    t0 = time.perf_counter()
    path = request.url.path
    req_ip = _client_ip(request)
    try:
        if content_length_exceeds_limit(request.headers.get("content-length")):
            response: Response = JSONResponse(
                status_code=413,
                content={"detail": {"code": "FILE_TOO_LARGE", "message": "请求体超过大小限制"}},
            )
        elif path.startswith("/v1/"):
            ban_retry = auth_failure_guard.retry_after_if_banned(req_ip)
            if ban_retry > 0:
                response = JSONResponse(
                    status_code=429,
                    content={"detail": {"code": "AUTH_TEMP_BANNED", "message": "鉴权失败次数过多，请稍后再试"}},
                    headers={"Retry-After": str(ban_retry)},
                )
            else:
                response = await call_next(request)
                if response.status_code == 401:
                    auth_failure_guard.record_failure(req_ip)
                elif 200 <= response.status_code < 300:
                    auth_failure_guard.record_success(req_ip)
        else:
            response = await call_next(request)
    finally:
        unbind_request_id(ctx_token)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    metrics.inc("http_requests_total")
    metrics.inc(f"http_status_{response.status_code}")
    metrics.observe_ms("http_request_ms", elapsed_ms)
    apply_security_headers(response, req_id)
    return response


def _verified_payload(authorization: Optional[str], user_hash: Optional[str], item_id: str) -> tuple:
    clean_user = _validate_user_hash(user_hash)
    token = extract_bearer_token(authorization)
    payload = verify_relay_token(token, clean_user, item_id) if token else None
    if not payload:
        raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "凭证无效或已过期"})
    return payload, clean_user


def _consume_action(
    payload: dict,
    user_hash: str,
    item_id: str,
    client_ip: str,
    *,
    kind: str,
):
    if kind == "generate":
        rate_bucket = f"gen:{user_hash}"
        rate_limit = config.RATE_LIMIT_PER_MIN
        quota_bucket = user_hash
        # 提交时只检查 nonce/限流；安全与属性分析通过后，由后台原子登记生图额度。
        daily_quota = 0
        quota_msg = "今日生成次数已用完"
    else:
        rate_bucket = f"vis:{user_hash}"
        rate_limit = config.VISION_RATE_LIMIT_PER_MIN
        quota_bucket = f"vis:{user_hash}"
        daily_quota = config.VISION_DAILY_QUOTA
        quota_msg = "今日视觉分析次数已用完"

    ok, code = storage.consume_action_atomic(
        nonce=payload["nonce"],
        user_hash=user_hash,
        item_id=item_id,
        exp=float(payload.get("exp", 0)),
        client_ip=client_ip,
        rate_bucket=rate_bucket,
        rate_limit=rate_limit,
        quota_bucket=quota_bucket,
        daily_quota=daily_quota,
    )
    if not ok:
        if code == "REPLAY":
            raise HTTPException(401, detail={"code": "REPLAY", "message": "凭证已使用，请重新签发"})
        if code == "DAILY_QUOTA":
            raise HTTPException(429, detail={"code": "DAILY_QUOTA", "message": quota_msg})
        if code == "RATE_LIMITED":
            raise HTTPException(429, detail={"code": "RATE_LIMITED", "message": "请求过于频繁，请稍后再试"})
        raise HTTPException(429, detail={"code": "RATE_LIMITED", "message": "请求受限，请稍后再试"})


async def _load_task_image(file: Optional[UploadFile], image_url: str):
    if file is not None and config.ALLOW_DIRECT_FILE_UPLOAD:
        content = await _read_upload_limited(file)
        mime = (file.content_type or "image/png").split(";")[0].strip().lower()
        final_url = image_url
    else:
        content, mime, final_url = await download_image_safely(image_url)
    _check_image_bytes(content)
    return content, mime, final_url


async def _read_upload_limited(file: UploadFile) -> bytes:
    buf = bytearray()
    while True:
        chunk = await file.read(_UPLOAD_CHUNK_SIZE)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > config.MAX_UPLOAD_BYTES:
            raise HTTPException(
                413,
                detail={"code": "FILE_TOO_LARGE", "message": f"文件超过 {config.MAX_UPLOAD_BYTES // 1024 // 1024} MB"},
            )
    return bytes(buf)


async def _analyze(image_bytes: bytes) -> dict:
    """带通道降级的视觉调用。传入已安全下载并校验过的原图，返回结果里附带实际生效的通道名。"""
    await global_concurrency.acquire()
    try:
        try:
            provider = get_provider(config.PROVIDER)
            result, channel = await analyze_with_fallback(image_bytes, provider)
            result["vision_channel"] = channel
            return result
        except ProviderError as e:
            raise HTTPException(e.status, detail={"code": e.code, "message": e.message})
    finally:
        global_concurrency.release()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/ready")
def health_ready():
    from app.readiness import evaluate_readiness

    report = evaluate_readiness()
    return JSONResponse(status_code=200 if report["ready"] else 503, content=report)


@app.get("/health/cluster")
def health_cluster():
    report = collect_cluster_health()
    return JSONResponse(status_code=200 if report["status"] == "ok" else 503, content=report)


@app.get("/health/metrics")
def health_metrics(request: Request, format: Optional[str] = None):
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    fmt = str(format or "").strip().lower()
    accept = str(request.headers.get("accept", "")).lower()
    if fmt in ("prometheus", "prom", "text") or ("text/plain" in accept and "application/json" not in accept):
        return Response(
            content=metrics.render_prometheus(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )
    return metrics.snapshot()


@app.get("/health/cost-summary")
def health_cost_summary(request: Request, limit: int = 1000):
    """估算近期 AI 调用花费与去重/断点复用节省的费用（受 METRICS_ENABLED + METRICS_TOKEN 保护）。"""
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    db_file = str(getattr(storage, "_db_path", "") or f"{config.DATA_DIR}/wardrobe.db")
    return summarize_db_cost(db_file, limit=limit)


@app.get("/health/queue")
def health_queue(request: Request):
    """查询任务队列积压、超时卡死任务数与近期失败率（受 METRICS_ENABLED + METRICS_TOKEN 保护）。"""
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    db_file = str(getattr(storage, "_db_path", "") or f"{config.DATA_DIR}/wardrobe.db")
    return inspect_task_queue(db_file)


@app.get("/health/slo")
def health_slo(request: Request):
    """评估当前服务 5xx 错误率、P95 延迟与剩余错误预算（受 METRICS_ENABLED + METRICS_TOKEN 保护）。"""
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    return evaluate_service_slo(metrics.snapshot())


@app.get("/health/cache")
def health_cache(request: Request):
    """Task PNG blob cache footprint, stale-blob reclaimability, and reuse inspector."""
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    db_file = str(getattr(storage, "_db_path", "") or f"{config.DATA_DIR}/wardrobe.db")
    return inspect_task_cache(db_file, download_ttl_sec=float(config.DOWNLOAD_TTL))


@app.get("/health/idempotency")
def health_idempotency(request: Request):
    """Nonce replay backlog, tombstone error breakdown, and attempt retry hotspot inspector."""
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    db_file = str(getattr(storage, "_db_path", "") or f"{config.DATA_DIR}/wardrobe.db")
    return inspect_idempotency_store(db_file)


@app.get("/health/quotas")
def health_quotas(request: Request):
    """Daily quota saturation, near-cap user count, and masked heavy-user breakdown."""
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    db_file = str(getattr(storage, "_db_path", "") or f"{config.DATA_DIR}/wardrobe.db")
    return inspect_daily_quotas(db_file, daily_limit=int(config.DAILY_QUOTA))


@app.get("/health/pipeline")
def health_pipeline(request: Request):
    """Garment processing pipeline stage funnel, stall detector, and failure-code breakdown."""
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    db_file = str(getattr(storage, "_db_path", "") or f"{config.DATA_DIR}/wardrobe.db")
    return inspect_pipeline_funnel(db_file)


@app.get("/health/latency-budget")
def health_latency_budget(request: Request):
    """Per-stage latency budget and P99/P50 tail-amplification inspector."""
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    return evaluate_latency_budgets(metrics.snapshot())


@app.get("/health/providers")
def health_providers(request: Request):
    """Multi-channel AI provider SLA grade and failover advisory scoreboard."""
    if not config.METRICS_ENABLED:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "Not Found"})
    required_token = str(getattr(config, "METRICS_TOKEN", "") or "").strip()
    if required_token:
        supplied = extract_bearer_token(request.headers.get("authorization"))
        if not supplied or not hmac.compare_digest(supplied, required_token):
            raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "指标访问凭证无效"})
    return evaluate_provider_sla(provider_metrics.report())


@app.post("/v1/wardrobe/items/{item_id}/resume")
async def resume_item(
    item_id: str,
    request: Request,
    image_url: Optional[str] = Form(None),
    task_key: Optional[str] = Form(None),
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """已存在的任务从持久化产物继续，不重新生图。"""
    clean_item_id = _validate_item_id(item_id)
    ip = _client_ip(request)
    payload, clean_user = _verified_payload(authorization, user_hash, clean_item_id)
    if task_key:
        key = _validate_task_key(task_key)
        # 只查当前用户、当前条目；任务已清理时也不重新调用视觉模型。
        if not storage.allow_read_rate(clean_user, ip):
            raise HTTPException(429, detail={"code": "RATE_LIMITED"})
        task = task_store.get(key)
        if task is None:
            old = storage.get_task_tombstone(key, clean_user)
            if not old or old["item_id"] != clean_item_id:
                raise HTTPException(404, detail={"code": "NOT_FOUND"})
            code = old["error_code"]
            raise HTTPException(409, detail={"code": code if code in ("GENERATION_UNCERTAIN", "SAFETY_REJECTED") else "NEED_GENERATE"})
        if task.user_hash != clean_user or task.item_id != clean_item_id:
            raise HTTPException(404, detail={"code": "NOT_FOUND"})
        if task is not None and task.error_code in ("GENERATION_UNCERTAIN", "SAFETY_REJECTED"):
            raise HTTPException(409, detail={"code": task.error_code})
        if task and task.status in ("queued", "processing"):
            raise HTTPException(409, detail={"code": "GENERATE_NOT_READY"})
        expired = task and task.status == "succeeded" and task.finished_at is not None and (
            time.time() - task.finished_at > config.DOWNLOAD_TTL
        )
        if not task or not task.result_png or expired:
            raise HTTPException(409, detail={"code": "NEED_GENERATE"})
        if task.status == "failed":
            if storage.claim_failed_for_retry(key):
                schedule(key)
            raise HTTPException(409, detail={"code": "GENERATE_NOT_READY"})
        return {"itemId": clean_item_id, "taskKey": key, "stage": "done", "describe": task.meta}

    _consume_action(payload, clean_user, clean_item_id, ip, kind="vision")

    row = storage.get_pipeline(clean_user, clean_item_id)
    stage = row["stage"] if row else "precheck"
    if stage == "failed":
        if not _precheck_passed(row):
            stage = "precheck"
        elif row.get("task_key"):
            stage = "describe"
        else:
            stage = "generate"
    if stage == "done":
        return _pipeline_view(row)

    current_url = (image_url or "").strip()
    if stage == "precheck" or not row:
        if not current_url:
            raise HTTPException(400, detail={"code": "NO_IMAGE", "message": "缺少 image_url"})
        content, _, final_url = await download_image_safely(current_url)
        _check_image_bytes(content)
        result = await _analyze(content)
        if not result["safety_check"]["allow"]:
            storage.save_pipeline(
                clean_user, clean_item_id,
                image_url=final_url,
                stage="failed",
                precheck=json.dumps(result["safety_check"], ensure_ascii=False),
                error_code="SAFETY_REJECTED",
            )
            return _pipeline_view(storage.get_pipeline(clean_user, clean_item_id))
        storage.save_pipeline(
            clean_user, clean_item_id,
            image_url=final_url,
            stage="generate",
            precheck=json.dumps(result, ensure_ascii=False),
            error_code=None,
        )
        stage = "generate"
        row = storage.get_pipeline(clean_user, clean_item_id)

    if stage == "generate":
        if not row.get("task_key"):
            raise HTTPException(
                409,
                detail={"code": "NEED_GENERATE", "message": "请创建透明图任务", "next": "POST /v1/wardrobe/transparent-tasks"},
            )
        task = task_store.get(row["task_key"])
        if not task or task.user_hash != clean_user or task.item_id != clean_item_id:
            raise HTTPException(409, detail={"code": "NEED_GENERATE", "message": "透明图不存在，请重新创建任务"})
        if task.status == "failed":
            # 有透明图：只补跑描述，复用结果且不扣生图额度；没有透明图：只能重新创建。
            if not task.result_png:
                raise HTTPException(409, detail={"code": "NEED_GENERATE", "message": "透明图不存在，请重新创建任务"})
            if storage.claim_failed_for_retry(task.key):
                schedule(task.key)
            raise HTTPException(409, detail={"code": "GENERATE_NOT_READY", "message": "正在补跑描述"})
        if task.status != "succeeded":
            raise HTTPException(409, detail={"code": "GENERATE_NOT_READY", "message": "透明图尚未完成"})
        storage.save_pipeline(clean_user, clean_item_id, stage="describe", error_code=None)
        stage = "describe"

    if stage == "describe":
        task_key = row.get("task_key")
        task = task_store.get(task_key) if task_key else None
        if not task or task.user_hash != clean_user or task.item_id != clean_item_id or not task.result_png:
            raise HTTPException(409, detail={"code": "NEED_GENERATE", "message": "透明图不存在，请重新创建任务"})
        if task.status == "failed":
            if storage.claim_failed_for_retry(task_key):
                schedule(task_key)
            raise HTTPException(409, detail={"code": "GENERATE_NOT_READY", "message": "正在补跑描述"})
        if task.status != "succeeded" or not task.meta:
            raise HTTPException(409, detail={"code": "GENERATE_NOT_READY", "message": "生图和描述尚未完成"})
        result = task.meta
        storage.save_pipeline(
            clean_user, clean_item_id,
            stage="done",
            describe=json.dumps(result, ensure_ascii=False),
            error_code=None,
        )
    return _pipeline_view(storage.get_pipeline(clean_user, clean_item_id))


@app.post("/v1/wardrobe/taste-rank")
async def taste_rank(
    request: Request,
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """基于用户隐式审美偏好权重对候选穿搭进行可解释个性化重排。"""
    ip = _client_ip(request)
    _, clean_user = _verified_payload(authorization, user_hash, "taste-rank")
    if not storage.allow_read_rate(clean_user, ip):
        raise HTTPException(429, detail={"code": "RATE_LIMITED", "message": "请求过于频繁，请稍后再试"})
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, detail={"code": "INVALID_JSON", "message": "请求体必须为合法 JSON"})
    if not isinstance(body, dict):
        raise HTTPException(400, detail={"code": "INVALID_JSON", "message": "请求体必须为 JSON 对象"})
    candidates = body.get("candidates")
    if not isinstance(candidates, list) or len(candidates) > 50:
        raise HTTPException(400, detail={"code": "BAD_CANDIDATES", "message": "candidates 必须为不超过 50 项的数组"})
    profile = body.get("profile") if isinstance(body.get("profile"), dict) else None
    scene_id = str(body.get("scene_id") or "").strip()[:32]
    ranked = rank_outfit_candidates(profile, candidates, scene_id=scene_id)
    return {"ranked": ranked, "count": len(ranked)}


@app.post("/v1/wardrobe/batch-ingest-check")
async def batch_ingest_check(
    request: Request,
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """批量零上游费用入库预检：最多 20 张图片，支持跨已有衣橱与同批内双重 dHash 去重。"""
    ip = _client_ip(request)
    _, clean_user = _verified_payload(authorization, user_hash, "batch-ingest")
    if not storage.allow_read_rate(clean_user, ip):
        raise HTTPException(429, detail={"code": "RATE_LIMITED", "message": "请求过于频繁，请稍后再试"})
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, detail={"code": "INVALID_JSON", "message": "请求体必须为合法 JSON"})
    if not isinstance(body, dict):
        raise HTTPException(400, detail={"code": "INVALID_JSON", "message": "请求体必须为 JSON 对象"})
    items = body.get("items")
    if not isinstance(items, list) or not items or len(items) > MAX_BATCH_ITEMS:
        raise HTTPException(
            400,
            detail={"code": "BAD_BATCH_ITEMS", "message": f"items 必须为 1~{MAX_BATCH_ITEMS} 项的数组"},
        )
    raw_hashes = body.get("existing_hashes")
    existing_hashes = [h for h in raw_hashes[:500] if isinstance(h, dict)] if isinstance(raw_hashes, list) else []
    report = await evaluate_batch_ingest(
        items,
        downloader=download_image_safely,
        image_checker=_check_image_bytes,
        existing_hashes=existing_hashes,
    )
    return report


@app.post("/v1/wardrobe/ingest-check")
async def ingest_check(
    request: Request,
    item_id: str = Form(...),
    image_url: str = Form(...),
    existing_hashes_json: Optional[str] = Form(None),
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """零上游费用入库预检：检测画质、主色与感知哈希去重，避免重复或低质图片浪费 AI 抠图额度。"""
    clean_item_id = _validate_item_id(item_id)
    ip = _client_ip(request)
    _, clean_user = _verified_payload(authorization, user_hash, clean_item_id)
    if not storage.allow_read_rate(clean_user, ip):
        raise HTTPException(429, detail={"code": "RATE_LIMITED", "message": "请求过于频繁，请稍后再试"})

    existing_hashes: list[dict] = []
    if existing_hashes_json:
        if len(existing_hashes_json) > 65536:
            raise HTTPException(400, detail={"code": "BAD_HASH_LIST", "message": "existing_hashes_json 过长"})
        try:
            parsed = json.loads(existing_hashes_json)
            if not isinstance(parsed, list):
                raise ValueError("not a list")
            existing_hashes = [item for item in parsed[:500] if isinstance(item, dict)]
        except Exception:
            raise HTTPException(400, detail={"code": "BAD_HASH_LIST", "message": "existing_hashes_json 格式无效"})

    content, _, _ = await download_image_safely(image_url.strip())
    _check_image_bytes(content)
    diag = build_ingest_diagnostics(content, existing_hashes=existing_hashes)
    storage.audit(
        "ingest_check",
        user_hash=sign_user_hash(clean_user),
        item_id=clean_item_id,
        client_ip=ip,
        provider="local",
        status="ok" if diag["should_proceed"] else "advisory",
    )
    return diag


@app.post("/v1/wardrobe/precheck")
async def precheck(
    request: Request,
    item_id: str = Form(...),
    image_url: str = Form(...),
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    clean_item_id = _validate_item_id(item_id)
    ip = _client_ip(request)
    payload, clean_user = _verified_payload(authorization, user_hash, clean_item_id)
    _consume_action(payload, clean_user, clean_item_id, ip, kind="vision")

    checked_url = image_url.strip()
    content, _, final_url = await download_image_safely(checked_url)
    _check_image_bytes(content)
    result = await _analyze(content)
    if result["safety_check"]["allow"]:
        storage.save_pipeline(
            clean_user, clean_item_id,
            image_url=final_url,
            stage="generate",
            precheck=json.dumps(result, ensure_ascii=False),
            error_code=None,
        )
    else:
        storage.save_pipeline(
            clean_user, clean_item_id,
            image_url=final_url,
            stage="failed",
            precheck=json.dumps(result["safety_check"], ensure_ascii=False),
            error_code="SAFETY_REJECTED",
        )
    storage.audit(
        "precheck",
        user_hash=sign_user_hash(clean_user),
        item_id=clean_item_id,
        client_ip=ip,
        provider=config.PROVIDER,
        status="allow" if result["safety_check"]["allow"] else "reject",
    )
    response = dict(result["safety_check"])
    response["image_url"] = final_url
    return response


@app.post("/v1/wardrobe/describe")
async def describe(
    request: Request,
    item_id: str = Form(...),
    image_url: str = Form(...),
    task_key: Optional[str] = Form(None),
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """用户主动重新生成描述。只调用视觉模型，不重新生图，不扣生图额度。"""
    clean_item_id = _validate_item_id(item_id)
    ip = _client_ip(request)
    payload, clean_user = _verified_payload(authorization, user_hash, clean_item_id)

    clean_task_key = _validate_task_key(task_key) if task_key else None
    if clean_task_key:
        task = task_store.get(clean_task_key)
        if not task or task.user_hash != clean_user or task.item_id != clean_item_id or task.status != "succeeded":
            raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "可更新的生图任务不存在"})

    _consume_action(payload, clean_user, clean_item_id, ip, kind="vision")

    checked_url = image_url.strip()
    content, _, final_url = await download_image_safely(checked_url)
    _check_image_bytes(content)
    result = await _analyze(content)

    if clean_task_key and result["safety_check"]["allow"]:
        storage.update_description(clean_task_key, result)
        storage.save_pipeline(
            clean_user, clean_item_id,
            image_url=final_url,
            stage="done",
            task_key=clean_task_key,
            describe=json.dumps(result, ensure_ascii=False),
            error_code=None,
        )
    storage.audit(
        "describe",
        user_hash=sign_user_hash(clean_user),
        item_id=clean_item_id,
        task_key=clean_task_key or "",
        client_ip=ip,
        provider=config.PROVIDER,
        status="succeeded" if result["safety_check"]["allow"] else "rejected",
    )
    return result


@app.post("/v1/wardrobe/transparent-tasks/recreate")
@app.post("/v1/wardrobe/transparent-tasks")
async def create_task(
    request: Request,
    item_id: str = Form(...),
    image_url: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    attempt_id: Optional[str] = Form(None),
    recreate_task_key: Optional[str] = Form(None),
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """普通提交幂等。重建需显式传入原任务号和本次操作 ID。"""
    clean_item_id = _validate_item_id(item_id)
    ip = _client_ip(request)
    payload, clean_user = _verified_payload(authorization, user_hash, clean_item_id)

    clean_url = (image_url or "").strip()
    if not clean_url:
        if file is not None:
            if not config.ALLOW_DIRECT_FILE_UPLOAD:
                raise HTTPException(400, detail={"code": "FILE_UPLOAD_DISABLED", "message": "不支持直接文件上传，请提供 image_url"})
            raise HTTPException(400, detail={"code": "NO_IMAGE", "message": "安全预检与描述需要提供 image_url"})
        raise HTTPException(400, detail={"code": "NO_IMAGE", "message": "缺少 image_url"})

    is_recreate = request.url.path.endswith("/recreate")
    if is_recreate != bool(recreate_task_key):
        raise HTTPException(400, detail={"code": "BAD_RECREATE_REQUEST"})
    if attempt_id is not None and not _SAFE_ID_RE.fullmatch(attempt_id):
        raise HTTPException(400, detail={"code": "BAD_ATTEMPT_ID"})
    if recreate_task_key:
        recreate_task_key = _validate_task_key(recreate_task_key)
        if not attempt_id:
            raise HTTPException(400, detail={"code": "BAD_ATTEMPT_ID"})

    content, downloaded_mime, final_url = await _load_task_image(file, clean_url)
    _consume_action(payload, clean_user, clean_item_id, ip, kind="generate")
    mime = downloaded_mime if downloaded_mime in ALLOWED_MIME else "image/png"
    key, status, scheduled = storage.enqueue_generation(
        task_key(clean_user, clean_item_id), clean_user, clean_item_id,
        {"mime": mime, "image_url": final_url, "attempt_id": attempt_id}, recreate_task_key,
    )
    if status == "expired" and not is_recreate:
        return {"taskKey": key, "status": "failed", "suggest_poll_after": 15, "reused": True, "recreated": False}
    if status in ("conflict", "uncertain", "rejected", "expired"):
        code = {"conflict": "TASK_CONFLICT", "uncertain": "GENERATION_UNCERTAIN", "rejected": "SAFETY_REJECTED",
                "expired": "NEED_GENERATE"}[status]
        raise HTTPException(409, detail={"code": code, **({"taskKey": key} if status == "expired" else {})})
    if scheduled:
        task_store.remember_image(key, content)
        schedule(key)
        storage.audit(
            "task_recreated" if recreate_task_key else "task_created", user_hash=sign_user_hash(clean_user),
            item_id=clean_item_id, task_key=key, client_ip=ip, provider=config.PROVIDER, status="queued",
        )
    return {"taskKey": key, "status": status, "suggest_poll_after": 15, "reused": not scheduled,
            "recreated": bool(recreate_task_key and scheduled)}


def _authorize_task_access(
    task_key: str,
    authorization: Optional[str],
    user_hash: Optional[str],
    client_ip: str,
    not_found_msg: str,
):
    clean_user = (user_hash or "").strip()
    if _SAFE_ID_RE.match(clean_user):
        if not storage.allow_read_rate(clean_user, client_ip):
            raise HTTPException(429, detail={"code": "RATE_LIMITED", "message": "请求过于频繁，请稍后再试"})
    else:
        if not storage.allow_ip_rate(client_ip):
            raise HTTPException(429, detail={"code": "RATE_LIMITED", "message": "请求过于频繁，请稍后再试"})

    clean_key = _validate_task_key(task_key)
    token = extract_bearer_token(authorization)
    if not token or not _SAFE_ID_RE.match(clean_user):
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": not_found_msg})

    t = task_store.get(clean_key)
    if t is None or t.user_hash != clean_user:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": not_found_msg})

    if not verify_relay_token(token, clean_user, t.item_id):
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": not_found_msg})

    return t, clean_user


@app.get("/v1/wardrobe/transparent-tasks/{task_key}")
async def query_task(
    task_key: str,
    request: Request,
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """查询任务状态。同时严格校验任务归属。"""
    ip = _client_ip(request)
    try:
        t, _ = _authorize_task_access(task_key, authorization, user_hash, ip, "任务不存在")
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        clean_user = (user_hash or "").strip()
        old = storage.get_task_tombstone(task_key, clean_user)
        token = extract_bearer_token(authorization)
        if not old or not token or not verify_relay_token(token, clean_user, old["item_id"]):
            raise
        return {"taskKey": task_key, "status": "failed", "errorCode": old["error_code"], "canResume": False}

    resp = {
        "taskKey": t.key,
        "status": t.status,
        "elapsed": round(t.elapsed, 2) if t.started_at else 0,
    }
    if t.status == "succeeded":
        resp["canDownload"] = bool(t.result_png) and (t.finished_at is None or time.time() - t.finished_at <= config.DOWNLOAD_TTL)
        resp["downloadUrl"] = f"/v1/wardrobe/transparent-tasks/{t.key}/download"
        resp["describe"] = t.meta or None
    elif t.status == "failed":
        resp["errorCode"] = t.error_code
        resp["errorMessage"] = t.error_message
        resp["canResume"] = bool(t.result_png)
    return resp


@app.get("/v1/wardrobe/transparent-tasks/{task_key}/download")
async def download_task(
    task_key: str,
    request: Request,
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """下载透明 PNG（强制校验归属与 DOWNLOAD_TTL，默认 10 分钟有效）。"""
    ip = _client_ip(request)
    t, clean_user = _authorize_task_access(task_key, authorization, user_hash, ip, "结果不存在或已过期")

    if t.status != "succeeded" or t.result_png is None:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "结果不存在或已过期"})

    if t.finished_at is not None and (time.time() - t.finished_at) > config.DOWNLOAD_TTL:
        storage.clear_result_png(t.key)
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "结果不存在或已过期"})

    if not is_valid_transparent_png(t.result_png):
        raise HTTPException(500, detail={"code": "INVALID_RESULT", "message": "结果图校验失败"})

    png_bytes = t.result_png
    etag = compute_etag(png_bytes)
    if not config.ONE_TIME_DOWNLOAD and etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "private, no-cache"})

    if config.ONE_TIME_DOWNLOAD:
        storage.clear_result_png(t.key)

    storage.audit(
        "task_downloaded",
        user_hash=sign_user_hash(clean_user),
        item_id=t.item_id,
        task_key=t.key,
        client_ip=ip,
        provider=config.PROVIDER,
        status="succeeded",
    )

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Content-Disposition": 'attachment; filename="transparent.png"',
            "Cache-Control": "private, no-store",
            "ETag": etag,
            "X-Content-Type-Options": "nosniff",
        },
    )
