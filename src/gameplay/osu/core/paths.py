"""Resolve mutable application data independently of the working directory."""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]


def resolve_data_path(relative_path: str) -> Path:
    """Honor an explicit data directory, including temporary test storage."""
    override = os.environ.get("OSU_DATA_DIR")
    directory = Path(override).expanduser() if override else PROJECT_ROOT / "data"
    if not directory.is_absolute():
        directory = PROJECT_ROOT / directory
    return directory / relative_path
