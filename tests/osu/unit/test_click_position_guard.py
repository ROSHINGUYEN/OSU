"""Presses must use the intended hit position even after a missed aim move."""

import pytest

from src.gameplay.osu.input.action_model import ActionIntent, ActionType, InputStateStatus
from src.gameplay.osu.input.backends.mock_backend import MockInputBackend
from src.gameplay.osu.input.controller import CentralInputController


@pytest.fixture
def controller():
    controller = CentralInputController(backend=MockInputBackend())
    yield controller
    controller._worker_running = False
    controller._wake_event.set()
    controller._worker_thread.join(timeout=2)
    controller.emergency_release_all()


def press(action_type=ActionType.KEY_TAP, target="circle"):
    return ActionIntent("hit", action_type, 0, 10**20, target_id=target,
                        key="z", x=940, y=570, metadata={"requires_hit_position": True})


@pytest.mark.parametrize("action_type", [ActionType.KEY_TAP, ActionType.KEY_DOWN,
                                        ActionType.MOUSE_CLICK, ActionType.MOUSE_DOWN])
def test_press_repositions_cursor_before_down(controller, action_type):
    controller.backend.move_cursor(100, 100)
    assert controller.execute_action(press(action_type))
    events = controller.backend.history
    down = next(i for i, event in enumerate(events) if event[0] in ("key_down", "mouse_down"))
    assert events[down - 1][:2] == ("move", (940, 570))


def test_failed_aim_never_presses_at_wrong_location(controller, monkeypatch):
    monkeypatch.setattr(controller.backend, "move_cursor", lambda *args: False)
    action = press()
    assert not controller.execute_action(action)
    assert action.status == InputStateStatus.REJECTED
    assert not controller.backend.active_keys
    assert not controller.backend.history


def test_manual_aim_preserves_user_cursor(controller):
    controller.auto_aim_enabled = False
    assert controller.execute_action(press())
    assert all(event[0] != "move" for event in controller.backend.history)


def test_foreign_press_preserves_active_slider_position(controller):
    slider = press(ActionType.KEY_DOWN, "slider")
    slider.metadata["is_slider"] = True
    assert controller.execute_action(slider)
    controller.backend.history.clear()
    assert controller.execute_action(press())
    assert all(event[0] != "move" for event in controller.backend.history)
    assert "z" in controller.backend.active_keys


def test_planned_circle_and_slider_enable_hit_position_check():
    from src.gameplay.osu.beatmap.models import HitCircle, Slider
    from src.gameplay.osu.brains.standard_brain import StandardBrain
    from src.gameplay.osu.world.object_lifecycle import WorldObject

    brain = StandardBrain()
    for hit in (HitCircle(200, 180, 1000, 1),
                Slider(x=200, y=180, time_ms=1000, hit_type=2,
                       duration_ms=200, end_time_ms=1200)):
        brain.reset()
        actions = brain.plan_actions(900, [WorldObject("target", hit)], 1_000_000_000)
        down = next(a for a in actions if a.action_type in (ActionType.KEY_TAP, ActionType.KEY_DOWN))
        assert down.metadata["requires_hit_position"] is True
        assert (down.x, down.y) == brain.preprocessor.osu_to_screen(200, 180)
