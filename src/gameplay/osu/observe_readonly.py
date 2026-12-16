"""One-shot status from an explicit local export, not a live game connection."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

MAX_SNAPSHOT_BYTES = 4096
MAX_AGE = timedelta(seconds=5)


def _status(status, reason, *, age_ms=None, is_playing=None):
    return {
        "status": status,
        "reason": reason,
        "source": "snapshot_file" if reason != "no_snapshot" else None,
        "live_connection": False,
        "verified": False,
        "age_ms": age_ms,
        "is_playing": is_playing,
    }


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def snapshot_status(path: Path | None = None, *, now: datetime | None = None) -> dict:
    """Read a small local JSON snapshot without creating or updating any file."""
    if path is None:
        return _status("unavailable", "no_snapshot")
    raw_path = str(path)
    if path.suffix.lower() != ".json" or path.is_reserved() or raw_path.startswith(("\\\\", "//")):
        return _status("invalid", "unsupported_path")
    try:
        if path.is_symlink():
            return _status("invalid", "unsupported_path")
        if not path.exists():
            return _status("unavailable", "snapshot_missing")
        if not path.is_file():
            return _status("invalid", "not_a_file")
        with path.open("rb") as stream:
            raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
    except FileNotFoundError:
        return _status("unavailable", "snapshot_missing")
    except OSError:
        return _status("unavailable", "snapshot_unreadable")
    if len(raw) > MAX_SNAPSHOT_BYTES:
        return _status("invalid", "snapshot_too_large")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
        if not isinstance(data, dict) or data.keys() != {"schema_version", "captured_at", "is_playing"}:
            raise ValueError("unexpected snapshot fields")
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise ValueError("unexpected snapshot schema")
        if type(data["is_playing"]) is not bool or not isinstance(data["captured_at"], str):
            raise ValueError("invalid snapshot fields")
        captured_at = datetime.fromisoformat(data["captured_at"])
        if captured_at.utcoffset() != timedelta(0):
            raise ValueError("expected UTC timestamp")
    except (ValueError, RecursionError):
        return _status("invalid", "invalid_snapshot")
    age = (datetime.now(timezone.utc) if now is None else now) - captured_at
    if age < timedelta(0):
        return _status("invalid", "future_timestamp")
    age_ms = age // timedelta(milliseconds=1)
    if age > MAX_AGE:
        return _status("stale", "snapshot_too_old", age_ms=age_ms)
    return _status("fresh", "snapshot_current", age_ms=age_ms, is_playing=data["is_playing"])
