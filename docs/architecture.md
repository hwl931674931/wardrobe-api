# Architecture Overview

```text
WeChat CloudFunction (aiGateway)
   │  HMAC-signed short-lived Bearer token (RELAY_SIGNING_SECRET)
   ▼
Nginx / Caddy TLS Reverse Proxy (passes X-Real-IP)
   ▼
wardrobe-api (FastAPI, 127.0.0.1:8000)
   ├── app/auth.py         — HMAC verification & SQLite nonce replay defense
   ├── app/rate_limit.py   — Per-user / per-IP token bucket + global concurrency gate
   ├── app/url_guard.py    — DNS/IP SSRF guard, redirect re-check, streaming size cap
   ├── app/tasks.py        — Background async generation & vision fallback orchestrator
   ├── app/alpha_matte.py  — Pure Pillow border flood-fill studio matting
   ├── app/png_check.py    — Magic header, RGBA alpha & 4-corner transparency check
   ├── app/readiness.py    — Non-secret /health/ready configuration & storage probe
   └── app/storage.py      — SQLite WAL task & quota persistence under DATA_DIR
```

## Pre-Flight Check
Before launching in production, run:
```bash
python -m app.env_doctor
```
