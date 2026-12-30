# wardrobe-api

[English](README.md)

[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE) [![Commercial License](https://img.shields.io/badge/commercial%20license-available-green)](COMMERCIAL-LICENSE.md) [![CI](https://github.com/hwl931674931/wardrobe-api/actions/workflows/ci.yml/badge.svg)](https://github.com/hwl931674931/wardrobe-api/actions/workflows/ci.yml)

衣物图片预检、透明图生成和服装描述的 FastAPI 服务，支持签名请求和调用配额。

### 背景

这个服务最初是为了绕开微信云函数的 60 秒执行时间限制。

衣物透明图的上游生成耗时不稳定，常见需要几十秒，也可能接近或超过 60 秒。把生图请求直接放在云函数里时，云函数会先超时返回，但上游生成并不会因此停止，调用方也拿不到最终图片。重试又可能对同一张图片重复付费。

`wardrobe-api` 把不可控的等待移出云函数：

1. 云函数校验用户并签发短期凭证。
2. API 立即创建任务并返回 `taskKey`。
3. 生图和描述在 API 后台继续执行。
4. 小程序按 `taskKey` 查询状态，完成后再下载 PNG。

云函数只处理发起请求、查询和下载，不再被上游生图时间绑定。

### 处理流程

1. `POST /v1/wardrobe/precheck` 单独检查原图并返回安全结果。
2. `POST /v1/wardrobe/transparent-tasks` 创建一个生图任务。
3. 后台再次检查图片，通过后生成透明 PNG 和服装描述。
4. 轮询 `GET /v1/wardrobe/transparent-tasks/{taskKey}`，返回 `succeeded` 后下载 PNG。
5. 用户只想更换描述时，调用 `POST /v1/wardrobe/describe`，不会重新生图。

只有安全检查、生图、透明 PNG 校验和描述全部成功，任务才会变成 `succeeded`。生图使用配置的图像模型，预检和描述使用配置的视觉模型。

### 重试与任务标识

新任务 key 由服务端根据 `user_hash` 和 `item_id` 派生，已存在的旧任务保留原 key。同一件衣物仅在更换原图时使用新的服务端条目标识。

- `POST /v1/wardrobe/transparent-tasks`：幂等提交，已有任务只返回其状态，失败也不会自动重建。安全检查和属性解析通过后，后台才登记生图额度。
- `POST /v1/wardrobe/items/{item_id}/resume`：传原 `task_key` 即可恢复，复用透明 PNG 与已保存的视觉结果，不扣生图额度。`GENERATE_NOT_READY` 表示继续轮询；`NEED_GENERATE` 表示没有可复用的图。
- `POST /v1/wardrobe/transparent-tasks/recreate`：仅在用户确认后提交 `item_id`、`image_url`、`recreate_task_key` 和稳定的 `attempt_id`。同一 `attempt_id` 不重复排队；有可用 PNG 时不重生。`GENERATION_UNCERTAIN` 表示上游接单结果未知，不能重发；安全拒绝需更换原图。

部署使用单 worker，并保留 SQLite 数据卷、`TASK_SIGNING_SECRET`。衣橱网关接入时保持 `ONE_TIME_DOWNLOAD=false`，使云端转存失败后仍可下载原结果。

### 视觉兜底

部署示例使用 `gpt-6.2-sol` 主用、`gemini-4-neon` 唯一兜底（`VISION_FALLBACK_CHAIN=openai,gemini`）。需配置独立的 `GEMINI_VISION_API_KEY`；留空时只走主通道。网络错误、超时、上游 5xx、401/403/429 或无效视觉结果可以触发切换，内容安全拒绝不会切换。两个视觉通道复用同一张降采样后的内联图片；生图仍使用原图和 `gpt-image-2.6-flare`。

### 快速开始

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

启动前先把 `.env` 中的占位密钥替换掉。本地调试文档时设置 `ENABLE_DOCS=true`；生产环境默认关闭 `/docs`。

Docker / Compose（支持直接拉取 GHCR 预构建多架构镜像或本地构建）：

```bash
cp .env.example .env
python -m app.env_doctor   # 启动前离线自检（不发外部请求）
docker compose pull && docker compose up -d
# 可选多 Worker + Redis 分布式协调模式：
# docker compose --profile multiworker up -d
```

容器监听 8000 端口（`docker-compose.yml` 默认仅绑定本机回环地址），并以非 root 用户运行。

### 支持的供应商（Providers）

在 `.env` 中通过 `PROVIDER` 切换上游引擎（代码不含任何硬编码真实域名）：

| `PROVIDER` | 适用场景 | 参考文档 |
| :--- | :--- | :--- |
| `arcai` | 默认 OpenAI 兼容生图 + 视觉对话网关 | `.env.example` |
| `openai_compat` | 通用 OpenAI 兼容端点 + 本地 Pillow 棚拍抠图（`app/alpha_matte.py`） | [docs/providers.md](docs/providers.md) |
| `aliyun_dashscope` | 阿里云 DashScope 异步图生图 + 本地 Pillow 抠图 | [docs/providers.md](docs/providers.md) |

### 鉴权

业务请求都需要以下请求头：

```text
Authorization: Bearer <token>
user_hash: <64 位小写 SHA-256 hex>
```

调用方使用 `RELAY_SIGNING_SECRET` 对 `base64url(JSON payload)` 做 HMAC-SHA256。payload 格式：

```json
{"user_hash":"...","item_id":"...","exp":1765000000,"nonce":"..."}
```

`exp` 是 Unix 秒级时间戳。凭证最长有效期由 `MAX_TOKEN_TTL` 控制，默认 10 分钟。每次会改变状态的请求都要使用新的 nonce。查询和下载可以复用仍在有效期内的凭证；创建任务、预检、描述和断点续跑会消耗 nonce。

### 接口

| 方法 | 路径 | 用途 |
|---|---|---|
| `GET` | `/health` | 存活健康检查（不泄露内部配置） |
| `GET` | `/health/ready` | 就绪检查（密钥、`DATA_DIR` 可写性与 Provider 配置） |
| `GET` | `/health/metrics` | 可选监控指标（JSON P50/P95/P99 分位或 `?format=prometheus`，附 `docs/grafana-dashboard.json`，仅 `METRICS_ENABLED=true` 开启） |
| `GET` | `/health/cost-summary` | 可选 AI 花费与去重/断点复用省钱估算（受 `METRICS_ENABLED` + `METRICS_TOKEN` 保护） |
| `POST` | `/v1/wardrobe/taste-rank` | 基于个人审美反馈权重对候选穿搭做可解释个性化重排 |
| `POST` | `/v1/wardrobe/batch-ingest-check` | 批量零费用入库预检（最多 20 张图，跨衣橱+批内双重 dHash 去重） |
| `POST` | `/v1/wardrobe/ingest-check` | 零上游费用入库预检（画质评分、主色提取与 dHash 感知哈希去重） |
| `POST` | `/v1/wardrobe/precheck` | 单独执行安全预检 |
| `POST` | `/v1/wardrobe/transparent-tasks` | 创建透明图任务 |
| `GET` | `/v1/wardrobe/transparent-tasks/{taskKey}` | 查询任务状态和描述 |
| `GET` | `/v1/wardrobe/transparent-tasks/{taskKey}/download` | 下载透明 PNG |
| `POST` | `/v1/wardrobe/describe` | 重新生成描述 |
| `POST` | `/v1/wardrobe/items/{item_id}/resume` | 从失败阶段继续 |

创建任务使用 `multipart/form-data`：

```text
item_id=item_001
image_url=https://example.com/source.jpg
```

图片地址必须是 HTTPS，并且解析到公网地址。可用 `ALLOWED_IMAGE_HOSTS` 限制域名，例如 `.tcb.qcloud.la,.myqcloud.com`。除非设置 `ALLOW_DIRECT_FILE_UPLOAD=true`，否则不接受直接文件上传。

创建请求返回：

```json
{"taskKey":"...","status":"queued","suggest_poll_after":30}
```

按返回的秒数等待后再轮询。成功结果包含 `downloadUrl` 和 `describe`；失败结果包含 `errorCode` 和 `errorMessage`。

只替换描述时，向 `/v1/wardrobe/describe` 提交 `item_id`、`image_url` 和已有的 `task_key`。新的描述通过安全检查后，会覆盖该任务中的旧描述。

### 限额

默认值：

| 限额 | 默认 |
|---|---|
| 每用户每分钟生图 | 20 |
| 每用户每分钟视觉调用 | 30 |
| 每用户每分钟查询和下载 | 60 |
| 每 IP 每分钟总请求 | 300 |
| 每用户每天生图 | 100 |
| 每用户每天视觉调用 | 300 |
| 上游并发 | 4 |
| 原图大小 | 8 MB |
| 原图最长边 | 4096 px |
| 单次上游超时 | 300 秒 |
| 结果保留 | 24 小时 |

只有创建透明图任务会计入生图配额。预检、描述和断点续跑计入单独的视觉配额。被每分钟限额拒绝的请求不扣每日配额。

### 配置

复制 `.env.example` 为 `.env`，至少设置：

```text
ARCAI_IMAGE_API_KEY
ARCAI_VISION_API_KEY
ARCAI_VISION_MODEL
RELAY_SIGNING_SECRET
TASK_SIGNING_SECRET
```

`ARCAI_VISION_API_KEY` 为空时，视觉调用会使用 `ARCAI_IMAGE_API_KEY`，但 `ARCAI_VISION_MODEL` 仍必须配置。签名密钥可以用以下命令生成：

```bash
openssl rand -hex 32
```

默认适配 ArcAI 兼容接口。新增供应商时实现 `BaseProvider`，在 `app/providers/registry.py` 注册，然后在 `.env` 中设置 `PROVIDER`。

### 目录

```text
app/
  main.py              HTTP 路由和请求校验
  auth.py              HMAC 凭证校验
  tasks.py             后台生图流程
  storage.py           任务、配额和审计持久化
  cloth_parse.py       服装描述归一化
  providers/           上游供应商适配器
```

任务状态保存在 `DATA_DIR` 指向的本地数据库中，默认是 `/app/data`。Docker 运行时挂载这个目录，容器重建后任务仍在。

### 安全说明

- 不要提交 `.env`，也不要把 API key 写入镜像；启动前运行 `python -m app.env_doctor` 自动审计密钥熵值、占位符和密钥分离（`RELAY_SIGNING_SECRET != TASK_SIGNING_SECRET`）。
- 支持通过 `RELAY_SIGNING_SECRET_PREVIOUS` 实现签名密钥零停机轮换。
- 生产环境保持 API 文档与直传关闭；开启 `METRICS_ENABLED=true` 时建议配置 `METRICS_TOKEN` Bearer 鉴权。
- 服务应放在反向代理后面并配置 `TRUSTED_PROXIES` 白名单（默认仅 `127.0.0.1/32,::1/128`），防止公网直连伪造 `X-Real-IP` / `X-Forwarded-For`。
- 拒绝内网、回环、链路本地、CGNAT、云元数据 IMDS（`169.254.169.254` / `fd00:ec2::254`）、NAT64 与 6to4 地址，逐跳校验重定向与真实连接对端 IP，并在首块校验 MIME 与 PNG/JPEG/WEBP 魔数防止 SVG/HTML/JS 伪装。
- 针对 `/v1/*` 接口内置单 IP 401 暴力破解滑动窗口封禁（`AuthFailureGuard`），自动返回 `429` 与 `Retry-After`；全部响应附带 OWASP API 安全头（`CSP`、`Permissions-Policy`、`CORP`、可选 `ENABLE_HSTS`）与前置 `413 Content-Length` 防护。
- 下载的 PNG 会校验文件头、alpha 通道和真实透明像素。
- 完整生产加固手册见 [docs/security-hardening.md](docs/security-hardening.md)。

### 许可协议

采用 [GNU AGPL-3.0](LICENSE) + [商业授权](COMMERCIAL-LICENSE.md) 双许可。若修改本服务并通过网络对外提供，必须以 AGPL-3.0 向其用户提供修改后的完整源码；如需闭源使用，可购买商业授权。

### 版本兼容与运维文档

| wardrobe-api | [wardrobe](https://github.com/hwl931674931/wardrobe) 小程序 |
|---|---|
| `v1.6.x` | `v1.6.x`（向下兼容 `v0.1.x` – `v1.5.x`） |

更多文档：[接口契约](docs/api-contract.md) · [错误码参考](docs/api-error-codes.md) · [可观测性](docs/observability.md) · [供应商适配](docs/providers.md) · [生产检查清单](docs/production-checklist.md) · [安全加固](docs/security-hardening.md) · [升级至 v1.0](docs/upgrade-v1.md)
