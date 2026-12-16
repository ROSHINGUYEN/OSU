import copy
import json
import subprocess
import sys

import pytest

from src.gameplay.osu.evaluation.aim_preview import compare_aim_samples, main


ROW = {"obj_id": "one", "target": [100, 100], "ai": [103, 104], "rx": [100, 102]}


def test_paired_metrics_ignore_unmatched_endpoints_on_both_sides():
    rows = [
        ROW,
        dict(ROW, obj_id="two", ai=[100, 100], rx=[106, 108]),
        dict(ROW, obj_id="three", ai=None, rx=[512, 384]),
        dict(ROW, obj_id="four", ai=[0, 0], rx=None),
        dict(ROW, obj_id="five", ai=None, rx=None),
    ]
    before = copy.deepcopy(rows)
    report = compare_aim_samples(rows)
    assert rows == before
    assert report == compare_aim_samples(rows[::-1])
    assert (report["samples"], report["paired"], report["unpaired"]) == (5, 2, 3)
    assert report["ai"] == {"median_error_osu": 2.5, "p95_error_osu": 5, "missing": 2}
    assert report["rx"] == {"median_error_osu": 6, "p95_error_osu": 10, "missing": 2}
    assert report["closer"] == {"ai": 1, "rx": 1, "tie": 0}


def test_no_overlap_is_not_zero_error():
    report = compare_aim_samples([dict(ROW, ai=None)])
    assert report["paired"] == 0
    for label in ("ai", "rx"):
        assert report[label]["median_error_osu"] is report[label]["p95_error_osu"] is None
    assert sum(report["closer"].values()) == 0


def test_nearest_rank_p95_and_ties():
    rows = [dict(ROW, obj_id=str(i), ai=[100 + i, 100], rx=[100, 100 - i]) for i in range(1, 21)]
    result = compare_aim_samples(rows)
    assert result["closer"]["tie"] == 20
    assert result["ai"]["p95_error_osu"] == result["rx"]["p95_error_osu"] == 19


@pytest.mark.parametrize("rows", [
    None, [], {}, [None], [{}], [ROW, dict(ROW, obj_id=" one ")],
    [dict(ROW, obj_id=" ")], [dict(ROW, target=None)], [dict(ROW, source="observed")],
    [dict(ROW, rx=[0, 385])], [dict(ROW, ai=[-1, 0])], [dict(ROW, ai=[True, 0])],
    [dict(ROW, target=[0, float("nan")])], [dict(ROW, rx=[float("inf"), 100], ai=None)],
    [dict(ROW, ai=[0, 1, 2])], [dict(ROW, rx="12")], [dict(ROW, ai=[513, 0])],
])
def test_reject_invalid_fixtures_even_if_missing_other_endpoint(rows):
    with pytest.raises(ValueError):
        compare_aim_samples(rows)


def test_cli_demo_offline():
    result = subprocess.run(
        [sys.executable, "-B", "-m", "src.gameplay.osu.evaluation.aim_preview", "--demo"],
        check=True, text=True, capture_output=True, timeout=20,
    )
    report = json.loads(result.stdout)
    assert report["verified"] is False and report["source"] == "offline_fixture"
    assert report["paired"] == 3 and report["unpaired"] == 1
    assert report["closer"] == {"ai": 1, "rx": 1, "tie": 1}


def test_cli_reads_bom_json_and_rejects_duplicates(tmp_path, capsys):
    path = tmp_path / "samples.json"
    path.write_text(json.dumps([ROW]), encoding="utf-8-sig")
    before = path.read_bytes()
    assert main([str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == compare_aim_samples([ROW])
    assert path.read_bytes() == before
    path.write_text('[{"ai":null,"ai":[0,0],"rx":null,"target":[0,0],"obj_id":"1"}]')
    for args in ([], ["--demo", str(path)], [str(path)]):
        with pytest.raises(SystemExit) as error:
            main(args)
        assert error.value.code == 2
        assert not capsys.readouterr().out
