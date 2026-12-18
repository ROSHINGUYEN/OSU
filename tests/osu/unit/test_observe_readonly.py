"""No-history Observe status uses one explicit fixture, never a game or transport."""

import builtins
import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.gameplay.osu.observation import main
from src.gameplay.osu.observe_readonly import MAX_SNAPSHOT_BYTES, snapshot_status

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)


def _row(**values):
    return {"schema_version": 1, "captured_at": NOW.isoformat(), "is_playing": False, **values}


def test_missing_and_invalid_paths_are_distinct(tmp_path):
    assert snapshot_status()["status"] == "unavailable"
    assert snapshot_status()["reason"] == "no_snapshot"
    assert snapshot_status(tmp_path / "missing.json")["reason"] == "snapshot_missing"
    assert snapshot_status(tmp_path / "private.txt")["reason"] == "unsupported_path"
    directory = tmp_path / "snapshot.json"
    directory.mkdir()
    assert snapshot_status(directory)["reason"] == "not_a_file"


@pytest.mark.parametrize(("delta", "status", "value"), [
    (timedelta(milliseconds=125), "fresh", True),
    (timedelta(seconds=5), "fresh", True),
    (timedelta(seconds=5, microseconds=1), "stale", None),
    (timedelta(microseconds=-1), "invalid", None),
])
def test_snapshot_age_and_unverified_provenance(tmp_path, delta, status, value):
    folder = tmp_path / "snapshot_inputs"
    folder.mkdir()
    file = folder / "input.json"
    original = json.dumps(_row(is_playing=True)).encode()
    file.write_bytes(original)
    result = snapshot_status(file, now=NOW + delta)
    assert result["status"] == status
    assert result["source"] == "snapshot_file"
    assert result["is_playing"] is value
    assert result["live_connection"] is result["verified"] is False
    assert file.read_bytes() == original
    assert sorted(p.name for p in folder.iterdir()) == ["input.json"]


@pytest.mark.parametrize("raw", [
    b"[",
    b"null",
    b"[]",
    b"\xff",
    b'{"schema_version":1,"captured_at":"2026-12-16T10:00:00Z","is_playing":true,"is_playing":false}',
    json.dumps(_row(schema_version=True)).encode(),
    json.dumps(_row(schema_version=1.0)).encode(),
    json.dumps(_row(is_playing=0)).encode(),
    json.dumps(_row(is_playing=float("nan"))).encode(),
    json.dumps(_row(captured_at="2026-12-16T10:00:00")).encode(),
    json.dumps(_row(captured_at="2026-12-16T10:00:00+07:00")).encode(),
    json.dumps(_row(secret="private test text")).encode(),
    b"[" * 1200 + b"]" * 1200,
])
def test_malformed_snapshot_fails_closed_and_never_echoes_payload(tmp_path, raw):
    file = tmp_path / "input.json"
    file.write_bytes(raw)
    report = snapshot_status(file, now=NOW)
    assert report["status"] == "invalid"
    assert report["is_playing"] is None
    assert "private test text" not in json.dumps(report)


def test_size_limit_and_unreadable_or_non_local_path(tmp_path, monkeypatch):
    file = tmp_path / "oversize.json"
    file.write_bytes(b" " * (MAX_SNAPSHOT_BYTES + 1))
    assert snapshot_status(file)["reason"] == "snapshot_too_large"
    assert snapshot_status(Path(r"\\server\share\input.json"))["reason"] == "unsupported_path"

    def denied(*args, **kwargs):
        raise PermissionError("private test text")

    monkeypatch.setattr(Path, "open", denied)
    result = snapshot_status(file)
    assert result["reason"] == "snapshot_unreadable"
    assert "private test text" not in json.dumps(result)


def test_read_only_default_never_imports_live_or_storage_modules(tmp_path, monkeypatch, capsys):
    data = tmp_path / "must_not_exist"
    monkeypatch.setenv("OSU_DATA_DIR", str(data))
    import_module = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        assert not any(part in name for part in ("game_memory", "telemetry", "tosu_client"))
        return import_module(name, *args, **kwargs)

    def forbidden(*args, **kwargs):
        pytest.fail("read-only mode tried to read a file, launch a process or open a socket")

    with monkeypatch.context() as guarded:
        guarded.setattr(builtins, "__import__", guarded_import)
        guarded.setattr(Path, "open", forbidden)
        guarded.setattr(socket, "socket", forbidden)
        guarded.setattr(subprocess, "Popen", forbidden)
        assert main(["--read-only"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "unavailable"
    assert result["live_connection"] is False
    assert not data.exists()


@pytest.mark.parametrize("args", [
    ["--snapshot", "input.json"], ["--manual", "--read-only"],
])
def test_conflicting_flags_rejected_before_legacy_path(args, capsys):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert not capsys.readouterr().out


def test_real_cli_reads_only_explicit_snapshot_and_reports_no_connection(tmp_path):
    file = tmp_path / "snapshot.json"
    original = json.dumps(_row(captured_at="2000-01-01T00:00:00Z")).encode()
    file.write_bytes(original)
    data = tmp_path / "must_not_exist"
    result = subprocess.run(
        [sys.executable, "-B", "-m", "src.gameplay.osu.observation",
         "--read-only", "--snapshot", str(file)],
        env={**os.environ, "OSU_DATA_DIR": str(data)}, check=True, text=True, capture_output=True, timeout=20,
    )
    assert not result.stderr
    report = json.loads(result.stdout)
    assert report["status"] == "stale"
    assert report["live_connection"] is False
    assert str(file) not in result.stdout
    assert file.read_bytes() == original
    assert not data.exists()
