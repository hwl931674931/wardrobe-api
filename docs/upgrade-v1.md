# Upgrading wardrobe-api to v1.0.0

## Backward Compatibility

`v1.0.0` is **100% API-compatible** with `v0.1.x` – `v0.4.x` clients (including `wardrobe` Mini Program `v0.1.x` – `v1.0.x`). Existing SQLite databases (`DATA_DIR/wardrobe.db`) migrate automatically in place.

## Recommended Upgrade Procedure

1. Pull `v1.0.0` and run offline pre-flight checks:
   ```bash
   git fetch --tags
   git checkout v1.0.0
   python -m app.env_doctor
   python -m pytest -q
   ```
2. Review new optional environment variables in `.env.example`:
   - `PROVIDER=arcai | openai_compat | aliyun_dashscope`
   - `METRICS_ENABLED=false` (set `true` only behind internal monitoring)
3. Update Nginx / container healthcheck probes to target `GET /health/ready` for readiness and `GET /health` for liveness.
4. Restart the single-worker Uvicorn / Docker Compose container (`docker compose up -d --build`).
