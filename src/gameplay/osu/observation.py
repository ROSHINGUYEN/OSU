"""Read-only observer for manually played Standard sessions using an existing Tosu."""
import argparse
import math
import time
from datetime import datetime, timezone
from uuid import uuid4


class Observer:
    def __init__(self, memory, telemetry, manual=False):
        self.memory = memory
        self.telemetry = telemetry
        self.manual = manual
        self.last = None
        self._sample_times_ms: list[float | None] = []

    def _record_sample_times(self, snapshot) -> None:
        errors = snapshot.get("hit_errors") or []
        if not isinstance(errors, list):
            return
        if len(errors) < len(self._sample_times_ms):
            self._sample_times_ms = []
        raw_t = snapshot.get("time_ms")
        t_ms = float(raw_t) if type(raw_t) in (int, float) and math.isfinite(raw_t) else None
        while len(self._sample_times_ms) < len(errors):
            self._sample_times_ms.append(t_ms)

    def feed(self, snapshot):
        if not snapshot.get("connected") or snapshot.get("stale"):
            return self.finish("quit")
        if snapshot.get("mode") != "standard" or not snapshot.get("mode_available"):
            return self.finish("quit")
        if snapshot.get("is_results") or snapshot.get("is_failed"):
            if self.last and snapshot.get("map_hash") == self.last.get("map_hash"):
                if sum(snapshot["hits"].values()) >= sum(self.last["hits"].values()) and snapshot.get("hit_errors"):
                    self._record_sample_times(snapshot)
                    self.last = snapshot
                return self.finish("fail" if snapshot.get("is_failed") else "pass")
            return self.finish("quit")
        if not snapshot.get("is_playing"):
            return self.finish("quit")
        if self.last and (snapshot.get("map_hash") != self.last.get("map_hash")
                          or snapshot["time_ms"] + 250 < self.last["time_ms"]
                          or sum(snapshot["hits"].values()) < sum(self.last["hits"].values())):
            self.finish("quit")
        self._record_sample_times(snapshot)
        self.last = snapshot

    def finish(self, result):
        if self.last is None:
            return None
        snap = self.last
        errors = list(snap.get("hit_errors") or [])
        if not all(type(x) in (int, float) and math.isfinite(x) for x in errors):
            errors = []
        hits = snap["hits"]
        mods = snap.get("mods")
        manual = isinstance(mods, list) and not any(
            str(m).upper() in {"AT", "RX", "AP", "CN", "AUTOPLAY", "RELAX", "AUTOPILOT", "CINEMA"}
            for m in mods
        )
        verified = bool(self.manual and manual and result != "quit" and errors
                        and snap.get("accuracy") is not None and sum(hits.values()) > 0)
        sample_times = list(self._sample_times_ms[:len(errors)])
        while len(sample_times) < len(errors):
            sample_times.append(None)
        record = {k: snap.get(k) for k in ("map_hash", "mode", "mods", "rate", "game_version",
                                          "hits", "accuracy", "beatmap_title", "max_combo")}
        record.update(schema_version=2, session_id="observe_" + uuid4().hex,
                      timestamp=datetime.now(timezone.utc).isoformat(), result=result,
                      execution_mode="observe", provenance="observed", source="observed",
                      verified=verified, timing_errors=errors, timing_timestamps_ms=sample_times,
                      duration_s=max(0, snap["time_ms"] / 1000))
        if not self.memory.log_session(record):
            raise OSError("Cannot save observed session")
        self.last = None
        self._sample_times_ms = []
        self.telemetry.start_session(record["session_id"])
        try:
            self.telemetry.log_event("play_started", {k: record[k] for k in (
                "map_hash", "mode", "mods", "rate", "source", "game_version", "execution_mode")})
            for delta in errors:
                self.telemetry.log_event("timing_sample", {"source": "observed", "delta_ms": delta,
                                                          "time_ms": None})
            self.telemetry.log_event("play_summary", record)
        finally:
            self.telemetry.stop_session()
        return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--manual", action="store_true",
                      help="Confirm manual play without input assistance for coaching")
    mode.add_argument("--read-only", action="store_true",
                      help="report one local snapshot without connecting to the game or saving history")
    parser.add_argument("--snapshot", metavar="FILE", help="explicit local .json export for --read-only")
    args = parser.parse_args(argv)
    if args.snapshot is not None and not args.read_only:
        parser.error("--snapshot requires --read-only")
    if args.read_only:
        import json
        from pathlib import Path

        from .observe_readonly import snapshot_status

        path = Path(args.snapshot) if args.snapshot is not None else None
        print(json.dumps(snapshot_status(path), allow_nan=False))
        return 0

    from .evaluation.game_memory import osu_game_memory
    from .evaluation.telemetry import telemetry_logger
    from .integrations.tosu_client import TosuClient

    observer = Observer(osu_game_memory, telemetry_logger, args.manual)
    client = TosuClient()
    print("Observe only. Start Tosu separately. Ctrl+C to stop.")
    client.start(auto_launch=False)
    try:
        while True:
            record = observer.feed(client.get_snapshot())
            if record:
                print(record["session_id"], record["result"], "verified:", record["verified"])
            time.sleep(0.1)
    except KeyboardInterrupt:
        observer.finish("quit")
    finally:
        client.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
