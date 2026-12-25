"""Unit tests for app.logging_config JSON formatter and request_id ContextVar propagation."""
from __future__ import annotations

import json
import logging

from app.logging_config import JsonLogFormatter, bind_request_id, configure_logging, unbind_request_id


def test_json_log_formatter_includes_bound_request_id():
    formatter = JsonLogFormatter()
    token = bind_request_id("req_trace_12345678")
    try:
        record = logging.LogRecord(
            name="wardrobe.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello %s",
            args=("world",),
            exc_info=None,
        )
        line = formatter.format(record)
        parsed = json.loads(line)
        assert parsed["level"] == "INFO"
        assert parsed["logger"] == "wardrobe.test"
        assert parsed["request_id"] == "req_trace_12345678"
        assert parsed["message"] == "hello world"
    finally:
        unbind_request_id(token)


def test_configure_logging_switches_between_json_and_text():
    configure_logging("json", "DEBUG")
    assert any(isinstance(h.formatter, JsonLogFormatter) for h in logging.getLogger().handlers)
    configure_logging("text", "INFO")
    assert all(not isinstance(h.formatter, JsonLogFormatter) for h in logging.getLogger().handlers)
