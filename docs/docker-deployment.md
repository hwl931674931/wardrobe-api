# Docker & Docker Compose Deployment Guide

## 1. Prepare `.env`

```bash
cp .env.example .env
# Edit .env with your provider URL, API keys, ALLOWED_IMAGE_HOSTS, and 32-byte signing secrets
python -m app.env_doctor
```

## 2. Launch with Docker Compose

`docker-compose.yml` binds port `127.0.0.1:8000` (loopback only, intended behind Nginx/Caddy TLS), runs a single Uvicorn worker as a non-root user, persists SQLite WAL files in a named volume, and polls `GET /health`.

```bash
docker compose up -d --build
docker compose logs -f wardrobe-api
```

## 3. SQLite Volume Backups

Because SQLite runs in WAL mode (`wardrobe.db`, `wardrobe.db-wal`, `wardrobe.db-shm`), use SQLite's online backup command rather than raw file copy while under heavy load:

```bash
docker compose exec wardrobe-api python -c "import sqlite3; src=sqlite3.connect('/app/data/wardrobe.db'); dst=sqlite3.connect('/app/data/backup.db'); src.backup(dst); dst.close(); src.close()"
```
