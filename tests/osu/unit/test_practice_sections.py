"""Offline, generated fixtures only. No game, network or stored play history."""

from copy import deepcopy
import json

import pytest

from src.gameplay.osu import cli
from src.gameplay.osu.evaluation.coaching import build_coaching_report, build_history_report


def _play(sid, counts=(3, 4, 5, 3)):
    rows = [
        dict(obj_id=f"{block}:{note}", time_ms=block * 10_000 + note * 200,
             result="100", source="observed", delta_ms=-40 if note < count else 2)
        for block, count in enumerate(counts) for note in range(5)
    ]
    return dict(schema_version=2, session_id=sid, source="observed", provenance="observed",
                verified=True, result="pass", mode="standard", map_hash="a" * 32,
                mods=[], rate=1.0, timeline=rows, timing_errors=[r["delta_ms"] for r in rows])


def test_sections_are_ranked_bounded_and_do_not_modify_history():
    plays = [_play("new"), _play("old", (3, 3, 5, 3))]
    original = deepcopy(plays)
    sections = build_history_report(plays)["practice_sections"]
    assert plays == original
    assert [s["start_ms"] for s in sections] == [20_000, 10_000, 0]
    assert all(s["end_ms"] == s["start_ms"] + 800 for s in sections)
    assert all(s["session_count"] == 2 and s["matched_hits"] == 5 and s["reason"] for s in sections)
    assert sections[1]["current_large_errors"] == 4
    assert sections[1]["previous_large_errors"] == 3
    json.dumps(sections, allow_nan=False)


@pytest.mark.parametrize("patch", [
    {"session_id": "new"}, {"map_hash": "b" * 32}, {"mods": ["HD"]}, {"rate": 1.5},
    {"mode": "mania"}, {"verified": False}, {"source": "simulated"},
    {"provenance": "estimated"}, {"timeline": None}, {"schema_version": 1}, {"schema_version": 2.0},
])
def test_single_incomplete_or_incompatible_plays_have_no_sections(patch):
    current = _play("new")
    assert build_coaching_report(current)["practice_sections"] == []
    prior = {**_play("old"), **patch}
    assert build_coaching_report(current, prior)["practice_sections"] == []


@pytest.mark.parametrize("patch", [
    {"time_ms": None}, {"time_ms": -1}, {"time_ms": False}, {"time_ms": float("nan")},
    {"time_ms": 10_000}, {"delta_ms": -41}, {"delta_ms": True}, {"source": "estimated"},
    {"obj_id": None}, {"obj_id": "0:0"}, {"result": "miss"},
])
def test_no_section_from_unreliable_timeline(patch):
    current = _play("new")
    current["timeline"][1].update(patch)
    report = build_coaching_report(current, _play("old"))
    assert report["status"] == "ok" and report["practice_sections"] == []


def test_evidence_must_repeat_on_same_objects_and_positions():
    current, prior = _play("new"), _play("old", (3, 3, 2, 3))
    prior["timeline"][0]["obj_id"] = "unrelated"
    prior["timeline"][5]["time_ms"] += 10
    sections = build_coaching_report(current, prior)["practice_sections"]
    assert [s["start_ms"] for s in sections] == [30_000]


@pytest.mark.parametrize("mod", ["AT", " rx ", "aP", "CN", "Autoplay", " Relax ", "Autopilot", "Cinema"])
def test_explicit_assist_mods_do_not_produce_sections_even_with_observed_claim(mod):
    current, previous = _play("new"), _play("old")
    current["mods"] = previous["mods"] = [mod]
    assert build_coaching_report(current, previous)["practice_sections"] == []


@pytest.mark.parametrize("hits", [{}, {"100": 19}, {"100": True}, {"100": 20, "miss": -1}, None])
def test_sections_reject_contradictory_declared_hit_counts(hits):
    current = {**_play("new"), "hits": hits}
    assert build_coaching_report(current, _play("old"))["practice_sections"] == []


def test_compatible_non_assist_mods_and_unmatched_total_counts_are_allowed():
    current = {**_play("new"), "mods": [" hd "], "hits": {"100": 21, "miss": 1}}
    previous = {**_play("old"), "mods": ["HD"], "hits": {"100": 20}}
    assert len(build_coaching_report(current, previous)["practice_sections"]) == 3


def test_replay_to_coach_cli(tmp_path, capsys):
    def replay(sid):
        summary = _play(sid)
        rows = summary.pop("timeline")
        metadata = {key: summary[key] for key in ("source", "mode", "map_hash", "mods", "rate")}
        summary.update(timestamp="2026-12-16T00:00:00Z", accuracy=100 / 3,
                       hits={"300": 0, "100": 20, "50": 0, "miss": 0})
        events = [("session_started", {}), ("play_started", metadata)]
        events.extend(("hit_evaluated", row) for row in rows)
        events.extend([("play_summary", summary), ("session_ended", {})])
        raw, output = tmp_path / f"{sid}.jsonl", tmp_path / f"{sid}.json"
        raw.write_text("".join(json.dumps(dict(
            schema_version=2, session_id=sid, timestamp_ns=i, event_type=kind, payload=payload
        )) + "\n" for i, (kind, payload) in enumerate(events)), encoding="utf-8")
        assert cli.main(["replay", str(raw), "-o", str(output)]) == 0
        return str(output)

    assert cli.main(["coach", replay("new"), "--previous", replay("old")]) == 0
    assert len(json.loads(capsys.readouterr().out)["practice_sections"]) == 3
