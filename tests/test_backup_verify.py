"""Tests for online SQLite backup snapshot and integrity verification CLI."""
from __future__ import annotations

import json

from app.backup_verify import create_verified_backup, main as cli_main, verify_sqlite_backup
from app.storage import Storage


def test_create_verified_backup_roundtrip_and_cli(tmp_path, capsys) -> None:
    src_db = tmp_path / "wardrobe.db"
    dest_db = tmp_path / "backups" / "wardrobe-snap.db"

    store = Storage(str(src_db))
    store.create_task("tk_backup_1", "a" * 64, "item-1", {"source": "test"})

    result = create_verified_backup(str(src_db), str(dest_db))
    assert result["ok"] is True
    ver = result["verification"]
    assert ver["integrity"] == "ok"
    assert ver["missing_tables"] == []
    assert ver["row_counts"]["tasks"] == 1
    assert len(ver["sha256"]) == 64

    rc = cli_main(["--db", str(dest_db)])
    assert rc == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["ok"] is True
    assert parsed["sha256"] == ver["sha256"]


def test_verify_sqlite_backup_handles_missing_and_corrupt_files(tmp_path) -> None:
    missing = verify_sqlite_backup(str(tmp_path / "does-not-exist.db"))
    assert missing["ok"] is False
    assert missing["error"] == "FILE_NOT_FOUND"

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"not-a-valid-sqlite-database-file")
    bad = verify_sqlite_backup(str(corrupt))
    assert bad["ok"] is False
    assert bad["integrity"] == "error"
