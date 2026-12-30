"""Online SQLite backup snapshotter and integrity/checksum verification CLI."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from typing import Any

from . import config

REQUIRED_CORE_TABLES = (
    "tasks",
    "audit_log",
    "used_nonce",
    "daily_quota",
    "pipeline",
)


def compute_file_sha256(file_path: str) -> str:
    """Compute streaming SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with open(file_path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def verify_sqlite_backup(
    db_path: str,
    *,
    required_tables: tuple[str, ...] = REQUIRED_CORE_TABLES,
) -> dict[str, Any]:
    """Run PRAGMA integrity_check, required-table audit, and SHA-256 manifest on a SQLite file."""
    if not os.path.isfile(db_path):
        return {
            "ok": False,
            "path": db_path,
            "error": "FILE_NOT_FOUND",
            "integrity": "missing",
            "missing_tables": list(required_tables),
            "size_bytes": 0,
            "sha256": "",
        }

    integrity_result = "error"
    existing_tables: set[str] = set()
    row_counts: dict[str, int] = {}

    try:
        conn = sqlite3.connect(db_path)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            integrity_result = str(row[0]).strip().lower() if row and row[0] else "unknown"
            table_rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            existing_tables = {str(r[0]) for r in table_rows}
            for table in required_tables:
                if table in existing_tables:
                    cnt = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
                    row_counts[table] = int(cnt[0]) if cnt else 0
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return {
            "ok": False,
            "path": db_path,
            "error": f"SQLITE_ERROR: {exc}",
            "integrity": "error",
            "missing_tables": list(required_tables),
            "size_bytes": os.path.getsize(db_path),
            "sha256": "",
        }

    missing = [t for t in required_tables if t not in existing_tables]
    ok = integrity_result == "ok" and len(missing) == 0
    return {
        "ok": ok,
        "path": db_path,
        "integrity": integrity_result,
        "missing_tables": missing,
        "row_counts": row_counts,
        "size_bytes": os.path.getsize(db_path),
        "sha256": compute_file_sha256(db_path),
    }


def create_verified_backup(
    source_db: str,
    dest_db: str,
    *,
    required_tables: tuple[str, ...] = REQUIRED_CORE_TABLES,
) -> dict[str, Any]:
    """Create a hot online backup via SQLite Backup API and immediately verify integrity."""
    if not os.path.isfile(source_db):
        return {
            "ok": False,
            "source": source_db,
            "destination": dest_db,
            "error": "SOURCE_NOT_FOUND",
        }

    os.makedirs(os.path.dirname(os.path.abspath(dest_db)), exist_ok=True)
    src = sqlite3.connect(source_db)
    dst = sqlite3.connect(dest_db)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()

    verification = verify_sqlite_backup(dest_db, required_tables=required_tables)
    return {
        "ok": bool(verification["ok"]),
        "source": source_db,
        "destination": dest_db,
        "verification": verification,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create and/or verify an online SQLite backup snapshot for wardrobe-api."
    )
    parser.add_argument(
        "--db",
        default=os.path.join(config.DATA_DIR, "wardrobe.db"),
        help="Path to SQLite database to inspect or back up",
    )
    parser.add_argument(
        "--dest",
        default="",
        help="Optional backup destination path (uses SQLite Online Backup API)",
    )
    args = parser.parse_args(argv)

    if args.dest:
        report = create_verified_backup(args.db, args.dest)
    else:
        report = verify_sqlite_backup(args.db)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
