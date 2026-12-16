"""The offline entry point must never start the gameplay application."""

import json

import pytest

from src.gameplay.osu import cli


def test_simulation_output_is_repeatable_and_never_overwrites(tmp_path, capsys):
    path = tmp_path / "synthetic.json"
    args = ["simulate", "--seed", "11", "--notes", "12"]
    assert cli.main(args) == 0
    expected = json.loads(capsys.readouterr().out)
    assert expected["source"] == "simulated"
    assert cli.main([*args, "-o", str(path)]) == 0
    assert json.loads(path.read_text(encoding="utf-8")) == expected
    with pytest.raises(SystemExit) as exc:
        cli.main(["simulate", "--seed", "20", "-o", str(path)])
    assert exc.value.code == 2
    assert json.loads(path.read_text(encoding="utf-8")) == expected


@pytest.mark.parametrize("payload", ["[]", "{", '{"sessions": [{}, {}]}'])
def test_reject_invalid_or_ambiguous_summary(tmp_path, capsys, payload):
    path = tmp_path / "sessions.json"
    path.write_text(payload, encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        cli.main(["coach", str(path)])
    assert exc.value.code == 2
    assert "Traceback" not in capsys.readouterr().err
