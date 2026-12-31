# Changelog

All notable changes to this project are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- **Multi-Channel AI Provider SLA Scoreboard** (`app/provider_sla.py`, `GET /health/providers`): grades upstream vision/cutout providers (`A/B/C/F`) by success rate and average latency with failover advisories (protected by `METRICS_ENABLED` + `METRICS_TOKEN`).
- **Mini Program Relay Contract Verifier CLI** (`app/client_sdk_check.py`, `python -m app.client_sdk_check`): verifies all 10 required `/v1/wardrobe/*` endpoints and auth headers exist in the OpenAPI schema to prevent breaking client regressions.
- **Per-Stage Latency Budget & Tail-Spike Inspector** (`app/latency_budget.py`, `GET /health/latency-budget`): evaluates observed latency histograms against P95 budgets and flags P99/P50 tail amplification spikes (protected by `METRICS_ENABLED` + `METRICS_TOKEN`).
- **Reproducible Service Capability Manifest CLI** (`app/release_manifest.py`, `python -m app.release_manifest`): emits a secret-free JSON manifest of service version, `/v1/*` and `/health/*` route surface SHA-256 fingerprint, and active security posture flags.
- **Garment Pipeline Funnel & Stall Inspector** (`app/pipeline_audit.py`, `GET /health/pipeline`): tracks `precheck -> generate -> describe -> done/failed` conversion rates, stalled jobs, and Top-5 pipeline error codes (protected by `METRICS_ENABLED` + `METRICS_TOKEN`).
- **Data-Retention Policy Simulator CLI** (`app/retention_policy.py`, `python -m app.retention_policy`): read-only estimator reporting purge-eligible rows across `tasks`, `audit_log`, `used_nonce`, `rate_hit`, and `pipeline` plus reclaimable PNG BLOB bytes.
- **Daily Quota Saturation & Heavy-User Inspector** (`app/quota_analytics.py`, `GET /health/quotas`): summarizes daily active users, near-cap/at-cap saturation ratio, and privacy-masked top consumers (protected by `METRICS_ENABLED` + `METRICS_TOKEN`).
- **Secret-Redacted Runtime Config Exporter & Drift Diff CLI** (`app/config_snapshot.py`, `python -m app.config_snapshot [--diff baseline.json]`): exports all runtime config keys with secrets and URL credentials strictly redacted and detects staging/prod configuration drift.

## [v1.7.0] - 2026-12-31

Major production observability, operational resilience, webhook security, and SQLite maintenance milestone consolidating **Waves 16–20** (expanded automated pytest suite to **243 tests**, **87.26% coverage**, Ruff 0 errors, Mypy 65 files 0 errors).

### Added
- **Idempotency & Replay Store Auditor** (`app/idempotency_audit.py`, `GET /health/idempotency`): inspects active/expired `used_nonce` backlog, `task_tombstones` error breakdown, and multi-attempt retry hotspots (protected by `METRICS_ENABLED` + `METRICS_TOKEN`).
- **Online SQLite Backup & Integrity Verification CLI** (`app/backup_verify.py`, `python -m app.backup_verify`): performs hot backups via SQLite's Online Backup API, verifies `PRAGMA integrity_check` and required core tables, and outputs a SHA-256 checksum manifest.
- **Task Cache & Stale-BLOB Auditor** (`app/cache_audit.py`, `GET /health/cache`): audits cached transparent-PNG footprint, expired reclaimable blobs, and repeat/duplicate source ratios (protected by `METRICS_ENABLED` + `METRICS_TOKEN`).
- **HMAC-SHA256 Outbound Webhook Signer & Verifier** (`app/webhook_signer.py`, `python -m app.webhook_signer`): Stripe-style `t=<ts>,v1=<hex>` webhook signing, replay-window verification, and rolling dual-secret rotation support.
- **SLO & Error-Budget Evaluator** (`app/slo_evaluator.py`, `GET /health/slo`): evaluates 5xx error rate, P95 latency compliance, and remaining error budget (protected by `METRICS_ENABLED` + `METRICS_TOKEN`).
- **Audit Error-Code Top-N Analyzer CLI** (`python -m app.error_analytics`): aggregates SQLite `audit_log` failure rates and Top-N error codes for rapid incident triage.
- **Task Queue Backlog & Zombie Detector** (`app/queue_inspector.py`, `GET /health/queue`): inspects queued/processing backlog, stuck zombie tasks, and recent failure rate (protected by `METRICS_ENABLED` + `METRICS_TOKEN`).
- **Offline Vision Circuit-Breaker Failover Drill CLI** (`python -m app.failover_simulator`): deterministically verifies `CLOSED -> OPEN -> fallback -> HALF_OPEN -> CLOSED` recovery without external network traffic.
- **Cluster & Worker Runtime Health Endpoint** (`app/cluster_health.py`, `GET /health/cluster`): reports single-worker SQLite vs multi-worker Redis mode, Redis probe connectivity, vision circuit breaker states, and process uptime without exposing secrets.
- **SQLite WAL Checkpoint & Pruning CLI** (`python -m app.storage_maintenance`): prunes expired `used_nonces` and old `audit_log` rows, executes `PRAGMA wal_checkpoint(TRUNCATE)` and `PRAGMA optimize`, and reports reclaimed storage stats.

## [v1.6.0] - 2026-12-30

Major personalization, cost-intelligence, commercial-extension, and production-ops milestone consolidating Waves 11–15.

### Added
- **Unified Production Deploy Preflight CLI** (`python -m app.deploy_preflight [--with-bench] [--json]`): combines readiness, security compliance grading (`A+/B/C`), OpenAPI auth-surface verification, and optional CPU micro-benchmarks into one rollout gate.
- **Tiered Tenant Quota Engine** (`app/tenant_quota.py`): defines `free` / `pro` / `enterprise` quota policies, `user_hash:tier` override parsing, and remaining-budget / upgrade evaluation.
- **Unified Offline Security Compliance Report CLI** (`python -m app.security_report`): aggregates `env_doctor`, secret-entropy, key-rotation, and OpenAPI `/v1/*` auth-surface audits into a non-secret A+/B/C compliance report (Markdown or `--json`).
- **AI Spend & Savings Estimator** (`app/cost_estimator.py`, `GET /health/cost-summary`): estimates recent upstream AI spend and money saved by `dHash` duplicate screening & `resume` PNG reuse (protected by `METRICS_ENABLED` + `METRICS_TOKEN`).
- **Offline OpenAPI Schema Exporter & Auth-Surface Auditor** (`python -m app.openapi_export --audit`): exports OpenAPI 3.1 JSON offline and verifies every `/v1/*` route declares `Authorization` and `user_hash` headers.
- **Batch Zero-Cost Ingest Screening** (`app/batch_ingest.py`, `POST /v1/wardrobe/batch-ingest-check`): screens up to 20 garment URLs in one call with both existing-wardrobe and intra-batch `dHash` deduplication.
- **Zero-Downtime Key Rotation CLI** (`python -m app.key_rotation`): generates 256-bit hex secrets, audits active rotation state, and emits a concrete two-phase drain runbook.
- **Aesthetic Preference Scoring & Re-Ranking** (`app/taste_scoring.py`, `POST /v1/wardrobe/taste-rank`): stateless implicit feedback weight updates (`wear_confirm`, `slot_replace`, `batch_skip`) and explainable personalized outfit candidate ranking.
- **Commercial Virtual Try-On Extension Contract** (`app/vton_contract.py`, `docs/commercial-vton-extension.md`): zero-coupling `TryOnProvider` protocol, `VtonRegistry`, strict biometric consent + HTTPS validation, and AI-generated content provenance metadata.
- **Offline CPU Pipeline Benchmark & Architecture Moat Doc** (`python -m app.bench_local`, `docs/architecture-moat.md`), expanding automated pytest suite to **218 tests** (Ruff 0 errors, Mypy 55 files 0 errors, >86% coverage).

## [v1.5.0] - 2026-12-30

Zero-cost pre-cutout garment ingest screening: perceptual dHash near-duplicate detection, dominant color extraction, and photo quality scoring before spending AI matting quota.

### Added
- **64-bit Perceptual Image Fingerprint (`app/image_fingerprint.py`)**: pure-Pillow `compute_dhash`, `hamming_distance`, `is_near_duplicate`, and ranked `find_near_duplicates` tolerant to resizing and JPEG recompression.
- **Unified Ingest Advisor (`app/ingest_advisor.py`)**: combines `image_quality`, `color_extractor`, and `image_fingerprint` into one offline pre-cutout report (`dhash`, `quality`, `dominant_colors`, `duplicates`, `should_proceed`, `advisory_codes`).
- **Zero-Upstream-Cost Endpoint (`POST /v1/wardrobe/ingest-check`)**: authenticated + SSRF-safe endpoint that screens incoming garment URLs against existing wardrobe `dhash` lists before paid AI generation.
- Expanded automated pytest suite to **199 tests** (Ruff 0 errors, Mypy 45 files 0 errors, >85% coverage).

## [v1.4.0] - 2026-12-30

Defense-in-depth security hardening across authentication, proxy trust boundaries, SSRF/file inspection, abuse protection, HTTP security headers, and secret auditing.

### Added
- **Zero-Downtime HMAC Key Rotation** (`app/auth.py`, `app/config.py`): supports `RELAY_SIGNING_SECRET_PREVIOUS` with constant-time multi-key signature verification (no early exit) plus strict ASCII & 64-char hex token validation.
- **Trusted Proxy CIDR Anti-IP-Spoofing** (`app/ip_trust.py`, `app/http_helpers.py`): honors `X-Real-IP` / right-to-left `X-Forwarded-For` only when the connecting peer matches `TRUSTED_PROXIES` (default `127.0.0.1/32,::1/128`), blocking spoofed client IP headers from untrusted callers.
- **Hardened SSRF & File Magic-Byte Inspection** (`app/url_guard.py`, `app/file_signature.py`): blocks CGNAT (`100.64.0.0/10`), Cloud IMDS (`169.254.169.254/32`, `fd00:ec2::254/128`), NAT64, 6to4, benchmarking/IETF reserved networks, backslash/DEL URL tricks, and DNS-rebinding peer IPs; validates response MIME and PNG/JPEG/WEBP leading magic bytes on the first chunk to reject HTML/SVG/JS/PDF payloads.
- **Per-IP 401 Brute-Force Guard** (`app/abuse_guard.py`, `app/main.py`): sliding-window `AuthFailureGuard` temporarily bans abusive IPs (`429` + `Retry-After`) after repeated 401s (`AUTH_FAIL_BAN_THRESHOLD=20`, `AUTH_FAIL_WINDOW_SEC=300`, `AUTH_FAIL_BAN_SEC=300`) and emits `security_auth_fail_total` / `security_auth_ban_total` metrics.
- **OWASP API Security Headers, Early 413 DoS Guard & Metrics Auth** (`app/security_headers.py`, `app/main.py`): adds `Content-Security-Policy`, `Permissions-Policy`, `Cross-Origin-Resource-Policy`, `X-Permitted-Cross-Domain-Policies`, optional `ENABLE_HSTS`, early `Content-Length` 413 rejection, and optional `METRICS_TOKEN` Bearer auth for `/health/metrics`.
- **Secret Entropy & Posture Auditor** (`app/secret_audit.py`, `app/env_doctor.py`): checks secret length, Shannon entropy, placeholder patterns, key separation (`RELAY_SIGNING_SECRET != TASK_SIGNING_SECRET`), active key-rotation reminders, and `TRUSTED_PROXIES=*` / unauthenticated metrics warnings.
- Expanded automated pytest suite to **192 tests** (Ruff 0 errors, Mypy 43 files 0 errors, >84% coverage) and updated [docs/security-hardening.md](docs/security-hardening.md).

## [v1.3.0] - 2026-12-30

Image quality diagnostics, dominant garment color extraction, HTTP ETag downloads, and privacy-masked audit export.

### Added
- **Dominant Foreground Color Extractor** (`app/color_extractor.py`): pure-Pillow color quantization on opaque garment pixels returning `#rrggbb` hex, coverage ratios, and bilingual Chinese/English wardrobe color labels.
- **Pre-Flight Image Quality Analyzer** (`app/image_quality.py`): checks resolution, exposure (under/overexposed luma), and edge sharpness variance with deterministic 0–100 quality scores and warning codes.
- **HTTP ETag & `304 Not Modified` Downloads** (`app/cache_headers.py` + `app/main.py`): computes strong SHA-256 ETags on `/v1/wardrobe/transparent-tasks/{taskKey}/download` and honors `If-None-Match` when `ONE_TIME_DOWNLOAD=false`.
- **Per-Provider Latency/Success Tracker & Rate Policy** (`app/provider_metrics.py`, `app/rate_policy.py`): structured `Retry-After` quota evaluation and per-provider success-rate breakdown.
- **Privacy-Masked Audit Exporter CLI** (`python -m app.audit_export`): exports recent SQLite audit records as JSONL or CSV with client IPs masked (`x.x.x.0` / `xxxx::`) and hashes truncated.
- Expanded automated pytest suite to **170 tests** (Ruff 0 errors, Mypy 38 files 0 errors, >84% coverage).

## [v1.2.0] - 2026-12-27

Studio cutout polish, multi-worker Redis coordination, Prometheus/Grafana observability, and GHCR multi-arch container distribution.

### Added
- **Optional Redis Multi-Worker Coordination** (`app/redis_store.py`): when `REDIS_URL` or `REDIS_HOST` is configured, automatically shares hot task source-image cache across workers, enforces distributed sliding-window rate limits, and syncs vision circuit-breaker open state (`docker compose --profile multiworker up -d`). Gracefully degrades to zero-dependency SQLite single-worker mode when unconfigured.
- **Prometheus Metrics Exposition & Grafana Dashboard**: `GET /health/metrics?format=prometheus` (or `Accept: text/plain`) outputs standard Prometheus v0.0.4 counters and latency histograms (`wardrobe_api_http_request_ms_bucket`); JSON snapshots now include `p50_ms` / `p95_ms` / `p99_ms` quantiles; ships import-ready [`docs/grafana-dashboard.json`](./docs/grafana-dashboard.json).
- **Studio Alpha Matting Polish** (`app/alpha_matte.py`): added 1-px soft-edge anti-alias feathering, background color despill (de-fringing white halos on dark UI themes), and automatic tight crop with uniform centered studio padding (`center_and_pad_image`).
- **CI Quality Gates & Automated Distribution**: CI enforces `ruff check`, `mypy`, and `pytest --cov=app --cov-fail-under=80` (**159 tests, 84% coverage**); added multi-arch (`linux/amd64`, `linux/arm64`) GHCR Docker workflow (`.github/workflows/docker-ghcr.yml`), Dependabot, and tag auto-release workflow.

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

[v1.7.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.7.0
[v1.6.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.6.0
[v1.5.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.5.0
[v1.4.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.4.0
[v1.3.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.3.0
[v1.2.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.2.0
[v1.1.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.1.0
[v1.0.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v1.0.0
[v0.4.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v0.4.0
[v0.3.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v0.3.0
[v0.2.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v0.2.0
[v0.1.0]: https://github.com/hwl931674931/wardrobe-api/releases/tag/v0.1.0