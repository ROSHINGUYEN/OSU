"""Post-Alt+Tab input safeguards; all desktop/window calls here are mocked."""

import ctypes
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.gameplay.osu.app import OsuGameplayApp
from src.gameplay.osu.input.action_model import ActionIntent, ActionType
from src.gameplay.osu.input.backends.win32_sendinput import KEYEVENTF_KEYUP, MOUSEEVENTF_LEFTUP, Win32SendInputBackend
from src.gameplay.osu.input.queue import CentralInputQueue
from src.gameplay.osu.perception import capture

OSU = 201
OTHER = 202


@pytest.fixture
def harmless_input(monkeypatch):
    user32 = Mock()
    user32.OpenInputDesktop.return_value = 0
    user32.GetSystemMetrics.return_value = 0
    user32.IsWindow.return_value = True
    user32.IsIconic.return_value = False
    user32.GetForegroundWindow.return_value = OSU
    user32.MapVirtualKeyW.return_value = 44
    user32.SetCursorPos.return_value = True
    user32.SendInput.return_value = 1
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=user32, winmm=Mock()), raising=False)
    backend = Win32SendInputBackend()
    monkeypatch.setattr(backend, "_get_osu_hwnd", lambda: OSU)
    backend.enable_deadman_switch = False
    return backend, user32


@pytest.mark.parametrize(("foreground", "minimized", "is_window"), [
    (0, False, True),
    (OTHER, False, True),
    (OSU, True, True),
    (OSU, False, False),
])
def test_background_or_unknown_windows_never_receive_input(harmless_input, foreground, minimized, is_window):
    backend, user32 = harmless_input
    user32.GetForegroundWindow.return_value = foreground
    user32.IsIconic.return_value = minimized
    user32.IsWindow.return_value = is_window
    user32.GetWindowTextW.side_effect = AssertionError("must not trust window title")
    for result in (backend.move_cursor(100, 100), backend.mouse_down(), backend.key_down("z"),
                   backend.mouse_up(), backend.key_up("z")):
        assert not result
    backend.release_all()
    user32.SetCursorPos.assert_not_called()
    user32.SendInput.assert_not_called()
    user32.ShowWindow.assert_not_called()
    user32.SetForegroundWindow.assert_not_called()
    user32.GetWindowThreadProcessId.assert_not_called()


def test_capture_does_not_restore_minimized_game(harmless_input, monkeypatch):
    _, user32 = harmless_input
    monkeypatch.setattr(capture, "find_osu_window_hwnd", lambda: OSU)
    user32.IsIconic.return_value = True
    assert capture.find_osu_window_region() is None
    user32.ShowWindow.assert_not_called()
    user32.ClientToScreen.assert_not_called()


def test_win32_minimized_placement_without_isiconic_never_restores(harmless_input, monkeypatch):
    _, user32 = harmless_input
    monkeypatch.setattr(capture, "find_osu_window_hwnd", lambda: OSU)

    def placement(_hwnd, ptr):
        ptr._obj.showCmd = 2
        return True

    user32.GetWindowPlacement.side_effect = placement
    assert capture.find_osu_window_region() is None
    user32.ShowWindow.assert_not_called()


def test_late_focus_change_blocks_key_down_and_secondary_cursor_move(harmless_input):
    backend, user32 = harmless_input

    def switched_while_mapping(*_):
        user32.GetForegroundWindow.return_value = OTHER
        return 44

    user32.MapVirtualKeyW.side_effect = switched_while_mapping
    assert not backend.key_down("z")
    user32.SendInput.assert_not_called()
    user32.GetForegroundWindow.return_value = OSU

    def switched_after_first_move(*_):
        user32.GetForegroundWindow.return_value = OTHER
        return True

    user32.SetCursorPos.side_effect = switched_after_first_move
    assert not backend.move_cursor(100, 100)
    user32.SetCursorPos.assert_called_once()
    user32.SendInput.assert_not_called()


def test_pending_releases_wait_for_same_window_and_block_new_inputs(harmless_input):
    backend, user32 = harmless_input
    assert backend.key_down("z") and backend.mouse_down()
    user32.SendInput.reset_mock()
    user32.GetForegroundWindow.return_value = OTHER
    assert not backend.key_up("z") and not backend.mouse_up()
    backend.release_all()
    assert backend.has_pending_release
    assert not backend.key_down("x") and not backend.mouse_down("right")
    user32.SendInput.assert_not_called()

    # Re-entering the original game permits only the tracked releases first.
    user32.GetForegroundWindow.return_value = OSU
    assert not backend.key_down("x")
    backend.release_all()
    assert not backend.has_pending_release
    assert not backend.key_up("x") and not backend.mouse_up("right")
    assert user32.SendInput.call_count == 2
    key_up, mouse_up = (call.args[1]._obj for call in user32.SendInput.call_args_list)
    assert key_up.union.ki.dwFlags & KEYEVENTF_KEYUP
    assert mouse_up.union.mi.dwFlags == MOUSEEVENTF_LEFTUP


def test_owned_key_release_rechecks_foreground_after_key_mapping(harmless_input):
    backend, user32 = harmless_input
    assert backend.key_down("z")
    user32.SendInput.reset_mock()

    def switch(*_):
        user32.GetForegroundWindow.return_value = OTHER
        return 44

    user32.MapVirtualKeyW.side_effect = switch
    assert not backend.key_up("z")
    assert backend.has_pending_release
    user32.SendInput.assert_not_called()


def test_focus_lost_and_restored_drop_preexisting_plan(harmless_input):
    backend, user32 = harmless_input
    queue = CentralInputQueue()
    reset = Mock()
    app = SimpleNamespace(
        controller=SimpleNamespace(backend=backend, emergency_release_all=backend.release_all),
        queue=queue, planner=SimpleNamespace(reset=reset),
    )

    def queue_old():
        assert queue.push(ActionIntent("queued-key", ActionType.KEY_DOWN, 10, 100, key="z"))

    queue_old()
    user32.GetForegroundWindow.return_value = OTHER
    assert OsuGameplayApp._input_suspended_by_focus(app)
    assert len(queue) == 0
    queue_old()
    assert OsuGameplayApp._input_suspended_by_focus(app)
    assert len(queue) == 0
    queue_old()
    user32.GetForegroundWindow.return_value = OSU
    assert OsuGameplayApp._input_suspended_by_focus(app)
    assert len(queue) == 0 and reset.call_count == 2
    assert not OsuGameplayApp._input_suspended_by_focus(app)
    user32.SendInput.assert_not_called()
