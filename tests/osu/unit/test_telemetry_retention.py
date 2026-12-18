"""Telemetry retention, bounded reads, and concurrent file lifecycle coverage."""

import json
import os
import threading
import tracemalloc
from concurrent.futures import ThreadPoolExecutor

import pytest

from src.gameplay.osu.evaluation.telemetry import TelemetryLogger


@pytest.fixture
def logger(tmp_path):
    recorder = TelemetryLogger(output_dir=str(tmp_path))
    yield recorder
    recorder.stop_session()


@pytest.mark.parametrize("retained", [1, 3])
def test_retention_includes_current_session(tmp_path, retained):
    logger = TelemetryLogger(str(tmp_path), max_retained_sessions=retained)
    try:
        for index in range(8):
            logger.start_session(str(index))
            files = set(tmp_path.glob("session_*.jsonl"))
            assert len(files) == min(index + 1, retained)
            assert files == {
                tmp_path / f"session_{number}.jsonl"
                for number in range(max(0, index - retained + 1), index + 1)
            }
            # Distinct mtimes make the expected oldest-first eviction deterministic.
            logger.stop_session()
            os.utime(tmp_path / f"session_{index}.jsonl", (index + 1, index + 1))
    finally:
        logger.stop_session()


def test_reopened_session_is_preserved_even_with_older_mtime(tmp_path):
    for name, timestamp in [("old", 1), ("new", 4_000_000_000)]:
        path = tmp_path / f"session_{name}.jsonl"
        path.write_text("", encoding="utf-8")
        os.utime(path, (timestamp, timestamp))
    logger = TelemetryLogger(str(tmp_path), max_retained_sessions=1)
    try:
        logger.start_session("old")
        assert list(tmp_path.glob("session_*.jsonl")) == [tmp_path / "session_old.jsonl"]
        assert logger.get_recent_events()[0]["event_type"] == "session_started"
    finally:
        logger.stop_session()


@pytest.mark.parametrize("limit", [0, -1, -100])
def test_nonpositive_recent_limit_returns_without_io(logger, monkeypatch, limit):
    logger.start_session("bounds")

    def unexpected_open(*args, **kwargs):
        pytest.fail("Nonpositive limits must not read the session file")

    with monkeypatch.context() as patch:
        patch.setattr("builtins.open", unexpected_open)
        assert logger.get_recent_events(limit) == []


def test_recent_events_order_limit_and_latest_fallback(logger):
    assert logger.get_recent_events() == []
    logger.start_session("recent")
    for index in range(100):
        logger.log_event("sample", {"index": index})
    assert [event["payload"]["index"] for event in logger.get_recent_events(3)] == [97, 98, 99]
    assert len(logger.get_recent_events()) == 50
    assert len(logger.get_recent_events(200)) == 101
    logger.stop_session()
    assert logger.get_recent_events(1)[0]["event_type"] == "session_ended"


def test_recent_events_preserve_blank_and_malformed_line_behavior(logger, tmp_path):
    path = tmp_path / "session_existing.jsonl"
    path.write_text('{"index": 1}\n\n{"index": 2}\n', encoding="utf-8")
    assert logger.get_recent_events(2) == [{"index": 2}]
    path.write_text('{"index": 1}\ninvalid json\n{"index": 2}\n', encoding="utf-8")
    assert logger.get_recent_events(3) == [{"index": 1}]


def test_recent_events_memory_is_bounded_by_limit(logger, tmp_path):
    path = tmp_path / "session_large.jsonl"
    with path.open("w", encoding="utf-8") as output:
        for index in range(6000):
            output.write(json.dumps({"index": index, "padding": "x" * 1024}) + "\n")
    tracemalloc.start()
    try:
        events = logger.get_recent_events(3)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert [event["index"] for event in events] == [5997, 5998, 5999]
    # Reading the entire 6MB file would exceed this budget by several multiples.
    assert peak_bytes < 1_000_000


def test_concurrent_writers_preserve_all_events_and_counts(logger, tmp_path):
    logger.start_session("writers")
    barrier = threading.Barrier(5)

    def write_events(worker):
        barrier.wait(timeout=5)
        for index in range(200):
            logger.log_event("sample", {"worker": worker, "index": index})

    def read_events():
        barrier.wait(timeout=5)
        for _ in range(50):
            events = logger.get_recent_events(7)
            assert 1 <= len(events) <= 7
            assert all(event["session_id"] == "writers" for event in events)

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(write_events, worker) for worker in range(4)]
        futures.append(pool.submit(read_events))
        for future in futures:
            future.result(timeout=10)
    logger.stop_session()
    events = logger.load_replay(str(tmp_path / "session_writers.jsonl"))
    assert len(events) == 802
    assert {(event["payload"]["worker"], event["payload"]["index"]) for event in events[1:-1]} == {
        (worker, index) for worker in range(4) for index in range(200)
    }
    assert events[-1]["payload"]["total_events"] == 801


@pytest.mark.parametrize("operation", ["start", "stop", "write", "recent", "replay", "cleanup", "clear"])
def test_file_operations_wait_for_inflight_write(logger, tmp_path, monkeypatch, operation):
    logger.start_session("locked")
    path = tmp_path / "session_locked.jsonl"
    writing = threading.Event()
    release_write = threading.Event()
    operation_started = threading.Event()
    operation_finished = threading.Event()
    real_dumps = json.dumps

    def paused_dumps(entry):
        if entry.get("event_type") == "paused":
            writing.set()
            assert release_write.wait(timeout=5)
        return real_dumps(entry)

    operations = {
        "start": lambda: logger.start_session("next"),
        "stop": logger.stop_session,
        "write": lambda: logger.log_event("other", {}),
        "recent": logger.get_recent_events,
        "replay": lambda: logger.load_replay(str(path)),
        "cleanup": logger._cleanup_old_sessions,
        "clear": logger.clear_all_sessions,
    }

    def run_operation():
        operation_started.set()
        try:
            return operations[operation]()
        finally:
            operation_finished.set()

    monkeypatch.setattr(json, "dumps", paused_dumps)
    with ThreadPoolExecutor(max_workers=2) as pool:
        writer = pool.submit(logger.log_event, "paused", {})
        try:
            assert writing.wait(timeout=5)
            operation_future = pool.submit(run_operation)
            assert operation_started.wait(timeout=5)
            assert not operation_finished.wait(timeout=0.05)
        finally:
            release_write.set()
        writer.result(timeout=5)
        operation_future.result(timeout=5)
    if operation not in {"clear", "start"}:
        assert any(event["event_type"] == "paused" for event in logger.load_replay(str(path)))


def test_clear_closes_matching_active_session_and_honors_prefix(logger, tmp_path):
    logger.start_session("keep")
    active_handle = logger._file_handle
    (tmp_path / "session_test_old.jsonl").write_text("", encoding="utf-8")
    assert logger.clear_all_sessions("session_test_") == 1
    assert logger.session_id == "keep"
    assert not active_handle.closed
    assert logger.clear_all_sessions() == 1
    assert active_handle.closed
    assert logger.session_id == ""
    logger.log_event("after_clear", {})
    assert list(tmp_path.glob("*.jsonl")) == []


def test_default_data_directory_and_explicit_output_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("OSU_DATA_DIR", str(tmp_path / "data_override"))
    assert TelemetryLogger().output_dir == tmp_path / "data_override" / "osu_telemetry"
    explicit = tmp_path / "explicit"
    assert TelemetryLogger(str(explicit)).output_dir == explicit
    monkeypatch.chdir(tmp_path)
    assert TelemetryLogger("relative").output_dir.as_posix() == "relative"
    assert (tmp_path / "relative").is_dir()


@pytest.mark.parametrize("session_id, expected", [("01", "session_test_01.jsonl"), ("session_01", "session_test_01.jsonl"), ("test_run", "session_test_run.jsonl")])
def test_default_directory_session_naming_compatibility(tmp_path, monkeypatch, session_id, expected):
    monkeypatch.setenv("OSU_TEST_ENV", "1")
    logger = TelemetryLogger(str(tmp_path / "data" / "osu_telemetry"))
    assert logger._resolve_session_file(session_id).name == expected
    explicit = TelemetryLogger(str(tmp_path / "explicit"))
    expected_explicit = f"{session_id}.jsonl" if session_id.startswith("session_") else f"session_{session_id}.jsonl"
    assert explicit._resolve_session_file(session_id).name == expected_explicit
