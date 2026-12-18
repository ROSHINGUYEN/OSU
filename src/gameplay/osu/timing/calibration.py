"""
Adaptive Timing Offset and Latency Calibration Engine.
Continuously measures feedback errors to eliminate audio-visual-input latency.
"""

import math
from statistics import median
from typing import List, Optional

from src.gameplay.osu.core.clock import clock
from src.gameplay.osu.core.state_store import TimingState, state_store


class AdaptiveTimingCalibrator:
    """Estimates system latency and adaptively learns timing offset."""

    def __init__(
        self,
        default_latency_ms: float = 14.5,
        learning_rate: float = 0.12,
        max_offset_ms: float = 8.0,
        max_adjustment_ms: float = 3.0,
    ):
        if not math.isfinite(learning_rate) or not 0.0 < learning_rate <= 1.0:
            raise ValueError("learning_rate must be finite and in (0, 1]")
        if not math.isfinite(max_offset_ms) or max_offset_ms < 0.0:
            raise ValueError("max_offset_ms must be finite and non-negative")
        if not math.isfinite(max_adjustment_ms) or max_adjustment_ms <= 0.0:
            raise ValueError("max_adjustment_ms must be finite and positive")
        self._system_latency_ms = default_latency_ms
        self._baseline_hardware_offset_ms = 0.0
        self._adaptive_offset_ms = 0.0
        self._learning_rate = learning_rate
        self._max_offset_ms = max_offset_ms
        self._max_adjustment_ms = max_adjustment_ms
        self._sample_errors: List[float] = []
        self._last_consumed_hit_count: int = 0
        self._accepted_hit_count: int = 0

    @property
    def system_latency_ms(self) -> float:
        return self._system_latency_ms

    @property
    def baseline_hardware_offset_ms(self) -> float:
        return self._baseline_hardware_offset_ms

    @property
    def adaptive_offset_ms(self) -> float:
        return self._adaptive_offset_ms

    @property
    def total_lead_time_ms(self) -> float:
        """Total composite lead time before note hit window: system + hardware baseline + adaptive offset."""
        return self._system_latency_ms + self._baseline_hardware_offset_ms + self._adaptive_offset_ms

    def set_system_latency_ms(self, latency_ms: float) -> None:
        self._system_latency_ms = max(0.5, latency_ms)
        self._sync_to_store()

    def set_baseline_hardware_offset_ms(self, offset_ms: float) -> float:
        """Sets the fixed OS/hardware compensation baseline (e.g. 12.5ms for Windows SendInput)."""
        self._baseline_hardware_offset_ms = max(0.0, offset_ms)
        self._sync_to_store()
        return self.total_lead_time_ms

    def calibrate_for_bpm(self, bpm: float, is_memory_mode: Optional[bool] = None) -> float:
        """
        Dynamically tunes system latency based on beatmap tempo:
        - Memory mode (Tosu 0ms latency audio clock):
          Fast BPM (>175): 1.0ms
          Normal BPM (<=175): 2.0ms
        - Optics / Optical capture mode:
          Fast BPM (>175): 9.0ms
          Standard BPM (<=175): 12.0ms
        """
        if is_memory_mode is None:
            try:
                from src.gameplay.osu.integrations.tosu_client import tosu_client
                is_memory_mode = tosu_client.is_connected
            except Exception:
                is_memory_mode = False

        if is_memory_mode:
            if bpm > 175.0:
                self._system_latency_ms = 1.0
            else:
                self._system_latency_ms = 2.0
        else:
            if bpm > 175.0:
                self._system_latency_ms = 9.0
            else:
                self._system_latency_ms = 12.0
        self._sync_to_store()
        return self._system_latency_ms

    def consume_hit_errors(self, hit_errors: List[float]) -> float:
        """
        Consume a cumulative Tosu hitErrorArray once per new sample.

        Median/MAD rejection removes isolated errors even inside the 35ms
        validity window. The gain accounts for the number of retained samples,
        while dispersion and a step limit prevent noisy batches from jerking
        the dispatch deadline. Positive residuals increase the dispatch lead.
        Call reset_offset on a retry; array length alone cannot identify every
        possible replacement or a fixed-length rolling array.
        """
        if not hit_errors:
            self._last_consumed_hit_count = 0
            return self._adaptive_offset_ms

        # Detect array reset on song transition or rewind
        if len(hit_errors) < self._last_consumed_hit_count:
            self._last_consumed_hit_count = 0

        if len(hit_errors) <= self._last_consumed_hit_count:
            return self._adaptive_offset_ms

        new_samples = hit_errors[self._last_consumed_hit_count:]
        self._last_consumed_hit_count = len(hit_errors)

        valid_errors = [float(e) for e in new_samples if math.isfinite(e) and abs(e) <= 35.0]
        self._apply_feedback(valid_errors)
        return self._adaptive_offset_ms

    def _apply_feedback(self, errors: List[float]) -> None:
        """Robust bounded feedback shared by cumulative and single-hit callers."""
        if not errors:
            return

        center = median(errors)
        mad = median([abs(error - center) for error in errors])
        # A floor preserves normal quantization noise when MAD is zero.
        scale_ms = 1.4826 * mad
        rejection_radius_ms = max(3.0, 3.0 * scale_ms)
        retained = [error for error in errors if abs(error - center) <= rejection_radius_ms]
        residual_ms = sum(retained) / len(retained)
        self._sample_errors.extend(retained)
        self._sample_errors = self._sample_errors[-50:]

        # Fold per-hit gains into one batch gain. Cap evidence at eight hits
        # because a delayed telemetry packet is not eight fresh control cycles.
        remaining = 1.0
        for index in range(min(len(retained), 8)):
            if self._learning_rate == 0.12:
                rate = 0.28 if self._accepted_hit_count + index < 5 else 0.10
            else:
                rate = self._learning_rate
            remaining *= 1.0 - rate
        self._accepted_hit_count += len(retained)

        # Keep the converged offset instead of integrating sub-ms noise.
        if abs(residual_ms) <= 1.0:
            return

        reliability = min(1.0, 4.0 / max(4.0, scale_ms))
        adjustment = (1.0 - remaining) * reliability * residual_ms
        adjustment = max(-self._max_adjustment_ms, min(self._max_adjustment_ms, adjustment))
        self._adaptive_offset_ms = max(
            -self._max_offset_ms,
            min(self._max_offset_ms, self._adaptive_offset_ms + adjustment),
        )
        self._sync_to_store()

    def record_hit_sample(self, error_ms: float, confidence: float = 1.0) -> None:
        """Incorporate a trusted residual; positive means the hit was late."""
        if (
            not math.isfinite(confidence)
            or not 0.7 <= confidence <= 1.0
            or not math.isfinite(error_ms)
            or abs(error_ms) > 35.0
        ):
            return
        self._apply_feedback([float(error_ms)])

    def calculate_dispatch_time_ns(self, target_time_ms: float, timeline_anchor_ns: int) -> int:
        """
        Calculates exact monotonic nanosecond deadline to dispatch input.
        T_dispatch = Anchor + Target_time - (System_latency + Baseline_hardware + Adaptive_offset)
        """
        target_ns = timeline_anchor_ns + int(target_time_ms * 1_000_000)
        total_lead_ms = self.total_lead_time_ms
        lead_ns = int(total_lead_ms * 1_000_000)
        return target_ns - lead_ns

    def reset_offset(self, reset_baseline: bool = False) -> None:
        """Resets dynamic adaptive offset while safely preserving hardware baseline offset by default."""
        if reset_baseline:
            self._baseline_hardware_offset_ms = 0.0
        self._adaptive_offset_ms = 0.0
        self._sample_errors.clear()
        self._last_consumed_hit_count = 0
        self._accepted_hit_count = 0
        self._sync_to_store()

    def set_adaptive_offset_ms(self, offset_ms: float) -> float:
        """Sets the adaptive offset directly (clamped to max_offset_ms)."""
        self._adaptive_offset_ms = max(-self._max_offset_ms, min(self._max_offset_ms, offset_ms))
        self._sync_to_store()
        return self.total_lead_time_ms

    def adjust_offset(self, delta_ms: float) -> float:
        """Manually nudge timing offset (positive = hit earlier, negative = hit later)."""
        self._adaptive_offset_ms += delta_ms
        self._adaptive_offset_ms = max(-self._max_offset_ms, min(self._max_offset_ms, self._adaptive_offset_ms))
        self._sync_to_store()
        return self.total_lead_time_ms

    def _sync_to_store(self) -> None:
        state_store.mutate_domain(
            "timing",
            lambda curr: TimingState(
                monotonic_time_ns=clock.now_ns(),
                estimated_audio_time_ms=curr.estimated_audio_time_ms,
                system_latency_ms=self._system_latency_ms,
                adaptive_offset_ms=self._adaptive_offset_ms,
                updated_at_ns=clock.now_ns(),
            ),
            caller="timing_engine",
        )


timing_calibrator = AdaptiveTimingCalibrator()
