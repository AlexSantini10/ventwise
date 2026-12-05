"""Deterministic evaluation of current outdoor safety evidence."""

from __future__ import annotations

from datetime import timedelta

from ..domain.decision_contracts import Availability
from ..domain.input_validation import validate_decision_measurement
from ..domain.rule_contracts import (
    BlockingCondition,
    DecisionInputField,
    InputQuality,
    RuleInputMeasurement,
    SafetyAssessment,
    SafetyPolicyConfiguration,
    SafetyPolicyMode,
    SafetyStatus,
    ValidatedDecisionInputs,
    WindowState,
)


_SEVERE_CONDITION_TOKENS = (
    "thunder",
    "lightning",
    "storm",
    "hail",
    "tornado",
    "hurricane",
    "blizzard",
)
_PRECIPITATION_ADVISORY_TOKENS = ("rainy", "pouring", "snowy", "snowy-rain")
_WIND_LIMIT_M_S = 12.0
_GUST_LIMIT_M_S = 15.0


def evaluate_safety(
    inputs: ValidatedDecisionInputs,
    policies: SafetyPolicyConfiguration,
    *,
    max_observation_age: timedelta = timedelta(minutes=15),
) -> SafetyAssessment:
    """Evaluate every configured current-weather safety policy independently.

    Forecast, particulate matter, pollen, and precipitation measurements are
    intentionally excluded. Rain and snow can only be recognized through the
    current provider condition string in this phase.
    """

    quality_by_field = {item.field: item for item in inputs.input_quality}
    observations = {item.field: item.observation for item in inputs.measurements}
    used_quality: list[InputQuality] = []
    unresolved: list[InputQuality] = []
    reason_codes: list[str] = []
    advisory_codes: list[str] = []
    non_restricting_codes: list[str] = []
    hard_blocks: list[BlockingCondition] = []

    def add_reason(code: str, category: str | None = None) -> None:
        if code not in reason_codes:
            reason_codes.append(code)
        if category == "advisory" and code not in advisory_codes:
            advisory_codes.append(code)
        elif category == "non_restricting" and code not in non_restricting_codes:
            non_restricting_codes.append(code)

    def reading(field: DecisionInputField) -> tuple[object | None, InputQuality]:
        quality = quality_by_field.get(
            field,
            InputQuality(field, Availability.UNCONFIGURED, "input_not_configured"),
        )
        observation = observations.get(field)
        if observation is None:
            return None, quality
        measurement = RuleInputMeasurement(field, observation)
        validated, validated_quality = validate_decision_measurement(
            measurement,
            inputs.evaluated_at,
            observation.freshness or max_observation_age,
        )
        if validated_quality != quality:
            quality = validated_quality
        return validated.observation.value, quality

    def required_reading(field: DecisionInputField) -> object | None:
        value, quality = reading(field)
        used_quality.append(quality)
        if quality.availability is not Availability.AVAILABLE or value is None:
            unresolved.append(quality)
            code = _quality_reason_code(field, quality)
            add_reason(code)
            return None
        return value

    def optional_reading(field: DecisionInputField) -> object | None:
        value, quality = reading(field)
        if quality.availability is Availability.AVAILABLE and value is not None:
            used_quality.append(quality)
            return value
        return None

    condition_mode = policies.severe_weather
    precipitation_mode = policies.rain_snow
    condition_needed = any(
        mode is SafetyPolicyMode.BLOCKING
        for mode in (condition_mode, precipitation_mode)
    )
    condition_observed = False
    condition_value: str | None = None
    if condition_mode is not SafetyPolicyMode.DISABLED or precipitation_mode is not SafetyPolicyMode.DISABLED:
        if condition_needed:
            raw_condition = required_reading(DecisionInputField.OUTDOOR_CONDITION)
            condition_observed = raw_condition is not None
            condition_value = str(raw_condition).strip().lower() if raw_condition is not None else None
        else:
            raw_condition, condition_quality = reading(DecisionInputField.OUTDOOR_CONDITION)
            if condition_quality.availability is Availability.AVAILABLE and raw_condition is not None:
                used_quality.append(condition_quality)
                condition_observed = True
                condition_value = str(raw_condition).strip().lower()

    if condition_observed and condition_value is not None:
        if condition_mode is not SafetyPolicyMode.DISABLED:
            if any(token in condition_value for token in _SEVERE_CONDITION_TOKENS):
                code = "severe_weather"
                if condition_mode is SafetyPolicyMode.BLOCKING:
                    hard_blocks.append(BlockingCondition(code, DecisionInputField.OUTDOOR_CONDITION))
                    add_reason(code)
                else:
                    add_reason("severe_weather_advisory", "advisory")
            else:
                add_reason("weather_condition_clear", "non_restricting")
        if precipitation_mode is not SafetyPolicyMode.DISABLED:
            if any(token in condition_value for token in _PRECIPITATION_ADVISORY_TOKENS):
                if precipitation_mode is SafetyPolicyMode.BLOCKING:
                    code = "precipitation_condition"
                    hard_blocks.append(BlockingCondition(code, DecisionInputField.OUTDOOR_CONDITION))
                    add_reason(code)
                else:
                    add_reason("precipitation_advisory", "advisory")
            else:
                add_reason("no_precipitation_condition", "non_restricting")

    wind_mode = policies.wind
    if wind_mode is not SafetyPolicyMode.DISABLED:
        wind_value = (
            required_reading(DecisionInputField.OUTDOOR_WIND_SPEED)
            if wind_mode is SafetyPolicyMode.BLOCKING
            else optional_reading(DecisionInputField.OUTDOOR_WIND_SPEED)
        )
        if wind_value is not None:
            if float(wind_value) >= _WIND_LIMIT_M_S:
                if wind_mode is SafetyPolicyMode.BLOCKING:
                    code = "unsafe_wind"
                    hard_blocks.append(BlockingCondition(code, DecisionInputField.OUTDOOR_WIND_SPEED))
                    add_reason(code)
                else:
                    add_reason("wind_advisory", "advisory")
            else:
                add_reason("wind_within_limit", "non_restricting")

    gust_mode = policies.gust
    if gust_mode is not SafetyPolicyMode.DISABLED:
        gust_value = (
            required_reading(DecisionInputField.OUTDOOR_WIND_GUST)
            if gust_mode is SafetyPolicyMode.BLOCKING
            else optional_reading(DecisionInputField.OUTDOOR_WIND_GUST)
        )
        if gust_value is not None:
            if float(gust_value) >= _GUST_LIMIT_M_S:
                if gust_mode is SafetyPolicyMode.BLOCKING:
                    code = "unsafe_gust"
                    hard_blocks.append(BlockingCondition(code, DecisionInputField.OUTDOOR_WIND_GUST))
                    add_reason(code)
                else:
                    add_reason("gust_advisory", "advisory")
            else:
                add_reason("gust_within_limit", "non_restricting")

    if not reason_codes:
        add_reason("no_active_safety_policy", "non_restricting")

    status = (
        SafetyStatus.UNSAFE
        if hard_blocks
        else SafetyStatus.UNKNOWN
        if unresolved
        else SafetyStatus.SAFE
    )
    close_requested = status is SafetyStatus.UNSAFE and inputs.window_state is not WindowState.CLOSED
    conditional_close = close_requested and inputs.window_state in {
        WindowState.NOT_CONFIGURED,
        WindowState.UNKNOWN,
        WindowState.UNAVAILABLE,
    }
    urgent = close_requested
    if conditional_close:
        add_reason("close_conditional_window_state")
    elif status is SafetyStatus.UNSAFE and not close_requested:
        add_reason("window_already_closed", "non_restricting")

    return SafetyAssessment(
        status=status,
        input_quality=tuple(_deduplicate_quality(used_quality)),
        blocking_conditions=tuple(_deduplicate_blocks(hard_blocks)),
        unresolved_inputs=tuple(_deduplicate_quality(unresolved)),
        reason_codes=tuple(reason_codes),
        advisory_reason_codes=tuple(advisory_codes),
        non_restricting_reason_codes=tuple(non_restricting_codes),
        close_requested=close_requested,
        close_is_conditional=conditional_close,
        urgent=urgent,
    )


def _quality_reason_code(field: DecisionInputField, quality: InputQuality) -> str:
    suffix = quality.availability.value
    if quality.reason_code:
        suffix = quality.reason_code.removeprefix("input_").replace("_", "_")
    return f"safety_{field.value}_{suffix}"


def _deduplicate_quality(items: list[InputQuality]) -> list[InputQuality]:
    return list(dict.fromkeys(items))


def _deduplicate_blocks(items: list[BlockingCondition]) -> list[BlockingCondition]:
    return list(dict.fromkeys(items))
