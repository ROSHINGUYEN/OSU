"""Local dashboard contracts. No game process or external data required."""

import json

import pytest
from fastapi.testclient import TestClient

from src.gameplay.osu.api.routes import osu_app, osu_game_memory, tosu_client
from src.gameplay.osu.api.server import app


@pytest.fixture
def client(monkeypatch):
    def no_input(*args, **kwargs):
        pytest.fail("A reporting endpoint attempted to start gameplay")

    monkeypatch.setattr(osu_app, "start_session", no_input)
    monkeypatch.setattr(tosu_client, "get_snapshot", lambda: {"is_playing": False})
    return TestClient(app)


def _play(session_id, **updates):
    record = dict(
        schema_version=2, session_id=session_id, timestamp="2026-12-16T10:00:00Z",
        source="observed", provenance="observed", verified=True, result="pass",
        map_hash="a" * 32, mode="standard", mods=[], rate=1.0, accuracy=97.5,
        hits={"300": 20}, timing_errors=[12] * 20, map_file_path="private.osu",
    )
    return {**record, **updates}


def test_coaching_uses_verified_history_only(client):
    records = [
        _play("old", timing_errors=[16] * 20), _play("other", rate=1.5),
        _play("recent"), _play("legacy", schema_version=1),
        _play("assisted", verified=False), _play("aborted", result="quit"),
        _play("fake", source="simulated", provenance="simulated"),
    ]
    path = osu_game_memory.memory_file
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    response = client.get("/api/osu/coaching?limit=1")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["source"] == "observed"
    assert [row["session_id"] for row in data["history"]] == ["recent"]
    assert data["report"]["comparison"]["session_id"] == "old"
    assert data["report"]["comparison"]["delta"]["mae_ms"] == -4
    assert "timing_errors" not in response.text and "private.osu" not in response.text


def test_hide_coaching_during_gameplay(client, monkeypatch):
    monkeypatch.setattr(tosu_client, "get_snapshot", lambda: {"is_playing": True})
    monkeypatch.setattr(osu_game_memory, "get_observed_history", lambda **kwargs: pytest.fail("read while playing"))
    body = client.get("/api/osu/coaching").json()
    assert body["status"] == "playing" and not body["history"] and body["report"] is None


def test_simulation_repeatable_and_separate(client):
    before = client.get("/api/osu/coaching").json()
    assert before["status"] == "empty" and before["report"]["status"] == "insufficient_data"
    config = {"seed": 0, "notes": 20, "interrupt_at": 4}
    first = client.post("/api/osu/simulation", json=config).json()
    assert first == client.post("/api/osu/simulation", json=config).json()
    assert first["source"] == "simulated" and "events" not in first
    assert first["metrics"]["processed_notes"] == 4 and first["metrics"]["interrupted"]
    assert client.get("/api/osu/coaching").json() == before
    assert not osu_game_memory.memory_file.exists()


@pytest.mark.parametrize("config", [
    {"path": "foo.osu"}, {"seed": True}, {"seed": -1}, {"notes": 0}, {"notes": 501},
    {"notes": 20, "interrupt_at": 20}, {"command": "play"},
])
def test_simulation_rejects_invalid_config(client, config):
    assert client.post("/api/osu/simulation", json=config).status_code == 422


def test_dashboard_local_only_and_bounded(client):
    assert client.get("/api/osu/coaching?limit=21").status_code == 422
    assert client.get("/api/osu/coaching?limit=0").status_code == 422
    response = client.get("/api/osu/coaching", headers={"Origin": "https://example.org"})
    assert "access-control-allow-origin" not in response.headers
    html = client.get("/api/osu/view").text
    assert 'id="observed-history"' in html and 'id="demo-metrics"' in html
    assert "innerHTML" not in html
