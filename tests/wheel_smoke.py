"""Build locally and exercise the installed console command in an empty venv."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import venv

ROOT = Path(__file__).resolve().parents[1]


def smoke_test(work: Path) -> None:
    source = work / "source"
    shutil.copytree(ROOT / "src", source / "src", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("pyproject.toml", "README.md"):
        shutil.copy2(ROOT / name, source)
    env = os.environ.copy()
    for name in ("PYTHONPATH", "PYTHONHOME", "OSU_TEST_ENV", "PYTEST_CURRENT_TEST"):
        env.pop(name, None)
    env.update(PYTHONUTF8="1", OSU_DATA_DIR=str(work / "state"), PIP_NO_INDEX="1")

    def run(*cmd):
        return subprocess.run(cmd, cwd=work, env=env, check=True, stdout=subprocess.PIPE,
                              text=True, encoding="utf-8", timeout=120)

    pip = (sys.executable, "-I", "-m", "pip")
    run(*pip, "wheel", "--no-deps", "--no-build-isolation", "--no-index", str(source))
    wheel, = work.glob("shiori_osu_player-*.whl")
    target = work / "installed"
    venv.create(target, with_pip=False)
    bin_dir = target / ("Scripts" if os.name == "nt" else "bin")
    python = bin_dir / ("python.exe" if os.name == "nt" else "python")
    cli = bin_dir / ("shiori-osu.exe" if os.name == "nt" else "shiori-osu")
    run(*pip, "--python", python, "install", "--no-deps", "--no-index", wheel)
    run(python, "-I", "-c",
        "from importlib.resources import files; "
        "assert files('src.gameplay.osu').joinpath('api/templates/dashboard.html').is_file()")
    version = run(cli, "--version").stdout.strip().split()[-1]
    assert version == wheel.name.split("-")[1]
    args = (cli, "simulate", "--seed", "17", "--notes", "8")
    first = run(*args).stdout
    assert json.loads(first)["source"] == "simulated"
    assert run(*args).stdout == first
    assert json.loads(run(cli, "benchmark", "--notes", "8", "--runs", "2").stdout)
    events = work / "sample.jsonl"
    session = work / "summary.json"
    run(*args, "-o", events)
    run(cli, "replay", events, "-o", session)
    replay, = json.loads(session.read_text(encoding="utf-8"))["sessions"]
    assert replay["session_id"] == json.loads(first)["session_id"]
    assert replay["source"] == "simulated" and replay["verified"] is False
    assert json.loads(run(cli, "coach", session).stdout)["status"] != "ok"
    assert not (work / "state").exists(), "the offline CLI created runtime state"
    print(f"{wheel.name}: installed CLI, dashboard, simulation, benchmark, coaching and replay checks passed")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="shiori-wheel-") as temp:
        smoke_test(Path(temp))
