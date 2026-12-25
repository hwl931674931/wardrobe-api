# Production Operations Checklist

Before exposing `wardrobe-api` to public traffic behind Nginx / Caddy / Cloud Load Balancer:

## Security & Isolation
- [ ] `ENABLE_DOCS=false` and `ALLOW_DIRECT_FILE_UPLOAD=false` in `.env`.
- [ ] `METRICS_ENABLED=false` (or `/health/metrics` restricted to internal IPs at the reverse proxy).
- [ ] `RELAY_SIGNING_SECRET` and `TASK_SIGNING_SECRET` generated with `openssl rand -hex 32` and never committed to Git.
- [ ] `ALLOWED_IMAGE_HOSTS` restricted to trusted Cloud Storage domains (e.g. `.tcb.qcloud.la,.myqcloud.com`).
- [ ] Reverse proxy overwrites `X-Real-IP` (`proxy_set_header X-Real-IP $remote_addr;`) matching `TRUSTED_IP_HEADER=x-real-ip`.

## Reliability & Persistence
- [ ] Run **single worker** (`uvicorn app.main:app --workers 1`) to guarantee SQLite WAL + in-memory hot image cache consistency.
- [ ] Mount persistent volume on `DATA_DIR` (`/app/data`) with automated daily backups of `wardrobe.db`.
- [ ] Keep `ONE_TIME_DOWNLOAD=false` so Mini Program `aiGateway` retries can still download completed PNGs if Cloud Storage transfer fails transiently.
- [ ] Verify `python -m app.env_doctor` exits `0` and `GET /health/ready` returns HTTP `200`.
