"""One-shot status from a local JSON export; no live controller."""

import argparse
import json
from pathlib import Path

from .observe_readonly import snapshot_status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-only", action="store_true", required=True,
                        help="report from an explicitly supplied snapshot, without writing history")
    parser.add_argument("--snapshot", type=Path, metavar="FILE", help="local .json export")
    args = parser.parse_args(argv)
    print(json.dumps(snapshot_status(args.snapshot), allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
