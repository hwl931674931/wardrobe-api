"""Unit tests for app.audit_export privacy-masked JSONL and CSV exporter."""
from __future__ import annotations

import json
import os
import tempfile

from app.audit_export import export_audit_rows, main, mask_ip
from app.storage import Storage


def test_mask_ip_redacts_ipv4_and_ipv6_addresses():
    assert mask_ip("203.0.113.45") == "203.0.113.0"
    assert mask_ip("2001:db8:85a3::8a2e") == "2001::"
    assert mask_ip("") == ""


def test_export_audit_rows_outputs_masked_jsonl_and_csv(capsys):
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "audit_test.db")
        store = Storage(db_path=db_path)
        store.audit(
            "task_downloaded",
            user_hash="a" * 64,
            item_id="item-01",
            task_key="b" * 64,
            client_ip="198.51.100.77",
            provider="arcai",
            status="succeeded",
            elapsed_ms=420,
        )
        store._conn.close()

        jsonl = export_audit_rows(db_path, fmt="jsonl", limit=10)
        rows = [json.loads(line) for line in jsonl.strip().splitlines()]
        assert len(rows) == 1
        assert rows[0]["client_ip"] == "198.51.100.0"
        assert "198.51.100.77" not in jsonl
        assert len(rows[0]["user_hash"]) == 12

        csv_out = export_audit_rows(db_path, fmt="csv", limit=10)
        assert "ts,action,user_hash" in csv_out
        assert "198.51.100.0" in csv_out

        code = main(["--db", db_path, "--format", "jsonl", "--limit", "5"])
        assert code == 0
        assert "task_downloaded" in capsys.readouterr().out
