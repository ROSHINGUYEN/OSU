"""Isolate persistent state before application modules are collected."""

import os
from tempfile import TemporaryDirectory

import pytest

# Configure storage before test imports initialize application singletons.
_storage = TemporaryDirectory(prefix="shiori-osu-tests-")
_previous_data_dir = os.environ.get("OSU_DATA_DIR")
_previous_test_env = os.environ.get("OSU_TEST_ENV")
os.environ["OSU_DATA_DIR"] = _storage.name
os.environ["OSU_TEST_ENV"] = "1"


@pytest.fixture(autouse=True)
def isolated_persistent_state(tmp_path, monkeypatch):
    """Each test gets fresh memory/policy files and restored class overrides."""
    from src.gameplay.osu.evaluation.game_memory import OsuGameMemory, osu_game_memory
    from src.gameplay.osu.evaluation.telemetry import telemetry_logger
    from src.gameplay.osu.evaluation.debug_logger import visual_debugger

    # Never start a real polling thread or launch a local Tosu binary in app tests.
    # Dedicated client tests construct independent clients with controlled transports.
    from src.gameplay.osu.integrations.tosu_client import tosu_client
    monkeypatch.setattr(tosu_client, "start", lambda *args, **kwargs: None)
    from src.gameplay.osu.timing.calibration import timing_calibrator
    timing_calibrator.reset_offset()
    monkeypatch.setenv("OSU_DATA_DIR", str(tmp_path))
    for name in ("memory_file", "profile_file", "skill_file"):
        monkeypatch.setattr(OsuGameMemory, name, OsuGameMemory.__dict__[name])
    osu_game_memory._profiles_cache = None
    osu_game_memory._skills_cache = None
    telemetry_logger.stop_session()
    monkeypatch.setattr(telemetry_logger, "output_dir", tmp_path / "osu_telemetry")
    telemetry_logger.output_dir.mkdir()
    monkeypatch.setattr(visual_debugger, "output_dir", str(tmp_path / "osu_debug"))
    yield
    telemetry_logger.stop_session()


def pytest_unconfigure(config):
    for key, previous in (("OSU_DATA_DIR", _previous_data_dir), ("OSU_TEST_ENV", _previous_test_env)):
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous
    _storage.cleanup()
