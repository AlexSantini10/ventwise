"""Tests for deterministic per-room engine orchestration."""

from datetime import datetime, timezone

from ventwise_core import (
    Availability,
    DecisionConfig,
    DecisionEngine,
    DecisionRoom,
    DecisionSnapshot,
    ExternalConditions,
    Observation,
    SafetyPolicyConfiguration,
    SafetyPolicyMode,
    Validity,
)


NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
CELSIUS = chr(176) + "C"


def _observation(value, unit):
    return Observation(value, unit, NOW, "test", Validity.VALID, Availability.AVAILABLE)


def _snapshot(rooms):
    return DecisionSnapshot(
        rooms=tuple(rooms),
        outdoor=ExternalConditions(
            temperature_c=_observation(20.0, CELSIUS),
            humidity_percent=_observation(50.0, "%"),
        ),
        evaluated_at=NOW,
    )


def _engine():
    disabled_safety = SafetyPolicyConfiguration(
        severe_weather=SafetyPolicyMode.DISABLED,
        rain_snow=SafetyPolicyMode.DISABLED,
        wind=SafetyPolicyMode.DISABLED,
        gust=SafetyPolicyMode.DISABLED,
    )
    return DecisionEngine(DecisionConfig(safety_policies=disabled_safety))


def _room(room_id, temperature):
    return DecisionRoom(
        room_id,
        room_id.title(),
        _observation(temperature, CELSIUS),
        _observation(50.0, "%"),
    )


def test_engine_returns_stable_sorted_room_results_without_aggregate_action():
    result = _engine().evaluate(
        _snapshot((_room("z_room", 28.0), _room("a_room", 28.0)))
    )

    assert tuple(item.room_id for item in result) == ("a_room", "z_room")
    assert all(
        item.action.value in {"open", "ventilate", "close", "none"} for item in result
    )
    assert not hasattr(result, "action")


def test_engine_is_reproducible_for_the_same_snapshot():
    snapshot = _snapshot((_room("living_room", 28.0),))

    assert _engine().evaluate(snapshot) == _engine().evaluate(snapshot)


def test_invalid_temperature_is_reported_without_unsupported_action():
    room = DecisionRoom(
        "living_room",
        "Living room",
        Observation(float("nan"), CELSIUS, NOW, "test"),
        _observation(50.0, "%"),
    )

    result = _engine().evaluate(_snapshot((room,)))[0]

    assert result.action.value == "none"
    assert any(
        item.field.value == "indoor_temperature" for item in result.input_quality
    )
