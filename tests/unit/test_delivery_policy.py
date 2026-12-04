"""Pure tests for notification delivery policy."""

from dataclasses import replace
from datetime import datetime, timezone

from ventwise_core.domain.physical_contracts import (
    DataStatus, EnvironmentSnapshot, EnvironmentState, Observation, RecommendationKind,
    RoomConfiguration, RoomState, WindowPosition,
)
from ventwise_core.engine.rule_engine import (
    DecisionEngine, DecisionPolicyConfig, RoomPolicy, SafetyEvidence, SafetyPolicy, Urgency,
)

from custom_components.ventwise.application.notifications.policy import DeliveryRequest, evaluate_delivery


NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
def _obs(value, unit):
    return Observation(value, unit, DataStatus.MEASURED, NOW, "test")


_room = RoomState("room", EnvironmentState(
    temperature_c=_obs(26, "degC"), humidity_percent=_obs(50, "%"),
), _obs(WindowPosition.CLOSED, "window"))
DECISION = DecisionEngine(DecisionPolicyConfig(
    rooms=(RoomPolicy(RoomConfiguration("room", target_temperature_c=22)),),
    safety=SafetyPolicy(),
)).evaluate(EnvironmentSnapshot(NOW, (_room,), EnvironmentState(
    temperature_c=_obs(22, "degC"), humidity_percent=_obs(50, "%"),
)), SafetyEvidence()).rooms


def _decision(action=RecommendationKind.OPEN, urgency=Urgency.ROUTINE):
    return replace(
        DECISION[0], action=action, urgency=urgency,
        reason_code="active_need", rule_id="unit_test",
    )


def request(**overrides):
    values = {
        "decision": _decision(),
        "notification_enabled": True,
        "channel_available": True,
        "ordinary_persistence_elapsed": True,
    }
    values.update(overrides)
    return DeliveryRequest(**values)


def test_delivery_allows_action_with_available_channel():
    assert evaluate_delivery(request()).should_notify


def test_quiet_hours_and_cooldown_suppress_delivery_only():
    assert evaluate_delivery(request(quiet_hours_active=True)).suppressed_by == "quiet_hours"
    assert evaluate_delivery(request(cooldown_active=True)).suppressed_by == "cooldown"


def test_urgent_recommendation_bypasses_ordinary_filters():
    decision = evaluate_delivery(request(
        decision=_decision(RecommendationKind.CLOSE, Urgency.PROTECTIVE),
        quiet_hours_active=True, cooldown_active=True, ordinary_persistence_elapsed=False,
    ))
    assert decision.should_notify


def test_urgent_recommendation_still_requires_enabled_channel():
    assert evaluate_delivery(request(
        decision=_decision(RecommendationKind.CLOSE, Urgency.PROTECTIVE),
        channel_available=False,
    )).suppressed_by == "notification_channel"


def test_active_duplicate_and_no_recommendation_are_suppressed():
    assert evaluate_delivery(request(duplicate_active_event=True)).suppressed_by == "duplicate_active_event"
    assert evaluate_delivery(request(decision=_decision(RecommendationKind.NONE))).suppressed_by == "no_recommendation"
