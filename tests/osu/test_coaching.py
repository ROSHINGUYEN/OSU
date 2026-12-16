"""Regression tests for evidence-backed offline coaching."""

from copy import deepcopy
import json

import pytest

from src.gameplay.osu.evaluation.coaching import build_coaching_report, build_history_report


def play(session_id="A", **overrides):
    return {
        "session_id": session_id, "map_hash": "a" * 32, "mode": "standard",
        "mods": ["HD", "HR"], "rate": 1.0, "result": "pass",
        "source": "observed", "provenance": "observed", "verified": True,
        "timing_errors": [-10.0, 20.0] * 10, **overrides,
    }


def test_measured_metrics_and_history_match_do_not_change_input():
    records = [
        play(), play("B", rate=1.5), play("C", verified=False), play("A"),
        play("D", timing_errors=[5.0] * 20, mods=["hr", "HD"]),
        play("E"),
    ]
    original = deepcopy(records)
    report = build_history_report(iter(records))
    assert records == original
    assert report["sample_count"] == 20 and report["status"] == "ok"
    assert report["metrics"] == {"bias_ms": 5.0, "mae_ms": 15.0, "p95_abs_ms": 20.0}
    pair = report["comparison"]
    assert pair["status"] == "ok" and pair["session_id"] == "D"
    assert pair["delta"] == {"bias_ms": 0.0, "mae_ms": 10.0, "p95_abs_ms": 15.0}
    assert report["suggestions"] == []


@pytest.mark.parametrize("field,value", [
    ("map_hash", "b" * 32), ("mode", "mania"), ("mods", []), ("rate", 1.1),
    ("map_hash", None), ("mode", None), ("mods", None), ("rate", None),
    ("session_id", "A"), ("timing_errors", [0] * 19), ("verified", False),
    ("provenance", "estimated"), ("source", "simulated"), ("result", "quit"),
])
def test_comparison_requires_distinct_observed_plays_with_complete_matching_metadata(field, value):
    previous = play("B")
    previous[field] = value
    pair = build_coaching_report(play(), previous)["comparison"]
    assert pair["status"] == "unavailable" and pair["reason"] and not pair["delta"]


@pytest.mark.parametrize("changes", [
    {"verified": False}, {"source": "estimated"}, {"provenance": "simulated"},
    {"source": "simulated"}, {"provenance": "unknown"}, {"source": None},
])
def test_never_coach_unverified_or_mixed_sources(changes):
    report = build_history_report([play(**changes), play("B")])
    assert report["status"] == "unverified" and report["reason"]
    assert not report["metrics"] and not report["suggestions"]
    assert report["comparison"]["status"] == "unavailable"


@pytest.mark.parametrize("errors", [[], None, [0] * 19, [True] * 20, [float("nan")] * 20, ["1"] * 20])
def test_missing_or_invalid_data_is_not_scored(errors):
    report = build_coaching_report(play(timing_errors=errors))
    assert report["status"] == "insufficient_data"
    assert report["metrics"] == {} and report["suggestions"] == []
    json.dumps(report, allow_nan=False)


def test_missing_source_cannot_inherit_trust_from_provenance():
    current = play()
    del current["source"]
    assert build_coaching_report(current)["status"] == "unverified"


def test_empty_history_and_real_zero_samples_are_distinct():
    assert build_history_report([])["status"] == "insufficient_data"
    report = build_coaching_report(play(timing_errors=[0] * 20, map_hash=None), play("B", map_hash=None))
    assert report["metrics"]["mae_ms"] == 0.0
    assert report["comparison"]["status"] == "unavailable"


def test_only_actionable_evidence_backed_suggestions():
    result = build_coaching_report(play(timing_errors=[-15] * 20 + [-50] * 20))
    tips = result["suggestions"]
    assert len(tips) == 3
    assert "sớm" in tips[0]["title"] and "muộn" in tips[0]["action"]
    assert "40/40" in tips[0]["evidence"]
    assert "50.00 ms" in tips[1]["evidence"]
    assert "15.00 ms" in tips[2]["evidence"]
    assert all(tip["action"] and tip["title"] and tip["evidence"] for tip in tips)
