"""Pure-stdlib osu! binary replay (.osr) parser and offline aim evaluator (P1b)."""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import lzma
from math import dist, isfinite
from pathlib import Path
from statistics import median
import struct
from typing import Any, Dict, List, Optional, Tuple

from src.gameplay.osu.beatmap.models import BeatmapData

_MODE_MAP = {0: "standard", 1: "taiko", 2: "catch", 3: "mania"}
_MOD_FLAGS: Tuple[Tuple[int, str], ...] = (
    (1 << 0, "NF"),
    (1 << 1, "EZ"),
    (1 << 2, "TD"),
    (1 << 3, "HD"),
    (1 << 4, "HR"),
    (1 << 5, "SD"),
    (1 << 6, "DT"),
    (1 << 7, "RX"),
    (1 << 8, "HT"),
    (1 << 9, "NC"),
    (1 << 10, "FL"),
    (1 << 11, "AT"),
    (1 << 12, "SO"),
    (1 << 13, "AP"),
    (1 << 14, "PF"),
)
_WINDOWS_TICKS_EPOCH = datetime(1, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class CursorFrame:
    time_ms: float
    x: float
    y: float
    keys: int


@dataclass
class OsrReplay:
    mode: str
    game_version: int
    map_hash: str
    player_name: str
    replay_hash: str
    hits: Dict[str, int]
    score: int
    max_combo: int
    perfect: bool
    mods: List[str]
    rate: float
    life_bar: str
    timestamp_utc: Optional[str]
    cursor_frames: List[CursorFrame] = field(default_factory=list)
    online_score_id: int = 0


def decode_mods_bitmask(mask: int) -> Tuple[List[str], float]:
    """Decode osu! mod bitmask into standard 2-letter names and playback rate."""
    mods = [name for bit, name in _MOD_FLAGS if mask & bit]
    if "NC" in mods and "DT" in mods:
        mods.remove("DT")
    if "PF" in mods and "SD" in mods:
        mods.remove("SD")
    if "NC" in mods or "DT" in mods:
        rate = 1.5
    elif "HT" in mods:
        rate = 0.75
    else:
        rate = 1.0
    return mods, rate


class _OsrReader:
    def __init__(self, data: bytes):
        self._data = data
        self._pos = 0

    def _read_exact(self, size: int) -> bytes:
        if self._pos + size > len(self._data):
            raise ValueError("Unexpected EOF while reading .osr replay")
        chunk = self._data[self._pos : self._pos + size]
        self._pos += size
        return chunk

    def byte(self) -> int:
        return struct.unpack("<B", self._read_exact(1))[0]

    def uint16(self) -> int:
        return struct.unpack("<H", self._read_exact(2))[0]

    def int32(self) -> int:
        return struct.unpack("<i", self._read_exact(4))[0]

    def int64(self) -> int:
        return struct.unpack("<q", self._read_exact(8))[0]

    def uleb128(self) -> int:
        result = 0
        shift = 0
        while True:
            b = self.byte()
            result |= (b & 0x7F) << shift
            if (b & 0x80) == 0:
                return result
            shift += 7
            if shift > 35:
                raise ValueError("Invalid ULEB128 length in .osr replay")

    def string(self) -> str:
        indicator = self.byte()
        if indicator == 0x00:
            return ""
        if indicator != 0x0B:
            raise ValueError(f"Unexpected .osr string indicator: 0x{indicator:02x}")
        length = self.uleb128()
        return self._read_exact(length).decode("utf-8", errors="replace")

    @property
    def remaining(self) -> int:
        return len(self._data) - self._pos


def _parse_cursor_frames(compressed: bytes) -> List[CursorFrame]:
    if not compressed:
        return []
    raw = lzma.decompress(compressed).decode("ascii", errors="ignore")
    frames: List[CursorFrame] = []
    elapsed_ms = 0.0
    for token in raw.split(","):
        if not token:
            continue
        parts = token.split("|")
        if len(parts) != 4:
            continue
        try:
            delta_ms = float(parts[0])
            x = float(parts[1])
            y = float(parts[2])
            keys = int(parts[3])
        except ValueError:
            continue
        if delta_ms == -12345.0:
            # Standard osu! RNG seed trailer frame
            continue
        if not (isfinite(delta_ms) and isfinite(x) and isfinite(y)):
            continue
        elapsed_ms += delta_ms
        frames.append(CursorFrame(time_ms=elapsed_ms, x=x, y=y, keys=keys))
    return frames


def parse_osr_bytes(data: bytes) -> OsrReplay:
    """Parse raw .osr replay bytes into a structured OsrReplay object."""
    r = _OsrReader(data)
    mode_id = r.byte()
    mode = _MODE_MAP.get(mode_id)
    if mode is None:
        raise ValueError(f"Unsupported osu! mode id in .osr: {mode_id}")

    game_version = r.int32()
    map_hash = r.string().strip().lower()
    player_name = r.string()
    replay_hash = r.string().strip().lower()

    hits = {
        "300": r.uint16(),
        "100": r.uint16(),
        "50": r.uint16(),
        "geki": r.uint16(),
        "katu": r.uint16(),
        "miss": r.uint16(),
    }
    score = r.int32()
    max_combo = r.uint16()
    perfect = r.byte() == 1
    mods_mask = r.int32()
    mods, rate = decode_mods_bitmask(mods_mask)
    life_bar = r.string()
    ticks = r.int64()

    timestamp_utc: Optional[str] = None
    if ticks > 0:
        try:
            dt = _WINDOWS_TICKS_EPOCH + timedelta(microseconds=ticks / 10.0)
            timestamp_utc = dt.isoformat()
        except OverflowError:
            timestamp_utc = None

    comp_len = r.int32()
    if comp_len < 0:
        raise ValueError("Negative compressed replay payload length")
    compressed = r._read_exact(comp_len) if comp_len > 0 else b""
    frames = _parse_cursor_frames(compressed)
    online_score_id = r.int64() if r.remaining >= 8 else 0

    return OsrReplay(
        mode=mode,
        game_version=game_version,
        map_hash=map_hash,
        player_name=player_name,
        replay_hash=replay_hash,
        hits=hits,
        score=score,
        max_combo=max_combo,
        perfect=perfect,
        mods=mods,
        rate=rate,
        life_bar=life_bar,
        timestamp_utc=timestamp_utc,
        cursor_frames=frames,
        online_score_id=online_score_id,
    )


def parse_osr_file(path: str | Path) -> OsrReplay:
    """Read and parse an osu! .osr replay file from disk."""
    return parse_osr_bytes(Path(path).read_bytes())


def _interpolate_cursor(frames: List[CursorFrame], times: List[float], target_ms: float) -> Optional[Tuple[float, float]]:
    if not frames:
        return None
    idx = bisect.bisect_left(times, target_ms)
    if idx == 0:
        return (frames[0].x, frames[0].y) if abs(frames[0].time_ms - target_ms) <= 100.0 else None
    if idx >= len(frames):
        return (frames[-1].x, frames[-1].y) if abs(frames[-1].time_ms - target_ms) <= 100.0 else None
    prev_f = frames[idx - 1]
    next_f = frames[idx]
    span = next_f.time_ms - prev_f.time_ms
    if span <= 0.0:
        return (next_f.x, next_f.y)
    t = (target_ms - prev_f.time_ms) / span
    return (prev_f.x + (next_f.x - prev_f.x) * t, prev_f.y + (next_f.y - prev_f.y) * t)


def analyze_osr_against_beatmap(replay: OsrReplay, beatmap: BeatmapData) -> Dict[str, Any]:
    """Compare real .osr cursor frames against beatmap HitObjects (offline analysis)."""
    if not replay.cursor_frames or not beatmap.hit_objects:
        return {
            "source": "osr_replay",
            "mode": replay.mode,
            "map_hash": replay.map_hash,
            "objects_evaluated": 0,
            "within_circle_count": 0,
            "median_aim_error_osu": None,
            "p95_aim_error_osu": None,
        }

    frames = sorted(replay.cursor_frames, key=lambda f: f.time_ms)
    times = [f.time_ms for f in frames]
    cs = float(getattr(beatmap.difficulty, "circle_size", 4.0) or 4.0)
    circle_radius = max(10.0, 54.4 - 4.48 * cs)

    errors: List[float] = []
    within = 0
    for obj in beatmap.hit_objects:
        pos = _interpolate_cursor(frames, times, obj.time_ms)
        if pos is None:
            continue
        err = dist((obj.x, obj.y), pos)
        errors.append(err)
        if err <= circle_radius:
            within += 1

    ordered = sorted(errors)
    p95 = ordered[(95 * len(ordered) - 1) // 100] if ordered else None
    return {
        "source": "osr_replay",
        "mode": replay.mode,
        "map_hash": replay.map_hash,
        "mods": list(replay.mods),
        "rate": replay.rate,
        "circle_radius_osu": round(circle_radius, 2),
        "objects_evaluated": len(errors),
        "within_circle_count": within,
        "median_aim_error_osu": round(median(ordered), 2) if ordered else None,
        "p95_aim_error_osu": round(p95, 2) if p95 is not None else None,
    }
