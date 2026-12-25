# API Error Codes Reference

Every error response from `wardrobe-api` uses a structured JSON `detail` payload (`{"code": "...", "message": "..."}`) and an `X-Request-ID` response header.

| HTTP | `code` | Meaning & Caller Action |
| :---: | :--- | :--- |
| `400` | `BAD_ITEM_ID` | `item_id` does not match `^[A-Za-z0-9_.:-]{1,128}$`. |
| `400` | `EMPTY_FILE` / `BAD_IMAGE` / `DIMENSION_TOO_LARGE` | Image could not be decoded or exceeded `MAX_DIMENSION`. |
| `401` | `UNAUTHORIZED` | Missing/invalid HMAC Bearer token or `user_hash` mismatch. |
| `401` | `REPLAY` | Nonce was already consumed; mint a fresh token before retrying. |
| `404` | `NOT_FOUND` | Unknown `taskKey` or endpoint disabled (e.g. `/health/metrics` when `METRICS_ENABLED=false`). |
| `409` | `NEED_GENERATE` | Task expired with no reusable transparent PNG; caller may submit a new task. |
| `409` | `GENERATE_NOT_READY` | Task is still `queued` or `processing`; keep polling. |
| `409` | `GENERATION_UNCERTAIN` | Upstream outcome uncertain; blocked from automatic double-billing. |
| `409` | `SAFETY_REJECTED` | Image failed content safety precheck; user must upload a different photo. |
| `413` | `FILE_TOO_LARGE` | Source image exceeded `MAX_UPLOAD_BYTES`. |
| `429` | `RATE_LIMITED` / `DAILY_QUOTA` | Per-minute rate limit or per-day user quota exhausted. |
| `502` / `504` | `UPSTREAM_*` | Upstream AI provider error or timeout (non-safety errors trigger vision fallback when configured). |
| `503` | Readiness failure (`GET /health/ready`) | Missing signing secret, unwritable `DATA_DIR`, or incomplete provider config. |
