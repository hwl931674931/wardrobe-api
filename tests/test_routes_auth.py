"""Integration tests for authentication enforcement across protected wardrobe-api routes."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_protected_routes_reject_missing_auth_headers():
    client = TestClient(app)
    fake_key = "a" * 64

    assert client.post("/v1/wardrobe/precheck", data={"item_id": "item-1", "image_url": "https://api.example.com/v1/a.jpg"}).status_code == 401
    assert client.post("/v1/wardrobe/transparent-tasks", data={"item_id": "item-1", "image_url": "https://api.example.com/v1/a.jpg"}).status_code == 401
    assert client.post("/v1/wardrobe/describe", data={"item_id": "item-1", "image_url": "https://api.example.com/v1/a.jpg", "task_key": fake_key}).status_code == 401
    assert client.post("/v1/wardrobe/items/item-1/resume", data={"task_key": fake_key}).status_code == 401
    assert client.get(f"/v1/wardrobe/transparent-tasks/{fake_key}").status_code in (401, 404)
    assert client.get(f"/v1/wardrobe/transparent-tasks/{fake_key}/download").status_code in (401, 404)


def test_docs_endpoints_disabled_by_default():
    client = TestClient(app)
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404
