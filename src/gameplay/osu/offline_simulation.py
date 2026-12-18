"""Deterministic, in-memory timing exercises. No gameplay or persistence imports."""

import hashlib
import json
import random
import statistics
import time
from datetime import datetime, timezone
from math import ceil


def _integer(name, value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")
    return value


def _number(name, value, high):
    if type(value) not in (int, float) or not 0 <= value <= high:
        raise ValueError(f"{name} must be a finite number from 0 to {high}")
    return float(value)


def simulate_session(*, seed=42, notes=100, early_ms=12, late_ms=12,
                     miss_rate=0.05, missing_rate=0.05, interrupt_at=None,
                     interval_ms=250, jump_distance_osu=None):
    """Generate a schema-v2 synthetic play. A missing sample hides timing only.

    Targets are interval_ms apart. Optional fixed jump distance (0 to 640,
    the 512 x 384 playfield diagonal) measures straight-line speed demand,
    not recorded cursor motion. Click cadence uses adjacent timed hits only.
    Judgement windows are illustrative, independent of game difficulty.
    """
    _integer("seed", seed, -(2**63), 2**63 - 1)
    _integer("notes", notes, 1, 10_000)
    count = notes if interrupt_at is None else _integer("interrupt_at", interrupt_at, 0, notes - 1)
    early_ms = _number("early_ms", early_ms, 120)
    late_ms = _number("late_ms", late_ms, 120)
    miss_rate = _number("miss_rate", miss_rate, 1)
    missing_rate = _number("missing_rate", missing_rate, 1)
    _integer("interval_ms", interval_ms, 1, 60_000)
    # Bound both edges at microsecond precision so rounded click timestamps
    # cannot tie, cross the next click, or extend past the play summary.
    window_us = ceil(early_ms * 1000) + ceil(late_ms * 1000)
    if interval_ms * 1000 <= window_us:
        raise ValueError("interval_ms must exceed early_ms + late_ms at microsecond precision")
    metadata = dict(generator_version=1, seed=seed, notes=notes, early_ms=early_ms, late_ms=late_ms,
                    miss_rate=miss_rate, missing_rate=missing_rate, interrupt_at=interrupt_at,
                    interval_ms=interval_ms, mode="standard", source="simulated", provenance="simulated",
                    map_hash=None, mods=[], rate=1.0, game_version=None, clock="virtual")
    if jump_distance_osu is not None:
        jump_distance_osu = _number("jump_distance_osu", jump_distance_osu, 640)
        metadata["jump_distance_osu"] = jump_distance_osu
    signature = json.dumps(metadata, sort_keys=True).encode()
    session_id = "sim_" + hashlib.sha256(signature).hexdigest()[:24]
    events = []

    def emit(kind, timestamp_ns, **payload):
        events.append(dict(schema_version=2, session_id=session_id, source="simulated",
                           timestamp_ns=timestamp_ns, event_type=kind,
                           payload={**payload, "source": "simulated"}))

    emit("session_started", 0, session_id=session_id, **metadata)
    emit("play_started", 1, **metadata)
    rng = random.Random(seed)
    hits = {"300": 0, "100": 0, "50": 0, "miss": 0}
    errors = []
    click_intervals_ms = []
    previous_click_ns = None
    combo = max_combo = missing = 0
    for i in range(count):
        target_ms = 500 + i * metadata["interval_ms"]
        offset = round(rng.uniform(-early_ms, late_ms), 3)
        missed = rng.random() < miss_rate
        hidden = rng.random() < missing_rate and not missed
        if missed:
            result = "MISS"
            combo = 0
        else:
            result = "300" if abs(offset) <= 30 else "100" if abs(offset) <= 80 else "50"
            combo += 1
            max_combo = max(max_combo, combo)
        hits[result.lower()] += 1
        missing += int(hidden)
        delta = None if missed or hidden else offset
        stamp_ns = round((target_ms + (delta or 0)) * 1_000_000)
        if delta is None:
            previous_click_ns = None  # Never bridge a miss or hidden timing sample.
        else:
            errors.append(delta)
            if previous_click_ns is not None:
                click_intervals_ms.append((stamp_ns - previous_click_ns) / 1_000_000)
            previous_click_ns = stamp_ns
        emit("hit_evaluated", stamp_ns,
             obj_id=f"obj_{i + 1}", time_ms=target_ms, result=result,
             delta_ms=delta, timing_missing=hidden)

    score = 300 * hits["300"] + 100 * hits["100"] + 50 * hits["50"]
    accuracy = score * 100 / (300 * count) if count else None
    n_intervals = len(click_intervals_ms)
    mean_interval = statistics.fmean(click_intervals_ms) if n_intervals else None
    required_speed = (jump_distance_osu * 1000 / interval_ms
                      if jump_distance_osu is not None and count >= 2 else None)
    metrics = dict(processed_notes=count, misses=hits["miss"], missing_samples=missing,
                   timing_samples=len(errors), early_count=sum(e < 0 for e in errors),
                   late_count=sum(e > 0 for e in errors), accuracy=accuracy,
                   mean_error_ms=statistics.fmean(errors) if errors else None,
                   unstable_rate=10 * statistics.stdev(errors) if len(errors) > 1 else None,
                   required_jump_speed_osu_per_s=required_speed,
                   click_interval_samples=n_intervals,
                   mean_click_interval_ms=mean_interval,
                   click_interval_stdev_ms=statistics.stdev(click_intervals_ms) if n_intervals > 1 else None,
                   click_rate_hz=1000 / mean_interval if mean_interval is not None else None,
                   max_combo=max_combo, interrupted=interrupt_at is not None)
    end_ms = 500 + count * metadata["interval_ms"]
    timestamp = datetime.fromtimestamp(end_ms / 1000, tz=timezone.utc).isoformat()
    emit("play_summary", end_ms * 1_000_000, **metadata, **metrics, schema_version=2,
         session_id=session_id, timestamp=timestamp, verified=False, hits=hits,
         timing_errors=errors, result="quit" if metrics["interrupted"] else "pass")
    emit("session_ended", end_ms * 1_000_000 + 1, total_events=len(events))
    return dict(source="simulated", session_id=session_id, metadata=metadata,
                metrics=metrics, events=events)


def benchmark_simulation(*, runs=10, **kwargs):
    """Measure only generation wall time, excluding result comparison and serialization."""
    _integer("runs", runs, 1, 100)
    durations = []
    reference = None
    for _ in range(runs):
        start = time.perf_counter_ns()
        session = simulate_session(**kwargs)
        durations.append((time.perf_counter_ns() - start) / 1_000_000)
        if reference is not None and session != reference:
            raise RuntimeError("Simulation produced inconsistent results")
        reference = session
    elapsed = sum(durations)
    total_notes = runs * reference["metrics"]["processed_notes"]
    return dict(source="simulated", runs=runs, session_id=reference["session_id"],
                metadata=reference["metadata"], metrics=reference["metrics"],
                median_ms=statistics.median(durations), min_ms=min(durations), max_ms=max(durations),
                total_ms=elapsed, notes_per_second=1000 * total_notes / elapsed if elapsed else None)
