from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.gameplay.osu.app import ActionType, OsuGameplayApp
from src.gameplay.osu.evaluation.feedback import FeedbackEvaluator, ObservationSource


@pytest.mark.parametrize("kind,target", [
    (ActionType.MOUSE_MOVE, 1000), (ActionType.KEY_UP, 1000), (ActionType.KEY_DOWN, None),
])
def test_no_synthetic_result_without_hit(kind, target):
    app = Mock()
    action = SimpleNamespace(action_type=kind, target_time_ms=target)
    OsuGameplayApp._log_simulated_hit(app, action, "z", 1000)
    app.feedback.evaluate_hit.assert_not_called()
    app.telemetry.log_event.assert_not_called()


def test_virtual_clock_and_source():
    app = Mock()
    action = SimpleNamespace(action_type=ActionType.KEY_DOWN, target_time_ms=1000,
                             target_id="note", confidence=1.0)
    OsuGameplayApp._log_simulated_hit(app, action, "z", 1012)
    assert app.feedback.evaluate_hit.call_args.kwargs["source"] == ObservationSource.SIMULATED
    event, data = app.telemetry.log_event.call_args.args
    assert event == "hit_evaluated"
    assert data["delta_ms"] == 12 and data["source"] == "simulated"


def test_dispatch_count_independent_of_sync():
    evaluator = FeedbackEvaluator()
    evaluator.reset()
    evaluator.record_dispatch()
    evaluator.record_tosu_hit_errors([5])
    evaluator.record_tosu_hit_errors([5])
    assert evaluator.actions_submitted == 1
    evaluator.reset()
    assert evaluator.actions_submitted == 0
