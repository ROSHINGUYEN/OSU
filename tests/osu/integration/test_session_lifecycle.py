"""Play boundaries and persistence with no real input or external services."""

from unittest.mock import Mock

import src.gameplay.osu.app as runtime
from src.gameplay.osu.evaluation.feedback import FeedbackEvaluator
from src.gameplay.osu.evaluation.game_memory import OsuGameMemory
from src.gameplay.osu.evaluation.telemetry import TelemetryLogger
from src.gameplay.osu.integrations.tosu_client import TosuClient


def make_app(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "tosu_client", TosuClient())
    monkeypatch.setattr(runtime, "osu_discord_reporter", Mock())
    monkeypatch.setattr(runtime, "osu_vts_bridge", Mock())
    return runtime.OsuGameplayApp(
        capture=Mock(), planner=Mock(), queue=Mock(stale_rejected_count=0),
        controller=Mock(), feedback=FeedbackEvaluator(),
        telemetry=TelemetryLogger(output_dir=str(tmp_path)),
    )


def test_play_rotation_resets_feedback_and_retries_persistence(monkeypatch, tmp_path):
    app = make_app(monkeypatch, tmp_path)
    save = Mock(side_effect=[False, True, True])
    monkeypatch.setattr(runtime.osu_game_memory, "log_session", save)
    app.telemetry.start_session(app._session_id)
    try:
        app._begin_play("same-map")
        first = app._session_id
        app.feedback.record_tosu_hit_errors([10, -4])
        app._session_reset("gameplay-resume", reset_metrics=False)
        assert app.feedback.metrics.timing_errors_ms == [10, -4]
        assert first == app._session_id
        app._log_session_to_memory("pass")
        assert not app._session_result_logged
        app._log_session_to_memory("pass")
        app._log_session_to_memory("pass")
        assert save.call_count == 2
        app._begin_play("same-map")
        assert first != app._session_id == app.telemetry.session_id
        app.feedback.record_tosu_hit_errors([5, -7])
        assert app.feedback.metrics.timing_errors_ms == [5, -7]
        app._log_session_to_memory("fail")
        assert save.call_count == 3
        assert save.call_args.args[0]["session_id"] == app._session_id
    finally:
        app.telemetry.stop_session()


def test_early_stop_with_high_accuracy_is_quit(monkeypatch, tmp_path):
    app = make_app(monkeypatch, tmp_path)
    app._begin_play("song")
    app.feedback.metrics.count_300 = 25
    app.feedback.metrics.accuracy = 100
    app._actions_dispatched_total = 25
    save = Mock(return_value=True)
    monkeypatch.setattr(runtime.osu_game_memory, "log_session", save)
    app.stop()
    app.stop()
    save.assert_called_once()
    assert save.call_args.args[0]["result"] == "quit"


def test_memory_acknowledges_only_the_record_write(tmp_path, monkeypatch):
    memory = OsuGameMemory(str(tmp_path))
    record = {"diagnostics": {"source": "test"}, "result": "quit"}
    assert memory.log_session(record) is False
    memory = OsuGameMemory(str(tmp_path / "history.jsonl"))
    monkeypatch.setattr(memory, "update_beatmap_profile_kalman", Mock(side_effect=OSError("offline")))
    assert memory.log_session(record) is True
    assert len(memory.memory_file.read_text(encoding="utf-8").splitlines()) == 1
