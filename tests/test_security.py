"""wardrobe-api 本地安全与回归测试套件（全部使用 Mock 上游与临时 SQLite，不访问外部网络）。"""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import io
import json
import os
import secrets
import socket
import tempfile
import time

# 在导入 app 之前注入安全的测试环境变量
_TEST_TMP_DIR = tempfile.mkdtemp(prefix="wardrobe_sec_test_")
os.environ["DATA_DIR"] = _TEST_TMP_DIR
os.environ["RELAY_SIGNING_SECRET"] = "test-relay-secret-0123456789abcdef"
os.environ["TASK_SIGNING_SECRET"] = "test-task-secret-0123456789abcdef"
os.environ["ARCAI_IMAGE_API_KEY"] = "test-arcai-key"
os.environ["ARCAI_VISION_MODEL"] = "test-vision-model"
os.environ["ENABLE_DOCS"] = "false"
os.environ["ALLOW_DIRECT_FILE_UPLOAD"] = "false"

import httpx
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app import auth, cloth_parse, config, main, png_check, tasks, url_guard
from app.providers.base import BaseProvider, TransparentResult
from app.storage import Storage


def _make_png(width=32, height=32, transparent=True, fmt="PNG") -> bytes:
    mode = "RGBA" if transparent and fmt == "PNG" else "RGB"
    color = (255, 0, 0, 0) if mode == "RGBA" else (255, 0, 0)
    img = Image.new(mode, (width, height), color)
    if mode == "RGBA":
        img.putpixel((0, 0), (0, 255, 0, 255))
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

    async def analyze_cloth(self, image_url: str) -> dict:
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

    # 查询任务状态：应为 failed / SAFETY_REJECTED，且从未调用生图接口
    q_tok = _sign_token(u, item)
    qr = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}",
        headers={"Authorization": f"Bearer {q_tok}", "user_hash": u},
    )
    assert qr.status_code == 200
    body = qr.json()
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
    tkey = auth.task_key()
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
    tkey2 = auth.task_key()
    isolated_storage.create_task(tkey2, u, item, {"mime": "image/png", "image_url": "https://cdn.example.com/ok.png"})
    isolated_storage.set_succeeded(tkey2, png, 1.0, {"safety_check": {"allow": True}})
    isolated_storage._conn.execute("UPDATE tasks SET finished_at=? WHERE task_key=?", (time.time() - 700, tkey2))
    monkeypatch.setattr(config, "ONE_TIME_DOWNLOAD", False)
    r_exp = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey2}/download",
        headers={"Authorization": f"Bearer {tok}", "user_hash": u},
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

    qr = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}",
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert qr.status_code == 200
    assert qr.json()["status"] == "failed"
    assert "/etc/shadow" not in (qr.json().get("errorMessage") or "")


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
        (auth.task_key(), now, now - 700, b"png"),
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

    # 3. query_task（确认 start 流程复用 precheck，未重复调两次视觉模型）
    r_q = client.get(
        f"/v1/wardrobe/transparent-tasks/{tkey}",
        headers={"Authorization": f"Bearer {_sign_token(u, item)}", "user_hash": u},
    )
    assert r_q.status_code == 200
    assert r_q.json()["status"] == "succeeded"
    assert r_q.json()["downloadUrl"] == f"/v1/wardrobe/transparent-tasks/{tkey}/download"
    assert r_q.json()["describe"]["cloth"]["category"] == "上衣"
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
    tkey = auth.task_key()
    isolated_storage.create_task(tkey, u, "item_retry", {"mime": "image/png", "image_url": "https://cdn.example.com/a.png"})
    isolated_storage.save_generated_png(tkey, _make_png(32, 32, transparent=True))
    isolated_storage.set_failed(tkey, "UPSTREAM_502", "fail", 1.0, keep_png=True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda _: isolated_storage.claim_failed_for_retry(tkey), range(8)))
    assert sum(1 for ok in claims if ok) == 1


def test_describe_unsafe_does_not_overwrite_and_missing_task_does_not_burn_quota(client, monkeypatch, isolated_storage):
    u = "r3" * 32
    item = "item_desc_safe"
    tkey = auth.task_key()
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
    missing_key = auth.task_key()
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

