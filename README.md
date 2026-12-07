# wardrobe-api

FastAPI service for wardrobe image prechecks, transparent image generation, and clothing descriptions, with signed requests and quotas.

The API accepts a public HTTPS image URL. It verifies a short-lived HMAC token, checks the image, creates an asynchronous generation task, and returns both the transparent PNG and structured clothing description when the task succeeds.

## Workflow

1. `POST /v1/wardrobe/precheck` checks the source image and returns the safety result.
2. `POST /v1/wardrobe/transparent-tasks` creates one generation task.
3. The background task checks the image again, generates the transparent PNG, and stores the clothing description.
4. Poll `GET /v1/wardrobe/transparent-tasks/{taskKey}` until it returns `succeeded`, then download the PNG.
5. `POST /v1/wardrobe/describe` can regenerate the description for an existing successful task without generating another image.

A task is `succeeded` only after the safety check, image generation, transparent-PNG validation, and description have all succeeded. Image generation uses the configured image model. Precheck and description use the configured vision model.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open `.env` and replace the placeholder secrets before starting the service. Set `ENABLE_DOCS=true` when you want `/docs` during local development. It is disabled by default.

Docker:

```bash
docker build -t wardrobe-api .
docker run --rm -p 8000:8000 --env-file .env -v wardrobe-data:/app/data wardrobe-api
```

The container listens on port 8000 and runs as a non-root user.

## Authentication

Every business request needs these headers:

```text
Authorization: Bearer <token>
user_hash: <64-character lowercase SHA-256 hex>
```

The caller signs `base64url(JSON payload)` with `RELAY_SIGNING_SECRET` using HMAC-SHA256. The payload contains:

```json
{"user_hash":"...","item_id":"...","exp":1765000000,"nonce":"..."}
```

`exp` is a Unix timestamp. The token can remain valid for at most `MAX_TOKEN_TTL` seconds, which defaults to 10 minutes. The nonce must be unique for each request. Querying and downloading can reuse a valid token, but creating a task, prechecking, describing, or resuming consumes its nonce.

## API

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

The image URL must use HTTPS and resolve to a public address. Configure `ALLOWED_IMAGE_HOSTS` to restrict accepted domains, for example `.tcb.qcloud.la,.myqcloud.com`. Direct file upload is disabled unless `ALLOW_DIRECT_FILE_UPLOAD=true`.

The create request returns:

```json
{"taskKey":"...","status":"queued","suggest_poll_after":30}
```

Wait the suggested number of seconds before polling. A successful task includes `downloadUrl` and `describe`. A failed task includes `errorCode` and `errorMessage`.

To replace only the description, call `/v1/wardrobe/describe` with `item_id`, `image_url`, and the existing `task_key`. If the new result passes its safety check, it replaces the description stored on that task.

## Limits

The defaults are:

| Limit | Default |
|---|---|
| Image generation per user per minute | 20 |
| Vision calls per user per minute | 30 |
| Requests per IP per minute | 60 |
| Image generation per user per day | 100 |
| Vision calls per user per day | 300 |
| Concurrent upstream calls | 4 |
| Source image size | 8 MB |
| Longest image side | 4096 px |
| Upstream request timeout | 180 seconds |
| Result retention | 24 hours |

Only transparent-task creation consumes the image-generation quota. Precheck, description, and resume consume the separate vision quota. A request rejected by a per-minute limit does not consume the daily quota.

## Configuration

Copy `.env.example` to `.env`. At minimum, set:

```text
ARCAI_IMAGE_API_KEY
ARCAI_VISION_API_KEY
ARCAI_VISION_MODEL
RELAY_SIGNING_SECRET
TASK_SIGNING_SECRET
```

If `ARCAI_VISION_API_KEY` is empty, the service uses `ARCAI_IMAGE_API_KEY` for vision calls. `ARCAI_VISION_MODEL` must still be set. Generate both signing secrets with:

```bash
openssl rand -hex 32
```

The default provider is ArcAI-compatible. To add another provider, implement `BaseProvider`, register it in `app/providers/registry.py`, and set `PROVIDER` in `.env`.

## Project layout

```text
app/
  main.py              HTTP routes and request checks
  auth.py              HMAC token verification
  tasks.py             Background generation workflow
  storage.py           Task, quota, and audit persistence
  cloth_parse.py       Clothing description normalization
  providers/           Upstream provider adapters
```

Task state is stored in a local database under `DATA_DIR`, which defaults to `/app/data`. Mount that directory when running in Docker so tasks survive container recreation.

## Security notes

- Do not commit `.env` or put API keys in the image.
- Keep API documentation disabled in production.
- Place the service behind a reverse proxy and pass the client address in `X-Real-IP`.
- The service rejects private, loopback, and link-local image targets and checks redirects before following them.
- Downloaded PNG files are validated for the PNG signature, alpha channel, and real transparent pixels.
- The Docker image runs with one worker. Horizontal worker scaling requires moving the in-memory source image handoff and concurrency gate to shared infrastructure first.
