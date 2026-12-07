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
ARCAI_BASE_URL = _get("ARCAI_BASE_URL", "https://arcaiapi.com/v1")
ARCAI_IMAGE_API_KEY = _get("ARCAI_IMAGE_API_KEY", "")
ARCAI_IMAGE_MODEL = _get("ARCAI_IMAGE_MODEL", "gpt-image-2.6-flare")
# 预检和描述走视觉对话。未单独配置时沿用生图 key，模型必须显式配置。
ARCAI_VISION_API_KEY = _get("ARCAI_VISION_API_KEY", "") or ARCAI_IMAGE_API_KEY
ARCAI_VISION_MODEL = _get("ARCAI_VISION_MODEL", "")

# ===== 认证/签名密钥（云函数与 FastAPI 两端共用，需一致）=====
TASK_SIGNING_SECRET = _get("TASK_SIGNING_SECRET", "")
RELAY_SIGNING_SECRET = _get("RELAY_SIGNING_SECRET", "")

# ===== 安全开关与边界配置 =====
# 生产环境默认关闭 OpenAPI/Swagger 文档路由
ENABLE_DOCS = _get_bool("ENABLE_DOCS", False)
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
UPSTREAM_TIMEOUT = int(_get("UPSTREAM_TIMEOUT", "180"))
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
