"""Compare paired synthetic endpoints offline, not gameplay or model accuracy.

    python -m src.gameplay.osu.evaluation.aim_preview --demo
    python -m src.gameplay.osu.evaluation.aim_preview samples.json

samples.json is a single array of points aligned at the same target instant:
[{"obj_id": "obj_1", "target": [100, 100], "ai": [103, 104], "rx": [100, 102]}]

AI and RX are fixture labels, not model calls. Positions must share the same
512 x 384 playfield, not screen pixels. Use null for missing cursor positions.
Schema-2 timing telemetry alone cannot supply these positions.
"""

import argparse
import json
from math import dist
from pathlib import Path
from statistics import median


_DEMO = [
    {"obj_id": "obj_1", "target": [100, 100], "ai": [103, 104], "rx": [100, 102]},
    {"obj_id": "obj_2", "target": [300, 150], "ai": [300, 150], "rx": [306, 158]},
    {"obj_id": "obj_3", "target": [224, 208], "ai": [225, 208], "rx": [224, 207]},
    {"obj_id": "obj_4", "target": [192, 240], "ai": None, "rx": [192, 240]},
]


def _point(value, label):
    if not isinstance(value, (tuple, list)) or len(value) != 2 or not all(
        type(v) in (int, float) and 0 <= v <= limit
        for v, limit in zip(value, (512, 384))
    ):
        raise ValueError(f"{label}: expected [x, y] inside the 512 x 384 playfield")
    return value


def _profile(errors, missing):
    ordered = sorted(errors)
    return {
        "missing": missing,
        "median_error_osu": median(ordered) if ordered else None,
        # Nearest rank: ceil(0.95 * n) - 1, with no extrapolation for small n.
        "p95_error_osu": ordered[(95 * len(ordered) - 1) // 100] if ordered else None,
    }


def compare_aim_samples(rows: list[dict]) -> dict:
    """Compute distances to shared targets. Only complete pairs enter either profile."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a non-empty JSON array of paired samples")
    seen = set()
    ai_errors, rx_errors = [], []
    ai_missing = rx_missing = 0
    closer = {"ai": 0, "rx": 0, "tie": 0}
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.keys() != {"obj_id", "target", "ai", "rx"}:
            raise ValueError(f"sample {i}: expected exactly obj_id, target, ai, rx")
        obj_id = row["obj_id"]
        if not isinstance(obj_id, str) or not obj_id.strip() or obj_id.strip() in seen:
            raise ValueError(f"sample {i}: invalid or duplicate obj_id")
        seen.add(obj_id.strip())
        target = _point(row["target"], f"sample {i} target")
        ai = None if row["ai"] is None else _point(row["ai"], f"sample {i} ai")
        rx = None if row["rx"] is None else _point(row["rx"], f"sample {i} rx")
        ai_missing += ai is None
        rx_missing += rx is None
        if ai is None or rx is None:
            continue
        a, r = dist(target, ai), dist(target, rx)
        ai_errors.append(a)
        rx_errors.append(r)
        closer["tie" if a == r else "ai" if a < r else "rx"] += 1
    return {
        "source": "offline_fixture",
        "verified": False,
        "note": "Offline synthetic coordinate comparison only; not live AI Aim or RX gameplay.",
        "samples": len(rows),
        "paired": len(ai_errors),
        "unpaired": len(rows) - len(ai_errors),
        "ai": _profile(ai_errors, ai_missing),
        "rx": _profile(rx_errors, rx_missing),
        "closer": closer,
    }


def _unique_keys(items):
    row = dict(items)
    if len(row) != len(items):
        raise ValueError("duplicate JSON field")
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", type=Path, nargs="?", help="JSON array of paired samples")
    parser.add_argument("--demo", action="store_true", help="use four synthetic samples")
    args = parser.parse_args(argv)
    if args.demo == (args.path is not None):
        parser.error("provide either samples.json or --demo")
    try:
        rows = _DEMO if args.demo else json.loads(
            args.path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_keys
        )
        report = compare_aim_samples(rows)
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, allow_nan=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
