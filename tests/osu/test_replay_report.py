"""Offline schema-2 replay validation and reporting."""

import json

import pytest

from src.gameplay.osu.evaluation.replay_report import read_replay_report


def _play(sid="a"):
    metadata = dict(source="simulated", mode="standard", map_hash="a" * 32, mods=[], rate=1.0)
    data = [
        ("session_started", {"session_id": sid}),
        ("play_started", metadata),
        ("hit_evaluated", dict(obj_id="1", source="simulated", result="300", time_ms=1000, delta_ms=-2)),
        ("hit_evaluated", dict(obj_id="2", source="simulated", result="300", time_ms=1200, delta_ms=2)),
        ("hit_evaluated", dict(obj_id="3", source="simulated", result="MISS", time_ms=1400, delta_ms=None)),
        ("play_summary", dict(
            **metadata, session_id=sid, schema_version=2, timestamp="2026-12-15T00:00:00Z",
            provenance="simulated", verified=False, result="pass", accuracy=200 / 3,
            hits={"300": 2, "100": 0, "50": 0, "miss": 1}, timing_errors=[-2, 2],
        )),
        ("session_ended", {"total_events": 6}),
    ]
    return [dict(schema_version=2, session_id=sid, timestamp_ns=i, event_type=kind, payload=payload)
            for i, (kind, payload) in enumerate(data)]


def _file(tmp_path, events):
    path = tmp_path / "replay.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def test_interleaved_sessions_and_determinism(tmp_path):
    first, second = _play(), _play("b")
    for event in second:
        event["timestamp_ns"] += 100
    path = _file(tmp_path, [e for pair in zip(first, second) for e in pair])
    report = read_replay_report(path)
    assert report == read_replay_report(path)
    assert [s["session_id"] for s in report["sessions"]] == ["a", "b"]
    for session in report["sessions"]:
        assert session["timing_samples"] == 2
        assert session["timing_mean_ms"] == 0
        assert session["early"] == session["late"] == 1
        assert session["unstable_rate"] == pytest.approx(10 * 8**0.5)
        assert session["timeline"][-1]["delta_ms"] is None


def test_observed_delta_has_no_inferred_position(tmp_path):
    events = _play()
    events[1]["payload"]["source"] = "unknown"
    events[2].update(event_type="timing_sample", payload=dict(source="observed", delta_ms=2, time_ms=None))
    del events[3:5]
    events[-2]["payload"].update(source="observed", provenance="observed", verified=True, timing_errors=[2])
    events[-1]["payload"]["total_events"] = 4
    session = read_replay_report(_file(tmp_path, events))["sessions"][0]
    assert session["missing_time"] == 1
    assert session["timeline"][0]["time_ms"] is None
    assert session["unstable_rate"] is None


@pytest.mark.parametrize("index, field, value", [
    (0, "schema_version", 1), (0, "session_id", ""),
    (2, "timestamp_ns", 0), (2, "timestamp_ns", True), (2, "payload", []),
    (2, "event_type", "unknown_event"), (2, "source", "observed"),
])
def test_bad_envelope(tmp_path, index, field, value):
    events = _play()
    events[index][field] = value
    with pytest.raises(ValueError, match=f"line {index + 1}:"):
        read_replay_report(_file(tmp_path, events))


@pytest.mark.parametrize("index, field, value", [
    (2, "source", "observed"), (2, "source", "other"), (2, "delta_ms", float("nan")),
    (3, "obj_id", "1"), (5, "verified", True), (5, "timing_errors", [2]),
    (5, "map_hash", "0" * 32), (5, "accuracy", True), (5, "hits", {}),
    (5, "hits", {"300": 0, "100": 0, "50": 0, "miss": 0}),
])
def test_bad_payload(tmp_path, index, field, value):
    events = _play()
    events[index]["payload"][field] = value
    with pytest.raises(ValueError, match=f"line {index + 1}:"):
        read_replay_report(_file(tmp_path, events))


def test_duplicate_truncated_and_damaged_input(tmp_path):
    events = _play()
    with pytest.raises(ValueError, match="duplicate event"):
        read_replay_report(_file(tmp_path, events[:3] + events[2:]))
    with pytest.raises(ValueError, match="incomplete"):
        read_replay_report(_file(tmp_path, events[:-1]))
    for bad in (b"{", b"\xff", b'{"x":1,"x":2}', b"", b"null"):
        path = tmp_path / "bad.jsonl"
        path.write_bytes(bad)
        with pytest.raises(ValueError, match="line 1:"):
            read_replay_report(path)
    with pytest.raises(ValueError, match="unsupported"):
        read_replay_report(tmp_path / "score.osr")


def test_generated_jsonl_round_trip(tmp_path):
    from src.gameplay.osu.offline_simulation import simulate_session

    simulation = simulate_session()
    report = read_replay_report(_file(tmp_path, simulation["events"]))["sessions"][0]
    assert report["verified"] is False
    assert report["source"] == "simulated"
    assert report["timing_samples"] == simulation["metrics"]["timing_samples"]
    assert report["unmatched_judgements"] == 0
    assert report["missing_timing_samples"] == simulation["metrics"]["missing_samples"]


def test_observer_jsonl_round_trip(tmp_path):
    from unittest.mock import Mock
    from src.gameplay.osu.evaluation.telemetry import TelemetryLogger
    from src.gameplay.osu.observation import Observer

    observer = Observer(Mock(), TelemetryLogger(tmp_path), manual=True)
    observer.feed(dict(
        connected=True, mode="standard", mode_available=True, is_playing=True, time_ms=1000,
        hits={"300": 2, "100": 0, "50": 0, "miss": 0}, hit_errors=[2, 2], accuracy=100,
        map_hash="d" * 32, mods=[], rate=1.0,
    ))
    observer.finish("pass")
    session = read_replay_report(next(tmp_path.glob("*.jsonl")))["sessions"][0]
    assert session["source"] == "observed"
    assert session["timing_samples"] == session["missing_time"] == 2
    assert session["unmatched_judgements"] == 2
    assert session["unstable_rate"] == 0
