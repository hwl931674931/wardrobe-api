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
import json
import logging
import re
import time
from typing import Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import Response

from . import config
from .auth import extract_bearer_token, sign_user_hash, verify_relay_token
from .png_check import image_info, is_valid_transparent_png
from .providers.base import ProviderError
from .providers.registry import get_provider
from .rate_limit import global_concurrency
from .storage import storage
from .tasks import schedule, task_store
from .url_guard import download_image_safely

logger = logging.getLogger("wardrobe.main")
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
_TASK_KEY_RE = re.compile(r"^[a-f0-9]{64}$")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_UPLOAD_CHUNK_SIZE = 65536


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    if not config.ALLOWED_IMAGE_HOSTS:
        logger.warning("ALLOWED_IMAGE_HOSTS is empty; consider restricting image hosts in production.")

    async def _loop():
        while True:
            await asyncio.sleep(3600)
            try:
                task_store.cleanup_expired()
            except Exception:
                logger.exception("Periodic cleanup_expired failed")

    cleanup_task = asyncio.create_task(_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="饭饭OOTD 透明图中转",
    version="1.0.0",
    docs_url="/docs" if config.ENABLE_DOCS else None,
    redoc_url="/redoc" if config.ENABLE_DOCS else None,
    openapi_url="/openapi.json" if config.ENABLE_DOCS else None,
    lifespan=_lifespan,
)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


def _client_ip(request: Request) -> str:
    """读取反代覆盖注入的可信 IP 头（默认 X-Real-IP），不盲信可伪造的 X-Forwarded-For 首值。"""
    header_name = config.TRUSTED_IP_HEADER
    if header_name:
        val = (request.headers.get(header_name) or "").strip()
        if val:
            if header_name == "x-forwarded-for":
                return val.split(",")[-1].strip()
            return val
    return request.client.host if request.client else "unknown"


def _validate_item_id(item_id: str) -> str:
    val = (item_id or "").strip()
    if not _SAFE_ID_RE.match(val):
        raise HTTPException(400, detail={"code": "BAD_ITEM_ID", "message": "item_id 格式无效"})
    return val


def _validate_user_hash(user_hash: Optional[str]) -> str:
    val = (user_hash or "").strip()
    if not _SAFE_ID_RE.match(val):
        raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "凭证无效或已过期"})
    return val


def _validate_task_key(key: str) -> str:
    val = (key or "").strip()
    if not _TASK_KEY_RE.match(val):
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "任务不存在"})
    return val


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
        daily_quota = config.DAILY_QUOTA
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


def _check_image_bytes(content: bytes) -> tuple:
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


async def _analyze(image_url: str) -> dict:
    await global_concurrency.acquire()
    try:
        try:
            return await get_provider(config.PROVIDER).analyze_cloth(image_url)
        except ProviderError as e:
            raise HTTPException(e.status, detail={"code": e.code, "message": e.message})
    finally:
        global_concurrency.release()


def _precheck_passed(row: Optional[dict]) -> bool:
    if not row or row.get("error_code") == "SAFETY_REJECTED":
        return False
    raw = row.get("precheck")
    if not raw:
        return False
    try:
        parsed = json.loads(raw)
    except Exception:
        return False
    if not isinstance(parsed, dict):
        return False
    if isinstance(parsed.get("safety_check"), dict):
        return parsed["safety_check"].get("allow") is True
    return parsed.get("allow") is True


def _pipeline_view(row: dict) -> dict:
    def load(value):
        return json.loads(value) if value else None
    return {
        "itemId": row["item_id"],
        "stage": row["stage"],
        "imageUrl": row["image_url"],
        "precheck": load(row["precheck"]),
        "taskKey": row["task_key"],
        "describe": load(row["describe"]),
        "errorCode": row["error_code"],
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/wardrobe/items/{item_id}/resume")
async def resume_item(
    item_id: str,
    request: Request,
    image_url: str = Form(...),
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """从失败步骤继续。已完成的预检和生图直接复用，不重新扣生图额度。"""
    clean_item_id = _validate_item_id(item_id)
    ip = _client_ip(request)
    payload, clean_user = _verified_payload(authorization, user_hash, clean_item_id)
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

    current_url = image_url.strip()
    if stage == "precheck" or not row:
        content, _, final_url = await download_image_safely(current_url)
        _check_image_bytes(content)
        result = await _analyze(final_url)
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
        if not task or task.user_hash != clean_user or task.item_id != clean_item_id or task.status != "succeeded":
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
    result = await _analyze(final_url)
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
    return result["safety_check"]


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
    result = await _analyze(final_url)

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


@app.post("/v1/wardrobe/transparent-tasks")
async def create_task(
    request: Request,
    item_id: str = Form(...),
    image_url: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    authorization: Optional[str] = Header(None),
    user_hash: Optional[str] = Header(None, convert_underscores=False),
):
    """创建透明图任务。鉴权通过 Authorization 里的 relay 凭证 + user_hash 头。"""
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

    _consume_action(payload, clean_user, clean_item_id, ip, kind="generate")

    if file is not None and config.ALLOW_DIRECT_FILE_UPLOAD:
        content = await _read_upload_limited(file)
        downloaded_mime = (file.content_type or "image/png").split(";")[0].strip().lower()
        final_url = clean_url
    else:
        content, downloaded_mime, final_url = await download_image_safely(clean_url)

    _check_image_bytes(content)

    mime = downloaded_mime if downloaded_mime in ALLOWED_MIME else "image/png"

    t = task_store.create(clean_user, clean_item_id, content, meta={"mime": mime, "image_url": final_url})
    existing_pipe = storage.get_pipeline(clean_user, clean_item_id)
    pipe_fields = {"image_url": final_url, "stage": "generate", "task_key": t.key, "error_code": None}
    if existing_pipe and existing_pipe.get("image_url") != final_url:
        pipe_fields["precheck"] = None
    storage.save_pipeline(clean_user, clean_item_id, **pipe_fields)
    schedule(t.key)

    storage.audit(
        "task_created",
        user_hash=sign_user_hash(clean_user),
        item_id=clean_item_id,
        task_key=t.key,
        client_ip=ip,
        provider=config.PROVIDER,
        status="queued",
    )

    return {
        "taskKey": t.key,
        "status": "queued",
        "suggest_poll_after": 30,
    }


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
    t, _ = _authorize_task_access(task_key, authorization, user_hash, _client_ip(request), "任务不存在")

    resp = {
        "taskKey": t.key,
        "status": t.status,
        "elapsed": round(t.elapsed, 2) if t.started_at else 0,
    }
    if t.status == "succeeded":
        resp["downloadUrl"] = f"/v1/wardrobe/transparent-tasks/{t.key}/download"
        resp["describe"] = t.meta or None
    elif t.status == "failed":
        resp["errorCode"] = t.error_code
        resp["errorMessage"] = t.error_message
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
            "X-Content-Type-Options": "nosniff",
        },
    )
