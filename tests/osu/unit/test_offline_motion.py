"""Synthetic timing and target demand; no controls, sensors or game session."""

import json
from unittest.mock import patch

import pytest

from src.gameplay.osu import cli
from src.gameplay.osu.evaluation.replay_report import read_replay_report
from src.gameplay.osu.offline_simulation import benchmark_simulation, simulate_session


def test_clock_defaults_are_compatible_and_distance_is_optional():
    original = simulate_session()
    assert original == simulate_session(interval_ms=250)
    assert original["session_id"] == "sim_4e61fc92d5f334eb2d8afb90"
    assert original["metrics"]["required_jump_speed_osu_per_s"] is None
    assert simulate_session(interval_ms=125)["session_id"] != original["session_id"]
    stacked = simulate_session(notes=2, jump_distance_osu=0, miss_rate=0, missing_rate=0)
    assert stacked["metrics"]["required_jump_speed_osu_per_s"] == 0
    assert stacked["metrics"]["click_interval_samples"] == 1
    assert stacked["metrics"]["click_interval_stdev_ms"] is None


def test_click_cadence_uses_signed_offsets_and_never_bridges_gaps():
    # Visible pairs (1,2), (4,5), (7,8); note 3 hidden, note 6 missed.
    with patch("src.gameplay.osu.offline_simulation.random.Random") as rng:
        rng.return_value.uniform.side_effect = [10, -10, 0, -10, 10, 0, 0, 0]
        rng.return_value.random.side_effect = [0.9] * 5 + [0] + [0.9] * 4 + [0] + [0.9] * 5
        data = simulate_session(notes=8, interval_ms=125, jump_distance_osu=100,
                                miss_rate=0.5, missing_rate=0.5)
    metrics = data["metrics"]
    assert metrics["missing_samples"] == metrics["misses"] == 1
    assert metrics["required_jump_speed_osu_per_s"] == 800
    assert metrics["click_interval_samples"] == 3
    assert metrics["mean_click_interval_ms"] == 125  # 105, 145, 125
    assert metrics["click_interval_stdev_ms"] == 20
    assert metrics["click_rate_hz"] == 8


@pytest.mark.parametrize("options", [
    {"interrupt_at": 0}, {"interrupt_at": 1}, {"missing_rate": 1}, {"miss_rate": 1},
])
def test_absent_clicks_are_not_zero_speed(options):
    metrics = simulate_session(jump_distance_osu=640, **options)["metrics"]
    assert metrics["click_interval_samples"] == 0
    for key in ("mean_click_interval_ms", "click_interval_stdev_ms", "click_rate_hz"):
        assert metrics[key] is None
    # Map demand is independent of whether synthetic clicks were recorded.
    expected = None if metrics["processed_notes"] < 2 else 2560
    assert metrics["required_jump_speed_osu_per_s"] == expected


@pytest.mark.parametrize("invalid", [
    {"interval_ms": True}, {"interval_ms": 250.0}, {"interval_ms": 0},
    {"interval_ms": 60_001}, {"interval_ms": 24}, {"interval_ms": 23},
    {"interval_ms": 1, "early_ms": 0.4996, "late_ms": 0.4996},
    {"jump_distance_osu": False}, {"jump_distance_osu": -1},
    {"jump_distance_osu": 641}, {"jump_distance_osu": float("inf")},
    {"jump_distance_osu": float("nan")}, {"jump_distance_osu": 10**500},
])
def test_reject_bad_ranges_and_clock_collisions(invalid):
    with pytest.raises(ValueError):
        simulate_session(**invalid)


def test_fast_clock_round_trips_through_offline_cli(tmp_path, capsys):
    path = tmp_path / "fast.jsonl"
    options = ["--notes", "4", "--interval-ms", "1", "--jump-distance-osu", "0.5",
               "--early-ms", "0.499", "--late-ms", "0.500", "--miss-rate", "0", "--missing-rate", "0"]
    assert cli.main(["simulate", *options, "-o", str(path)]) == 0
    events = list(map(json.loads, path.read_text(encoding="utf-8").splitlines()))
    assert all(a["timestamp_ns"] < b["timestamp_ns"] for a, b in zip(events, events[1:]))
    session, = read_replay_report(path)["sessions"]
    assert session["required_jump_speed_osu_per_s"] == 500
    assert session["click_interval_samples"] == 3
    expected_ms = (events[5]["timestamp_ns"] - events[2]["timestamp_ns"]) / 3_000_000
    assert session["mean_click_interval_ms"] == pytest.approx(expected_ms)
    assert session["click_rate_hz"] == pytest.approx(1000 / expected_ms)
    assert cli.main(["benchmark", "--runs", "2", *options]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["session_id"] == session["session_id"]
    assert report["metrics"]["click_rate_hz"] == session["click_rate_hz"]
    assert report["metrics"] == benchmark_simulation(
        runs=1, notes=4, interval_ms=1, jump_distance_osu=0.5,
        early_ms=0.499, late_ms=0.5, miss_rate=0, missing_rate=0,
    )["metrics"]
