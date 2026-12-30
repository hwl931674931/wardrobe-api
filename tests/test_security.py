"""wardrobe-api 本地安全与回归测试套件（全部使用 Mock 上游与临时 SQLite，不访问外部网络）。"""
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import io
import json
import os
import secrets
import tempfile
import time

# 在导入 app 之前注入安全的测试环境变量
_TEST_TMP_DIR = tempfile.mkdtemp(prefix="wardrobe_sec_test_")
os.environ["DATA_DIR"] = _TEST_TMP_DIR
os.environ["RELAY_SIGNING_SECRET"] = "test-relay-secret-0123456789abcdef"
os.environ["TASK_SIGNING_SECRET"] = "test-task-secret-0123456789abcdef"
os.environ["ARCAI_BASE_URL"] = "https://api.example.com/v1"
os.environ["ARCAI_IMAGE_API_KEY"] = "test-arcai-key"
os.environ["ARCAI_VISION_MODEL"] = "test-vision-model"
os.environ["ENABLE_DOCS"] = "false"
os.environ["ALLOW_DIRECT_FILE_UPLOAD"] = "false"

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
import pytest  # noqa: E402

from app import auth, cloth_parse, config, main, png_check, tasks, url_guard, vision  # noqa: E402
from app.providers.base import BaseProvider, ProviderError, TransparentResult  # noqa: E402
from app.storage import Storage  # noqa: E402


def _make_png(width=32, height=32, transparent=True, fmt="PNG") -> bytes:
    mode = "RGBA" if transparent and fmt in ("PNG", "WEBP") else "RGB"
    color = (0, 0, 0, 0) if mode == "RGBA" else (255, 0, 0)
    img = Image.new(mode, (width, height), color)
    if mode == "RGBA":
        x0, x1 = width // 4, max(width // 4 + 1, width * 3 // 4)
        y0, y1 = height // 4, max(height // 4 + 1, height * 3 // 4)
        for y in range(y0, y1):
            for x in range(x0, x1):
                img.putpixel((x, y), (0, 255, 0, 255))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _sign_token(
    user_hash: str,
    item_id: str,
    *,
    ttl: int = 300,
    nonce: str = None,
    secret: str = None,
    raw_payload=None,
) -> str:
    payload = raw_payload if raw_payload is not None else {
        "user_hash": user_hash,
        "item_id": item_id,
        "exp": int(time.time()) + ttl,
        "nonce": nonce or secrets.token_hex(16),
    }
    b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    sig = hmac.new(
        (secret or config.RELAY_SIGNING_SECRET).encode(),
        b64.encode(),
        hashlib.sha256,
    ).hexdigest()
    return f"{b64}.{sig}"


class _MockProvider(BaseProvider):
    name = "mock"

    def __init__(self, allow: bool = True, fail_internal: bool = False):
        self.allow = allow
        self.fail_internal = fail_internal
        self.generate_calls = 0
        self.analyze_calls = 0

    async def generate_transparent(self, image_bytes: bytes, meta: dict) -> TransparentResult:
        self.generate_calls += 1
        return TransparentResult(png_bytes=_make_png(64, 64, transparent=True), meta={})

    async def analyze_cloth(self, image_url: str, channel: dict = None) -> dict:
        self.analyze_calls += 1
        if self.fail_internal:
            raise RuntimeError("secret internal db path /etc/shadow")
        return {
            "safety_check": {
                "allow": self.allow,
                "reason": "" if self.allow else "包含违规内容",
                "issues": [] if self.allow else ["nsfw"],
            },
            "cloth": {
                "category": "上衣",
                "sub_category": "针织衫",
                "view_angle": "front",
                "color": ["白色"],
                "season": ["春"],
                "temperature": ["15~24℃"],
                "style": ["简约"],
                "material": "棉",
                "thickness": "中等",
                "version": "合身",
                "description": "测试衣物描述",
            },
        }


@pytest.fixture
def isolated_storage(tmp_path, monkeypatch):
    st = Storage(db_path=str(tmp_path / "test.db"))
    monkeypatch.setattr(main, "storage", st)
    monkeypatch.setattr(tasks, "storage", st)
    monkeypatch.setattr(config, "ALLOWED_IMAGE_HOSTS", ())
    monkeypatch.setattr(config, "ALLOW_DIRECT_FILE_UPLOAD", False)
    monkeypatch.setattr(config, "ONE_TIME_DOWNLOAD", False)
    monkeypatch.setattr(config, "DOWNLOAD_TTL", 600)
    monkeypatch.setattr(config, "RATE_LIMIT_PER_MIN", 20)
    monkeypatch.setattr(config, "VISION_RATE_LIMIT_PER_MIN", 30)
    monkeypatch.setattr(config, "READ_RATE_LIMIT_PER_MIN", 60)
    monkeypatch.setattr(config, "IP_RATE_LIMIT_PER_MIN", 300)
    monkeypatch.setattr(config, "DAILY_QUOTA", 100)
    monkeypatch.setattr(config, "VISION_DAILY_QUOTA", 300)
    yield st
    st.close()


@pytest.fixture
def client(isolated_storage):
    with TestClient(main.app) as c:
        yield c


# ---------- 1. 文档、健康检查与安全响应头 ----------

def test_docs_disabled_and_health_minimal(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "no-referrer"


# ---------- 2. 鉴权健壮性 ----------

def test_verify_relay_token_hardening():
    u = "a" * 64
    item = "item_001"
    valid = _sign_token(u, item)
    assert auth.verify_relay_token(valid, u, item) is not None

    # 篡改签名
    bad_sig = valid[:-2] + ("00" if not valid.endswith("00") else "ff")
    assert auth.verify_relay_token(bad_sig, u, item) is None

    # 非 dict payload 与非法 exp 类型不应抛异常（防止 500）
    list_tok = _sign_token(u, item, raw_payload=["not", "a", "dict"])
    assert auth.verify_relay_token(list_tok, u, item) is None

    str_exp_tok = _sign_token(u, item, raw_payload={"user_hash": u, "item_id": item, "exp": "9999999999", "nonce": "x" * 16})
    assert auth.verify_relay_token(str_exp_tok, u, item) is None

    bool_exp_tok = _sign_token(u, item, raw_payload={"user_hash": u, "item_id": item, "exp": True, "nonce": "x" * 16})
    assert auth.verify_relay_token(bool_exp_tok, u, item) is None

    # 超长有效期拒绝
    long_tok = _sign_token(u, item, ttl=3600)
    assert auth.verify_relay_token(long_tok, u, item) is None

    # 已过期拒绝
    expired_tok = _sign_token(u, item, ttl=-10)
    assert auth.verify_relay_token(expired_tok, u, item) is None

    # 过短 nonce 拒绝
    short_nonce_tok = _sign_token(u, item, nonce="short")
    assert auth.verify_relay_token(short_nonce_tok, u, item) is None


# ---------- 3. SSRF 防护与流式大小上限 ----------

@pytest.mark.parametrize("bad_url", [
    "http://example.com/a.png",
    "file:///etc/passwd",
    "https://user:pass@example.com/a.png",
    "https://example.com:8443/a.png",
    "https://127.0.0.1/a.png",
    "https://169.254.169.254/latest/meta-data/",
    "https://10.0.0.1/a.png",
    "https://[::1]/a.png",
    "https://example.com/a.png\r\nX-Injected: 1",
])
def test_validate_image_url_blocks_bad_urls(bad_url):
    with pytest.raises(main.HTTPException) as exc:
        import asyncio
        asyncio.run(url_guard.validate_image_url(bad_url))
    assert exc.value.status_code == 400


def test_validate_image_url_blocks_dns_to_private_and_ipv4_mapped(monkeypatch):
    import asyncio

    # 域名解析到内网 IP
    monkeypatch.setattr(url_guard, "_resolve_host_ips", lambda host, port: ["127.0.0.1"])
    with pytest.raises(main.HTTPException) as exc:
        asyncio.run(url_guard.validate_image_url("https://evil.example.com/img.png"))
    assert exc.value.status_code == 400

    # 域名解析到 IPv4-mapped IPv6 元数据地址
    monkeypatch.setattr(url_guard, "_resolve_host_ips", lambda host, port: ["::ffff:169.254.169.254"])
    with pytest.raises(main.HTTPException) as exc2:
        asyncio.run(url_guard.validate_image_url("https://evil2.example.com/img.png"))
    assert exc2.value.status_code == 400

    # 域名白名单校验
    monkeypatch.setattr(config, "ALLOWED_IMAGE_HOSTS", (".tcb.qcloud.la",))
    monkeypatch.setattr(url_guard, "_resolve_host_ips", lambda host, port: ["93.184.216.34"])
    assert asyncio.run(url_guard.validate_image_url("https://abc.tcb.qcloud.la/a.png")) == "https://abc.tcb.qcloud.la/a.png"
    with pytest.raises(main.HTTPException) as exc3:
        asyncio.run(url_guard.validate_image_url("https://other-public.com/a.png"))
    assert exc3.value.status_code == 400


def test_download_image_blocks_unsafe_redirect_and_oversized_stream(monkeypatch):
    import asyncio

    monkeypatch.setattr(url_guard, "_resolve_host_ips", lambda host, port: ["93.184.216.34"] if host == "pub.example.com" else ["127.0.0.1"])

    def _redirect_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://internal.local/secret"})

    orig_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        url_guard.httpx,
        "AsyncClient",
        lambda **kw: orig_async_client(transport=httpx.MockTransport(_redirect_handler), **kw),
    )
    with pytest.raises(main.HTTPException) as exc:
        asyncio.run(url_guard.download_image_safely("https://pub.example.com/a.png"))
    assert exc.value.status_code == 400

    # 流式超限返回 413
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 1024)

    def _big_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"A" * 2048, headers={"content-type": "image/png"})

    monkeypatch.setattr(
        url_guard.httpx,
        "AsyncClient",
        lambda **kw: orig_async_client(transport=httpx.MockTransport(_big_handler), **kw),
    )
    with pytest.raises(main.HTTPException) as exc2:
        asyncio.run(url_guard.download_image_safely("https://pub.example.com/big.png"))
    assert exc2.value.status_code == 413


def test_resume_blocks_ssrf_url(client, monkeypatch):
    u = "u" * 64
    item = "item_ssrf"
    tok = _sign_token(u, item)
    resp = client.post(
        f"/v1/wardrobe/items/{item}/resume",
        data={"image_url": "http://169.254.169.254/latest/meta-data/"},
        headers={"Authorization": f"Bearer {tok}", "user_hash": u},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "BAD_IMAGE_URL"


# ---------- 4. 防重放、限流、配额与并发原子性 ----------

def test_precheck_replay_rate_and_quota(client, monkeypatch):
    u = "v" * 64
    item = "item_vis"
    png = _make_png(32, 32, transparent=False)

    async def _fake_dl(url: str):
        return png, "image/png", url

    mock_prov = _MockProvider(allow=True)
    monkeypatch.setattr(main, "download_image_safely", _fake_dl)
    monkeypatch.setattr(main, "get_provider", lambda name: mock_prov)
    monkeypatch.setattr(config, "VISION_RATE_LIMIT_PER_MIN", 2)
    monkeypatch.setattr(config, "VISION_DAILY_QUOTA", 2)

    tok1 = _sign_token(u, item)
    r1 = client.post(
        "/v1/wardrobe/precheck",
        data={"item_id": item, "image_url": "https://cdn.example.com/1.png"},
        headers={"Authorization": f"Bearer {tok1}", "user_hash": u},
    )
    assert r1.status_code == 200
    assert r1.json()["allow"] is True
    assert r1.json()["image_url"] == "https://cdn.example.com/1.png"

    # 重放同一 token 必须被拦截
    r_replay = client.post(
        "/v1/wardrobe/precheck",
        data={"item_id": item, "image_url": "https://cdn.example.com/1.png"},
        headers={"Authorization": f"Bearer {tok1}", "user_hash": u},
    )
    assert r_replay.status_code == 401
    assert r_replay.json()["detail"]["code"] == "REPLAY"

    # 第二次正常
    tok2 = _sign_token(u, item)
    r2 = client.post(
        "/v1/wardrobe/precheck",
        data={"item_id": item, "image_url": "https://cdn.example.com/2.png"},
        headers={"Authorization": f"Bearer {tok2}", "user_hash": u},
    )
    assert r2.status_code == 200

    # 第三次超日配额（429）
    tok3 = _sign_token(u, item)
    r3 = client.post(
        "/v1/wardrobe/precheck",
        data={"item_id": item, "image_url": "https://cdn.example.com/3.png"},
        headers={"Authorization": f"Bearer {tok3}", "user_hash": u},
    )
    assert r3.status_code == 429
    assert r3.json()["detail"]["code"] == "DAILY_QUOTA"


def test_atomic_nonce_and_quota_under_concurrency(isolated_storage):
    u = "c" * 64
    fixed_nonce = secrets.token_hex(16)
    exp = time.time() + 300

    def _hit_same_nonce(_):
        return isolated_storage.consume_action_atomic(
            nonce=fixed_nonce,
            user_hash=u,
            item_id="item_race",
            exp=exp,
            client_ip="1.2.3.4",
            rate_bucket=f"gen:{u}",
            rate_limit=100,
            quota_bucket=u,
            daily_quota=100,
        )

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(_hit_same_nonce, range(10)))

    assert sum(1 for ok, _ in results if ok) == 1
    assert sum(1 for ok, code in results if not ok and code == "REPLAY") == 9

    # 并发日配额上限 = 5
    u2 = "q" * 64

    def _hit_quota(i):
        return isolated_storage.consume_action_atomic(
            nonce=secrets.token_hex(16),
            user_hash=u2,
            item_id=f"item_{i}",
            exp=exp,
            client_ip="2.3.4.5",
            rate_bucket=f"gen:{u2}",
            rate_limit=100,
            quota_bucket=u2,
            daily_quota=5,
        )

    with ThreadPoolExecutor(max_workers=12) as pool:
        q_results = list(pool.map(_hit_quota, range(15)))

    assert sum(1 for ok, _ in q_results if ok) == 5
    assert sum(1 for ok, code in q_results if not ok and code == "DAILY_QUOTA") == 10


def test_client_ip_does_not_trust_spoofed_xff(client, monkeypatch, isolated_storage):
    u = "i" * 64
    item = "item_ip"
    png = _make_png(32, 32, transparent=False)

    async def _fake_dl(url: str):
        return png, "image/png", url

    monkeypatch.setattr(main, "download_image_safely", _fake_dl)
    monkeypatch.setattr(main, "get_provider", lambda name: _MockProvider(allow=True))

    tok = _sign_token(u, item)
    resp = client.post(
        "/v1/wardrobe/precheck",
        data={"item_id": item, "image_url": "https://cdn.example.com/1.png"},
        headers={
            "Authorization": f"Bearer {tok}",
            "user_hash": u,
            "X-Forwarded-For": "9.9.9.9, 8.8.8.8",
            "X-Real-IP": "203.0.113.10",
        },
    )
    assert resp.status_code == 200
    row = isolated_storage._conn.execute("SELECT user_hash, client_ip FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row["client_ip"] == "203.0.113.10"
    # 确认 TASK_SIGNING_SECRET 生效，审计日志中不落原始 user_hash
    assert row["user_hash"] != u
    assert row["user_hash"] == auth.sign_user_hash(u)


# ---------- 5. 内容安全预检 Fail-Closed 与防绕过 ----------

def test_normalize_safety_fail_closed():
    # 不允许因包含“身体/手”字样把 allow=False 改写为 True
    res = cloth_parse.normalize_safety({
        "allow": False,
        "reason": "手部持危险物品，存在安全风险",
        "issues": ["hand_weapon"],
    })
    assert res["allow"] is False

    # 缺少 allow 字段时默认拒绝
    assert cloth_parse.normalize_safety({})["allow"] is False


def test_create_task_cannot_bypass_safety_precheck(client, monkeypatch, isolated_storage):
    u = "s" * 64
    item = "item_unsafe"
    png = _make_png(32, 32, transparent=False)

    async def _fake_dl(url: str):
        return png, "image/png", url

    async def _fake_val(url: str):
        return url

    mock_prov = _MockProvider(allow=False)
    monkeypatch.setattr(main, "download_image_safely", _fake_dl)
    monkeypatch.setattr(tasks, "validate_image_url", _fake_val)
    monkeypatch.setattr(tasks, "get_provider", lambda name: mock_prov)

    tok = _sign_token(u, item)
    r = client.post(
        "/v1/wardrobe/transparent-tasks",
        data={"item_id": item, "image_url": "https://cdn.example.com/unsafe.png"},
        headers={"Authorization": f"Bearer {tok}", "user_hash": u},
    )
    assert r.status_code == 200
    tkey = r.json()["taskKey"]

    # 查询任务状态：等待后台协程落盘，应为 failed / SAFETY_REJECTED，且从未调用生图接口
    body = {}
    for _ in range(40):
        q_tok = _sign_token(u, item)
        qr = client.get(
            f"/v1/wardrobe/transparent-tasks/{tkey}",
            headers={"Authorization": f"Bearer {q_tok}", "user_hash": u},
        )
        assert qr.status_code == 200
        body = qr.json()
        if body.get("status") not in ("queued", "processing"):
            break
        time.sleep(0.025)
    assert body["status"] == "failed"
    assert body["errorCode"] == "SAFETY_REJECTED"
    assert mock_prov.generate_calls == 0

    # 尝试下载必须返回 404
    d_tok = _sign_token(u, item)
    dr = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}/download",
        headers={"Authorization": f"Bearer {d_tok}", "user_hash": u},
    )
    assert dr.status_code == 404


# ---------- 6. 下载归属、TTL、一次性下载与错误脱敏 ----------

def test_download_requires_user_hash_and_enforces_ttl_and_onetime(client, monkeypatch, isolated_storage):
    u = "d" * 64
    other_u = "e" * 64
    item = "item_dl"
    tkey = auth.task_key(u, item)
    png = _make_png(64, 64, transparent=True)
    isolated_storage.create_task(tkey, u, item, {"mime": "image/png", "image_url": "https://cdn.example.com/ok.png"})
    isolated_storage.set_succeeded(tkey, png, 1.2, {"safety_check": {"allow": True}})

    tok = _sign_token(u, item)

    # 缺少 user_hash 头必须拒绝（修复旧版 user_hash or t.user_hash 漏洞）
    r_no_user = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}/download",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert r_no_user.status_code == 404

    # 他人 user_hash 必须拒绝
    r_other = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}/download",
        headers={"Authorization": f"Bearer {tok}", "user_hash": other_u},
    )
    assert r_other.status_code == 404

    # 正常下载返回 PNG 及安全响应头
    r_ok = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}/download",
        headers={"Authorization": f"Bearer {tok}", "user_hash": u},
    )
    assert r_ok.status_code == 200
    assert r_ok.headers.get("Cache-Control") == "private, no-store"
    assert r_ok.headers.get("X-Content-Type-Options") == "nosniff"
    assert r_ok.content == png

    # 开启 ONE_TIME_DOWNLOAD 后，下载一次即失效
    monkeypatch.setattr(config, "ONE_TIME_DOWNLOAD", True)
    r_once = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}/download",
        headers={"Authorization": f"Bearer {tok}", "user_hash": u},
    )
    assert r_once.status_code == 200
    r_twice = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}/download",
        headers={"Authorization": f"Bearer {tok}", "user_hash": u},
    )
    assert r_twice.status_code == 404

    # 超过 DOWNLOAD_TTL 返回 404 并清理 result_png
    tkey2 = auth.task_key(u, item + "-expired")
    isolated_storage.create_task(tkey2, u, item + "-expired", {"mime": "image/png", "image_url": "https://cdn.example.com/ok.png"})
    isolated_storage.set_succeeded(tkey2, png, 1.0, {"safety_check": {"allow": True}})
    isolated_storage._conn.execute("UPDATE tasks SET finished_at=? WHERE task_key=?", (time.time() - 700, tkey2))
    monkeypatch.setattr(config, "ONE_TIME_DOWNLOAD", False)
    tok2 = _sign_token(u, item + "-expired")
    r_exp = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey2}/download",
        headers={"Authorization": f"Bearer {tok2}", "user_hash": u},
    )
    assert r_exp.status_code == 404
    assert isolated_storage.get_task(tkey2)["result_png"] is None


def test_internal_exception_does_not_leak(client, monkeypatch):
    u = "f" * 64
    item = "item_err"
    png = _make_png(32, 32, transparent=False)

    async def _fake_dl(url: str):
        return png, "image/png", url

    async def _fake_val(url: str):
        return url

    monkeypatch.setattr(main, "download_image_safely", _fake_dl)
    monkeypatch.setattr(tasks, "validate_image_url", _fake_val)
    monkeypatch.setattr(tasks, "get_provider", lambda name: _MockProvider(fail_internal=True))

    tok = _sign_token(u, item)
    r = client.post(
        "/v1/wardrobe/transparent-tasks",
        data={"item_id": item, "image_url": "https://cdn.example.com/err.png"},
        headers={"Authorization": f"Bearer {tok}", "user_hash": u},
    )
    assert r.status_code == 200
    tkey = r.json()["taskKey"]

    body_err = {}
    for _ in range(40):
        qr = client.get(
            f"/v1/wardrobe/transparent-tasks/{tkey}",
            headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
        )
        assert qr.status_code == 200
        body_err = qr.json()
        if body_err.get("status") not in ("queued", "processing"):
            break
        time.sleep(0.025)
    assert body_err["status"] == "failed"
    assert "/etc/shadow" not in (body_err.get("errorMessage") or "")


# ---------- 7. 直接上传开关、图片格式与尺寸校验 ----------

def test_direct_file_upload_disabled_and_image_format_check(client):
    u = "g" * 64
    item = "item_up"
    tok = _sign_token(u, item)
    r = client.post(
        "/v1/wardrobe/transparent-tasks",
        data={"item_id": item},
        files={"file": ("a.png", _make_png(32, 32), "image/png")},
        headers={"Authorization": f"Bearer {tok}", "user_hash": u},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "FILE_UPLOAD_DISABLED"

    # BMP 不在允许格式列表内，image_info 返回 None
    bmp_bytes = _make_png(32, 32, transparent=False, fmt="BMP")
    assert png_check.image_info(bmp_bytes) is None


# ---------- 8. 过期数据清理覆盖全部表 ----------

def test_cleanup_expired_purges_all_tables(isolated_storage):
    now = time.time()
    old = now - 100000
    isolated_storage._conn.execute(
        "INSERT INTO tasks (task_key, user_hash, item_id, status, created_at, finished_at, result_png) "
        "VALUES (?, 'u', 'i', 'succeeded', ?, ?, ?)",
        (auth.task_key("u", "i"), now, now - 700, b"png"),
    )
    isolated_storage._conn.execute(
        "INSERT INTO used_nonce (nonce, user_hash, item_id, used_at, exp) VALUES ('old_n', 'u', 'i', ?, ?)",
        (old, old),
    )
    isolated_storage._conn.execute(
        "INSERT INTO pipeline (user_hash, item_id, image_url, stage, updated_at) VALUES ('u', 'i', 'https://a', 'done', ?)",
        (old,),
    )
    isolated_storage._conn.execute(
        "INSERT INTO audit_log (ts, action) VALUES (?, 'old_action')",
        (now - 40 * 86400,),
    )

    isolated_storage._conn.execute(
        "INSERT INTO daily_quota (user_hash, day, used) VALUES ('u', '2020-01-01', 5)"
    )

    stats = isolated_storage.cleanup_expired(config.TASK_TTL)
    assert stats["pngs_purged"] == 1
    assert stats["nonces"] == 1
    assert stats["pipelines"] == 1
    assert stats["quotas"] == 1
    assert stats["audits"] == 1


# ---------- 9. 正常业务闭环回归（与 wardrobeTransparent 云函数契约一致） ----------

def test_happy_path_full_wardrobe_flow(client, monkeypatch):
    u = "a1" * 32
    item = "item_happy_001"
    src_png = _make_png(48, 48, transparent=False)

    async def _fake_dl(url: str):
        return src_png, "image/png", url

    async def _fake_val(url: str):
        return url

    mock_prov = _MockProvider(allow=True)
    monkeypatch.setattr(main, "download_image_safely", _fake_dl)
    monkeypatch.setattr(main, "get_provider", lambda name: mock_prov)
    monkeypatch.setattr(tasks, "validate_image_url", _fake_val)
    monkeypatch.setattr(tasks, "get_provider", lambda name: mock_prov)

    url = "https://env.tcb.qcloud.la/wardrobe-items/u/1.png"

    # 1. precheck
    r_pre = client.post(
        "/v1/wardrobe/precheck",
        data={"item_id": item, "image_url": url},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r_pre.status_code == 200
    assert r_pre.json()["allow"] is True

    # 2. create_task（使用新 nonce）
    r_create = client.post(
        "/v1/wardrobe/transparent-tasks",
        data={"item_id": item, "image_url": url},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r_create.status_code == 200
    tkey = r_create.json()["taskKey"]
    assert tkey == auth.task_key(u, item)
    r_again = client.post(
        "/v1/wardrobe/transparent-tasks",
        data={"item_id": item, "image_url": url},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r_again.status_code == 200
    assert r_again.json()["taskKey"] == tkey
    assert r_again.json()["reused"] is True

    # 3. query_task（确认 start 流程复用 precheck，未重复调两次视觉模型）
    body_q = {}
    for _ in range(40):
        r_q = client.get(
            f"/v1/wardrobe/transparent-tasks/{tkey}",
            headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
        )
        assert r_q.status_code == 200
        body_q = r_q.json()
        if body_q.get("status") not in ("queued", "processing"):
            break
        time.sleep(0.025)
    assert body_q["status"] == "succeeded"
    assert body_q["downloadUrl"] == f"/v1/wardrobe/transparent-tasks/{tkey}/download"
    assert body_q["describe"]["cloth"]["category"] == "上衣"
    assert mock_prov.analyze_calls == 1

    # 4. download_task
    r_dl = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}/download",
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r_dl.status_code == 200
    assert png_check.is_valid_transparent_png(r_dl.content)

    # 5. describe（更新已有任务描述）
    r_desc = client.post(
        "/v1/wardrobe/describe",
        data={"item_id": item, "image_url": url, "task_key": tkey},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r_desc.status_code == 200
    assert r_desc.json()["safety_check"]["allow"] is True

    # 6. resume（已完成任务直接返回 done）
    r_res = client.post(
        f"/v1/wardrobe/items/{item}/resume",
        data={"image_url": url},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r_res.status_code == 200
    assert r_res.json()["stage"] == "done"


# ---------- 10. Code Review 补充回归测试 ----------

def test_resume_after_safety_rejected_stays_in_precheck(client, monkeypatch):
    u = "r1" * 32
    item = "item_rej_resume"
    png = _make_png(32, 32, transparent=False)

    async def _fake_dl(url: str):
        return png, "image/png", url

    mock_prov = _MockProvider(allow=False)
    monkeypatch.setattr(main, "download_image_safely", _fake_dl)
    monkeypatch.setattr(main, "get_provider", lambda name: mock_prov)

    url = "https://cdn.example.com/bad.png"
    r1 = client.post(
        f"/v1/wardrobe/items/{item}/resume",
        data={"image_url": url},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r1.status_code == 200
    assert r1.json()["stage"] == "failed"
    assert r1.json()["errorCode"] == "SAFETY_REJECTED"

    # 再次 resume 不应误跳入 generate，而应重新执行 precheck
    r2 = client.post(
        f"/v1/wardrobe/items/{item}/resume",
        data={"image_url": url},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r2.status_code == 200
    assert r2.json()["stage"] == "failed"
    assert r2.json()["errorCode"] == "SAFETY_REJECTED"
    assert mock_prov.analyze_calls == 2


def test_claim_failed_for_retry_is_atomic(isolated_storage):
    u = "r2" * 32
    tkey = auth.task_key(u, "item_retry")
    isolated_storage.create_task(tkey, u, "item_retry", {"mime": "image/png", "image_url": "https://cdn.example.com/a.png"})
    isolated_storage.save_generated_png(tkey, _make_png(32, 32, transparent=True))
    isolated_storage.set_failed(tkey, "UPSTREAM_502", "fail", 1.0, keep_png=True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda _: isolated_storage.claim_failed_for_retry(tkey), range(8)))
    assert sum(1 for ok in claims if ok) == 1


def test_task_key_is_stable_and_retry_paths_differ(client, monkeypatch, isolated_storage):
    """在真实后台任务写入 PNG 后注入故障，验证原任务恢复与显式重建。"""
    u = "s1" * 32
    item = "item_stable"
    tkey = auth.task_key(u, item)
    src = _make_png(48, 48, transparent=False)
    png = _make_png(64, 64, transparent=True)

    async def _fake_dl(url: str):
        return src, "image/png", url

    async def _fake_val(url: str):
        return url

    mock_prov = _MockProvider(allow=True)
    scheduled = []
    monkeypatch.setattr(main, "download_image_safely", _fake_dl)
    monkeypatch.setattr(main, "get_provider", lambda name: mock_prov)
    monkeypatch.setattr(main, "schedule", scheduled.append)
    monkeypatch.setattr(tasks, "validate_image_url", _fake_val)
    monkeypatch.setattr(tasks, "get_provider", lambda name: mock_prov)

    url = "https://env.tcb.qcloud.la/wardrobe-items/u/stable.png"

    def headers():
        return {"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u}

    r1 = client.post(
        "/v1/wardrobe/transparent-tasks",
        data={"item_id": item, "image_url": url},
        headers=headers(),
    )
    assert r1.status_code == 200
    assert r1.json()["taskKey"] == tkey
    assert scheduled == [tkey]
    finalize = isolated_storage.set_succeeded

    def fail_finalize(*args):
        raise RuntimeError("test: final write interrupted")

    monkeypatch.setattr(isolated_storage, "set_succeeded", fail_finalize)
    asyncio.run(tasks.run_task(scheduled.pop()))
    failed = isolated_storage.get_task(tkey)
    assert failed["status"] == "failed"
    assert failed["result_png"] == png
    assert mock_prov.generate_calls == mock_prov.analyze_calls == 1
    monkeypatch.setattr(isolated_storage, "set_succeeded", finalize)

    def no_provider(_):
        raise AssertionError("Cached recovery must not initialize upstream")

    monkeypatch.setattr(tasks, "get_provider", no_provider)
    r_res = client.post(
        f"/v1/wardrobe/items/{item}/resume",
        data={"task_key": tkey},
        headers=headers(),
    )
    assert r_res.status_code == 409
    assert r_res.json()["detail"]["code"] == "GENERATE_NOT_READY"
    assert scheduled == [tkey]
    asyncio.run(tasks.run_task(scheduled.pop()))
    assert client.get(f"/v1/wardrobe/transparent-tasks/{tkey}/download", headers=headers()).content == png
    assert mock_prov.generate_calls == mock_prov.analyze_calls == 1
    assert isolated_storage._conn.execute("SELECT used FROM daily_quota WHERE user_hash=?", (u,)).fetchone()[0] == 1

    isolated_storage.clear_result_png(tkey)
    missing = client.post(f"/v1/wardrobe/items/{item}/resume", data={"task_key": tkey}, headers=headers())
    assert missing.status_code == 409 and missing.json()["detail"]["code"] == "NEED_GENERATE"
    normal = client.post("/v1/wardrobe/transparent-tasks", data={"item_id": item, "image_url": url}, headers=headers())
    assert normal.status_code == 200 and normal.json()["taskKey"] == tkey and normal.json()["reused"]
    assert scheduled == []

    fields = {"item_id": item, "image_url": url, "recreate_task_key": tkey, "attempt_id": "first-recreate"}
    r2 = client.post("/v1/wardrobe/transparent-tasks/recreate", data=fields, headers=headers())
    assert r2.status_code == 200 and r2.json()["taskKey"] == tkey and r2.json()["recreated"]
    assert scheduled == [tkey]
    monkeypatch.setattr(tasks, "get_provider", lambda name: mock_prov)
    asyncio.run(tasks.run_task(scheduled.pop()))
    assert mock_prov.generate_calls == mock_prov.analyze_calls == 2
    assert isolated_storage._conn.execute("SELECT used FROM daily_quota WHERE user_hash=?", (u,)).fetchone()[0] == 2
    isolated_storage.clear_result_png(tkey)
    repeated = client.post("/v1/wardrobe/transparent-tasks/recreate", data=fields, headers=headers())
    assert repeated.status_code == 200 and repeated.json()["reused"] and not repeated.json()["recreated"]
    assert scheduled == []


def test_expired_legacy_key_and_uncertain_status_survive_cleanup(isolated_storage):
    user, item = "u" * 64, "legacy-item"
    old_key = "7" * 64
    fixed_key = auth.task_key(user, item)
    meta = {"image_url": "https://storage.invalid/source.png", "mime": "image/png"}
    isolated_storage.create_task(old_key, user, item, meta)
    isolated_storage.set_processing(old_key)
    isolated_storage.recover_interrupted_tasks()
    isolated_storage.cleanup_expired(-1)
    assert isolated_storage.get_task(old_key) is None
    assert isolated_storage.get_task_tombstone(old_key, user)["error_code"] == "GENERATION_UNCERTAIN"
    assert isolated_storage.enqueue_generation(fixed_key, user, item, {**meta, "attempt_id": "new"}, old_key) == (old_key, "uncertain", False)
    assert isolated_storage.enqueue_generation(fixed_key, user, item, meta) == (old_key, "uncertain", False)


def test_legacy_task_recreate_concurrent_and_earlier_attempt_replay(isolated_storage):
    user, item = "v" * 64, "legacy-item"
    old_key = "8" * 64
    fixed_key = auth.task_key(user, item)
    meta = {"image_url": "https://storage.invalid/source.png", "mime": "image/png"}
    isolated_storage.create_task(old_key, user, item, meta)
    isolated_storage.set_failed(old_key, "UPSTREAM_502", "vision failed", 1)
    isolated_storage.cleanup_expired(-1)

    def recreate(attempt):
        return isolated_storage.enqueue_generation(fixed_key, user, item, {**meta, "attempt_id": attempt}, old_key)

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(recreate, ["first"] * 4))
    assert all(key == old_key for key, _, _ in outcomes)
    assert sum(scheduled for _, _, scheduled in outcomes) == 1
    isolated_storage.set_failed(old_key, "INVALID_RESULT", "failed", 1)
    assert recreate("second") == (old_key, "queued", True)
    isolated_storage.set_failed(old_key, "INVALID_RESULT", "failed", 1)
    assert recreate("first") == (old_key, "failed", False)


def test_describe_unsafe_does_not_overwrite_and_missing_task_does_not_burn_quota(client, monkeypatch, isolated_storage):
    u = "r3" * 32
    item = "item_desc_safe"
    tkey = auth.task_key(u, item)
    orig_desc = {"safety_check": {"allow": True}, "cloth": {"description": "原始合法描述"}}
    isolated_storage.create_task(tkey, u, item, {"mime": "image/png", "image_url": "https://cdn.example.com/ok.png"})
    isolated_storage.set_succeeded(tkey, _make_png(32, 32, transparent=True), 1.0, orig_desc)

    png = _make_png(32, 32, transparent=False)

    async def _fake_dl(url: str):
        return png, "image/png", url

    monkeypatch.setattr(main, "download_image_safely", _fake_dl)
    monkeypatch.setattr(main, "get_provider", lambda name: _MockProvider(allow=False))
    monkeypatch.setattr(config, "VISION_DAILY_QUOTA", 1)

    # 不存在的 task_key 返回 404，不应消耗日配额
    missing_key = auth.task_key(u, "missing-item")
    r_miss = client.post(
        "/v1/wardrobe/describe",
        data={"item_id": item, "image_url": "https://cdn.example.com/ok.png", "task_key": missing_key},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r_miss.status_code == 404

    # 真实 task_key + 不安全图片：不覆盖原有合法描述
    r_bad = client.post(
        "/v1/wardrobe/describe",
        data={"item_id": item, "image_url": "https://cdn.example.com/unsafe.png", "task_key": tkey},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r_bad.status_code == 200
    assert r_bad.json()["safety_check"]["allow"] is False
    saved = json.loads(isolated_storage.get_task(tkey)["result_json"])
    assert saved["cloth"]["description"] == "原始合法描述"


def test_dimension_too_large_rejected_without_full_decode(client, monkeypatch):
    u = "r4" * 32
    item = "item_dim"
    # 创建一个 200x200 PNG 并临时把 MAX_DIMENSION 设为 100
    png = _make_png(200, 200, transparent=False)

    async def _fake_dl(url: str):
        return png, "image/png", url

    monkeypatch.setattr(config, "MAX_DIMENSION", 100)
    monkeypatch.setattr(main, "download_image_safely", _fake_dl)

    r = client.post(
        "/v1/wardrobe/precheck",
        data={"item_id": item, "image_url": "https://cdn.example.com/big.png"},
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "DIMENSION_TOO_LARGE"


def test_arcai_base64_with_newlines_decodes_cleanly(monkeypatch):
    import asyncio
    from app.providers.arcai import ArcAIProvider

    png = _make_png(32, 32, transparent=True)
    raw_b64 = base64.b64encode(png).decode()
    wrapped_b64 = "\n".join(raw_b64[i:i + 76] for i in range(0, len(raw_b64), 76)) + "\n"

    orig_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.providers.arcai.httpx.AsyncClient",
        lambda **kw: orig_async_client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json={"data": [{"b64_json": wrapped_b64}]})
            ),
            **kw,
        ),
    )
    prov = ArcAIProvider()
    res = asyncio.run(prov.generate_transparent(png, {"mime": "image/png"}))
    assert res.png_bytes == png


def test_zero_limits_mean_unlimited_and_read_rate_isolated(isolated_storage, monkeypatch):
    u = "r5" * 32
    monkeypatch.setattr(config, "IP_RATE_LIMIT_PER_MIN", 0)
    monkeypatch.setattr(config, "READ_RATE_LIMIT_PER_MIN", 2)

    ok, code = isolated_storage.consume_action_atomic(
        nonce=secrets.token_hex(16),
        user_hash=u,
        item_id="i1",
        exp=time.time() + 300,
        client_ip="1.1.1.1",
        rate_bucket=f"gen:{u}",
        rate_limit=0,
        quota_bucket=u,
        daily_quota=0,
    )
    assert ok is True and code == ""

    # 读桶按用户独立计数，上限 2
    assert isolated_storage.allow_read_rate(u, "1.1.1.1") is True
    assert isolated_storage.allow_read_rate(u, "1.1.1.1") is True
    assert isolated_storage.allow_read_rate(u, "1.1.1.1") is False
    # 其他用户共享同一出口 IP 时不受前一个用户的读桶影响
    assert isolated_storage.allow_read_rate("r6" * 32, "1.1.1.1") is True



# ---------- 视觉通道降级链 ----------

class _ChainProvider:
    """按通道名决定成功或失败的视觉 provider，用于验证降级顺序。"""

    name = "chain"

    def __init__(self, fail_channels, raise_on=None):
        self.fail_channels = set(fail_channels)
        self.raise_on = raise_on or {}
        self.tried = []
        self.generate_calls = 0

    async def generate_transparent(self, image_bytes, meta):
        self.generate_calls += 1
        raise AssertionError("This provider is only for vision tests")

    async def analyze_cloth(self, image_url: str, channel: dict = None) -> dict:
        name = (channel or {}).get("name", "openai")
        self.tried.append(name)
        if name in self.raise_on:
            raise self.raise_on[name]
        if name in self.fail_channels:
            raise ProviderError("UPSTREAM_502", "视觉模型调用失败", 502)
        return {
            "safety_check": {"allow": True, "reason": "", "issues": []},
            "cloth": {"category": "上衣"},
        }


def _channels(*names):
    return tuple(
        {"name": n, "api_key": f"k-{n}", "model": f"m-{n}", "base_url": "https://x/v1"}
        for n in names
    )


_VISION_IMG = _make_png(32, 32, transparent=False)


def test_vision_fallback_uses_first_healthy_channel(monkeypatch):
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini", "cn"))
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)

    prov = _ChainProvider(fail_channels={"openai"})
    result, used = asyncio.run(vision.analyze_with_fallback(_VISION_IMG, prov))

    assert used == "gemini"
    assert prov.tried == ["openai", "gemini"]
    assert result["safety_check"]["allow"] is True


def test_vision_fallback_stops_at_first_success(monkeypatch):
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini", "cn"))
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)

    prov = _ChainProvider(fail_channels={"openai"})
    result, used = asyncio.run(vision.analyze_with_fallback(_VISION_IMG, prov))

    assert used == "gemini"
    assert prov.tried == ["openai", "gemini"]
    assert result["cloth"]["category"] == "上衣"


def test_worker_vision_failure_does_not_generate_or_charge(monkeypatch, isolated_storage):
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini", "cn"))
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)
    provider = _ChainProvider(fail_channels={"openai", "gemini", "cn"})
    user, item = "w" * 64, "vision-failure"
    url = "https://img.example.com/a.png"

    async def validate(source):
        return source

    monkeypatch.setattr(tasks, "validate_image_url", validate)
    monkeypatch.setattr(tasks, "get_provider", lambda _: provider)
    key = auth.task_key(user, item)
    assert isolated_storage.enqueue_generation(key, user, item, {"image_url": url}) == (key, "queued", True)
    tasks.task_store.remember_image(key, _make_png(32, 32, transparent=False))
    asyncio.run(tasks.run_task(key))
    assert isolated_storage.get_task(key)["error_code"] == "UPSTREAM_502"
    assert provider.tried == ["openai", "gemini", "cn"]
    assert provider.generate_calls == 0
    assert isolated_storage._conn.execute("SELECT used FROM daily_quota WHERE user_hash=?", (user,)).fetchone() is None


def test_vision_fallback_all_failed_raises_last_error(monkeypatch):
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini", "cn"))
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)

    prov = _ChainProvider(fail_channels={"openai", "gemini", "cn"})
    with pytest.raises(ProviderError) as exc:
        asyncio.run(vision.analyze_with_fallback(_VISION_IMG, prov))

    assert exc.value.code == "UPSTREAM_502"
    assert prov.tried == ["openai", "gemini", "cn"]


def test_vision_fallback_disabled_uses_first_channel_only(monkeypatch):
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini", "cn"))
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", False)

    prov = _ChainProvider(fail_channels={"openai"})
    with pytest.raises(ProviderError):
        asyncio.run(vision.analyze_with_fallback(_VISION_IMG, prov))

    assert prov.tried == ["openai"]


def test_vision_fallback_skips_config_error(monkeypatch):
    """配置类错误不换通道，避免对不可用配置做无意义重试。"""
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini", "cn"))
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)

    prov = _ChainProvider(
        fail_channels=set(),
        raise_on={"openai": ProviderError("UPSTREAM_CONFIG", "视觉服务配置未就绪", 500)},
    )
    with pytest.raises(ProviderError) as exc:
        asyncio.run(vision.analyze_with_fallback(_VISION_IMG, prov))

    assert exc.value.code == "UPSTREAM_CONFIG"
    assert prov.tried == ["openai"]


def test_vision_fallback_does_not_bypass_safety_rejection(monkeypatch):
    """安全拦截是正常返回，不触发降级，也不存在绕过内容安全判定的路径。"""
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini", "cn"))
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)

    class _RejectingProvider:
        name = "reject"

        def __init__(self):
            self.tried = []

        async def analyze_cloth(self, image_url: str, channel: dict = None) -> dict:
            self.tried.append((channel or {}).get("name", "openai"))
            return {
                "safety_check": {"allow": False, "reason": "包含违规内容", "issues": ["nsfw"]},
                "cloth": {},
            }

    prov = _RejectingProvider()
    result, used = asyncio.run(vision.analyze_with_fallback(_VISION_IMG, prov))

    assert result["safety_check"]["allow"] is False
    assert used == "openai"
    assert prov.tried == ["openai"]


def test_vision_channels_skip_missing_key_or_model(monkeypatch):
    """缺 key 或模型的通道在配置层就被跳过，不会运行时才报错。"""
    monkeypatch.setenv("VISION_FALLBACK_CHAIN", "openai,gemini,cn")
    monkeypatch.setenv("ARCAI_VISION_API_KEY", "k-openai")
    monkeypatch.setenv("ARCAI_VISION_MODEL", "m-openai")
    monkeypatch.setenv("GEMINI_VISION_API_KEY", "k-gemini")
    monkeypatch.setenv("GEMINI_VISION_MODEL", "")
    monkeypatch.setenv("CN_VISION_API_KEY", "")
    monkeypatch.setenv("CN_VISION_MODEL", "m-cn")

    channels = config._vision_channels()
    names = [c["name"] for c in channels]
    assert names == ["openai"]


# ---------- 视觉输入内联、降级条件与预算 ----------

def _arcai_vision_client(monkeypatch, content, captured=None, status=200):
    """把 ArcAI 共享 client 替换为 MockTransport，可选记录请求体。"""
    from app.providers import arcai

    def handler(req):
        if captured is not None:
            captured.append(json.loads(req.content))
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "mock"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    orig = httpx.AsyncClient
    monkeypatch.setattr(arcai.httpx, "AsyncClient", lambda **kw: orig(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(arcai, "_client_slot", {"loop": None, "client": None})


_GOOD_VISION_JSON = json.dumps({
    "safety_check": {"allow": True, "reason": "", "issues": []},
    "cloth": {"category": "下装", "sub_category": "百褶裙", "description": "一条灰色百褶半身裙"},
}, ensure_ascii=False)


def test_vision_sends_inline_image_never_remote_url(monkeypatch):
    """网关不会替非 OpenAI 模型拉取 https 图片，因此视觉请求必须内联 base64。"""
    from app.providers.arcai import ArcAIProvider

    captured = []
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 4096 * 4096)
    _arcai_vision_client(monkeypatch, _GOOD_VISION_JSON, captured)
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini"))
    result, used = asyncio.run(vision.analyze_with_fallback(_make_png(2000, 1500, transparent=True), ArcAIProvider()))

    assert used == "openai"
    assert result["cloth"]["category"] == "下装"
    url = captured[0]["messages"][0]["content"][1]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    img = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert max(img.size) == config.VISION_INLINE_MAX_EDGE


@pytest.mark.parametrize("reply", [
    json.dumps({"safety_check": {"allow": True, "reason": "", "issues": []}}),
    json.dumps({"safety_check": {"allow": True}, "cloth": {"description": "抱歉，我没有看到图片，无法识别"}}, ensure_ascii=False),
    json.dumps({"safety_check": {"allow": False, "reason": "No image was provided"}, "cloth": {}}),
])
def test_vision_no_image_reply_is_parse_error(monkeypatch, reply):
    """模型看不到图时的“凭空作答”不能被当成有效结果（尤其不能凭空放行）。"""
    from app.providers.arcai import ArcAIProvider

    _arcai_vision_client(monkeypatch, reply)
    with pytest.raises(ProviderError) as exc:
        asyncio.run(ArcAIProvider().analyze_cloth("data:image/jpeg;base64,AAAA", _channels("gemini")[0]))
    assert exc.value.code == "UPSTREAM_PARSE"


@pytest.mark.parametrize("first, expected_channel", [
    ({"choices": None}, "gemini"),
    ({"choices": [{"message": {"content": json.dumps({
        "safety_check": {"allow": True},
        "cloth": {"category": " ", "sub_category": "", "description": None},
    })}}]}, "gemini"),
    ({"choices": [{"finish_reason": "content_filter", "message": {"content": None}}]}, "openai"),
    ({"choices": [{"message": {"content": json.dumps({
        "safety_check": {"allow": False, "has_face": True, "reason": "no image", "issues": 1},
        "cloth": "invalid",
    })}}]}, "openai"),
])
def test_arcai_vision_malformed_results_fallback_but_refusals_do_not(monkeypatch, first, expected_channel):
    from app.providers import arcai

    attempted = []

    def handler(req):
        body = json.loads(req.content)
        attempted.append((body["model"], req.headers["authorization"], body["messages"][0]["content"][1]))
        if len(attempted) == 1:
            return httpx.Response(200, json=first)
        return httpx.Response(200, json={"choices": [{"message": {"content": _GOOD_VISION_JSON}}]})

    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini"))
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)
    monkeypatch.setattr(arcai, "_client_slot", {"loop": None, "client": None})

    async def analyze():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as upstream:
            monkeypatch.setattr(arcai, "get_http_client", lambda: upstream)
            return await vision.analyze_with_fallback(_VISION_IMG, arcai.ArcAIProvider())

    result, used = asyncio.run(analyze())
    assert used == expected_channel
    assert result["safety_check"]["allow"] is (used == "gemini")
    assert attempted[0][:2] == ("m-openai", "Bearer k-openai")
    assert len(attempted) == (2 if used == "gemini" else 1)
    if used == "gemini":
        assert attempted[1][:2] == ("m-gemini", "Bearer k-gemini")
        assert attempted[0][2] == attempted[1][2]


@pytest.mark.parametrize("code,expect_fallback", [
    ("UPSTREAM_429", True), ("UPSTREAM_401", True), ("UPSTREAM_403", True),
    ("UPSTREAM_503", True), ("UPSTREAM_PARSE", True),
    ("UPSTREAM_400", False), ("UPSTREAM_CONFIG", False), ("BAD_IMAGE", False),
])
def test_vision_fallback_codes(monkeypatch, code, expect_fallback):
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini"))
    monkeypatch.setattr(config, "VISION_FALLBACK_ENABLED", True)
    prov = _ChainProvider(fail_channels=set(), raise_on={"openai": ProviderError(code, "x", 502)})
    if expect_fallback:
        _, used = asyncio.run(vision.analyze_with_fallback(_VISION_IMG, prov))
        assert used == "gemini"
    else:
        with pytest.raises(ProviderError):
            asyncio.run(vision.analyze_with_fallback(_VISION_IMG, prov))
        assert prov.tried == ["openai"]


def test_vision_budget_reaches_every_channel(monkeypatch):
    monkeypatch.setattr(config, "VISION_PRIMARY_BUDGET_RATIO", 0.6)
    assert vision._channel_budget(0, 3, 90, True) == pytest.approx(54)
    assert vision._channel_budget(1, 3, 36, True) == pytest.approx(18)
    assert vision._channel_budget(2, 3, 18, True) == pytest.approx(18)
    assert vision._channel_budget(0, 3, 90, False) == pytest.approx(90)
    assert vision._channel_budget(0, 1, 90, True) == pytest.approx(90)


def test_vision_undecodable_image_is_bad_image_without_upstream_call(monkeypatch):
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai", "gemini"))
    prov = _ChainProvider(fail_channels=set())
    with pytest.raises(ProviderError) as exc:
        asyncio.run(vision.analyze_with_fallback(b"not an image", prov))
    assert exc.value.code == "BAD_IMAGE"
    assert prov.tried == []


def test_worker_redownloads_source_when_memory_image_missing(monkeypatch, isolated_storage):
    """补跑描述时内存原图已释放：worker 必须重新安全下载，再以内联图做视觉分析。"""
    user, item = "d" * 64, "redownload"
    url = "https://img.example.com/src.png"
    key = auth.task_key(user, item)
    isolated_storage.enqueue_generation(key, user, item, {"image_url": url})
    isolated_storage.save_generated_png(key, _make_png(64, 64, transparent=True))

    downloads = []

    async def fake_dl(source):
        downloads.append(source)
        return _VISION_IMG, "image/png", source

    async def validate(source):
        return source

    prov = _MockProvider(allow=True)
    monkeypatch.setattr(config, "VISION_CHANNELS", _channels("openai"))
    monkeypatch.setattr(tasks, "validate_image_url", validate)
    monkeypatch.setattr(tasks, "download_image_safely", fake_dl)
    monkeypatch.setattr(tasks, "get_provider", lambda _: prov)
    asyncio.run(tasks.run_task(key))

    assert downloads == [url]
    assert prov.analyze_calls == 1
    assert prov.generate_calls == 0
    assert isolated_storage.get_task(key)["status"] == "succeeded"


def test_arcai_generate_transparent_sends_required_params_and_converts_webp(monkeypatch):
    from app.providers import arcai
    from app.providers.arcai import ArcAIProvider

    captured = []
    webp_bytes = _make_png(32, 32, transparent=True, fmt="WEBP")
    webp_b64 = base64.b64encode(webp_bytes).decode()

    def handler(req):
        captured.append(req.content.decode("latin1"))
        return httpx.Response(200, json={"data": [{"b64_json": webp_b64}]})

    orig_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.providers.arcai.httpx.AsyncClient",
        lambda **kw: orig_async_client(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setattr(arcai, "_client_slot", {"loop": None, "client": None})

    src_jpg = _make_png(32, 32, transparent=False, fmt="JPEG")
    res = asyncio.run(ArcAIProvider().generate_transparent(src_jpg, {"mime": "image/jpeg"}))
    body = captured[0]
    assert 'name="background"\r\n\r\ntransparent' in body
    assert 'name="output_format"\r\n\r\npng' in body
    assert 'name="negative_prompt"' in body
    assert 'filename="input.jpg"' in body
    assert "white background" not in body.lower()
    assert res.png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    assert png_check.is_valid_transparent_png(res.png_bytes)


def test_png_check_rejects_opaque_empty_and_bad_corner_pngs():
    # 全透明（无可见主体）
    empty = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    buf = io.BytesIO()
    empty.save(buf, format="PNG")
    assert not png_check.is_valid_transparent_png(buf.getvalue())

    # 全不透明但带 1 个透明像素（假透明白底）
    fake = Image.new("RGBA", (32, 32), (255, 255, 255, 255))
    fake.putpixel((0, 0), (255, 255, 255, 0))
    buf = io.BytesIO()
    fake.save(buf, format="PNG")
    assert not png_check.is_valid_transparent_png(buf.getvalue())

    # 有一角不透明（未抠净背景）
    bad_corner = Image.open(io.BytesIO(_make_png(32, 32, transparent=True)))
    for y in range(4):
        for x in range(4):
            bad_corner.putpixel((x, y), (255, 255, 255, 255))
    buf = io.BytesIO()
    bad_corner.save(buf, format="PNG")
    assert not png_check.is_valid_transparent_png(buf.getvalue())

    # 正常透明底 + 居中不透明主体
    assert png_check.is_valid_transparent_png(_make_png(32, 32, transparent=True))
