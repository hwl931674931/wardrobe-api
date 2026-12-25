# Production Security Hardening Checklist

Before exposing `wardrobe-api` behind your reverse proxy, verify every item below:

- [ ] Run `python -m app.env_doctor` and confirm **0 FAIL** and **0 WARN**.
- [ ] Keep `ENABLE_DOCS=false` and `ALLOW_DIRECT_FILE_UPLOAD=false`.
- [ ] Set `ALLOWED_IMAGE_HOSTS` strictly to your WeChat CloudBase storage host suffix (e.g., `.tcb.qcloud.la,.myqcloud.com`).
- [ ] Generate independent 256-bit secrets for `RELAY_SIGNING_SECRET` and `TASK_SIGNING_SECRET` (`openssl rand -hex 32`).
- [ ] Bind uvicorn strictly to `127.0.0.1:8000` and terminate TLS 1.2/1.3 in Nginx/Caddy while setting `X-Real-IP $remote_addr`.
- [ ] Keep `--workers 1` until in-memory handoff and concurrency locks are migrated to Redis.
