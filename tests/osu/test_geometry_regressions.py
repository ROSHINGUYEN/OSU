"""Regression tests for slider geometry and offline timeline seeks."""

import pytest

from src.gameplay.osu.beatmap.models import BeatmapData, CurveType, HitCircle, HitObjectFlag, Slider, Spinner
from src.gameplay.osu.beatmap.timeline import HitObjectTimeline
from src.gameplay.osu.core.state_store import GameMode
from src.gameplay.osu.math.slider_curves import calculate_slider_path


@pytest.mark.parametrize("repeats, expected_tail", [(1, (200, 100)), (2, (0, 0))])
def test_linear_slider_keeps_corners(repeats, expected_tail):
    corners = [(100, 0), (100, 100), (200, 100)]
    slider = Slider(
        x=0, y=0, time_ms=0, hit_type=HitObjectFlag.SLIDER,
        curve_type=CurveType.LINEAR, curve_points=corners,
        pixel_length=300, repeat_count=repeats,
    )

    assert calculate_slider_path(slider) == [(0, 0), *corners]
    assert slider.end_position == expected_tail


@pytest.mark.parametrize("kind, flag", [(Slider, HitObjectFlag.SLIDER), (Spinner, HitObjectFlag.SPINNER)])
def test_long_object_survives_seek_and_overlaps(kind, flag):
    long = kind(x=0, y=0, time_ms=1000, hit_type=flag, end_time_ms=13000, duration_ms=12000)
    short = Slider(x=0, y=0, time_ms=2000, hit_type=HitObjectFlag.SLIDER, end_time_ms=3000, duration_ms=1000)
    circle = HitCircle(x=0, y=0, time_ms=12000, hit_type=HitObjectFlag.CIRCLE)
    timeline = HitObjectTimeline([circle, short, long])

    beatmap = BeatmapData(mode=GameMode.STANDARD, hit_objects=[long, short, circle])
    assert beatmap.end_time_ms == timeline.end_time_ms == 13000
    assert timeline.get_active_sliders_or_holds(999) == []
    assert timeline.get_active_sliders_or_holds(1000) == [long]
    assert timeline.get_active_sliders_or_holds(12000) == [long]
    assert timeline.get_active_sliders_or_holds(13000) == [long]
    assert timeline.get_active_sliders_or_holds(13001) == []
    assert timeline.get_active_sliders_or_holds(2500) == [long, short]
