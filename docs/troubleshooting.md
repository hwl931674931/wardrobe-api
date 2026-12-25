# Troubleshooting Guide

## `401 UNAUTHORIZED` or `401 REPLAY`
- Verify `RELAY_SIGNING_SECRET` matches identically between `wardrobe-api` `.env` and WeChat CloudBase `aiGateway` environment variables.
- Ensure system clock skew between CloudBase and your server is `< 30s` and `exp - now <= MAX_TOKEN_TTL`.
- Each write call (`/precheck`, `/transparent-tasks`, `/describe`, `/resume`) consumes its `nonce`; never reuse a nonce across retries.

## `400` Image URL Rejected (SSRF Guard)
- `image_url` must be HTTPS on port `443` and resolve exclusively to public IPs.
- Check `ALLOWED_IMAGE_HOSTS` (e.g. `.tcb.qcloud.la,.myqcloud.com`).

## `503` on `GET /health/ready`
- Run `python -m app.env_doctor` inside the container or host venv to see exactly which check failed (`relay_signing_secret`, `task_signing_secret`, `upstream_base_url_https`, `upstream_image_key`, or `data_dir_writable`) without exposing secret values.

## `409 GENERATION_UNCERTAIN`
- Indicates the upstream image provider connection dropped after submission; automatic blind retry is intentionally blocked to prevent double billing. Use `/v1/wardrobe/items/{item_id}/resume` or confirm explicit recreate if needed.
