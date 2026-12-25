"""Unit tests for app.readiness and /health/ready."""
from __future__ import annotations

import tempfile

from fastapi.testclient import TestClient

from app import main
from app.readiness import evaluate_readiness


def test_evaluate_readiness_passes_with_complete_config():
    with tempfile.TemporaryDirectory() as tmp:
        report = evaluate_readiness(
            {
                "RELAY_SIGNING_SECRET": "a" * 32,
                "TASK_SIGNING_SECRET": "b" * 32,
                "ARCAI_BASE_URL": "https://api.example.com/v1",
                "ARCAI_IMAGE_API_KEY": "stub-image-key",
                "DATA_DIR": tmp,
            }
        )
        assert report["ready"] is True
        assert report["status"] == "ready"
        assert all(report["checks"].values())
        # Ensure secret values are never echoed
        assert "aaaa" not in str(report)
        assert "stub-image-key" not in str(report)


def test_evaluate_readiness_flags_missing_or_http_url():
    with tempfile.TemporaryDirectory() as tmp:
        report = evaluate_readiness(
            {
                "RELAY_SIGNING_SECRET": "short",
                "TASK_SIGNING_SECRET": "b" * 32,
                "ARCAI_BASE_URL": "http://insecure.example.com/v1",
                "ARCAI_IMAGE_API_KEY": "",
                "DATA_DIR": tmp,
            }
        )
        assert report["ready"] is False
        assert report["status"] == "degraded"
        assert report["checks"]["relay_signing_secret"] is False
        assert report["checks"]["upstream_base_url_https"] is False
        assert report["checks"]["upstream_image_key"] is False


def test_health_ready_endpoint_returns_structured_status():
    client = TestClient(main.app)
    resp = client.get("/health/ready")
    assert resp.status_code in (200, 503)
    body = resp.json()
    assert "ready" in body
    assert "checks" in body
