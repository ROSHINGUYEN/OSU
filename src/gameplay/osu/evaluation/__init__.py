"""Evaluation exports are loaded on demand to keep offline analysis independent."""

from importlib import import_module

# Preserve the singleton whose name is also the name of its submodule.
from .strategy_learner import StrategyLearner, strategy_learner

_EXPORTS = {
    "GameplayMetrics": "metrics",
    "FeedbackEvaluator": "feedback",
    "feedback_evaluator": "feedback",
    "ObservationSource": "feedback",
    "TelemetryLogger": "telemetry",
    "telemetry_logger": "telemetry",
    "OsuGameMemory": "game_memory",
    "osu_game_memory": "game_memory",
    "ErrorCategory": "diagnostics",
    "DiagnosisReport": "diagnostics",
    "GameplayDiagnosticsEngine": "diagnostics",
    "diagnostics_engine": "diagnostics",
}

__all__ = [*_EXPORTS, "StrategyLearner", "strategy_learner"]


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{_EXPORTS[name]}", __name__), name)
    globals()[name] = value
    return value
