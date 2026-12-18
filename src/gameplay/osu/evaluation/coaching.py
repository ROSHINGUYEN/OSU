"""Offline coaching from observed, unassisted play summaries. No input or I/O.

The thresholds below are practice heuristics. Timing errors describe measured
hits only. They do not reveal the causes of misses or individual map patterns.
"""

from collections.abc import Iterable, Mapping
from math import ceil, isfinite
from re import fullmatch
from statistics import fmean
from typing import Any

MIN_SAMPLES = 20
# Keep the explicit assistance labels aligned with Observer's manual-play check.
_ASSISTED_MODS = {"AT", "RX", "AP", "CN", "AUTOPLAY", "RELAX", "AUTOPILOT", "CINEMA"}
_JUDGEMENTS = ("300", "100", "50", "miss")
Summary = Mapping[str, Any]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _number(value: Any) -> bool:
    try:
        return type(value) in (float, int) and isfinite(value)
    except OverflowError:
        return False


def _identity(play: Summary) -> tuple | None:
    digest = _text(play.get("map_hash")).lower()
    mode = _text(play.get("mode")).lower()
    mods = play.get("mods")
    rate = play.get("rate")
    if digest in ("", "unknown", "none") or mode not in ("standard", "mania", "taiko", "catch"):
        return None
    if not _number(rate) or rate <= 0:
        return None
    if not isinstance(mods, (list, tuple)) or not all(_text(m) for m in mods):
        return None
    return digest, mode, tuple(sorted(m.strip().upper() for m in mods)), rate


def _samples(play: Summary) -> tuple[str, str, list]:
    provenance = play.get("provenance")
    source = play.get("source")
    for kind, message in (
        ("simulated", "Dữ liệu mô phỏng không dùng để đánh giá lượt chơi."),
        ("estimated", "Dữ liệu ước tính chưa đủ để tư vấn luyện tập."),
    ):
        if kind in (source, provenance):
            return "unverified", message, []
    if provenance != "observed" or source != "observed" or play.get("verified") is not True:
        return "unverified", "Chưa xác minh được nguồn của lượt chơi.", []
    if play.get("result") not in ("pass", "fail"):
        return "insufficient_data", "Thiếu kết quả hoặc lượt chơi bị bỏ dở.", []
    errors = play.get("timing_errors")
    if not isinstance(errors, (tuple, list)) or not all(_number(e) for e in errors):
        return "insufficient_data", "Thiếu mẫu thời gian hoặc có mẫu không hợp lệ.", []
    if len(errors) < MIN_SAMPLES:
        return "insufficient_data", f"Cần ít nhất {MIN_SAMPLES} mẫu thời gian.", list(errors)
    return "ok", "", list(errors)


def _metrics(errors: list) -> dict[str, float]:
    absolute = sorted(map(abs, errors))
    return {
        "bias_ms": round(fmean(errors), 2),
        "mae_ms": round(fmean(absolute), 2),
        "p95_abs_ms": round(absolute[ceil(0.95 * len(errors)) - 1], 2),
    }


def _suggestions(errors: list, metrics: dict[str, float]) -> list[dict[str, str]]:
    suggestions = []
    n = len(errors)
    bias = metrics["bias_ms"]
    same_side = sum((e > 0 if bias > 0 else e < 0) for e in errors)
    if abs(bias) >= 8 and same_side >= 0.7 * n:
        direction, adjustment = ("muộn", "sớm") if bias > 0 else ("sớm", "muộn")
        suggestions.append({
            "title": f"Giảm xu hướng bấm {direction}",
            "action": f"Chọn một đoạn nhịp đều, thử bấm {adjustment} hơn một chút theo tiếng trống rồi so lại độ lệch.",
            "evidence": f"{same_side}/{n} mẫu {direction}, độ lệch trung bình {bias:+.2f} ms.",
        })
    if metrics["p95_abs_ms"] >= 40:
        suggestions.append({
            "title": "Giảm những lần lệch nhịp lớn",
            "action": "Luyện một đoạn ngắn ở tốc độ chậm, sau đó trở lại tốc độ ban đầu để so sánh P95.",
            "evidence": f"P95 của sai số tuyệt đối là {metrics['p95_abs_ms']:.2f} ms trên {n} mẫu.",
        })
    # This is a trend in sample order, not a diagnosis of fatigue or a map section.
    if n >= 2 * MIN_SAMPLES:
        half = n // 2
        first = fmean(map(abs, errors[:half]))
        last = fmean(map(abs, errors[-half:]))
        if last - first >= 10:
            suggestions.append({
                "title": "Giữ nhịp đều ở cuối lượt",
                "action": "Tập riêng phần cuối rồi chơi lại toàn bài để so sánh hai nhóm mẫu.",
                "evidence": f"Sai số tuyệt đối trung bình của {half} mẫu đầu là {first:.2f} ms, {half} mẫu cuối là {last:.2f} ms.",
            })
    return suggestions


def _timed_hits(play: Summary) -> dict:
    """Accept only internally consistent, object-linked standard replay rows."""
    rows = play.get("timeline")
    version = play.get("schema_version")
    if type(version) is not int or version != 2 or play.get("mode") != "standard" or not isinstance(rows, list):
        return {}
    if any(_text(mod).upper() in _ASSISTED_MODS for mod in play["mods"]):
        return {}
    if not fullmatch(r"[0-9a-fA-F]{32}", _text(play.get("map_hash"))):
        return {}
    declared = play.get("hits")
    if "hits" in play and not isinstance(declared, Mapping):
        return {}
    counts = dict.fromkeys(_JUDGEMENTS, 0)
    seen = set()
    hits = {}
    last_ms = -1
    for row in rows:
        if not isinstance(row, Mapping) or row.get("source") != "observed":
            return {}
        obj_id, stamp = row.get("obj_id"), row.get("time_ms")
        if not _text(obj_id) or obj_id in seen or not _number(stamp) or stamp < 0 or stamp < last_ms:
            return {}
        seen.add(obj_id)
        last_ms = stamp
        delta, result = row.get("delta_ms"), row.get("result")
        if result not in _JUDGEMENTS:
            return {}
        counts[result] += 1
        if result == "miss" and delta is None:
            continue
        if result == "miss" or not _number(delta):
            return {}
        hits[obj_id, stamp] = delta
    if declared is not None:
        for judgement, recorded_count in counts.items():
            total = declared.get(judgement, 0)
            if type(total) is not int or total < recorded_count:
                return {}
    return hits if list(hits.values()) == list(play["timing_errors"]) else {}


def _practice_sections(current: Summary, previous: Summary) -> list[dict]:
    """Use repeated absolute offsets on matching notes, not a single-run trend."""
    current_hits = _timed_hits(current)
    previous_hits = _timed_hits(previous) if current_hits else {}
    windows: dict[int, list] = {}
    for key, delta in current_hits.items():
        if key in previous_hits:
            stamp = key[1]
            windows.setdefault(int(stamp) // 10_000, []).append((stamp, delta, previous_hits[key]))

    sections = []
    for rows in windows.values():
        n = len(rows)
        if n < 5 or rows[0][0] == rows[-1][0]:
            continue
        now = sum(abs(row[1]) >= 40 for row in rows)
        before = sum(abs(row[2]) >= 40 for row in rows)
        if min(now, before) < 3:
            continue
        sections.append({
            "start_ms": rows[0][0], "end_ms": rows[-1][0], "session_count": 2,
            "matched_hits": n, "current_large_errors": now, "previous_large_errors": before,
            "reason": f"Lệch ít nhất 40 ms ở {now}/{n} nốt lượt này và {before}/{n} nốt lượt trước.",
        })
    sections.sort(key=lambda s: (
        -(s["current_large_errors"] + s["previous_large_errors"]) / s["matched_hits"],
        -s["matched_hits"], s["start_ms"],
    ))
    return sections[:3]


def build_coaching_report(current: Summary | None, previous: Summary | None = None) -> dict:
    """Return an observed play report. Deltas are current minus previous."""
    play = current if isinstance(current, Mapping) else {}
    prior = previous if isinstance(previous, Mapping) else {}
    status, reason, errors = _samples(play) if play else ("insufficient_data", "Chưa có lượt chơi.", [])
    comparison = {"status": "unavailable", "reason": "Chưa có lượt phù hợp để so sánh.", "delta": {}, "session_id": None}
    report = {
        "session_id": _text(play.get("session_id")) or None,
        "status": status, "reason": reason, "sample_count": len(errors),
        "metrics": {}, "comparison": comparison, "suggestions": [], "practice_sections": [],
    }
    if status != "ok":
        comparison["reason"] = reason
        return report
    metrics = _metrics(errors)
    report["metrics"] = metrics
    report["suggestions"] = _suggestions(errors, metrics)
    key = _identity(play)
    if key is None:
        comparison["reason"] = "Thiếu mã băm bản đồ, chế độ, mod hoặc tốc độ."
    elif prior:
        previous_id = _text(prior.get("session_id"))
        prior_status, prior_reason, prior_errors = _samples(prior)
        if prior_status != "ok":
            comparison["reason"] = prior_reason
        elif not previous_id or not report["session_id"] or previous_id == report["session_id"]:
            comparison["reason"] = "Cần hai lượt chơi có mã riêng biệt."
        elif key != _identity(prior):
            comparison["reason"] = "Bản đồ, chế độ, mod hoặc tốc độ không khớp."
        else:
            report["practice_sections"] = _practice_sections(play, prior)
            baseline = _metrics(prior_errors)
            comparison.update({
                "status": "ok", "reason": "", "session_id": previous_id,
                "sample_count": len(prior_errors),
                "delta": {k: round(value - baseline[k], 2) for k, value in metrics.items()},
            })
    return report


def build_history_report(records: Iterable[Summary]) -> dict:
    """Use the newest play and the nearest comparable predecessor, newest first."""
    history = iter(records)
    current = next(history, None)
    if isinstance(current, Mapping) and _text(current.get("session_id")):
        key = _identity(current)
        if key is not None and _samples(current)[0] == "ok":
            for prior in history:
                if not isinstance(prior, Mapping) or _identity(prior) != key:
                    continue
                previous_id = _text(prior.get("session_id"))
                if previous_id and previous_id != _text(current["session_id"]) and _samples(prior)[0] == "ok":
                    return build_coaching_report(current, prior)
    return build_coaching_report(current)
