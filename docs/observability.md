# Observability & Operations Guide

`wardrobe-api` ships lightweight, zero-dependency operational probes and request tracing designed for reverse-proxied Docker / systemd deployments.

## 1. Request Tracing (`X-Request-ID`)

Every HTTP response includes an `X-Request-ID` header:
- If the caller sends a safe `X-Request-ID` matching `^[A-Za-z0-9._-]{8,64}$`, it is preserved on `request.state.request_id` and echoed back in the response.
- If absent or containing unsafe characters (spaces, CRLF, symbols), a fresh random `req_<24-hex>` ID is generated.

## 2. Health & Readiness Endpoints

| Endpoint | Default | Behavior |
| :--- | :---: | :--- |
| `GET /health` | Enabled | Liveness probe returning `{"status": "ok"}`. Never exposes provider keys or model names. |
| `GET /health/ready` | Enabled | Readiness probe validating required signing secrets, writable `DATA_DIR`, and active provider config. Returns `200` when ready, `503` when misconfigured. |
| `GET /health/metrics` | Disabled (`METRICS_ENABLED=false`) | Opt-in in-memory HTTP counter & latency snapshot (`counters`, `latencies`). Restrict to internal/localhost scraping via Nginx when enabled. |

## 3. Structured JSON Logging (`LOG_FORMAT=json`)

Set `LOG_FORMAT=json` (optional `LOG_LEVEL=INFO`) to emit single-line JSON logs containing `ts`, `level`, `logger`, `request_id` (bound automatically from the request's `X-Request-ID` via `ContextVar`), and `message`.

## 4. Vision Circuit Breaker

`app/circuit_breaker.py` tracks consecutive upstream failures per vision channel (`VISION_CB_THRESHOLD=3`, `VISION_CB_COOLDOWN_SEC=60`). When a primary channel trips `OPEN`, requests fail over immediately to the secondary channel without wasting timeout budget, then probe `HALF_OPEN` after cooldown. Safety rejections (`allow=False`) never trip the breaker.

## 5. Pre-Flight Environment Doctor

Before starting `uvicorn` or deploying a container, validate your `.env` without sending any live upstream requests (add `--json` for CI/CD scripts):

```bash
python -m app.env_doctor
python -m app.env_doctor --json
```

Exit code `0` means all required signing secrets, provider credentials, and storage paths pass static checks.
