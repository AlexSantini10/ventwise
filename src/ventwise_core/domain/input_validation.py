"""Validation for rule-engine inputs, independent of Home Assistant."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from math import isfinite

from .decision_contracts import Availability, Observation, Validity
from .rule_contracts import (
    BlockingCondition,
    DecisionConfiguration,
    DecisionInputField,
    DecisionInputs,
    InputQuality,
    RuleInputMeasurement,
    ValidatedDecisionInputs,
    WindowState,
)


_REQUIRED_FIELDS = frozenset(
    {DecisionInputField.INDOOR_TEMPERATURE, DecisionInputField.OUTDOOR_TEMPERATURE}
)
_CONFIGURABLE_MEASUREMENT_FIELDS = frozenset(set(DecisionInputField) - {DecisionInputField.WINDOW_STATE})
_FORECAST_FIELDS = frozenset(
    {
        DecisionInputField.FORECAST_TEMPERATURE,
        DecisionInputField.FORECAST_HUMIDITY,
        DecisionInputField.FORECAST_WIND_SPEED,
        DecisionInputField.FORECAST_WIND_GUST,
        DecisionInputField.FORECAST_CONDITION,
        DecisionInputField.FORECAST_PRECIPITATION_PROBABILITY,
    }
)
_NUMERIC_DOMAINS: dict[DecisionInputField, tuple[str, float, float]] = {
    DecisionInputField.INDOOR_TEMPERATURE: ("°C", -90.0, 70.0),
    DecisionInputField.OUTDOOR_TEMPERATURE: ("°C", -90.0, 70.0),
    DecisionInputField.FORECAST_TEMPERATURE: ("°C", -90.0, 70.0),
    DecisionInputField.INDOOR_HUMIDITY: ("%", 0.0, 100.0),
    DecisionInputField.OUTDOOR_HUMIDITY: ("%", 0.0, 100.0),
    DecisionInputField.FORECAST_HUMIDITY: ("%", 0.0, 100.0),
    DecisionInputField.INDOOR_CO2: ("ppm", 0.0, 100000.0),
    DecisionInputField.OUTDOOR_WIND_SPEED: ("m/s", 0.0, 150.0),
    DecisionInputField.OUTDOOR_WIND_GUST: ("m/s", 0.0, 150.0),
    DecisionInputField.FORECAST_WIND_SPEED: ("m/s", 0.0, 150.0),
    DecisionInputField.FORECAST_WIND_GUST: ("m/s", 0.0, 150.0),
    DecisionInputField.OUTDOOR_PRESSURE: ("hPa", 0.0, float("inf")),
    DecisionInputField.FORECAST_PRECIPITATION_PROBABILITY: ("%", 0.0, 100.0),
}
_STRING_FIELDS = frozenset(
    {DecisionInputField.OUTDOOR_CONDITION, DecisionInputField.FORECAST_CONDITION}
)


def validate_decision_configuration(config: DecisionConfiguration) -> None:
    """Raise `ValueError` for invalid or internally inconsistent settings."""

    if not isinstance(config.configured_inputs, frozenset) or any(
        not isinstance(item, DecisionInputField) or item not in _CONFIGURABLE_MEASUREMENT_FIELDS
        for item in config.configured_inputs
    ):
        raise ValueError("configured_inputs must be a frozenset of DecisionInputField values")
    if not isinstance(config.co2_enabled, bool):
        raise ValueError("co2_enabled must be a bool")
    if not isinstance(config.max_observation_age, timedelta) or config.max_observation_age <= timedelta(0):
        raise ValueError("max_observation_age must be positive")
    if (
        isinstance(config.ventilation_duration_minutes, bool)
        or not isinstance(config.ventilation_duration_minutes, int)
        or config.ventilation_duration_minutes <= 0
    ):
        raise ValueError("ventilation_duration_minutes must be positive")
    if not _REQUIRED_FIELDS <= config.configured_inputs:
        raise ValueError("indoor and outdoor temperature inputs must be configured")
    if config.co2_enabled and DecisionInputField.INDOOR_CO2 not in config.configured_inputs:
        raise ValueError("CO2 cannot be enabled without a configured CO2 input")
    if config.configured_inputs & _FORECAST_FIELDS and (
        DecisionInputField.FORECAST_VALID_AT not in config.configured_inputs
    ):
        raise ValueError("configured forecast inputs require a configured valid time")
    if DecisionInputField.FORECAST_VALID_AT in config.configured_inputs and not (
        config.configured_inputs & _FORECAST_FIELDS
    ):
        raise ValueError("forecast valid time requires at least one configured forecast input")


def validate_decision_inputs(
    inputs: DecisionInputs,
    config: DecisionConfiguration,
) -> ValidatedDecisionInputs:
    """Validate fields without turning optional input failures into global failure.

    Invalid and stale readings are retained as quality states but their values
    are cleared so downstream rules cannot accidentally treat them as normal.
    Missing required temperature fields create blockers. Missing optional fields
    remain local to those inputs.
    """

    validate_decision_configuration(config)
    if not isinstance(inputs.room_id, str) or not inputs.room_id.strip():
        raise ValueError("room_id must not be empty")
    _require_aware(inputs.evaluated_at, "evaluated_at")
    if not isinstance(inputs.window_state, WindowState):
        raise ValueError("window_state must be a WindowState")

    seen: set[DecisionInputField] = set()
    validated: list[RuleInputMeasurement] = []
    qualities: list[InputQuality] = []
    blockers: list[BlockingCondition] = []
    for measurement in inputs.measurements:
        if not isinstance(measurement.observation, Observation):
            raise ValueError("measurement observation must be an Observation")
        if not isinstance(measurement.field, DecisionInputField):
            raise ValueError("measurement field must be a DecisionInputField")
            if measurement.field is DecisionInputField.WINDOW_STATE:
                raise ValueError("window state is provided separately from measurements")
        if measurement.field in seen:
            raise ValueError(f"duplicate input field: {measurement.field.value}")
        seen.add(measurement.field)
        if measurement.field not in config.configured_inputs:
            validated.append(_invalid_measurement(measurement, "input_not_configured"))
            qualities.append(InputQuality(measurement.field, Availability.INVALID, "input_not_configured"))
            blockers.append(BlockingCondition("input_not_configured", measurement.field))
            continue
        result, quality = _validate_measurement(
            measurement, inputs.evaluated_at, config.max_observation_age
        )
        validated.append(result)
        qualities.append(quality)
        if measurement.field in _REQUIRED_FIELDS and quality.availability not in {
            Availability.AVAILABLE,
            Availability.ESTIMATED,
        }:
            blockers.append(BlockingCondition("required_input_unavailable", measurement.field))

    for field in sorted(_CONFIGURABLE_MEASUREMENT_FIELDS - seen, key=lambda item: item.value):
        configured = field in config.configured_inputs
        availability = Availability.MISSING if configured else Availability.UNCONFIGURED
        reason = "configured_input_missing" if configured else "input_not_configured"
        qualities.append(InputQuality(field, availability, reason))
        if configured and field in _REQUIRED_FIELDS:
            blockers.append(BlockingCondition("required_input_unavailable", field))

    if inputs.window_state is WindowState.NOT_CONFIGURED:
        qualities.append(InputQuality(DecisionInputField.WINDOW_STATE, Availability.UNCONFIGURED, "window_contact_not_configured"))
    elif inputs.window_state in {WindowState.UNKNOWN, WindowState.UNAVAILABLE}:
        qualities.append(InputQuality(DecisionInputField.WINDOW_STATE, Availability.MISSING, "window_state_unknown"))
    else:
        qualities.append(InputQuality(DecisionInputField.WINDOW_STATE, Availability.AVAILABLE))

    validated.sort(key=lambda item: item.field.value)
    qualities.sort(key=lambda item: item.field.value)
    return ValidatedDecisionInputs(
        room_id=inputs.room_id,
        evaluated_at=inputs.evaluated_at,
        window_state=inputs.window_state,
        measurements=tuple(validated),
        input_quality=tuple(qualities),
        blocking_conditions=tuple(blockers),
    )


def validate_decision_measurement(
    measurement: RuleInputMeasurement,
    evaluated_at: datetime,
    max_age: timedelta,
) -> tuple[RuleInputMeasurement, InputQuality]:
    """Validate one canonical measurement using the shared domain rules."""

    _require_aware(evaluated_at, "evaluated_at")
    if not isinstance(measurement, RuleInputMeasurement):
        raise ValueError("measurement must be a RuleInputMeasurement")
    if not isinstance(measurement.field, DecisionInputField):
        raise ValueError("measurement field must be a DecisionInputField")
    if not isinstance(measurement.observation, Observation):
        raise ValueError("measurement observation must be an Observation")
    if not isinstance(max_age, timedelta) or max_age <= timedelta(0):
        raise ValueError("max_age must be positive")
    return _validate_measurement(measurement, evaluated_at, max_age)


def _validate_measurement(
    measurement: RuleInputMeasurement,
    evaluated_at: datetime,
    max_age: timedelta,
) -> tuple[RuleInputMeasurement, InputQuality]:
    observation = measurement.observation
    if observation.availability is Availability.UNCONFIGURED:
        invalid = replace(
            observation,
            value=None,
            availability=Availability.INVALID,
            validity=Validity.INVALID,
            quality_reason="configured_input_unconfigured",
        )
        return (
            RuleInputMeasurement(measurement.field, invalid),
            InputQuality(measurement.field, Availability.INVALID, "configured_input_unconfigured"),
        )
    if observation.availability not in {Availability.AVAILABLE, Availability.ESTIMATED}:
        if observation.value is not None:
            observation = replace(observation, value=None)
        return (
            RuleInputMeasurement(measurement.field, observation),
            InputQuality(measurement.field, observation.availability, observation.quality_reason),
        )

    reason: str | None = None
    if observation.validity is not Validity.VALID:
        reason = "invalid_observation"
    elif observation.value is None:
        reason = "missing_value"
    elif not isinstance(observation.source_id, str) or not observation.source_id.strip():
        reason = "missing_source"
    elif observation.unit != _expected_unit(measurement.field):
        reason = "unit_mismatch"
    elif measurement.field in _STRING_FIELDS:
        if not isinstance(observation.value, str) or not observation.value.strip():
            reason = "invalid_condition"
        elif observation.value.strip().casefold() in {"unknown", "unavailable", "none"}:
            reason = "missing_condition"
    elif measurement.field is DecisionInputField.FORECAST_VALID_AT:
        if not isinstance(observation.value, datetime):
            reason = "invalid_forecast_time"
        else:
            try:
                _require_aware(observation.value, "forecast_valid_at")
            except ValueError:
                reason = "invalid_forecast_time"
            else:
                if observation.value < evaluated_at:
                    reason = "forecast_in_past"
    else:
        value = observation.value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            reason = "non_numeric_value"
        elif not isfinite(float(value)):
            reason = "non_finite_value"
        else:
            _, minimum, maximum = _NUMERIC_DOMAINS[measurement.field]
            if not minimum <= float(value) <= maximum:
                reason = "value_out_of_range"
            elif measurement.field is DecisionInputField.OUTDOOR_PRESSURE and float(value) <= 0:
                reason = "value_out_of_range"

    if reason is None:
        if observation.observed_at is None:
            reason = "missing_timestamp"
        else:
            try:
                _require_aware(observation.observed_at, "observed_at")
            except ValueError:
                reason = "invalid_timestamp"
            else:
                if observation.observed_at > evaluated_at:
                    reason = "future_timestamp"
                elif observation.freshness is not None and (
                    not isinstance(observation.freshness, timedelta)
                    or observation.freshness <= timedelta(0)
                ):
                    reason = "invalid_freshness"
                elif evaluated_at - observation.observed_at > (observation.freshness or max_age):
                    reason = "stale_observation"

    if reason is not None:
        invalid = replace(
            observation,
            value=None,
            availability=(
                Availability.STALE
                if reason == "stale_observation"
                else Availability.MISSING
                if reason == "missing_condition"
                else Availability.INVALID
            ),
            validity=Validity.INVALID,
            quality_reason=reason,
        )
        quality = InputQuality(measurement.field, invalid.availability, reason)
        return RuleInputMeasurement(measurement.field, invalid), quality

    if isinstance(observation.value, (int, float)) and not isinstance(observation.value, bool):
        observation = replace(observation, value=float(observation.value))
    quality = InputQuality(measurement.field, observation.availability)
    return RuleInputMeasurement(measurement.field, observation), quality


def _invalid_measurement(
    measurement: RuleInputMeasurement,
    reason: str,
) -> RuleInputMeasurement:
    invalid = replace(
        measurement.observation,
        value=None,
        availability=Availability.INVALID,
        validity=Validity.INVALID,
        quality_reason=reason,
    )
    return RuleInputMeasurement(measurement.field, invalid)


def _expected_unit(field: DecisionInputField) -> str:
    if field in _NUMERIC_DOMAINS:
        return _NUMERIC_DOMAINS[field][0]
    if field is DecisionInputField.FORECAST_VALID_AT:
        return ""
    return ""


def _require_aware(value: datetime, name: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
