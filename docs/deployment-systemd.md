# Native Linux systemd Deployment Guide (Without Docker)

If you prefer running `wardrobe-api` directly on Ubuntu/Debian without Docker:

## 1. Install Virtual Environment
```bash
sudo mkdir -p /opt/wardrobe-api /var/lib/wardrobe-api
cd /opt/wardrobe-api
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# Edit .env and set DATA_DIR=/var/lib/wardrobe-api
.venv/bin/python -m app.env_doctor
```

## 2. Create `/etc/systemd/system/wardrobe-api.service`
```ini
[Unit]
Description=AI Wardrobe Transparent Image API
After=network.target

[Service]
Type=simple
User=www-data
WorkingDirectory=/opt/wardrobe-api
EnvironmentFile=/opt/wardrobe-api/.env
ExecStart=/opt/wardrobe-api/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

## 3. Enable & Verify
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now wardrobe-api
curl -fsS http://127.0.0.1:8000/health/ready
```
