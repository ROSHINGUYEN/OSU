"""Deterministic feedback-loop regressions; no live game or input backend."""

import math

import pytest

from src.gameplay.osu.timing.calibration import AdaptiveTimingCalibrator


def test_balanced_even_batch_does_not_create_a_timing_bias():
    cal = AdaptiveTimingCalibrator()
    cal.set_adaptive_offset_ms(2.0)
    assert cal.consume_hit_errors([-20.0, 20.0]) == 2.0


def test_in_window_outlier_does_not_move_a_converged_offset():
    cal = AdaptiveTimingCalibrator()
    cal.set_adaptive_offset_ms(2.0)
    assert cal.consume_hit_errors([0.2, -0.2, 0.0, 30.0]) == 2.0


def test_batch_evidence_reduces_a_persistent_bias_faster_than_one_hit():
    single = AdaptiveTimingCalibrator()
    batch = AdaptiveTimingCalibrator()
    single.consume_hit_errors([4.0])
    batch.consume_hit_errors([4.0] * 4)
    assert 0.0 < single.adaptive_offset_ms < batch.adaptive_offset_ms < 4.0


def test_repeated_snapshot_does_not_apply_the_same_feedback_twice():
    cal = AdaptiveTimingCalibrator()
    snapshot = [5.0] * 4
    first = cal.consume_hit_errors(snapshot)
    for _ in range(100):
        assert cal.consume_hit_errors(snapshot) == first


def test_empty_snapshot_allows_a_new_short_session_to_be_consumed():
    cal = AdaptiveTimingCalibrator()
    before = cal.consume_hit_errors([5.0] * 4)
    assert cal.consume_hit_errors([]) == before
    assert cal.consume_hit_errors([-5.0]) < before


@pytest.mark.parametrize("invalid", [math.nan, math.inf, -math.inf, 36.0, -36.0])
def test_invalid_hit_errors_cannot_poison_offset_or_dispatch_time(invalid):
    cal = AdaptiveTimingCalibrator()
    cal.set_adaptive_offset_ms(1.0)
    cal.record_hit_sample(invalid)
    assert cal.consume_hit_errors([invalid]) == 1.0
    assert isinstance(cal.calculate_dispatch_time_ns(1000.0, 1_000_000_000), int)


@pytest.mark.parametrize("confidence", [math.nan, math.inf, -1.0, 0.6, 1.1])
def test_untrusted_single_samples_are_ignored(confidence):
    cal = AdaptiveTimingCalibrator()
    cal.record_hit_sample(10.0, confidence=confidence)
    assert cal.adaptive_offset_ms == 0.0


def test_step_limit_and_total_limit_hold_for_large_delayed_batches():
    cal = AdaptiveTimingCalibrator(max_offset_ms=7.0, max_adjustment_ms=2.0)
    errors = []
    for _ in range(20):
        previous = cal.adaptive_offset_ms
        errors.extend([30.0] * 100)
        updated = cal.consume_hit_errors(errors)
        assert 0.0 <= updated - previous <= 2.0
        assert abs(updated) <= 7.0
    assert cal.adaptive_offset_ms == 7.0


def test_noisy_packet_receives_less_correction_than_consistent_evidence():
    stable = AdaptiveTimingCalibrator()
    noisy = AdaptiveTimingCalibrator()
    stable.consume_hit_errors([4.0] * 4)
    noisy.consume_hit_errors([-8.0, 0.0, 8.0, 16.0])
    assert 0.0 < noisy.adaptive_offset_ms < stable.adaptive_offset_ms


def simulate_feedback_loop(calibrator, biases):
    """Packets contain residuals measured under the previous dispatch offset."""
    errors = []
    residuals = []
    offsets = []
    noise = [-0.4, 0.2, 0.0, 0.4, -0.2, 0.0, -0.1, 0.1]
    for bias in biases:
        residual = bias - calibrator.adaptive_offset_ms
        residuals.append(residual)
        errors.extend(residual + jitter for jitter in noise)
        offsets.append(calibrator.consume_hit_errors(errors))
    return residuals, offsets


def test_closed_loop_settles_and_tracks_reversed_latency_without_oscillation():
    cal = AdaptiveTimingCalibrator()
    residuals, offsets = simulate_feedback_loop(cal, [6.0] * 20 + [-3.0] * 20)
    assert max(abs(error) for error in residuals[10:20]) <= 1.0
    assert max(abs(error) for error in residuals[30:]) <= 1.0
    assert max(abs(b - a) for a, b in zip([0.0] + offsets, offsets)) <= 3.0


def test_batched_feedback_settles_within_four_packets():
    residuals, _ = simulate_feedback_loop(AdaptiveTimingCalibrator(), [6.0] * 20)
    assert max(abs(error) for error in residuals[3:]) <= 1.0


def test_reset_restarts_learning_and_preserves_hardware_baseline():
    cal = AdaptiveTimingCalibrator()
    cal.set_baseline_hardware_offset_ms(12.5)
    first = cal.consume_hit_errors([4.0] * 4)
    cal.consume_hit_errors([4.0] * 20)
    cal.reset_offset()
    assert cal.baseline_hardware_offset_ms == 12.5
    assert cal.consume_hit_errors([4.0] * 4) == first


@pytest.mark.parametrize("settings", [
    {"learning_rate": math.nan}, {"learning_rate": 0.0},
    {"learning_rate": 1.1}, {"max_offset_ms": -1.0},
    {"max_adjustment_ms": 0.0}, {"max_adjustment_ms": math.inf},
])
def test_invalid_controller_settings_are_rejected(settings):
    with pytest.raises(ValueError):
        AdaptiveTimingCalibrator(**settings)
