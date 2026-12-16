"""Offline simulation uses a private seeded RNG and a virtual time axis."""

import json
import random
from unittest.mock import patch

import pytest

from src.gameplay.osu.offline_simulation import benchmark_simulation, simulate_session


def test_identical_input_has_identical_events_without_side_effects():
    state = random.getstate()
    forbidden = AssertionError("offline generation touched an external resource")
    with (
        patch("builtins.open", side_effect=forbidden),
        patch("socket.socket", side_effect=forbidden),
        patch("subprocess.Popen", side_effect=forbidden),
        patch("time.sleep", side_effect=forbidden),
        patch("time.time", side_effect=forbidden),
    ):
        first = simulate_session()
        assert first == simulate_session()
        assert first != simulate_session(seed=43)
    assert random.getstate() == state
    assert first["source"] == "simulated"
    assert first["metadata"]["seed"] == 42
    events = first["events"]
    assert [e["event_type"] for e in events[:2]] == ["session_started", "play_started"]
    assert [e["event_type"] for e in events[-2:]] == ["play_summary", "session_ended"]
    assert all(e["payload"]["source"] == e["source"] == "simulated" for e in events)
    assert all(e["schema_version"] == 2 and e["session_id"] == first["session_id"] for e in events)
    assert all(a["timestamp_ns"] < b["timestamp_ns"] for a, b in zip(events, events[1:]))
    assert events[-2]["payload"]["verified"] is False
    json.dumps(first, allow_nan=False)


@pytest.mark.parametrize("config, key", [({"early_ms": 0}, "late_count"), ({"late_ms": 0}, "early_count")])
def test_timing_sign(config, key):
    metrics = simulate_session(notes=10, missing_rate=0, miss_rate=0, **config)["metrics"]
    assert metrics[key] == 10 and metrics["timing_samples"] == 10


def test_missing_is_not_a_miss_and_interrupt_stops_time():
    session = simulate_session(missing_rate=1, miss_rate=0, interrupt_at=5)
    metrics = session["metrics"]
    assert metrics["processed_notes"] == metrics["missing_samples"] == metrics["max_combo"] == 5
    assert metrics["misses"] == 0 and metrics["accuracy"] == 100
    assert metrics["mean_error_ms"] is None and metrics["unstable_rate"] is None
    assert metrics["interrupted"] and session["events"][-2]["payload"]["result"] == "quit"
    assert all(e["payload"]["delta_ms"] is None for e in session["events"][2:-2])
    assert simulate_session(interrupt_at=0)["metrics"]["accuracy"] is None
    misses = simulate_session(notes=5, miss_rate=1, missing_rate=1)["metrics"]
    assert misses["misses"] == 5 and misses["accuracy"] == 0
    assert misses["missing_samples"] == misses["timing_samples"] == 0


def test_timing_uses_whole_session_and_benchmark_does_not_modify_results():
    metrics = simulate_session(notes=510, early_ms=0, late_ms=0, miss_rate=0, missing_rate=0)["metrics"]
    assert metrics["timing_samples"] == 510 and metrics["unstable_rate"] == 0
    with patch("time.perf_counter_ns", side_effect=[0, 1_000_000, 3_000_000, 6_000_000]):
        report = benchmark_simulation(runs=2, notes=10)
    assert report["metrics"] == simulate_session(notes=10)["metrics"]
    assert report["median_ms"] == 2 and report["notes_per_second"] == 5000


@pytest.mark.parametrize("bad", [
    {"notes": 0}, {"notes": 10001}, {"notes": True}, {"seed": 1.5},
    {"early_ms": -1}, {"late_ms": 121}, {"miss_rate": float("nan")},
    {"missing_rate": 2}, {"interrupt_at": 100}, {"interrupt_at": -1}, {"runs": 0},
])
def test_bad_config(bad):
    with pytest.raises(ValueError):
        benchmark_simulation(**bad)
