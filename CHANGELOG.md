# Changelog

All notable changes to this project are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/).

## [v1.1.0] - 2026-12-26

Production resilience, structured observability, and graceful shutdown milestone.

### Added
- **Structured JSON Logging + Request-ID Correlation** (`app/logging_config.py`): zero-dependency `LOG_FORMAT=json` formatter binding `X-Request-ID` via `ContextVar` across every log line emitted during a request.
- **Vision Channel Circuit Breaker** (`app/circuit_breaker.py`): thread-safe `CLOSED -> OPEN -> HALF_OPEN` breaker wired into `app/vision.py` so an unhealthy primary vision provider fails over immediately without burning timeout budget (safety rejections never trip the breaker).
- **Graceful Shutdown Coordinator** (`app/shutdown.py`): tracks and cleanly drains in-flight async tasks during FastAPI lifespan shutdown.
- **Machine-Readable Doctor & Versioned Readiness**: added `python -m app.env_doctor --json` and `version: "1.1.0"` in `GET /health/ready`.
- Expanded offline pytest suite to **151 tests**.

## [v1.0.0] - 2026-12-25

First stable production milestone! Full API parity with `wardrobe` Mini Program `v1.0.x`.

### Highlights
- Modularized `app/main.py` by extracting `app/http_helpers.py` (client IP, ID validation, image checks) and `app/pipeline_view.py` (precheck & pipeline formatting).
- Expanded automated offline test suite to **145 pytest tests** covering authentication enforcement across all routes, `/health` & `/health/ready` & `/health/metrics`, all 3 pluggable providers (`arcai`, `openai_compat`, `aliyun_dashscope`), studio alpha matting, SQLite WAL storage, vision fallback, and `env_doctor`.
- Added production ops documentation (`docs/api-contract.md`, `docs/production-checklist.md`, `docs/upgrade-v1.md`, `Makefile`, and `pyproject.toml` v1.0.0 package metadata).

## [v0.4.0] - 2026-12-25

### Added
- Wired `X-Request-ID` tracing (`app/request_id.py`) and HTTP request/latency counters (`app/metrics.py`) into FastAPI middleware, plus opt-in `GET /health/metrics` gated by `METRICS_ENABLED` (default `false`).
- Added comprehensive offline test suites for middleware observability, `GlobalConcurrency` (`rate_limit`), SQLite WAL atomic storage (`storage`), Pillow inline preprocessing (`image_prep`), vision fallback routing (`vision`), `TaskStore` (`tasks`), provider registry (`registry`), and `config` parsing (**116 pytest tests passing**).
- Updated `.env.example`, `README.md`, `README_zh.md`, and added `docs/observability.md` covering `openai_compat`, `aliyun_dashscope`, `/health/ready`, and `python -m app.env_doctor`.

## [v0.3.0] - 2026-12-25

### Added
- Pluggable providers: `OpenAICompatProvider` (`PROVIDER=openai_compat`) and `AliyunDashScopeProvider` (`PROVIDER=aliyun_dashscope`), both zero-hardcoded-host and backed by pure Pillow studio matting (`app/alpha_matte.py`).
- Pre-flight CLI `python -m app.env_doctor`, input validators (`app/validation.py`), `app/request_id.py`, and `app/quota_policy.py`.
- Production reverse-proxy template (`docs/nginx-reverse-proxy.conf.example`), systemd deployment guide, provider authoring guide, security hardening checklist, and expanded pytest suite (84+ tests).

## [v0.2.0] - 2026-12-25

### Added
- `docker-compose.yml` for one-command production deployment with loopback port binding and healthcheck.
- `GET /health/ready` non-secret readiness check (`app/readiness.py`) and thread-safe in-memory metrics registry (`app/metrics.py`) with unit tests.
- `pyproject.toml` (`pytest` & `ruff` config), CI sanitization check blocking hardcoded upstream hosts/keys, and community files (`CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, Issue/PR templates).

## [v0.1.0] - 2026-12-24

Initial public release.

### Added
- FastAPI service for wardrobe image prechecks, transparent PNG/WebP generation, and structured garment descriptions with HMAC-signed relay authentication, SSRF protection, rate limits, and quotas.
- Dual licensing: **GNU AGPL-3.0** (LICENSE) + commercial license (COMMERCIAL-LICENSE.md).
- Environment-driven upstream configuration (ARCAI_BASE_URL, no hardcoded real API endpoints).
- GitHub Actions CI (.github/workflows/ci.yml) running python -m pytest -v (62 tests) on Python 3.11 and 3.12, plus .env tracking check.
- Compatibility table: works with the [wardrobe](https://github.com/hwl931674931/wardrobe) Mini Program 0.1.x.

### API contract (v0.1.x)
- POST /v1/wardrobe/precheck
- POST /v1/wardrobe/transparent-tasks, GET /v1/wardrobe/transparent-tasks/{taskKey}, POST /v1/wardrobe/transparent-tasks/recreate
- POST /v1/wardrobe/items/{item_id}/resume
- POST /v1/wardrobe/describe
- Requests are authenticated with short-lived HMAC tokens signed with RELAY_SIGNING_SECRET.

[v1.1.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.1.0
[v1.0.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.0.0
[v0.4.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v0.4.0
[v0.3.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v0.3.0
[v0.2.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v0.2.0
[v0.1.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v0.1.0