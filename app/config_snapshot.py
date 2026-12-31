"""Secret-redacted runtime configuration snapshot exporter and drift-diff CLI."""
from __future__ import annotations

import argparse
from collections.abc import Mapping
import json
import re
import sys
from typing import Any

from . import config

_SENSITIVE_NAME_RE = re.compile(
    r"(SECRET|KEY|TOKEN|PASSWORD|PASSWD|CREDENTIAL|AUTH|DSN)",
    re.IGNORECASE,
)
_URL_CRED_RE = re.compile(r"://([^/@\s]+)@")


def _is_sensitive_key(name: str) -> bool:
    return bool(_SENSITIVE_NAME_RE.search(name))


def _redact_value(name: str, value: Any) -> Any:
    if _is_sensitive_key(name):
        text = str(value or "").strip()
        return f"<set:len={len(text)}>" if text else "<unset>"
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, str):
        return _URL_CRED_RE.sub("://<redacted>@", value)
    if isinstance(value, (list, tuple)):
        return [_redact_value(name, item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(str(_redact_value(name, item)) for item in value)
    return str(value)


def build_redacted_config_snapshot(source: Any = None) -> dict[str, Any]:
    """Export all uppercase runtime config keys with secrets strictly redacted."""
    module = config if source is None else source
    entries: dict[str, Any] = {}
    if isinstance(module, Mapping):
        items = list(module.items())
    else:
        items = [
            (k, getattr(module, k))
            for k in dir(module)
            if k.isupper() and not k.startswith("_")
        ]

    for key, val in sorted(items, key=lambda pair: str(pair[0])):
        name = str(key)
        if not name.isupper() or name.startswith("_"):
            continue
        if callable(val):
            continue
        entries[name] = _redact_value(name, val)

    return {
        "total_keys": len(entries),
        "config": entries,
    }


def diff_config_snapshots(
    baseline: Mapping[str, Any],
    current: Mapping[str, Any],
) -> dict[str, Any]:
    """Compare two redacted config snapshots and return added/removed/changed keys."""
    base_cfg = baseline.get("config", baseline) if isinstance(baseline, Mapping) else {}
    curr_cfg = current.get("config", current) if isinstance(current, Mapping) else {}
    base_map: Mapping[str, Any] = base_cfg if isinstance(base_cfg, Mapping) else {}
    curr_map: Mapping[str, Any] = curr_cfg if isinstance(curr_cfg, Mapping) else {}

    added = sorted(k for k in curr_map if k not in base_map)
    removed = sorted(k for k in base_map if k not in curr_map)
    changed: dict[str, dict[str, Any]] = {}
    for key in sorted(set(base_map) & set(curr_map)):
        if base_map[key] != curr_map[key]:
            changed[key] = {"before": base_map[key], "after": curr_map[key]}

    drift_count = len(added) + len(removed) + len(changed)
    return {
        "in_sync": drift_count == 0,
        "drift_count": drift_count,
        "added": added,
        "removed": removed,
        "changed": changed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export a secret-redacted runtime config snapshot or diff against a baseline."
    )
    parser.add_argument(
        "--diff",
        default="",
        help="Optional path to baseline JSON snapshot for drift detection",
    )
    args = parser.parse_args(argv)

    snapshot = build_redacted_config_snapshot()
    if args.diff:
        with open(args.diff, encoding="utf-8") as fh:
            baseline = json.load(fh)
        diff_report = diff_config_snapshots(baseline, snapshot)
        print(json.dumps(diff_report, ensure_ascii=False, indent=2))
        return 0 if diff_report["in_sync"] else 2

    print(json.dumps(snapshot, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
