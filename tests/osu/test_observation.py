from unittest.mock import Mock

import pytest

from src.gameplay.osu.observation import Observer


def sample(**changes):
    return dict(dict(connected=True, mode="standard", mode_available=True, is_playing=True,
                     hits={"300": 25, "100": 0, "50": 0, "miss": 0}, time_ms=5000, max_combo=25,
                     beatmap_title="Example", hit_errors=[5.0] * 25, accuracy=100.0,
                     map_hash="a" * 32, mods=[], rate=1.0), **changes)


@pytest.mark.parametrize("manual,mods,expected", [(True, [], True), (False, [], False),
                                                 (True, ["RX"], False), (True, None, False)])
def test_observe(manual, mods, expected):
    memory = Mock()
    obs = Observer(memory, Mock(), manual)
    obs.feed(sample(mods=mods))
    result = obs.feed(sample(is_results=True, mods=mods))
    assert result["verified"] is expected
    assert obs.feed(sample(is_results=True, mods=mods)) is None
    memory.log_session.assert_called_once()


def test_disconnect_and_retry():
    memory = Mock()
    obs = Observer(memory, Mock(), True)
    obs.feed(sample())
    obs.feed(sample(time_ms=10))
    record = obs.feed(sample(stale=True))
    assert memory.log_session.call_count == 2
    assert record["result"] == "quit" and not record["verified"]


def test_observer_to_coaching(tmp_path):
    from src.gameplay.osu.evaluation.coaching import build_history_report
    from src.gameplay.osu.evaluation.game_memory import osu_game_memory
    from src.gameplay.osu.evaluation.telemetry import TelemetryLogger
    from src.gameplay.osu.evaluation.replay_report import read_replay_report

    obs = Observer(osu_game_memory, TelemetryLogger(str(tmp_path)), True)
    for _ in range(2):
        obs.feed(sample())
        obs.feed(sample(is_results=True))
    report = build_history_report(osu_game_memory.get_observed_history(limit=100))
    assert report["comparison"]["status"] == "ok", report
    for path in tmp_path.glob("session_*.jsonl"):
        assert read_replay_report(path)["sessions"][0]["source"] == "observed"
