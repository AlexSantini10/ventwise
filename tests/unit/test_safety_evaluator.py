"""Tests for deterministic current outdoor safety evaluation."""

from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core import (
    Availability,
    DecisionConfiguration,
    DecisionInputField,
    DecisionInputs,
    InputQuality,
    Observation,
    RuleInputMeasurement,
    SafetyPolicyConfiguration,
    SafetyPolicyMode,
    SafetyStatus,
    Validity,
    WindowState,
    evaluate_safety,
    validate_decision_inputs,
)


NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
CURRENT_FIELDS = frozenset(
    {
        DecisionInputField.OUTDOOR_CONDITION,
        DecisionInputField.OUTDOOR_WIND_SPEED,
        DecisionInputField.OUTDOOR_WIND_GUST,
    }
)
REQUIRED_FIELDS = frozenset(
    {
        DecisionInputField.INDOOR_TEMPERATURE,
        DecisionInputField.OUTDOOR_TEMPERATURE,
    }
)


def _observation(field: DecisionInputField, value, *, observed_at=NOW, availability=Availability.AVAILABLE, validity=Validity.VALID):
    units = {
        DecisionInputField.INDOOR_TEMPERATURE: "°C",
        DecisionInputField.OUTDOOR_TEMPERATURE: "°C",
        DecisionInputField.OUTDOOR_CONDITION: "",
        DecisionInputField.OUTDOOR_WIND_SPEED: "m/s",
        DecisionInputField.OUTDOOR_WIND_GUST: "m/s",
    }
    return Observation(value, units[field], observed_at, "weather.test", validity=validity, availability=availability)


def _evaluate(
    *,
    condition="clear",
    wind=1.0,
    gust=1.0,
    policies=SafetyPolicyConfiguration(),
    window=WindowState.OPEN,
    evaluated_at=NOW,
    condition_observation=None,
    wind_observation=None,
    gust_observation=None,
    configured_fields=CURRENT_FIELDS,
):
    values = {
        DecisionInputField.INDOOR_TEMPERATURE: _observation(DecisionInputField.INDOOR_TEMPERATURE, 21.0),
        DecisionInputField.OUTDOOR_TEMPERATURE: _observation(DecisionInputField.OUTDOOR_TEMPERATURE, 18.0),
        DecisionInputField.OUTDOOR_CONDITION: condition_observation or (
            _observation(DecisionInputField.OUTDOOR_CONDITION, condition) if condition is not None else None
        ),
        DecisionInputField.OUTDOOR_WIND_SPEED: wind_observation or (
            _observation(DecisionInputField.OUTDOOR_WIND_SPEED, wind) if wind is not None else None
        ),
        DecisionInputField.OUTDOOR_WIND_GUST: gust_observation or (
            _observation(DecisionInputField.OUTDOOR_WIND_GUST, gust) if gust is not None else None
        ),
    }
    measurements = tuple(
        RuleInputMeasurement(field, observation)
        for field, observation in values.items()
        if observation is not None
    )
    config = DecisionConfiguration(
        configured_inputs=REQUIRED_FIELDS | configured_fields,
        max_observation_age=timedelta(minutes=15),
        ventilation_duration_minutes=10,
        co2_enabled=False,
    )
    validated = validate_decision_inputs(
        DecisionInputs("living_room", evaluated_at, window, measurements), config
    )
    return evaluate_safety(validated, policies)


@pytest.mark.parametrize(
    "condition",
    ("thunderstorm", "lightning", "stormy", "hail", "tornado", "hurricane", "blizzard"),
)
def test_legacy_severe_weather_conditions_are_hard_blocks(condition: str) -> None:
    result = _evaluate(condition=condition, window=WindowState.OPEN)

    assert result.status is SafetyStatus.UNSAFE
    assert "severe_weather" in result.reason_codes
    assert result.close_requested is True
    assert result.urgent is True


@pytest.mark.parametrize(
    "condition", ("rainy", "pouring", "snowy", "snowy-rainy")
)
def test_rain_and_snow_conditions_are_advisory_by_default(condition: str) -> None:
    result = _evaluate(condition=condition)

    assert result.status is SafetyStatus.SAFE
    assert "precipitation_advisory" in result.advisory_reason_codes
    assert result.close_requested is False


@pytest.mark.parametrize(("wind", "unsafe"), ((11.999, False), (12.0, True), (12.001, True)))
def test_wind_threshold_is_inclusive(wind: float, unsafe: bool) -> None:
    result = _evaluate(wind=wind)

    assert (result.status is SafetyStatus.UNSAFE) is unsafe
    assert ("unsafe_wind" in result.reason_codes) is unsafe


@pytest.mark.parametrize(("gust", "unsafe"), ((14.999, False), (15.0, True), (15.001, True)))
def test_gust_threshold_is_inclusive(gust: float, unsafe: bool) -> None:
    result = _evaluate(gust=gust)

    assert (result.status is SafetyStatus.UNSAFE) is unsafe
    assert ("unsafe_gust" in result.reason_codes) is unsafe


def test_simultaneous_blocks_keep_all_reason_codes() -> None:
    result = _evaluate(condition="thunderstorm", wind=12.0, gust=15.0)

    assert result.status is SafetyStatus.UNSAFE
    assert {"severe_weather", "unsafe_wind", "unsafe_gust"} <= set(result.reason_codes)
    assert len(result.blocking_conditions) == 3


@pytest.mark.parametrize(
    ("field", "availability", "observed_at", "configured"),
    (
        (DecisionInputField.OUTDOOR_WIND_SPEED, Availability.MISSING, NOW, True),
        (DecisionInputField.OUTDOOR_WIND_SPEED, Availability.AVAILABLE, NOW - timedelta(minutes=16), True),
        (DecisionInputField.OUTDOOR_WIND_GUST, Availability.INVALID, NOW, True),
        (DecisionInputField.OUTDOOR_WIND_GUST, Availability.UNCONFIGURED, NOW, False),
    ),
)
def test_required_missing_stale_invalid_and_unconfigured_evidence_is_unknown_without_close(
    field, availability, observed_at, configured
) -> None:
    observation = _observation(field, None if availability is Availability.MISSING else 2.0,
                              observed_at=observed_at, availability=availability)
    configured_fields = CURRENT_FIELDS if configured else CURRENT_FIELDS - {field}
    kwargs = {"wind": 1.0, "gust": 1.0}
    kwargs["wind_observation" if field is DecisionInputField.OUTDOOR_WIND_SPEED else "gust_observation"] = observation
    result = _evaluate(window=WindowState.OPEN, configured_fields=configured_fields, **kwargs)

    assert result.status is SafetyStatus.UNKNOWN
    assert result.close_requested is False
    assert any(item.field is field for item in result.unresolved_inputs)


@pytest.mark.parametrize("condition", ("unknown", "unavailable"))
def test_unknown_weather_state_is_missing_safety_evidence(condition: str) -> None:
    result = _evaluate(condition=condition, window=WindowState.OPEN)

    assert result.status is SafetyStatus.UNKNOWN
    assert result.close_requested is False
    assert any(
        item.field is DecisionInputField.OUTDOOR_CONDITION
        and item.availability is Availability.MISSING
        for item in result.unresolved_inputs
    )


def test_known_unsafe_condition_still_requests_close_when_another_input_is_missing() -> None:
    result = _evaluate(condition="storm", wind=None, window=WindowState.OPEN)

    assert result.status is SafetyStatus.UNSAFE
    assert result.close_requested is True
    assert "severe_weather" in result.reason_codes
    assert any(item.field is DecisionInputField.OUTDOOR_WIND_SPEED for item in result.unresolved_inputs)


def test_unknown_window_state_gets_a_conditional_urgent_close() -> None:
    result = _evaluate(condition="storm", window=WindowState.UNKNOWN)

    assert result.close_requested is True
    assert result.close_is_conditional is True
    assert result.urgent is True


def test_closed_window_does_not_get_a_close_request() -> None:
    result = _evaluate(condition="storm", window=WindowState.CLOSED)

    assert result.status is SafetyStatus.UNSAFE
    assert result.close_requested is False
    assert "window_already_closed" in result.reason_codes


def test_fresh_safe_conditions_recover_from_previous_hard_block() -> None:
    unsafe = _evaluate(condition="storm")
    recovered = _evaluate(condition="clear", wind=11.0, gust=14.0)

    assert unsafe.status is SafetyStatus.UNSAFE
    assert recovered.status is SafetyStatus.SAFE
    assert recovered.blocking_conditions == ()


def test_disabled_policies_do_not_require_any_safety_inputs() -> None:
    policies = SafetyPolicyConfiguration(
        severe_weather=SafetyPolicyMode.DISABLED,
        rain_snow=SafetyPolicyMode.DISABLED,
        wind=SafetyPolicyMode.DISABLED,
        gust=SafetyPolicyMode.DISABLED,
    )
    result = _evaluate(
        condition=None,
        wind=None,
        gust=None,
        policies=policies,
        configured_fields=frozenset(),
    )

    assert result.status is SafetyStatus.SAFE
    assert result.unresolved_inputs == ()
    assert result.close_requested is False


def test_advisory_modes_do_not_block_or_require_missing_evidence() -> None:
    policies = SafetyPolicyConfiguration(
        severe_weather=SafetyPolicyMode.DISABLED,
        rain_snow=SafetyPolicyMode.DISABLED,
        wind=SafetyPolicyMode.ADVISORY,
        gust=SafetyPolicyMode.ADVISORY,
    )
    result = _evaluate(wind=13.0, gust=16.0, policies=policies)
    missing = _evaluate(wind=None, gust=None, policies=policies)

    assert result.status is SafetyStatus.SAFE
    assert {"wind_advisory", "gust_advisory"} <= set(result.advisory_reason_codes)
    assert missing.status is SafetyStatus.SAFE
    assert missing.unresolved_inputs == ()


def test_rain_can_be_configured_as_a_blocking_policy() -> None:
    policies = SafetyPolicyConfiguration(rain_snow=SafetyPolicyMode.BLOCKING)
    result = _evaluate(condition="snowy-rainy", policies=policies)

    assert result.status is SafetyStatus.UNSAFE
    assert "precipitation_condition" in result.reason_codes


def test_forecast_conditions_are_not_evaluated() -> None:
    values = {
        DecisionInputField.INDOOR_TEMPERATURE: _observation(DecisionInputField.INDOOR_TEMPERATURE, 21.0),
        DecisionInputField.OUTDOOR_TEMPERATURE: _observation(DecisionInputField.OUTDOOR_TEMPERATURE, 18.0),
        DecisionInputField.OUTDOOR_CONDITION: _observation(DecisionInputField.OUTDOOR_CONDITION, "clear"),
        DecisionInputField.OUTDOOR_WIND_SPEED: _observation(DecisionInputField.OUTDOOR_WIND_SPEED, 1.0),
        DecisionInputField.OUTDOOR_WIND_GUST: _observation(DecisionInputField.OUTDOOR_WIND_GUST, 1.0),
        DecisionInputField.FORECAST_CONDITION: Observation("storm", "", NOW, "weather.test"),
        DecisionInputField.FORECAST_VALID_AT: Observation(NOW + timedelta(hours=1), "", NOW, "weather.test"),
    }
    config = DecisionConfiguration(
        REQUIRED_FIELDS
        | CURRENT_FIELDS
        | {DecisionInputField.FORECAST_CONDITION, DecisionInputField.FORECAST_VALID_AT},
        timedelta(minutes=15), 10, False,
    )
    validated = validate_decision_inputs(
        DecisionInputs(
            "living_room", NOW, WindowState.OPEN,
            tuple(RuleInputMeasurement(field, item) for field, item in values.items()),
        ),
        config,
    )

    assert evaluate_safety(validated, SafetyPolicyConfiguration()).status is SafetyStatus.SAFE
