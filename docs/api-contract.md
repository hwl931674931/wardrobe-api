# HTTP API Contract (v1.0.x)

All protected endpoints under `/v1/*` require:
- `Authorization: Bearer <HMAC-SHA256 signed base64url payload>`
- `user_hash: <64-char lowercase hex>`

Every response carries `X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: no-referrer`.

## Endpoints

### `GET /health`
- **200**: `{"status": "ok"}`

### `GET /health/ready`
- **200 / 503**:
  ```json
  {
    "ready": true,
    "provider": "arcai",
    "checks": {
      "relay_signing_secret": true,
      "task_signing_secret": true,
      "data_dir_writable": true,
      "provider_config": true
    }
  }
  ```

### `POST /v1/wardrobe/precheck`
- **Form**: `item_id`, `image_url`
- **200**: `{"safety_check": {"allow": true, ...}, "cloth": {...}, "vision_channel": "openai"}`

### `POST /v1/wardrobe/transparent-tasks`
- **Form**: `item_id`, `image_url`
- **200**: `{"taskKey": "<64-hex>", "status": "queued", "suggest_poll_after": 30}`

### `GET /v1/wardrobe/transparent-tasks/{taskKey}`
- **200**:
  ```json
  {
    "taskKey": "<64-hex>",
    "status": "succeeded",
    "downloadUrl": "/v1/wardrobe/transparent-tasks/<64-hex>/download",
    "describe": {"safety_check": {"allow": true}, "cloth": {...}}
  }
  ```

### `GET /v1/wardrobe/transparent-tasks/{taskKey}/download`
- **200**: `image/png` binary stream (transparent PNG validated by `png_check.py`).

### `POST /v1/wardrobe/describe`
- **Form**: `item_id`, `image_url`, `task_key`
- **200**: Refreshed garment description JSON without regenerating the transparent PNG.

### `POST /v1/wardrobe/items/{item_id}/resume`
- **Form**: `task_key`, optional `image_url`
- **200**: Reuses persisted PNG & vision metadata without billing another generation.
