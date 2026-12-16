"""Malformed .osu rows cannot poison otherwise usable offline beatmap data."""

from math import isfinite, isnan

import pytest

from src.gameplay.osu.beatmap import BeatmapLoader, BeatmapParser


BASE = """osu file format v14

[General]
Mode: 0
StackLeniency: 0.7

[Metadata]
Title: Parser regression
BeatmapID: 12345
{metadata}

[Difficulty]
ApproachRate: 8
SliderMultiplier: 1.4
{difficulty}

[TimingPoints]
-120,500,4,1,0,100,1,0
1000,-50,4,1,0,100,0,0
{timing}

[HitObjects]
64,64,1000,1,0
{object}
200,100,1500,2,0,L|340:100,1,140
256,192,3000,8,0,4000
"""


def _map(**updates):
    return BASE.format(**{"metadata": "", "difficulty": "", "timing": "", "object": "", **updates})


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "1e999"])
def test_bad_metadata_number_keeps_previous_value(value):
    assert BeatmapParser.parse_string(_map(metadata=f"BeatmapID: {value}")).metadata.beatmap_id == 12345


@pytest.mark.parametrize("line", ["ApproachRate: NaN", "SliderMultiplier: -inf", "SliderMultiplier: 0"])
def test_bad_difficulty_number_keeps_previous_value(line):
    beatmap = BeatmapParser.parse_string(_map(difficulty=line))
    assert beatmap.difficulty.approach_rate == 8
    assert beatmap.difficulty.slider_multiplier == 1.4
    assert beatmap.hit_objects[1].duration_ms == pytest.approx(250)


@pytest.mark.parametrize("line", [
    "nan,1200,4,1,0,100,1,0",
    "1100,inf,4,1,0,100,1,0",
    "1100,nan,4,1,0,100,1,0",
    "1100,0,4,1,0,100,1,0",
    "1100,-500,4,1,0,100,1,0",
    "1100,-inf,4,1,0,100,0,0",
])
def test_bad_timing_row_does_not_override_valid_bpm_or_sv(line):
    beatmap = BeatmapParser.parse_string(_map(timing=line))
    assert [t.time_ms for t in beatmap.timing_points] == [-120, 1000]
    assert beatmap.hit_objects[1].duration_ms == pytest.approx(250)


@pytest.mark.parametrize("line", [
    "128,64,nan,1,0",
    "128,64,inf,1,0",
    "128,-inf,1100,1,0",
    "128,64,1100,-1,0",
    "128,64,1100,2,0,L|nan:64,1,140",
    "128,64,1100,2,0,L|228:64,1,inf",
    "128,64,1100,2,0,L|228:64,0,140",
    "128,64,1100,8,0,inf",
    "128,64,1100,8,0,1000",
    "128,64,1100,2,0,L|228:64,999,1e308",
])
def test_bad_object_row_does_not_corrupt_timeline(tmp_path, line):
    path = tmp_path / "numeric.osu"
    path.write_text(_map(object=line), encoding="utf-8")
    beatmap, timeline = BeatmapLoader.load_from_file(str(path), use_cache=False)
    assert [obj.time_ms for obj in beatmap.hit_objects] == [1000, 1500, 3000]
    assert timeline.total_objects == 3 and timeline.end_time_ms == 4000
    assert timeline.get_next_object(1050).time_ms == 1500
    assert all(isfinite(obj.x) and isfinite(obj.y) for obj in beatmap.hit_objects)


def test_legacy_inherited_nan_beat_length_retains_neutral_slider_velocity():
    beatmap = BeatmapParser.parse_string(_map(timing="1100,NaN,4,1,0,100,0,0"))
    last = beatmap.timing_points[-1]
    assert last.time_ms == 1100 and not last.uninherited
    assert isnan(last.beat_length) and last.sv_multiplier == 1
    assert beatmap.hit_objects[1].duration_ms == pytest.approx(500)
