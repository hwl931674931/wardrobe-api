"""Integration test for task status polling & download isolation with invalid/unknown keys."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_task_query_and_download_reject_malformed_key_with_404():
    client = TestClient(app)
    assert client.get("/v1/wardrobe/transparent-tasks/short-bad-key").status_code == 404
    assert client.get("/v1/wardrobe/transparent-tasks/short-bad-key/download").status_code == 404
