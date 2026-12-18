"""Regression tests for Priorities 2, 3, and 4 updates."""

from __future__ import annotations

import ctypes
import lzma
import struct
import time
from types import SimpleNamespace
from unittest.mock import Mock

from src.gameplay.osu.beatmap.parser import BeatmapParser
from src.gameplay.osu.evaluation.aim_preview import compare_aim_samples
from src.gameplay.osu.evaluation.osr_parser import (
    analyze_osr_against_beatmap,
    decode_mods_bitmask,
    parse_osr_bytes,
)
from src.gameplay.osu.input.action_model import ActionIntent, ActionType
from src.gameplay.osu.input.backends.mock_backend import MockInputBackend
from src.gameplay.osu.input.backends.win32_sendinput import Win32SendInputBackend
from src.gameplay.osu.input.controller import CentralInputController
from src.gameplay.osu.integrations.tosu_client import TosuClient
from src.gameplay.osu.observation import Observer


def _pack_osr_str(text: str) -> bytes:
    if not text:
        return b"\x00"
    raw = text.encode("utf-8")
    length = len(raw)
    uleb = bytearray()
    while True:
        byte = length & 0x7F
        length >>= 7
        if length:
            uleb.append(byte | 0x80)
        else:
            uleb.append(byte)
            break
    return b"\x0b" + bytes(uleb) + raw


def _build_osr_bytes(
    *,
    mode: int = 0,
    mods_mask: int = (1 << 3) | (1 << 6),  # HD + DT
    frames_text: str = "1000|100|100|1,500|200|150|2,-12345|0|0|1234",
) -> bytes:
    compressed = lzma.compress(frames_text.encode("ascii"), format=lzma.FORMAT_ALONE)
    parts = [
        struct.pack("<Bi", mode, 20260101),
        _pack_osr_str("a" * 32),
        _pack_osr_str("ShioriTester"),
        _pack_osr_str("b" * 32),
        struct.pack("<HHHHHH", 100, 5, 1, 20, 2, 0),
        struct.pack("<iHBi", 1_000_000, 106, 1, mods_mask),
        _pack_osr_str(""),
        struct.pack("<q", 639000000000000000),
        struct.pack("<i", len(compressed)),
        compressed,
        struct.pack("<q", 987654321),
    ]
    return b"".join(parts)


def test_tosu_preserves_map_file_path_on_partial_packet_for_same_map():
    client = TosuClient()
    client._parse_payload({
        "state": {"number": 2},
        "beatmap": {"id": 42, "artist": "A", "title": "B", "version": "Hard"},
        "folders": {"songs": "C:/osu/Songs", "beatmap": "42 A - B"},
        "files": {"beatmap": "map.osu"},
    })
    assert client.map_file_path and client.map_file_path.endswith("map.osu")

    # Partial packet for the same beatmap without folders/files keeps the resolved path.
    client._parse_payload({
        "state": {"number": 2},
        "beatmap": {"id": 42, "artist": "A", "title": "B", "version": "Hard"},
    })
    assert client.map_file_path and client.map_file_path.endswith("map.osu")

    # Switching beatmap clears the previous path.
    client._parse_payload({
        "state": {"number": 2},
        "beatmap": {"id": 99, "artist": "C", "title": "D", "version": "Insane"},
    })
    assert client.map_file_path is None


def test_beatmap_parser_handles_utf8_bom_and_bisect_slider_duration():
    osu_text = (
        "\ufeffosu file format v14\n"
        "[General]\nMode: 0\n"
        "[Difficulty]\nSliderMultiplier: 1.4\n"
        "[TimingPoints]\n0,500,4,1,0,100,1,0\n1000,-50,4,1,0,100,0,0\n"
        "[HitObjects]\n100,100,1000,1,0\n200,150,1500,2,0,L|340:150,1,140\n"
    )
    bm = BeatmapParser.parse_string(osu_text)
    assert len(bm.hit_objects) == 2
    assert abs(bm.hit_objects[1].duration_ms - 250.0) < 1e-6


def test_win32_backend_clears_pending_release_when_old_window_closes(monkeypatch):
    user32 = Mock()
    user32.GetSystemMetrics.return_value = 0
    user32.IsWindow.side_effect = lambda hwnd: hwnd == 201
    user32.IsIconic.return_value = False
    user32.GetForegroundWindow.return_value = 201
    user32.MapVirtualKeyW.return_value = 44
    user32.SendInput.return_value = 1
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=user32, winmm=Mock()), raising=False)

    backend = Win32SendInputBackend()
    backend.enable_deadman_switch = False
    monkeypatch.setattr(backend, "_get_osu_hwnd", lambda: 201)
    assert backend.key_down("z")

    # Focus lost -> release blocked
    user32.GetForegroundWindow.return_value = 999
    backend.release_all()
    assert backend.has_pending_release

    # Old window closes and a new osu! window opens (HWND 305)
    user32.IsWindow.side_effect = lambda hwnd: hwnd == 305
    user32.GetForegroundWindow.return_value = 305
    monkeypatch.setattr(backend, "_get_osu_hwnd", lambda: 305)
    assert backend.key_down("x")
    assert not backend.has_pending_release


def test_controller_allows_hybrid_tap_during_human_cursor_override():
    backend = MockInputBackend()
    backend._human_override_until_s = time.time() + 1.0
    backend.move_cursor = lambda *args: False  # Simulate Deadman's Switch yield
    ctrl = CentralInputController(backend=backend)
    try:
        action = ActionIntent(
            "hit_1",
            ActionType.KEY_TAP,
            0,
            10**20,
            target_id="obj_1",
            key="z",
            x=400,
            y=300,
            metadata={"requires_hit_position": True},
        )
        assert ctrl.execute_action(action) is True
        assert any(ev[0] == "key_down" and ev[1] == "z" for ev in backend.history)
    finally:
        ctrl._worker_running = False
        ctrl._wake_event.set()
        ctrl._worker_thread.join(timeout=2)


def test_observer_records_timing_timestamps():
    memory = Mock()
    memory.log_session.return_value = True
    telemetry = Mock()
    obs = Observer(memory, telemetry, manual=True)
    base = dict(
        connected=True,
        mode="standard",
        mode_available=True,
        is_playing=True,
        hits={"300": 1, "100": 0, "50": 0, "miss": 0},
        time_ms=1000,
        max_combo=1,
        beatmap_title="Test",
        hit_errors=[2.0],
        accuracy=100.0,
        map_hash="a" * 32,
        mods=[],
        rate=1.0,
    )
    obs.feed(base)
    obs.feed(dict(base, time_ms=2500, hits={"300": 2, "100": 0, "50": 0, "miss": 0}, hit_errors=[2.0, -4.0]))
    rec = obs.feed(dict(base, is_results=True, time_ms=3000, hits={"300": 2, "100": 0, "50": 0, "miss": 0}, hit_errors=[2.0, -4.0]))
    assert rec["timing_timestamps_ms"] == [1000.0, 2500.0]


def test_aim_preview_includes_offline_note():
    report = compare_aim_samples([{"obj_id": "1", "target": [100, 100], "ai": [100, 100], "rx": [101, 100]}])
    assert "offline" in report["note"].lower()


def test_osr_parser_and_beatmap_aim_analysis():
    mods, rate = decode_mods_bitmask((1 << 3) | (1 << 6) | (1 << 9))  # HD + DT + NC
    assert mods == ["HD", "NC"] and rate == 1.5

    replay = parse_osr_bytes(_build_osr_bytes())
    assert replay.mode == "standard"
    assert replay.player_name == "ShioriTester"
    assert replay.mods == ["HD", "DT"] and replay.rate == 1.5
    assert replay.max_combo == 106 and replay.perfect is True
    assert len(replay.cursor_frames) == 2
    assert replay.cursor_frames[0].time_ms == 1000.0
    assert replay.cursor_frames[1].time_ms == 1500.0

    bm = BeatmapParser.parse_string(
        "osu file format v14\n[General]\nMode: 0\n[Difficulty]\nCircleSize: 4\n"
        "[HitObjects]\n100,100,1000,1,0\n203,154,1500,1,0\n"
    )
    analysis = analyze_osr_against_beatmap(replay, bm)
    assert analysis["objects_evaluated"] == 2
    assert analysis["within_circle_count"] == 2
    assert analysis["median_aim_error_osu"] == 2.5
    assert analysis["p95_aim_error_osu"] == 5.0
