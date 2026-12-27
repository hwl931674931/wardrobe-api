# Observability, Prometheus & Multi-Worker Operations Guide

`wardrobe-api` ships lightweight, zero-dependency operational probes, Prometheus exposition, Grafana dashboard templates, and optional Redis multi-worker coordination designed for reverse-proxied Docker / systemd deployments.

## 1. Request Tracing (`X-Request-ID`)

Every HTTP response includes an `X-Request-ID` header:
- If the caller sends a safe `X-Request-ID` matching `^[A-Za-z0-9._-]{8,64}$`, it is preserved on `request.state.request_id` and echoed back in the response.
- If absent or containing unsafe characters (spaces, CRLF, symbols), a fresh random `req_<24-hex>` ID is generated.

## 2. Health, Readiness & Prometheus Metrics Endpoints

| Endpoint | Default | Behavior |
| :--- | :---: | :--- |
| `GET /health` | Enabled | Liveness probe returning `{"status": "ok"}`. Never exposes provider keys or model names. |
| `GET /health/ready` | Enabled | Readiness probe validating signing secrets, writable `DATA_DIR`, active provider config, and `redis_configured` status. Returns `200` when ready, `503` when degraded. |
| `GET /health/metrics` | Disabled (`METRICS_ENABLED=false`) | Opt-in JSON snapshot (`counters`, `latencies` with `avg_ms` / `p50_ms` / `p95_ms` / `p99_ms`). |
| `GET /health/metrics?format=prometheus` | Disabled (`METRICS_ENABLED=false`) | Standard **Prometheus text exposition format (`text/plain; version=0.0.4`)** with counters and `wardrobe_api_http_request_ms_bucket` histograms (also negotiated via `Accept: text/plain`). |

### Prometheus Scrape Config Example

```yaml
scrape_configs:
  - job_name: "wardrobe-api"
    metrics_path: "/health/metrics"
    params:
      format: ["prometheus"]
    static_configs:
      - targets: ["127.0.0.1:8000"]
```

### Grafana Dashboard Template

Import [`docs/grafana-dashboard.json`](./grafana-dashboard.json) directly into Grafana (`Dashboards → Import`) for pre-built panels covering HTTP throughput, P50/P95/P99 latency quantiles, 4xx/5xx error breakdown, and Vision fallback / circuit breaker trips.

## 3. Structured JSON Logging (`LOG_FORMAT=json`)

Set `LOG_FORMAT=json` (optional `LOG_LEVEL=INFO`) to emit single-line JSON logs containing `ts`, `level`, `logger`, `request_id` (bound automatically from the request's `X-Request-ID` via `ContextVar`), and `message`.

## 4. Vision Circuit Breaker & Multi-Worker Redis Coordination

`app/circuit_breaker.py` tracks consecutive upstream failures per vision channel (`VISION_CB_THRESHOLD=3`, `VISION_CB_COOLDOWN_SEC=60`). When a primary channel trips `OPEN`, requests fail over immediately to the secondary channel without wasting timeout budget, then probe `HALF_OPEN` after cooldown. Safety rejections (`allow=False`) never trip the breaker.

For **multi-worker deployments** (`--workers 2+`):
1. Install optional `redis` (`pip install redis>=5.0`) and configure `REDIS_URL=redis://redis:6379/0` (or `REDIS_HOST` / `REDIS_PORT` / `REDIS_PASSWORD`).
2. `app/redis_store.py` (`RedisCoordinator`) automatically coordinates:
   - Cross-worker task source-image hot cache (`REDIS_IMAGE_TTL`, default `900s`)
   - Distributed sliding-window rate limits
   - Shared vision circuit breaker open/failure states across workers
3. With `docker compose --profile multiworker up -d`, the bundled Redis container starts alongside `wardrobe-api`.

## 5. Pre-Flight Environment Doctor

Before starting `uvicorn` or deploying a container, validate your `.env` without sending any live upstream requests (add `--json` for CI/CD scripts):

```bash
python -m app.env_doctor
python -m app.env_doctor --json
```

Exit code `0` means all required signing secrets, provider credentials, and storage paths pass static checks.
