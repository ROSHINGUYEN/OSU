"""Deterministic input/telemetry endurance run without operating-system input."""

import os
import random
import time

import pytest

from src.gameplay.osu.core.clock import clock
from src.gameplay.osu.evaluation.telemetry import TelemetryLogger
from src.gameplay.osu.input.action_model import ActionIntent, ActionType, CursorOwnerState
from src.gameplay.osu.input.backends.mock_backend import MockInputBackend
from src.gameplay.osu.input.controller import CentralInputController
from src.gameplay.osu.input.queue import CentralInputQueue


@pytest.mark.soak
def test_click_queue_and_session_endurance(tmp_path):
    """Check every down edge after delayed dispatch and keep storage bounded."""
    rng = random.Random(20261114)
    backend = MockInputBackend()
    controller = CentralInputController(backend=backend)
    # Drive release explicitly so the simulation does not depend on OS scheduling.
    controller._worker_running = False
    controller._wake_event.set()
    controller._worker_thread.join(timeout=2)
    queue = CentralInputQueue(max_size=16)
    telemetry = TelemetryLogger(str(tmp_path / "telemetry"), max_retained_sessions=3)
    duration = max(0.0, float(os.environ.get("OSU_SOAK_SECONDS", "0")))
    started = time.perf_counter()
    cycle = 0
    try:
        while cycle < 10_000 or time.perf_counter() - started < duration:
            if cycle % 1000 == 0:
                telemetry.start_session(f"soak_{cycle // 1000:06d}")
            target = (rng.randrange(400, 1500), rng.randrange(200, 850))
            hit_ns = clock.now_ns()
            target_id = f"note_{cycle}"
            actions = [
                ActionIntent(f"{target_id}_aim", ActionType.MOUSE_MOVE, hit_ns - 8_000_000,
                             hit_ns + 100_000_000, target_id=target_id, x=target[0], y=target[1],
                             cursor_owner=CursorOwnerState.CIRCLE_TARGET),
                ActionIntent(f"{target_id}_hit", ActionType.KEY_TAP, hit_ns, hit_ns + 100_000_000,
                             target_id=target_id, x=target[0], y=target[1],
                             key="z" if cycle % 2 == 0 else "x",
                             metadata={"requires_hit_position": True}),
            ]
            assert queue.push_group(actions)
            assert not queue.push_group(actions)
            now_ns = hit_ns + rng.randrange(0, 30_000_000)
            while (action := queue.pop_due(now_ns)) is not None:
                if action.action_type == ActionType.KEY_TAP:
                    # Reproduce drift after the aim waypoint was sent.
                    backend.move_cursor(target[0] + 120, target[1] - 80)
                assert controller.execute_action(action)
            downs = [i for i, event in enumerate(backend.history) if event[0] == "key_down"]
            assert len(downs) == 1
            assert backend.history[downs[0] - 1][:2] == ("move", target)
            assert len(queue) == 0
            controller.emergency_release_all()
            assert not backend.active_keys
            assert not controller._release_heap
            backend.history.clear()
            telemetry.log_event("verified_hit", {"cycle": cycle, "target": target})
            if cycle % 100 == 0:
                recent = telemetry.get_recent_events(5)
                assert recent[-1]["payload"]["cycle"] == cycle
                assert len(recent) <= 5
                assert len(list(telemetry.output_dir.glob("*.jsonl"))) <= 3
            cycle += 1
    finally:
        telemetry.stop_session()
        controller.emergency_release_all()
    elapsed = time.perf_counter() - started
    print(f"\nEndurance: {cycle:,} verified clicks, {elapsed:.2f}s, retained sessions <= 3")
