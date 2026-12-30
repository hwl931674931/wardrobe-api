# wardrobe-api

[中文](README_zh.md)

[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE) [![Commercial License](https://img.shields.io/badge/commercial%20license-available-green)](COMMERCIAL-LICENSE.md) [![CI](https://github.com/hwl931674931/wardrobe-api/actions/workflows/ci.yml/badge.svg)](https://github.com/hwl931674931/wardrobe-api/actions/workflows/ci.yml)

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

### Retry and task identity

New task keys are derived from `user_hash` and `item_id`. Existing tasks keep their original keys. Replacing the source image uses a new service-side item identifier.

- `POST /v1/wardrobe/transparent-tasks` is idempotent, even when the existing task has failed. The worker records image-generation quota only after safety and attribute analysis pass.
- `POST /v1/wardrobe/items/{item_id}/resume` with the original `task_key` reuses the saved PNG and cached vision result without another generation charge. `GENERATE_NOT_READY` means keep polling; `NEED_GENERATE` means no usable PNG remains.
- `POST /v1/wardrobe/transparent-tasks/recreate` requires explicit user confirmation and `item_id`, `image_url`, `recreate_task_key`, and a stable `attempt_id`. An attempt is never scheduled twice, and an available PNG is not regenerated. `GENERATION_UNCERTAIN` blocks resubmission; a safety rejection requires a different image.

### Vision fallback

The deployment example uses `gpt-6.2-sol` first and `gemini-4-neon` as the only fallback (`VISION_FALLBACK_CHAIN=openai,gemini`). Configure a separate `GEMINI_VISION_API_KEY` to enable the fallback; an empty key leaves only the primary channel. Network failures, timeouts, upstream 5xx, 401/403/429, and unusable responses can trigger a fallback. A content-safety rejection does not. Both vision channels use the same downscaled inline image; image generation still uses the original image and `gpt-image-2.6-flare`.

### Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Replace the placeholder secrets in `.env` before starting. Set `ENABLE_DOCS=true` for local API docs; production keeps `/docs` disabled by default.

Docker / Compose (prebuilt multi-arch GHCR image or local build):

```bash
cp .env.example .env
python -m app.env_doctor   # pre-flight check (no network calls)
docker compose pull && docker compose up -d
# Optional multi-worker mode with bundled Redis coordinator:
# docker compose --profile multiworker up -d
```

The container listens on port 8000 (loopback-bound in `docker-compose.yml`) and runs as a non-root user.

### Providers

Select the upstream engine via `PROVIDER` in `.env` (no real upstream host is ever hardcoded):

| `PROVIDER` | Use case | Docs |
| :--- | :--- | :--- |
| `arcai` | Default relay for OpenAI-compatible image + vision endpoints | `.env.example` |
| `openai_compat` | Generic OpenAI-compatible gateway + local Pillow studio matting (`app/alpha_matte.py`) | [docs/providers.md](docs/providers.md) |
| `aliyun_dashscope` | Aliyun DashScope async image-to-image (`X-DashScope-Async: enable`) + Pillow matting | [docs/providers.md](docs/providers.md) |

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
| `GET` | `/health` | Service liveness check (no secrets exposed) |
| `GET` | `/health/ready` | Readiness check (secrets, writable `DATA_DIR`, provider config) |
| `GET` | `/health/metrics` | Opt-in JSON quantiles or `?format=prometheus` (`METRICS_ENABLED=true` only; Grafana dashboard in `docs/grafana-dashboard.json`) |
| `GET` | `/health/cost-summary` | Opt-in AI spend & duplicate/resume savings estimator (`METRICS_ENABLED=true` + optional `METRICS_TOKEN`) |
| `POST` | `/v1/wardrobe/taste-rank` | Personalized outfit candidate re-ranking using learned aesthetic preference weights |
| `POST` | `/v1/wardrobe/batch-ingest-check` | Batch zero-cost screening for up to 20 URLs with existing + intra-batch dHash deduplication |
| `POST` | `/v1/wardrobe/ingest-check` | Zero-cost offline photo quality, dominant colors, and perceptual dHash duplicate screening |
| `POST` | `/v1/wardrobe/precheck` | Run the safety check only |
| `POST` | `/v1/wardrobe/transparent-tasks` | Create a transparent-image task |
| `GET` | `/v1/wardrobe/transparent-tasks/{taskKey}` | Read task status and description |
| `GET` | `/v1/wardrobe/transparent-tasks/{taskKey}/download` | Download the transparent PNG |
| `POST` | `/v1/wardrobe/describe` | Regenerate a description |
| `POST` | `/v1/wardrobe/items/{item_id}/resume` | Resume from the failed stage |

Create a task with `multipart/form-data`:

```text
item_id=item_001
image_url=https://example.tcb.qcloud.la/source.jpg
```

The image URL must use HTTPS on port 443 and resolve only to public addresses. `ALLOWED_IMAGE_HOSTS` is required in production. The current deployment allows `.tcb.qcloud.la` and `.myqcloud.com`; an empty value allows any public HTTPS host and should not be used in production. Direct upload stays disabled.

The create request returns:

```json
{"taskKey":"...","status":"queued","suggest_poll_after":30}
```

Wait for the suggested number of seconds before polling. A successful response includes `downloadUrl` and `describe`; a failure includes `errorCode` and `errorMessage`.

To replace only the description, call `/v1/wardrobe/describe` with `item_id`, `image_url`, and the existing `task_key`. A result that passes its safety check replaces the description stored on that task.

### Limits

| Limit | Production value |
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
| Upstream request timeout | 300 seconds |
| Result retention | 24 hours |

Image generation consumes its daily quota when the worker is ready to call the image provider. Standalone precheck, description, and legacy resume without `task_key` use the separate vision quota. A request rejected by a per-minute limit does not consume the daily quota.

### Configuration

Copy `.env.example` to `.env` and set at minimum:

```text
ARCAI_IMAGE_API_KEY
ARCAI_VISION_API_KEY
ARCAI_VISION_MODEL
RELAY_SIGNING_SECRET
TASK_SIGNING_SECRET
ALLOWED_IMAGE_HOSTS=.tcb.qcloud.la,.myqcloud.com
```

Production also sets these values explicitly instead of relying on code defaults:

```text
TRUSTED_IP_HEADER=x-real-ip
READ_RATE_LIMIT_PER_MIN=60
IP_RATE_LIMIT_PER_MIN=300
VISION_RATE_LIMIT_PER_MIN=30
VISION_DAILY_QUOTA=300
ENABLE_DOCS=false
ALLOW_DIRECT_FILE_UPLOAD=false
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

- Do not commit `.env` or place API keys in the image; run `python -m app.env_doctor` to audit secret entropy, placeholder patterns, and key separation (`RELAY_SIGNING_SECRET != TASK_SIGNING_SECRET`).
- Supports zero-downtime key rotation via `RELAY_SIGNING_SECRET_PREVIOUS`.
- Keep API documentation and direct file upload disabled in production, and set `METRICS_TOKEN` if `METRICS_ENABLED=true`.
- Set `ALLOWED_IMAGE_HOSTS` before exposing the service. Do not leave it empty.
- Run behind a reverse proxy bound to loopback and restrict `TRUSTED_PROXIES` (default `127.0.0.1/32,::1/128`) so untrusted callers cannot spoof `X-Real-IP` / `X-Forwarded-For`.
- Private, loopback, link-local, CGNAT, Cloud IMDS (`169.254.169.254` / `fd00:ec2::254`), NAT64, and 6to4 image targets are blocked with redirect, peer-IP, MIME, and PNG/JPEG/WEBP magic-byte verification.
- Repeated `401` authentication failures per IP trigger automatic temporary `429` cooldown (`AuthFailureGuard`), and all responses include OWASP API security headers (`CSP`, `Permissions-Policy`, `CORP`, optional `ENABLE_HSTS`) plus early `413` `Content-Length` DoS protection.
- PNG results are validated for the PNG signature, alpha channel, and real transparent pixels.
- See [docs/security-hardening.md](docs/security-hardening.md) for the full production hardening runbook.

### License

Dual-licensed under the [GNU AGPL-3.0](LICENSE) and a [commercial license](COMMERCIAL-LICENSE.md). If you modify this service and expose it over a network, you must offer the complete modified source to its users under AGPL-3.0; a commercial license is available for closed-source use.

### Compatibility & Operations Docs

| wardrobe-api | [wardrobe](https://github.com/hwl931674931/wardrobe) Mini Program |
|---|---|
| `v1.7.x` | `v1.7.x` (backward-compatible with `v0.1.x` – `v1.6.x`) |
| `v1.6.x` | `v1.6.x` (backward-compatible with `v0.1.x` – `v1.5.x`) |

More documentation: [API Contract](docs/api-contract.md) · [Error Codes](docs/api-error-codes.md) · [Observability](docs/observability.md) · [Providers](docs/providers.md) · [Production Checklist](docs/production-checklist.md) · [Security Hardening](docs/security-hardening.md) · [Upgrade to v1.0](docs/upgrade-v1.md)
