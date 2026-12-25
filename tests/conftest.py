"""Shared pytest bootstrap: inject safe offline test env vars before any app module imports."""
from __future__ import annotations

import os
import tempfile

_TEST_TMP_DIR = tempfile.mkdtemp(prefix="wardrobe_pytest_")
os.environ.setdefault("DATA_DIR", _TEST_TMP_DIR)
os.environ.setdefault("RELAY_SIGNING_SECRET", "test-relay-secret-0123456789abcdef")
os.environ.setdefault("TASK_SIGNING_SECRET", "test-task-secret-0123456789abcdef")
os.environ.setdefault("ARCAI_BASE_URL", "https://api.example.com/v1")
os.environ.setdefault("ARCAI_IMAGE_API_KEY", "test-arcai-key")
os.environ.setdefault("ARCAI_VISION_MODEL", "test-vision-model")
os.environ.setdefault("ENABLE_DOCS", "false")
os.environ.setdefault("ALLOW_DIRECT_FILE_UPLOAD", "false")
