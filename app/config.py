"""环境变量集中读取。所有供应商/密钥信息只从这里读取，代码其余部分不直接 os.environ。"""
import os


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _get_bool(name: str, default: bool = False) -> bool:
    raw = _get(name, "true" if default else "false").lower()
    return raw in ("1", "true", "yes", "on")


def _get_list(name: str) -> tuple:
    raw = _get(name, "")
    if not raw:
        return ()
    items = []
    for item in raw.split(","):
        cleaned = item.strip().lower().rstrip(".")
        if cleaned:
            items.append(cleaned)
    return tuple(items)


# ===== 供应商通用配置（换供应商只改 PROVIDER 和相关字段）=====
PROVIDER = _get("PROVIDER", "arcai")

# ===== ArcAI 供应商配置 =====
ARCAI_BASE_URL = _get("ARCAI_BASE_URL", "")
ARCAI_IMAGE_API_KEY = _get("ARCAI_IMAGE_API_KEY", "")
ARCAI_IMAGE_MODEL = _get("ARCAI_IMAGE_MODEL", "gpt-image-2.6-flare")
# 预检和描述走视觉对话。未单独配置时沿用生图 key，模型必须显式配置。
ARCAI_VISION_API_KEY = _get("ARCAI_VISION_API_KEY", "") or ARCAI_IMAGE_API_KEY
ARCAI_VISION_MODEL = _get("ARCAI_VISION_MODEL", "")


def _vision_channels():
    """解析视觉降级通道链。

    VISION_FALLBACK_CHAIN 形如 "openai,gemini,cn"，每段对应一组：
      <PREFIX>_VISION_API_KEY / <PREFIX>_VISION_MODEL / <PREFIX>_BASE_URL
    首段默认复用 ARCAI_VISION_*，保证未配置降级时行为不变。
    """
    raw = _get("VISION_FALLBACK_CHAIN", "")
    names = [n.strip().lower() for n in raw.split(",") if n.strip()]
    if not names:
        names = ["openai"]

    channels = []
    for idx, name in enumerate(names):
        upper = name.upper()
        if idx == 0:
            key = ARCAI_VISION_API_KEY
            model = ARCAI_VISION_MODEL
            base = ARCAI_BASE_URL
        else:
            key = _get(f"{upper}_VISION_API_KEY", "")
            model = _get(f"{upper}_VISION_MODEL", "")
            base = _get(f"{upper}_BASE_URL", "") or ARCAI_BASE_URL
        if not key or not model:
            # 缺 key 或模型的通道直接跳过，避免运行时才发现不可用
            continue
        channels.append({"name": name, "api_key": key, "model": model, "base_url": base.rstrip("/")})
    return tuple(channels)


VISION_CHANNELS = _vision_channels()
# 视觉调用失败时是否允许降级到下一个通道
VISION_FALLBACK_ENABLED = _get_bool("VISION_FALLBACK_ENABLED", True)
# 一次视觉分析（含所有降级通道）的总时间预算（秒），实际取 min(本值, UPSTREAM_TIMEOUT)
VISION_TOTAL_BUDGET = int(_get("VISION_TOTAL_BUDGET", "90"))
# 首通道占用总预算的比例，其余通道平分剩余时间
VISION_PRIMARY_BUDGET_RATIO = float(_get("VISION_PRIMARY_BUDGET_RATIO", "0.6"))
# ===== 视觉图片内联传输 =====
# 实测 gemini-4-neon 可能读不到 HTTPS 图片引用；统一降采样并用 Base64 data URI 内联。
VISION_INLINE_MAX_EDGE = int(_get("VISION_INLINE_MAX_EDGE", "1024"))
VISION_INLINE_JPEG_QUALITY = int(_get("VISION_INLINE_JPEG_QUALITY", "82"))

# ===== 认证/签名密钥（云函数与 FastAPI 两端共用，需一致）=====
TASK_SIGNING_SECRET = _get("TASK_SIGNING_SECRET", "")
RELAY_SIGNING_SECRET = _get("RELAY_SIGNING_SECRET", "")
# 零停机密钥轮换过渡期旧密钥（轮换完成后清空即可）
RELAY_SIGNING_SECRET_PREVIOUS = _get("RELAY_SIGNING_SECRET_PREVIOUS", "")

# ===== 安全开关与边界配置 =====
# 生产环境默认关闭 OpenAPI/Swagger 文档路由
ENABLE_DOCS = _get_bool("ENABLE_DOCS", False)
# 生产环境默认关闭内存指标端点（仅在需要内部监控时开启）
METRICS_ENABLED = _get_bool("METRICS_ENABLED", False)
# 可选：为 /health/metrics 配置独立 Bearer 令牌，避免内网横向暴露指标
METRICS_TOKEN = _get("METRICS_TOKEN", "")
# 是否启用 HSTS 响应头（仅在 HTTPS 反向代理后启用）
ENABLE_HSTS = _get_bool("ENABLE_HSTS", False)
# 可信反向代理 CIDR 列表（仅来自这些来源的 X-Real-IP / X-Forwarded-For 才会被采信；* 表示兼容旧行为）
TRUSTED_PROXIES = _get_list("TRUSTED_PROXIES") or ("127.0.0.1/32", "::1/128")
# 鉴权失败暴力探测防护（窗口内连续 401 超过阈值则临时封禁该 IP；0 表示关闭）
AUTH_FAIL_BAN_THRESHOLD = max(0, int(_get("AUTH_FAIL_BAN_THRESHOLD", "20")))
AUTH_FAIL_WINDOW_SEC = max(10, int(_get("AUTH_FAIL_WINDOW_SEC", "300")))
AUTH_FAIL_BAN_SEC = max(10, int(_get("AUTH_FAIL_BAN_SEC", "300")))
# 日志输出格式（text | json）与级别
LOG_FORMAT = _get("LOG_FORMAT", "text").lower()
LOG_LEVEL = _get("LOG_LEVEL", "INFO").upper()
# 视觉通道熔断阈值与冷却秒数
VISION_CB_THRESHOLD = max(1, int(_get("VISION_CB_THRESHOLD", "3")))
VISION_CB_COOLDOWN_SEC = max(1.0, float(_get("VISION_CB_COOLDOWN_SEC", "60")))
# 生产环境默认关闭直接文件上传（仅联调时按需开启）
ALLOW_DIRECT_FILE_UPLOAD = _get_bool("ALLOW_DIRECT_FILE_UPLOAD", False)
# 允许下载原图的 HTTPS 域名白名单（逗号分隔，支持 .suffix 后缀匹配，如 .tcb.qcloud.la,.myqcloud.com）
ALLOWED_IMAGE_HOSTS = _get_list("ALLOWED_IMAGE_HOSTS")
# Relay token 最大允许剩余有效期（秒），防止误签超长凭证
MAX_TOKEN_TTL = int(_get("MAX_TOKEN_TTL", "600"))
# 图片下载最大重定向次数
MAX_REDIRECTS = int(_get("MAX_REDIRECTS", "3"))
# 反向代理注入的可信客户端 IP 头（推荐 Nginx 使用 proxy_set_header X-Real-IP $remote_addr）
TRUSTED_IP_HEADER = _get("TRUSTED_IP_HEADER", "x-real-ip").lower()
# 是否启用严格一次性下载（下载一次后立即清除服务端结果图）
ONE_TIME_DOWNLOAD = _get_bool("ONE_TIME_DOWNLOAD", False)

# ===== 服务参数 =====
# 上游单次等待上限（秒）
UPSTREAM_TIMEOUT = int(_get("UPSTREAM_TIMEOUT", "300"))
# 生图请求的总截止时间，不包含前置视觉检查和排队。
GENERATION_TIMEOUT = max(1, int(_get("GENERATION_TIMEOUT", "300")))
# 结果图下载地址有效期（秒）
DOWNLOAD_TTL = int(_get("DOWNLOAD_TTL", "600"))
# 任务元数据保留时长（秒）
TASK_TTL = int(_get("TASK_TTL", "86400"))
# 流水线状态保留时长（秒）
PIPELINE_TTL = int(_get("PIPELINE_TTL", str(TASK_TTL)))
# 审计日志与历史日配额保留天数
AUDIT_RETENTION_DAYS = int(_get("AUDIT_RETENTION_DAYS", "30"))
QUOTA_RETENTION_DAYS = int(_get("QUOTA_RETENTION_DAYS", "30"))
# 单用户每分钟生图创建上限（0 表示不限制）
RATE_LIMIT_PER_MIN = int(_get("RATE_LIMIT_PER_MIN", "20"))
# 单用户每分钟视觉接口（precheck/describe/resume）调用上限（0 表示不限制）
VISION_RATE_LIMIT_PER_MIN = int(_get("VISION_RATE_LIMIT_PER_MIN", "30"))
# 单用户每分钟查询/下载只读接口上限（0 表示不限制）
READ_RATE_LIMIT_PER_MIN = int(_get("READ_RATE_LIMIT_PER_MIN", "60"))
# 单 IP 每分钟总请求上限（云函数共享出口 NAT IP，默认调高至 300；0 表示不限制）
IP_RATE_LIMIT_PER_MIN = int(_get("IP_RATE_LIMIT_PER_MIN", "300"))
# 单用户每天成功创建生图上限（SQLite，重启不丢）
DAILY_QUOTA = int(_get("DAILY_QUOTA", "100"))
# 单用户每天视觉接口调用上限
VISION_DAILY_QUOTA = int(_get("VISION_DAILY_QUOTA", "300"))
# 全局并发上游请求上限
GLOBAL_CONCURRENCY = int(_get("GLOBAL_CONCURRENCY", "4"))
# 上传/下载最大字节
MAX_UPLOAD_BYTES = int(_get("MAX_UPLOAD_BYTES", "8")) * 1024 * 1024
# 上游返回 PNG 最大字节
MAX_RESULT_PNG_BYTES = int(_get("MAX_RESULT_PNG_BYTES", "16")) * 1024 * 1024
# 图片最长边
MAX_DIMENSION = int(_get("MAX_DIMENSION", "4096"))

# ===== 持久化 =====
# SQLite 数据目录（建议挂载 volume 持久化，容器重启数据不丢）
DATA_DIR = _get("DATA_DIR", "/app/data")
# 可选后端：未配置时保持 SQLite 单机模式。
REDIS_URL = _get("REDIS_URL")
REDIS_HOST = _get("REDIS_HOST")
REDIS_PORT = int(_get("REDIS_PORT", "6379"))
REDIS_PASSWORD = _get("REDIS_PASSWORD")
REDIS_KEY_PREFIX = _get("REDIS_KEY_PREFIX", "wardrobe")
REDIS_IMAGE_TTL = max(60, int(_get("REDIS_IMAGE_TTL", "900")))
RESULT_IMAGE_TTL = max(1, int(_get("RESULT_IMAGE_TTL", "86400")))
MYSQL_HOST = _get("MYSQL_HOST")
MYSQL_PORT = int(_get("MYSQL_PORT", "3306"))
MYSQL_DATABASE = _get("MYSQL_DATABASE", "wardrobe")
MYSQL_USER = _get("MYSQL_USER")
MYSQL_PASSWORD = _get("MYSQL_PASSWORD")
