"""Contracts and validation for the upcoming rule-based decision engine."""

from dataclasses import fields
from datetime import datetime, timedelta, timezone

import pytest

from custom_components.ventwise.const import UNIT_FAHRENHEIT
from custom_components.ventwise.units import normalize_measurement
from ventwise_core import (
    Availability,
    BlockingCondition,
    DecisionConfiguration,
    DecisionDisposition,
    DecisionInputField,
    DecisionInputs,
    DecisionMemory,
    DecisionTradeoff,
    DiagnosticTraceEntry,
    EnvironmentalRuleResult,
    EnvironmentalTrigger,
    Observation,
    RecommendationAction,
    RuleDecisionResult,
    RuleInputMeasurement,
    RuleOutcome,
    SafetyAssessment,
    SafetyStatus,
    ValidatedDecisionInputs,
    Validity,
    WindowState,
    validate_decision_configuration,
    validate_decision_inputs,
)


NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
REQUIRED_FIELDS = frozenset(
    {DecisionInputField.INDOOR_TEMPERATURE, DecisionInputField.OUTDOOR_TEMPERATURE}
)


def config(*fields: DecisionInputField, co2_enabled: bool = False) -> DecisionConfiguration:
    return DecisionConfiguration(
        configured_inputs=REQUIRED_FIELDS | frozenset(fields),
        max_observation_age=timedelta(minutes=15),
        ventilation_duration_minutes=10,
        co2_enabled=co2_enabled,
    )


def measurement(
    field: DecisionInputField,
    value: float | str | datetime,
    unit: str,
    *,
    observed_at: datetime = NOW - timedelta(minutes=1),
    source_id: str | None = "sensor.test",
    availability: Availability = Availability.AVAILABLE,
) -> RuleInputMeasurement:
    return RuleInputMeasurement(
        field,
        Observation(
            value=value,
            unit=unit,
            observed_at=observed_at,
            source_id=source_id,
            availability=availability,
        ),
    )


def decision_inputs(*measurements: RuleInputMeasurement, state=WindowState.UNKNOWN) -> DecisionInputs:
    return DecisionInputs("living_room", NOW, state, tuple(measurements))


def valid_required_inputs() -> tuple[RuleInputMeasurement, ...]:
    return (
        measurement(DecisionInputField.INDOOR_TEMPERATURE, 22.0, "°C"),
        measurement(DecisionInputField.OUTDOOR_TEMPERATURE, 18.0, "°C"),
    )


def test_validated_inputs_preserve_unknown_physical_window_state() -> None:
    result = validate_decision_inputs(
        decision_inputs(*valid_required_inputs(), state=WindowState.UNKNOWN), config()
    )

    assert isinstance(result, ValidatedDecisionInputs)
    assert result.window_state is WindowState.UNKNOWN
    assert result.blocking_conditions == ()
    assert result.observation_for(DecisionInputField.INDOOR_TEMPERATURE).value == 22.0
    assert next(
        item for item in result.input_quality
        if item.field is DecisionInputField.WINDOW_STATE
    ).availability is Availability.MISSING


def test_missing_required_temperature_is_blocked_without_substituting_zero() -> None:
    result = validate_decision_inputs(
        decision_inputs(valid_required_inputs()[0]), config()
    )

    assert result.observation_for(DecisionInputField.OUTDOOR_TEMPERATURE) is None
    assert result.blocking_conditions == (
        BlockingCondition("required_input_unavailable", DecisionInputField.OUTDOOR_TEMPERATURE),
    )
    assert any(
        quality.field is DecisionInputField.OUTDOOR_TEMPERATURE
        and quality.availability is Availability.MISSING
        for quality in result.input_quality
    )


def test_unconfigured_optional_field_is_not_reported_as_normal_or_zero() -> None:
    result = validate_decision_inputs(decision_inputs(*valid_required_inputs()), config())

    assert result.observation_for(DecisionInputField.INDOOR_HUMIDITY) is None
    assert not result.blocking_conditions
    quality = next(
        item for item in result.input_quality
        if item.field is DecisionInputField.INDOOR_HUMIDITY
    )
    assert quality.availability is Availability.UNCONFIGURED


def test_unavailable_optional_input_does_not_block_required_inputs() -> None:
    humidity = measurement(
        DecisionInputField.INDOOR_HUMIDITY,
        75.0,
        "%",
        observed_at=NOW - timedelta(hours=1),
    )
    result = validate_decision_inputs(
        decision_inputs(*valid_required_inputs(), humidity),
        config(DecisionInputField.INDOOR_HUMIDITY),
    )

    assert not result.blocking_conditions
    assert result.observation_for(DecisionInputField.INDOOR_HUMIDITY).value is None
    assert next(
        item for item in result.input_quality
        if item.field is DecisionInputField.INDOOR_HUMIDITY
    ).availability is Availability.STALE


def test_estimated_input_is_usable_and_retains_quality() -> None:
    estimated = measurement(
        DecisionInputField.INDOOR_HUMIDITY,
        55.0,
        "%",
        availability=Availability.ESTIMATED,
    )
    result = validate_decision_inputs(
        decision_inputs(*valid_required_inputs(), estimated),
        config(DecisionInputField.INDOOR_HUMIDITY),
    )

    assert result.observation_for(DecisionInputField.INDOOR_HUMIDITY).value == 55.0
    assert next(
        item for item in result.input_quality
        if item.field is DecisionInputField.INDOOR_HUMIDITY
    ).availability is Availability.ESTIMATED


@pytest.mark.parametrize(
    "availability",
    [
        Availability.MISSING,
        Availability.INVALID,
        Availability.STALE,
        Availability.AWAITING_SOURCE,
    ],
)
def test_unavailable_quality_states_clear_values_without_blocking_other_inputs(availability) -> None:
    optional = measurement(
        DecisionInputField.INDOOR_HUMIDITY,
        55.0,
        "%",
        availability=availability,
    )
    result = validate_decision_inputs(
        decision_inputs(*valid_required_inputs(), optional),
        config(DecisionInputField.INDOOR_HUMIDITY),
    )

    assert not result.blocking_conditions
    assert result.observation_for(DecisionInputField.INDOOR_HUMIDITY).value is None
    assert next(
        item for item in result.input_quality
        if item.field is DecisionInputField.INDOOR_HUMIDITY
    ).availability is availability


def test_configured_input_marked_unconfigured_is_invalid() -> None:
    optional = measurement(
        DecisionInputField.INDOOR_HUMIDITY,
        55.0,
        "%",
        availability=Availability.UNCONFIGURED,
    )
    result = validate_decision_inputs(
        decision_inputs(*valid_required_inputs(), optional),
        config(DecisionInputField.INDOOR_HUMIDITY),
    )

    assert result.observation_for(DecisionInputField.INDOOR_HUMIDITY).value is None
    assert result.observation_for(DecisionInputField.INDOOR_HUMIDITY).availability is Availability.INVALID


@pytest.mark.parametrize(
    ("field", "value", "unit"),
    [
        (DecisionInputField.INDOOR_TEMPERATURE, float("nan"), "°C"),
        (DecisionInputField.INDOOR_TEMPERATURE, float("inf"), "°C"),
        (DecisionInputField.INDOOR_TEMPERATURE, -91.0, "°C"),
        (DecisionInputField.INDOOR_HUMIDITY, 101.0, "%"),
        (DecisionInputField.INDOOR_CO2, -1.0, "ppm"),
        (DecisionInputField.OUTDOOR_WIND_SPEED, 151.0, "m/s"),
        (DecisionInputField.OUTDOOR_PRESSURE, 0.0, "hPa"),
        (DecisionInputField.FORECAST_PRECIPITATION_PROBABILITY, 101.0, "%"),
    ],
)
def test_invalid_domains_are_cleared_and_reported(field, value, unit) -> None:
    measurements = {item.field: item for item in valid_required_inputs()}
    measurements[field] = measurement(field, value, unit)
    configured_fields = [field]
    if field in {
        DecisionInputField.FORECAST_TEMPERATURE,
        DecisionInputField.FORECAST_HUMIDITY,
        DecisionInputField.FORECAST_WIND_SPEED,
        DecisionInputField.FORECAST_WIND_GUST,
        DecisionInputField.FORECAST_CONDITION,
        DecisionInputField.FORECAST_PRECIPITATION_PROBABILITY,
    }:
        configured_fields.append(DecisionInputField.FORECAST_VALID_AT)
    configured = config(*configured_fields)

    result = validate_decision_inputs(decision_inputs(*measurements.values()), configured)

    validated = result.observation_for(field)
    assert validated.value is None
    assert validated.availability is Availability.INVALID
    assert any(item.field is field and item.availability is Availability.INVALID for item in result.input_quality)


def test_unknown_unit_is_invalid() -> None:
    result = validate_decision_inputs(
        decision_inputs(measurement(DecisionInputField.INDOOR_TEMPERATURE, 22, "F"), valid_required_inputs()[1]),
        config(),
    )

    invalid = result.observation_for(DecisionInputField.INDOOR_TEMPERATURE)
    assert invalid.value is None
    assert invalid.quality_reason == "unit_mismatch"


def test_existing_normalizer_converts_before_canonical_input_validation() -> None:
    value, unit, reason = normalize_measurement(68.0, UNIT_FAHRENHEIT, "temperature")
    assert reason is None
    assert value == 20.0

    result = validate_decision_inputs(
        decision_inputs(
            measurement(DecisionInputField.INDOOR_TEMPERATURE, value, unit),
            valid_required_inputs()[1],
        ),
        config(),
    )
    assert result.observation_for(DecisionInputField.INDOOR_TEMPERATURE).value == 20.0


def test_ratio_and_wind_normalization_keep_canonical_units() -> None:
    humidity, humidity_unit, humidity_reason = normalize_measurement(0.5, "ratio", "humidity")
    wind, wind_unit, wind_reason = normalize_measurement(36.0, "km/h", "wind_speed")

    assert (humidity, humidity_unit, humidity_reason) == (50.0, "%", None)
    assert (wind, wind_unit, wind_reason) == (10.0, "m/s", None)


def test_naive_and_future_timestamps_are_rejected() -> None:
    naive = measurement(
        DecisionInputField.INDOOR_TEMPERATURE,
        22.0,
        "°C",
        observed_at=datetime(2026, 12, 5, 11),
    )
    result = validate_decision_inputs(
        decision_inputs(naive, valid_required_inputs()[1]), config()
    )
    assert result.observation_for(DecisionInputField.INDOOR_TEMPERATURE).value is None
    assert result.observation_for(DecisionInputField.INDOOR_TEMPERATURE).quality_reason == "invalid_timestamp"

    future = measurement(
        DecisionInputField.INDOOR_TEMPERATURE,
        22.0,
        "°C",
        observed_at=NOW + timedelta(seconds=1),
    )
    result = validate_decision_inputs(
        decision_inputs(future, valid_required_inputs()[1]), config()
    )
    assert result.observation_for(DecisionInputField.INDOOR_TEMPERATURE).value is None
    assert result.observation_for(DecisionInputField.INDOOR_TEMPERATURE).quality_reason == "future_timestamp"


def test_missing_source_and_invalid_validity_are_rejected() -> None:
    source_missing = measurement(
        DecisionInputField.INDOOR_TEMPERATURE, 22, "°C", source_id="  "
    )
    result = validate_decision_inputs(
        decision_inputs(source_missing, valid_required_inputs()[1]), config()
    )
    assert result.observation_for(DecisionInputField.INDOOR_TEMPERATURE).quality_reason == "missing_source"

    invalid = RuleInputMeasurement(
        DecisionInputField.INDOOR_TEMPERATURE,
        Observation(22.0, "°C", NOW, "sensor.temp", validity=Validity.INVALID),
    )
    result = validate_decision_inputs(
        decision_inputs(invalid, valid_required_inputs()[1]), config()
    )
    assert result.observation_for(DecisionInputField.INDOOR_TEMPERATURE).value is None


def test_co2_monitoring_can_be_enabled_without_a_configured_source() -> None:
    validate_decision_configuration(config(co2_enabled=True))


def test_co2_and_forecast_configuration_consistency_is_checked() -> None:
    with pytest.raises(ValueError, match="valid time"):
        validate_decision_configuration(config(DecisionInputField.FORECAST_TEMPERATURE))
    with pytest.raises(ValueError, match="forecast input"):
        validate_decision_configuration(config(DecisionInputField.FORECAST_VALID_AT))
    with pytest.raises(ValueError, match="configured_inputs"):
        validate_decision_configuration(config(DecisionInputField.WINDOW_STATE))


def test_forecast_valid_time_is_timezone_checked_and_cannot_be_in_the_past() -> None:
    forecast_config = config(
        DecisionInputField.FORECAST_TEMPERATURE,
        DecisionInputField.FORECAST_VALID_AT,
    )
    future_valid_at = measurement(
        DecisionInputField.FORECAST_VALID_AT,
        NOW + timedelta(minutes=30),
        "",
    )
    future_temperature = measurement(
        DecisionInputField.FORECAST_TEMPERATURE,
        19.0,
        "°C",
    )
    result = validate_decision_inputs(
        decision_inputs(*valid_required_inputs(), future_temperature, future_valid_at),
        forecast_config,
    )
    assert result.observation_for(DecisionInputField.FORECAST_VALID_AT).value == NOW + timedelta(minutes=30)

    past_valid_at = measurement(
        DecisionInputField.FORECAST_VALID_AT,
        NOW - timedelta(seconds=1),
        "",
    )
    result = validate_decision_inputs(
        decision_inputs(*valid_required_inputs(), future_temperature, past_valid_at),
        forecast_config,
    )
    assert result.observation_for(DecisionInputField.FORECAST_VALID_AT).value is None
    assert result.observation_for(DecisionInputField.FORECAST_VALID_AT).quality_reason == "forecast_in_past"


@pytest.mark.parametrize(
    ("freshness", "duration"),
    [(timedelta(0), 10), (timedelta(minutes=5), 0), (timedelta(minutes=5), True)],
)
def test_configuration_rejects_nonpositive_freshness_or_duration(freshness, duration) -> None:
    invalid = DecisionConfiguration(REQUIRED_FIELDS, freshness, duration, co2_enabled=False)
    with pytest.raises(ValueError):
        validate_decision_configuration(invalid)


def test_duplicate_fields_and_unconfigured_supplied_input_are_rejected() -> None:
    indoor, outdoor = valid_required_inputs()
    with pytest.raises(ValueError, match="duplicate"):
        validate_decision_inputs(decision_inputs(indoor, indoor), config())

    result = validate_decision_inputs(
        decision_inputs(indoor, outdoor, measurement(DecisionInputField.INDOOR_HUMIDITY, 50, "%")),
        config(),
    )
    assert result.observation_for(DecisionInputField.INDOOR_HUMIDITY).value is None
    assert result.observation_for(DecisionInputField.INDOOR_HUMIDITY).availability is Availability.INVALID


def test_action_contract_keeps_window_state_separate_and_duration_specific() -> None:
    opened = RuleDecisionResult(
        action=RecommendationAction.OPEN,
        disposition=DecisionDisposition.RECOMMENDED,
        primary_reason_code="comfort_open",
        reason_codes=("comfort_open",),
        blocking_conditions=(),
        unresolved_triggers=(),
        ventilation_duration_minutes=None,
        urgent=False,
        input_quality=(),
        evaluated_at=NOW,
        window_state=WindowState.NOT_CONFIGURED,
    )
    assert opened.action is RecommendationAction.OPEN
    assert opened.window_state is WindowState.NOT_CONFIGURED

    ventilate = RuleDecisionResult(
        action=RecommendationAction.VENTILATE,
        disposition=DecisionDisposition.RECOMMENDED,
        primary_reason_code="air_exchange",
        reason_codes=("air_exchange",),
        blocking_conditions=(),
        unresolved_triggers=(),
        ventilation_duration_minutes=10,
        urgent=False,
        input_quality=(),
        evaluated_at=NOW,
        window_state=WindowState.CLOSED,
    )
    assert ventilate.ventilation_duration_minutes == 10
    close = RuleDecisionResult(
        action=RecommendationAction.CLOSE,
        disposition=DecisionDisposition.RECOMMENDED,
        primary_reason_code="close_window",
        reason_codes=("close_window",),
        blocking_conditions=(),
        unresolved_triggers=(),
        ventilation_duration_minutes=None,
        urgent=True,
        input_quality=(),
        evaluated_at=NOW,
        window_state=WindowState.OPEN,
    )
    assert close.action is RecommendationAction.CLOSE
    assert close.window_state is WindowState.OPEN
    with pytest.raises(ValueError, match="duration"):
        RuleDecisionResult(
            action=RecommendationAction.OPEN,
            disposition=DecisionDisposition.RECOMMENDED,
            primary_reason_code="comfort_open",
            reason_codes=("comfort_open",),
            blocking_conditions=(),
            unresolved_triggers=(),
            ventilation_duration_minutes=10,
            urgent=False,
            input_quality=(),
            evaluated_at=NOW,
            window_state=WindowState.UNKNOWN,
        )


def test_blocked_and_insufficient_results_are_not_actionable() -> None:
    blocked = RuleDecisionResult(
        action=RecommendationAction.NONE,
        disposition=DecisionDisposition.BLOCKED,
        primary_reason_code="safety_block",
        reason_codes=("safety_block",),
        blocking_conditions=(BlockingCondition("unsafe_weather"),),
        unresolved_triggers=(),
        ventilation_duration_minutes=None,
        urgent=False,
        input_quality=(),
        evaluated_at=NOW,
        window_state=WindowState.OPEN,
    )
    assert blocked.action is RecommendationAction.NONE
    with pytest.raises(ValueError, match="unresolved trigger"):
        RuleDecisionResult(
            action=RecommendationAction.NONE,
            disposition=DecisionDisposition.INSUFFICIENT_DATA,
            primary_reason_code="missing_input",
            reason_codes=("missing_input",),
            blocking_conditions=(),
            unresolved_triggers=(),
            ventilation_duration_minutes=None,
            urgent=False,
            input_quality=(),
            evaluated_at=NOW,
            window_state=WindowState.UNKNOWN,
        )


def test_rule_safety_tradeoff_memory_and_trace_contracts_are_typed() -> None:
    trigger = EnvironmentalTrigger("high_co2", (DecisionInputField.INDOOR_CO2,))
    block = BlockingCondition("wind_block", DecisionInputField.OUTDOOR_WIND_SPEED)
    safety = SafetyAssessment(
        SafetyStatus.UNSAFE,
        blocking_conditions=(block,),
        reason_codes=("wind_block",),
    )
    rule = EnvironmentalRuleResult(
        "ventilation", RuleOutcome.BLOCKED, (trigger,),
        (DecisionTradeoff("co2_vs_wind", ("high_co2", "wind_block")),),
        (block,), safety,
    )
    assert rule.outcome is RuleOutcome.BLOCKED
    assert DecisionMemory("living_room", RecommendationAction.OPEN, NOW).last_action is RecommendationAction.OPEN
    assert DiagnosticTraceEntry("input.stale", "indoor_humidity").code == "input.stale"
    with pytest.raises(ValueError, match="blocking condition"):
        SafetyAssessment(SafetyStatus.UNSAFE)


def test_new_contracts_do_not_define_numeric_decision_fields() -> None:
    contract_types = (
        DecisionConfiguration,
        EnvironmentalRuleResult,
        SafetyAssessment,
        RuleDecisionResult,
    )
    forbidden = {"score", "weight", "penalty", "objective", "candidate_rank"}
    for contract in contract_types:
        assert not ({field.name for field in fields(contract)} & forbidden)
