# wardrobe-api

[中文](readme_zh.md)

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
