"""No live Tosu server, Windows process, clock delay or game input required."""

import json
from unittest.mock import Mock, patch

import pytest

from src.gameplay.osu.integrations.tosu_client import TosuClient


def _response(status=200, **payload):
    response = Mock(status=status)
    response.read.return_value = json.dumps(payload).encode()
    return response


def _poll(client, responses, ticks):
    """Run an exact number of synchronous polls, including recovery attempts."""
    client._stop_event.clear()
    snapshots = []
    connection = Mock()
    connection.getresponse.side_effect = responses

    def next_tick(_delay):
        snapshots.append(client.get_snapshot())
        if len(snapshots) == ticks:
            client._stop_event.set()

    with patch("http.client.HTTPConnection", return_value=connection), patch("time.sleep", next_tick):
        client._poll_loop()
    return snapshots


@pytest.mark.parametrize("failure", [_response(503), TimeoutError(), _response(502)])
def test_bad_responses_expire_and_recover(failure):
    client = TosuClient()
    good = _response(menu={"state": 2}, gameplay={"time": 100, "accuracy": 96, "hitErrorArray": [2]})
    recovered = _response(menu={"state": 2}, gameplay={"time": 200})
    snapshots = _poll(client, [good] + [failure] * 6 + [recovered], 8)
    assert snapshots[0]["connected"] and snapshots[0]["accuracy"] == 96
    assert snapshots[5]["connected"]
    stale = snapshots[6]
    assert stale["stale"] and not stale["connected"] and not stale["is_playing"]
    assert stale["accuracy"] is None and stale["hit_errors"] == []
    assert snapshots[7]["connected"] and not snapshots[7]["stale"]
    assert snapshots[7]["hit_errors"] == [] and snapshots[7]["accuracy"] is None


def test_stalled_request_expires_without_waiting_for_another_response():
    client = TosuClient()
    with patch("time.monotonic_ns", return_value=0) as now:
        _poll(client, [_response(menu={"state": 2}, gameplay={"time": 500, "accuracy": 99})], 1)
        now.return_value = 1_000_000_001
        assert not client.is_connected
        snapshot = client.get_snapshot()
        assert snapshot["stale"] and not snapshot["is_playing"]
        assert snapshot["accuracy"] is None
    client.stop()
    assert not client.get_snapshot()["stale"]


@pytest.mark.parametrize("value", [None, False, "bad", -1, 110, float("nan"), float("inf")])
def test_invalid_or_missing_accuracy_has_no_observed_value(value):
    client = TosuClient()
    assert client.get_snapshot()["accuracy"] is None
    gameplay = {"hits": {"300": 1, "0": 1}, "gameMode": 0}
    if value is not None:
        gameplay["accuracy"] = value
    client._parse_payload({"gameplay": gameplay})
    assert client.get_snapshot()["accuracy"] is None
    assert not client.accuracy_available
    assert client.accuracy == 50.0  # Numeric fallback for legacy consumers only.
    client._parse_payload({"gameplay": {"accuracy": 0}})
    assert client.get_snapshot()["accuracy"] == 0.0 and client.accuracy_available


def test_empty_and_missing_error_arrays_clear_previous_samples():
    client = TosuClient()
    client._parse_payload({"gameplay": {"hits": {"hitErrorArray": [2, None, False, float("nan"), -4]}}})
    assert client.hit_errors == [2.0, -4.0]
    client._parse_payload({"gameplay": {"hitErrorArray": []}, "hitErrors": [20]})
    assert client.hit_errors == []
    client._parse_payload({"hitErrors": [3]})
    assert client.hit_errors == [3.0]
    client._parse_payload({"menu": {"state": 0}})
    assert client.hit_errors == []


def test_v2_precise_can_reset_errors_and_results_require_results_state():
    client = TosuClient(use_v2=True)
    playing = _response(state={"number": 2}, play={"time": 100, "hitErrorArray": [8]})
    precise = _response(currentTime=110, hitErrors=[])
    result = _response(state={"number": 7})
    first, second = _poll(client, [playing, precise, result], 2)
    assert first["hit_errors"] == [] and not first["is_results"]
    assert second["is_results"] and not second["is_playing"]
    client.stop()
    assert not client.is_results


def test_launcher_fallback_does_not_spawn_twice():
    client = TosuClient()
    with (
        patch("urllib.request.urlopen", side_effect=OSError),
        patch("pathlib.Path.is_file", autospec=True, side_effect=lambda path: path.parent.parent.name != "external"),
        patch("subprocess.Popen") as launch,
        patch("time.sleep"),
    ):
        launch.return_value.poll.return_value = None
        assert not client.ensure_tosu_running()
        assert not client.ensure_tosu_running()
        launch.assert_called_once()
        assert launch.call_args.kwargs["cwd"].endswith("tosu")
        assert "external" not in launch.call_args.kwargs["cwd"]
        client.stop()
        launch.return_value.terminate.assert_called_once()


def test_explicit_metadata_is_validated_copied_and_cleared():
    client = TosuClient()
    client._parse_payload({
        "gameVersion": "stable", "beatmap": {"md5": "AB" * 16},
        "play": {"mods": {"names": ["HD", "DT"], "rate": 1.5}},
    })
    state = client.get_snapshot()
    assert state["game_version"] == "stable" and state["map_hash"] == "ab" * 16
    assert state["mods"] == ["HD", "DT"] and state["rate"] == 1.5
    state["mods"].clear()
    assert client.mods == ["HD", "DT"]
    client._parse_payload({"gameplay": {"mods": {"str": "HDDT"}}})
    assert client.mods == ["HD", "DT"] and client.rate is None
    client._parse_payload({"gameplay": {"mods": {"str": "NM"}}})
    assert client.mods == []
    client._parse_payload({"menu": {"bm": {"md5": "invalid"}}, "gameplay": {"rate": float("nan")}})
    assert client.mods is None and client.rate is None and client.map_hash is None and client.game_version is None


def test_snapshot_requires_explicit_mode_and_current_failure():
    client = TosuClient()
    client._parse_payload({"play": {"mode": {"number": 0}, "failed": True}})
    snapshot = client.get_snapshot()
    assert snapshot["mode_available"] and snapshot["mode"] == "standard" and snapshot["is_failed"]
    client._parse_payload({"gameplay": {"gameMode": 3}})
    assert client.get_snapshot()["mode"] == "mania"
    for mode in (None, False, 7, "0"):
        client._parse_payload({"play": {"mode": mode}})
        snapshot = client.get_snapshot()
        assert not snapshot["mode_available"] and not snapshot["is_failed"]
