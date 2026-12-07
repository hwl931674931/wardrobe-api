# wardrobe-api

[中文](#中文) | [English](#english)

## 中文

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

### 快速开始

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

启动前先把 `.env` 中的占位密钥替换掉。本地调试文档时设置 `ENABLE_DOCS=true`；生产环境默认关闭 `/docs`。

Docker：

```bash
docker build -t wardrobe-api .
docker run --rm -p 8000:8000 --env-file .env -v wardrobe-data:/app/data wardrobe-api
```

容器监听 8000 端口，并以非 root 用户运行。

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
| `GET` | `/health` | 健康检查 |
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
| 单次上游超时 | 180 秒 |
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

- 不要提交 `.env`，也不要把 API key 写入镜像。
- 生产环境保持 API 文档关闭。
- 服务应放在反向代理后面，并由代理传入 `X-Real-IP`。
- 服务拒绝内网、回环和链路本地图片地址，并在跟随重定向前重新校验目标。
- 下载的 PNG 会校验文件头、alpha 通道和真实透明像素。
- 镜像默认只运行一个 worker。多 worker 扩展前，需要先把内存中的原图交接和并发控制移到共享基础设施。

## English

FastAPI service for wardrobe image prechecks, transparent image generation, and clothing descriptions, with signed requests and quotas.

### Background

This service was created because WeChat cloud functions stop at 60 seconds.

Upstream transparent-image generation has an unpredictable duration. It often takes several tens of seconds and may approach or exceed the cloud-function limit. If the call runs directly inside the cloud function, the function times out before the image is ready, while the upstream request may continue. The caller receives no image, and retrying can bill the same image again.

`wardrobe-api` moves the uncontrollable wait outside the cloud function:

1. The cloud function authenticates the user and signs a short-lived token.
2. The API creates a task and returns a `taskKey` immediately.
3. Image generation and description continue in the API background.
4. The mini program polls the `taskKey` and downloads the PNG after completion.

The cloud function handles request creation, polling, and download only. Its execution time is no longer tied to upstream generation time.

### Workflow

1. `POST /v1/wardrobe/precheck` checks the source image and returns the safety result.
2. `POST /v1/wardrobe/transparent-tasks` creates one generation task.
3. The background task checks the image again, generates the transparent PNG, and stores the clothing description.
4. Poll `GET /v1/wardrobe/transparent-tasks/{taskKey}` until it returns `succeeded`, then download the PNG.
5. `POST /v1/wardrobe/describe` regenerates the description for an existing successful task without generating another image.

A task becomes `succeeded` only after the safety check, image generation, transparent-PNG validation, and description have all succeeded. Image generation uses the configured image model. Precheck and description use the configured vision model.

### Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Replace the placeholder secrets in `.env` before starting. Set `ENABLE_DOCS=true` for local API docs; production keeps `/docs` disabled by default.

Docker:

```bash
docker build -t wardrobe-api .
docker run --rm -p 8000:8000 --env-file .env -v wardrobe-data:/app/data wardrobe-api
```

The container listens on port 8000 and runs as a non-root user.

### Authentication

Every business request needs:

```text
Authorization: Bearer <token>
user_hash: <64-character lowercase SHA-256 hex>
```

Sign `base64url(JSON payload)` with `RELAY_SIGNING_SECRET` using HMAC-SHA256:

```json
{"user_hash":"...","item_id":"...","exp":1765000000,"nonce":"..."}
```

`exp` is a Unix timestamp. `MAX_TOKEN_TTL` limits token lifetime and defaults to 10 minutes. Use a new nonce for every state-changing request. Query and download may reuse a valid token; task creation, precheck, description, and resume consume the nonce.

### API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Service health check |
| `POST` | `/v1/wardrobe/precheck` | Run the safety check only |
| `POST` | `/v1/wardrobe/transparent-tasks` | Create a transparent-image task |
| `GET` | `/v1/wardrobe/transparent-tasks/{taskKey}` | Read task status and description |
| `GET` | `/v1/wardrobe/transparent-tasks/{taskKey}/download` | Download the transparent PNG |
| `POST` | `/v1/wardrobe/describe` | Regenerate a description |
| `POST` | `/v1/wardrobe/items/{item_id}/resume` | Resume from the failed stage |

Create a task with `multipart/form-data`:

```text
item_id=item_001
image_url=https://example.com/source.jpg
```

The image URL must use HTTPS and resolve to a public address. `ALLOWED_IMAGE_HOSTS` restricts accepted domains, for example `.tcb.qcloud.la,.myqcloud.com`. Direct upload remains disabled unless `ALLOW_DIRECT_FILE_UPLOAD=true`.

The create request returns:

```json
{"taskKey":"...","status":"queued","suggest_poll_after":30}
```

Wait for the suggested number of seconds before polling. A successful response includes `downloadUrl` and `describe`; a failure includes `errorCode` and `errorMessage`.

To replace only the description, call `/v1/wardrobe/describe` with `item_id`, `image_url`, and the existing `task_key`. A result that passes its safety check replaces the description stored on that task.

### Limits

| Limit | Default |
|---|---|
| Image generation per user per minute | 20 |
| Vision calls per user per minute | 30 |
| Query and download calls per user per minute | 60 |
| Requests per IP per minute | 300 |
| Image generation per user per day | 100 |
| Vision calls per user per day | 300 |
| Concurrent upstream calls | 4 |
| Source image size | 8 MB |
| Longest image side | 4096 px |
| Upstream request timeout | 180 seconds |
| Result retention | 24 hours |

Only transparent-task creation consumes the image-generation quota. Precheck, description, and resume consume the separate vision quota. A request rejected by a per-minute limit does not consume the daily quota.

### Configuration

Copy `.env.example` to `.env` and set at minimum:

```text
ARCAI_IMAGE_API_KEY
ARCAI_VISION_API_KEY
ARCAI_VISION_MODEL
RELAY_SIGNING_SECRET
TASK_SIGNING_SECRET
```

If `ARCAI_VISION_API_KEY` is empty, vision calls use `ARCAI_IMAGE_API_KEY`. `ARCAI_VISION_MODEL` is still required. Generate signing secrets with:

```bash
openssl rand -hex 32
```

The default provider is ArcAI-compatible. Implement `BaseProvider`, register it in `app/providers/registry.py`, and set `PROVIDER` to add another provider.

### Project layout

```text
app/
  main.py              HTTP routes and request checks
  auth.py              HMAC token verification
  tasks.py             Background generation workflow
  storage.py           Task, quota, and audit persistence
  cloth_parse.py       Clothing description normalization
  providers/           Upstream provider adapters
```

Task state is stored in the local database at `DATA_DIR`, defaulting to `/app/data`. Mount that directory in Docker so tasks survive container recreation.

### Security notes

- Do not commit `.env` or place API keys in the image.
- Keep API documentation disabled in production.
- Run the service behind a reverse proxy and pass the client address in `X-Real-IP`.
- Private, loopback, and link-local image targets are rejected, and redirects are checked before use.
- PNG results are validated for the PNG signature, alpha channel, and real transparent pixels.
- The image runs one worker. Scale horizontally only after moving the in-memory source-image handoff and concurrency gate to shared infrastructure.
