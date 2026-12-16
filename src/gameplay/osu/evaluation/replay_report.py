"""Validate completed schema-2 telemetry sessions offline, without starting the game."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
from math import isfinite
from pathlib import Path
import re
from statistics import mean, stdev

_SOURCES = ("observed", "estimated", "simulated", "unknown")
_JUDGEMENTS = ("300", "100", "50", "miss")
_DIAGNOSTICS = ("action_cancelled", "action_executed", "slider_diagnostic")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _finite_float(text):
    number = float(text)
    _require(isfinite(number), "non-finite number")
    return number


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _metadata(data):
    _require(data["source"] in _SOURCES, "invalid source")
    _require(data["mode"] == "standard", "unsupported mode")
    digest, mods, rate = data["map_hash"], data["mods"], data["rate"]
    _require(digest is None or (_text(digest) and re.fullmatch(r"[0-9A-Fa-f]{32}", digest)), "invalid map_hash")
    _require(mods is None or (isinstance(mods, list) and all(map(_text, mods))), "invalid mods")
    _require(rate is None or (_number(rate) and rate > 0), "invalid rate")


@dataclass
class _Session:
    session_id: str
    time_ns: int = -1
    count: int = 0
    ended: bool = False
    start: dict | None = None
    summary: dict | None = None
    source: str | None = None
    simultaneous: set = field(default_factory=set)
    object_ids: set = field(default_factory=set)
    timeline: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    def accept(self, event):
        kind, data, stamp = event["event_type"], event["payload"], event["timestamp_ns"]
        _require(type(stamp) is int and stamp >= 0, "invalid timestamp_ns")
        _require(isinstance(data, dict) and _text(kind), "invalid payload or event_type")
        if "source" in event:
            _require(event["source"] in _SOURCES and event["source"] == data.get("source"),
                     "envelope source mismatch")
        _require(stamp >= self.time_ns, "timestamp_ns moved backwards")
        _require(not self.ended, "event after session_ended or duplicate session_id")
        if stamp != self.time_ns:
            self.simultaneous.clear()
        key = (kind, json.dumps(data, sort_keys=True))
        _require(key not in self.simultaneous, "duplicate event")
        self.simultaneous.add(key)
        self.time_ns = stamp
        _require(data.get("session_id", self.session_id) == self.session_id, "session_id mismatch")

        if self.count == 0:
            _require(kind == "session_started", "expected session_started")
        elif self.summary is not None:
            _require(kind == "session_ended", "expected session_ended")
            if "total_events" in data:
                _require(type(data["total_events"]) is int and data["total_events"] == self.count,
                         "total_events mismatch")
            self.ended = True
        elif self.start is None:
            _require(kind == "play_started", "expected play_started")
            _metadata(data)
            self.start = data
            if data["source"] != "unknown":
                self.source = data["source"]
        elif kind in ("hit_evaluated", "timing_sample"):
            self._sample(kind, data)
        elif kind == "play_summary":
            self._summary(data)
        else:
            _require(kind in _DIAGNOSTICS, f"unexpected event_type {kind!r}")
        self.count += 1

    def _sample(self, kind, data):
        source, delta, time_ms = data["source"], data["delta_ms"], data["time_ms"]
        _require(source in _SOURCES and source != "unknown", "invalid sample source")
        _require(self.source in (None, source), "mixed sources")
        self.source = source
        _require(time_ms is None or _number(time_ms), "invalid time_ms")
        _require(delta is None or _number(delta), "invalid delta_ms")
        obj_id = result = None
        if kind == "hit_evaluated":
            obj_id, result = data["obj_id"], data["result"]
            _require(_text(obj_id) and obj_id not in self.object_ids, "invalid or duplicate obj_id")
            self.object_ids.add(obj_id)
            _require(_text(result) and result.lower() in _JUDGEMENTS, "invalid judgement")
            result = result.lower()
            if result == "miss":
                delta = None  # A missed note provides no timing observation.
        else:
            _require(delta is not None, "missing timing_sample delta_ms")
        if delta is not None:
            self.errors.append(delta)
        self.timeline.append(dict(obj_id=obj_id, time_ms=time_ms, result=result, delta_ms=delta, source=source))

    def _summary(self, data):
        _metadata(data)
        _require(type(data["schema_version"]) is int and data["schema_version"] == 2, "invalid summary schema")
        _require(data["session_id"] == self.session_id, "invalid summary session")
        _require(_text(data["timestamp"]) and datetime.fromisoformat(data["timestamp"]).utcoffset() == timedelta(0),
                 "expected UTC timestamp")
        for key in ("mode", "map_hash", "mods", "rate"):
            _require(self.start[key] is None or self.start[key] == data[key], f"{key} mismatch")
        source = data["source"]
        _require(data["provenance"] == source and self.source in (None, source), "summary source mismatch")
        _require(type(data["verified"]) is bool and (not data["verified"] or source == "observed"),
                 "invalid verified flag")
        _require(data["result"] in ("pass", "fail", "quit"), "invalid play result")
        hits, errors, accuracy = data["hits"], data["timing_errors"], data["accuracy"]
        _require(isinstance(hits, dict) and set(hits) == set(_JUDGEMENTS)
                 and all(type(n) is int and n >= 0 for n in hits.values()), "invalid hits")
        _require(accuracy is None or (_number(accuracy) and 0 <= accuracy <= 100), "invalid accuracy")
        if self.object_ids:
            counts = dict.fromkeys(_JUDGEMENTS, 0)
            for row in self.timeline:
                if row["result"] is not None:
                    counts[row["result"]] += 1
            _require(all(counts[k] <= hits[k] for k in counts), "judgements exceed summary hits")
        _require(isinstance(errors, list) and all(map(_number, errors)) and errors == self.errors,
                 "timing_errors mismatch")
        self.summary = data

    def report(self):
        _require(self.ended, f"incomplete session {self.session_id}")
        errors = self.errors
        return {
            **self.summary,
            "timeline": self.timeline,
            "timing_samples": len(errors),
            "timing_mean_ms": mean(errors) if errors else None,
            "unstable_rate": 10 * stdev(errors) if len(errors) >= 2 else None,
            "early": sum(e < 0 for e in errors),
            "late": sum(e > 0 for e in errors),
            "on_time": errors.count(0),
            "missing_time": sum(row["time_ms"] is None for row in self.timeline),
            "unmatched_judgements": sum(self.summary["hits"].values()) - len(self.object_ids),
            "missing_timing_samples": sum(
                row["result"] != "miss" and row["delta_ms"] is None for row in self.timeline
            ),
        }


def read_replay_report(path: str | Path) -> dict:
    """Return independent reports, rejecting invalid or incomplete input with ValueError.

    Reads JSONL only. No timestamp is inferred from a cumulative timing sample.
    Monotonic timestamps are checked independently for interleaved session IDs.
    """
    path = Path(path)
    _require(path.suffix.lower() == ".jsonl", "expected telemetry JSONL; .osr is unsupported")
    sessions = {}
    line = 0
    try:
        with path.open("rb") as stream:
            for line, raw in enumerate(stream, 1):
                event = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_keys,
                                   parse_constant=_finite_float, parse_float=_finite_float)
                _require(isinstance(event, dict), "expected JSON object")
                _require(type(event["schema_version"]) is int and event["schema_version"] == 2,
                         "expected schema_version 2")
                sid = event["session_id"]
                _require(_text(sid), "invalid session_id")
                if sid not in sessions:
                    sessions[sid] = _Session(sid)
                sessions[sid].accept(event)
        _require(sessions, "empty replay")
        return {"schema_version": 2, "sessions": [session.report() for session in sessions.values()]}
    except (KeyError, ValueError, OverflowError, RecursionError) as exc:
        raise ValueError(f"line {line or 1}: {exc}") from exc
