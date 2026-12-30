# Production Security Hardening Guide

`wardrobe-api` implements defense-in-depth across authentication, proxy trust boundaries, SSRF/file validation, abuse mitigation, HTTP response hardening, and secret hygiene. Before exposing `wardrobe-api` behind your reverse proxy, review and verify every control below.

## 1. Pre-Flight Checklist

- [ ] Run `python -m app.env_doctor` and confirm **0 FAIL** and **0 WARN**.
- [ ] Keep `ENABLE_DOCS=false` and `ALLOW_DIRECT_FILE_UPLOAD=false`.
- [ ] Set `ALLOWED_IMAGE_HOSTS` strictly to your WeChat CloudBase storage host suffix (e.g., `.tcb.qcloud.la,.myqcloud.com`).
- [ ] Generate **independent** 256-bit secrets (`openssl rand -hex 32`) for `RELAY_SIGNING_SECRET` and `TASK_SIGNING_SECRET` (never reuse the same value).
- [ ] Bind uvicorn strictly to `127.0.0.1:8000` and terminate TLS 1.2/1.3 in Nginx/Caddy while setting `proxy_set_header X-Real-IP $remote_addr;`.
- [ ] Keep `TRUSTED_PROXIES` restricted to your reverse proxy CIDR (defaults to `127.0.0.1/32,::1/128`); never set `TRUSTED_PROXIES=*` on an internet-facing node.
- [ ] If `METRICS_ENABLED=true`, set a strong `METRICS_TOKEN` (`Authorization: Bearer <token>`) and restrict `/health/metrics` to your internal monitoring subnet.
- [ ] Keep `--workers 1` unless Redis multi-worker coordination (`REDIS_URL` / `REDIS_HOST`) is enabled.

## 2. Zero-Downtime Key Rotation (`RELAY_SIGNING_SECRET`)

`app/auth.py` validates incoming HMAC-SHA256 signatures in constant time across `[RELAY_SIGNING_SECRET, RELAY_SIGNING_SECRET_PREVIOUS]` without early exit, enabling zero-downtime key rotation:

1. Generate a new 256-bit secret: `openssl rand -hex 32`.
2. In `wardrobe-api` `.env`, copy the current `RELAY_SIGNING_SECRET` into `RELAY_SIGNING_SECRET_PREVIOUS`, put the new secret into `RELAY_SIGNING_SECRET`, and restart `wardrobe-api`.
3. Update `RELAY_SIGNING_SECRET` in your WeChat CloudBase `aiGateway` environment variables and redeploy.
4. Wait at least `MAX_TOKEN_TTL` (default 600s) so all old-key tokens expire naturally.
5. Clear `RELAY_SIGNING_SECRET_PREVIOUS` in `wardrobe-api` `.env` and restart. Run `python -m app.env_doctor` to confirm the rotation warning is cleared.

## 3. Trusted Proxy Anti-IP-Spoofing (`TRUSTED_PROXIES`)

Rate limits, brute-force bans, and audit logs depend on accurate client IP resolution (`app/ip_trust.py`):

- By default, `TRUSTED_PROXIES=127.0.0.1/32,::1/128`. Only requests arriving directly from a trusted proxy peer may supply `X-Real-IP` or `X-Forwarded-For`.
- Untrusted direct callers cannot forge `X-Real-IP` or `X-Forwarded-For` to bypass IP rate limits or 401 bans — their headers are ignored and the socket peer IP is used instead.
- For `X-Forwarded-For`, hops are walked right-to-left, stripping known trusted proxy CIDRs and returning the first untrusted external hop.
- If Nginx runs in a separate Docker bridge network (e.g. `172.18.0.0/16`), set `TRUSTED_PROXIES=127.0.0.1/32,::1/128,172.18.0.0/16`.

## 4. Hardened SSRF & File Signature Inspection

`app/url_guard.py` and `app/file_signature.py` enforce layered outbound fetch safety:

- **URL & Scheme**: Strictly `https` on port `443`, rejecting credentials (`user:pass@`), backslashes, and ASCII control/DEL characters.
- **IP Denylist**: Rejects loopback, private RFC1918, link-local, multicast, unspecified, reserved, **CGNAT (`100.64.0.0/10`)**, **Cloud Metadata IMDS (`169.254.169.254/32`, `fd00:ec2::254/128`)**, **NAT64 (`64:ff9b::/96`)**, **6to4 (`2002::/16`)**, benchmarking (`198.18.0.0/15`), and IETF protocol ranges (`192.0.0.0/24`).
- **Anti-DNS-Rebinding**: Re-validates the actual connected peer socket IP on the HTTP response stream (when available) as well as every redirect hop.
- **MIME & Magic-Byte Sniffing**: Rejects non-image MIME types (`text/html`, `image/svg+xml`, `application/javascript`, `application/pdf`, etc.) and verifies leading magic bytes (PNG, JPEG, WEBP) on the first chunk before buffering the full payload.

## 5. Auth Brute-Force Ban (`AuthFailureGuard`)

`app/abuse_guard.py` tracks repeated `401 Unauthorized` responses per resolved client IP on `/v1/*` routes:

- Defaults: `AUTH_FAIL_BAN_THRESHOLD=20` failures within `AUTH_FAIL_WINDOW_SEC=300` seconds triggers a temporary `AUTH_FAIL_BAN_SEC=300` second ban returning `429 Too Many Requests` (`AUTH_TEMPORARILY_BLOCKED`) with a `Retry-After` header.
- Security telemetry increments `security_auth_fail_total` and `security_auth_ban_total` counters in `/health/metrics`.
- Setting `AUTH_FAIL_BAN_THRESHOLD=0` disables automatic IP banning (not recommended for public deployments).

## 6. OWASP API Security Headers & Early DoS Guard

`app/security_headers.py` applies strict headers to all responses:

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: no-referrer`
- `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` (relaxed automatically on `/docs` & `/redoc` only when `ENABLE_DOCS=true`)
- `Permissions-Policy: camera=(), microphone=(), geolocation=(), interest-cohort=()`
- `Cross-Origin-Resource-Policy: same-origin`
- `X-Permitted-Cross-Domain-Policies: none`
- Optional `Strict-Transport-Security: max-age=31536000; includeSubDomains` when `ENABLE_HSTS=true`
- **Early 413 Guard**: Requests declaring an oversized `Content-Length` (> `MAX_UPLOAD_BYTES + 1 MiB`) are rejected immediately with `413 Payload Too Large` before body parsing.

## 7. Secret Entropy & Posture Auditing

`python -m app.env_doctor` (powered by `app/secret_audit.py`) audits:

- Minimum secret length (>= 32 chars) and Shannon entropy (>= 64 bits, >= 8 unique characters)
- Common placeholder markers (`changeme`, `placeholder`, `example`, `0123456789`, etc.)
- Key separation (`RELAY_SIGNING_SECRET != TASK_SIGNING_SECRET`)
- Active rotation window reminder when `RELAY_SIGNING_SECRET_PREVIOUS` is set
- Unauthenticated `/health/metrics` warning when `METRICS_ENABLED=true` without `METRICS_TOKEN`
- Overly permissive `TRUSTED_PROXIES=*` warning
