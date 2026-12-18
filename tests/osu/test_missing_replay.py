"""Replay scores require individual timing samples."""

import pytest

from src.gameplay.osu.evaluation.strategy_learner import StrategyLearner


@pytest.mark.parametrize(
    "session",
    [{}, {"timing_errors": None}, {"timing_errors": []}, {"avg_timing_error_ms": 0.0}],
)
def test_missing_samples_do_not_imply_a_perfect_replay(session):
    result = StrategyLearner().evaluate_replay_session(session, candidate_offset_ms=2.5)

    assert result["candidate_offset_ms"] == 2.5
    assert result["sample_count"] == 0
    assert result["simulated_accuracy"] is None
    assert result["simulated_unstable_rate"] is None
    assert result["simulated_mean_error_ms"] is None


def test_replay_uses_samples_including_zero_and_misses():
    session = {"timing_errors": [0.0, 120.0], "avg_timing_error_ms": 0.0}
    result = StrategyLearner().evaluate_replay_session(session, candidate_offset_ms=5.0)

    assert result["sample_count"] == 2
    assert result["simulated_accuracy"] == 50.0
    assert result["simulated_mean_error_ms"] == 55.0
    assert result["simulated_unstable_rate"] == 848.53
