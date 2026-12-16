"""Offline command line. Import only the selected analysis path."""

import argparse
import json
from pathlib import Path

from . import __version__


def _summary(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    # Accept one session returned by 'replay', or a standalone summary.
    if "sessions" in data:
        sessions = data["sessions"]
        if not isinstance(sessions, list) or len(sessions) != 1 or not isinstance(sessions[0], dict):
            raise ValueError(f"{path}: select exactly one session for coaching")
        return sessions[0]
    return data


def _run(args: argparse.Namespace) -> dict:
    if args.command == "replay":
        from .evaluation.replay_report import read_replay_report

        return read_replay_report(args.path)
    if args.command == "coach":
        from .evaluation.coaching import build_coaching_report

        previous = _summary(args.previous) if args.previous else None
        return build_coaching_report(_summary(args.path), previous)

    from .offline_simulation import benchmark_simulation, simulate_session

    options = {
        key: value
        for key, value in vars(args).items()
        if key not in {"command", "output"} and value is not None
    }
    if args.command == "benchmark":
        return benchmark_simulation(**options)
    return simulate_session(**options)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shiori-osu", description="Offline analysis and simulation")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    output = argparse.ArgumentParser(add_help=False)
    output.add_argument("-o", "--output", type=Path, help="create a UTF-8 JSON file (default: stdout)")
    replay = commands.add_parser("replay", parents=[output], help="validate local JSONL telemetry")
    replay.add_argument("path", type=Path)
    coach = commands.add_parser("coach", parents=[output], help="analyse one session summary")
    coach.add_argument("path", type=Path)
    coach.add_argument("--previous", type=Path, help="earlier session summary JSON")
    for name, description in (("simulate", "generate synthetic data"), ("benchmark", "time simulations")):
        cmd = commands.add_parser(name, parents=[output], help=description)
        if name == "simulate":
            cmd.epilog = "Use -o session.jsonl for a telemetry file readable by replay."
        cmd.add_argument("--seed", type=int)
        cmd.add_argument("--notes", type=int)
        cmd.add_argument("--interval-ms", type=int,
                         help="target interval, 1-60000 ms (default 250); must exceed early + late")
        cmd.add_argument("--jump-distance-osu", type=float,
                         help="fixed jump, 0-640 playfield units; reports required speed, not cursor data")
        cmd.add_argument("--early-ms", type=float)
        cmd.add_argument("--late-ms", type=float)
        cmd.add_argument("--miss-rate", type=float)
        cmd.add_argument("--missing-rate", type=float)
        cmd.add_argument("--interrupt-at", type=int)
        if name == "benchmark":
            cmd.add_argument("--runs", type=int)
    args = parser.parse_args(argv)
    try:
        report = _run(args)
        if args.command == "simulate" and args.output and args.output.suffix.lower() == ".jsonl":
            payload = "".join(json.dumps(event, allow_nan=False) + "\n" for event in report["events"])
        else:
            payload = json.dumps(report, allow_nan=False, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
        else:
            print(payload, end="")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
