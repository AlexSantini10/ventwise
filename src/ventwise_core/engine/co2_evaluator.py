"""Deterministic indoor CO2 ventilation rules, independent of action selection."""

from __future__ import annotations

from datetime import timedelta
from math import isfinite

from ..domain.constants import DEFAULT_FRESHNESS_SECONDS, MAX_CO2_PPM, MIN_CO2_PPM
from ..domain.decision_contracts import Availability, Observation, Validity
from ..domain.input_validation import validate_decision_measurement
from ..domain.rule_contracts import (
    Co2MonitoringStatus,
    Co2Trend,
    Co2VentilationAssessment,
    Co2VentilationConfiguration,
    DecisionInputField,
    EnvironmentalRuleResult,
    EnvironmentalTrigger,
    InputQuality,
    RuleInputMeasurement,
    RuleOutcome,
    ValidatedDecisionInputs,
)


_CO2_FIELD = DecisionInputField.INDOOR_CO2
_USABLE_AVAILABILITY = {Availability.AVAILABLE, Availability.ESTIMATED}


def evaluate_co2_ventilation(
    inputs: ValidatedDecisionInputs,
    configuration: Co2VentilationConfiguration = Co2VentilationConfiguration(),
    *,
    previous_demand_active: bool = False,
    previous_observation: Observation[float] | None = None,
    max_observation_age: timedelta = timedelta(seconds=DEFAULT_FRESHNESS_SECONDS),
) -> Co2VentilationAssessment:
    """Classify current CO2 demand and optionally expose an observed trend.

    The configured threshold is used for both activation and recovery. At the
    threshold, an inactive demand activates and an active demand recovers.
    Trends are diagnostics only and never alter the demand classification.
    """

    if not isinstance(inputs, ValidatedDecisionInputs):
        raise ValueError("inputs must be ValidatedDecisionInputs")
    if not isinstance(configuration, Co2VentilationConfiguration):
        raise ValueError("configuration must be Co2VentilationConfiguration")
    if not isinstance(previous_demand_active, bool):
        raise ValueError("previous_demand_active must be a bool")
    if not isinstance(max_observation_age, timedelta) or max_observation_age <= timedelta(0):
        raise ValueError("max_observation_age must be positive")

    quality = next(
        (item for item in inputs.input_quality if item.field is _CO2_FIELD),
        InputQuality(_CO2_FIELD, Availability.UNCONFIGURED, "input_not_configured"),
    )
    observation = inputs.observation_for(_CO2_FIELD)

    if not configuration.enabled:
        return _assessment(
            Co2MonitoringStatus.DISABLED,
            False,
            Co2Trend.UNKNOWN,
            None,
            None,
            "co2_monitoring_disabled",
            quality,
            _rule("co2_monitoring", RuleOutcome.NOT_MATCHED),
            _rule("co2_ventilation_demand", RuleOutcome.NOT_MATCHED),
            _rule("co2_trend_diagnostic", RuleOutcome.NOT_MATCHED),
        )

    if quality.availability is Availability.UNCONFIGURED:
        return _unavailable(quality)

    value, input_error = _read_current_value(observation, quality)
    if input_error is not None:
        return _unknown(quality, input_error)
    assert value is not None and observation is not None

    trend, trend_delta, trend_quality, trend_reason = _evaluate_trend(
        inputs,
        observation,
        previous_observation,
        max_observation_age,
    )
    reasons = [f"co2_trend_{trend.value}"]
    if trend_reason is not None:
        reasons.append(trend_reason)
    trend_rule = _rule(
        "co2_trend_diagnostic",
        RuleOutcome.MATCHED if trend is not Co2Trend.UNKNOWN else RuleOutcome.UNRESOLVED,
        f"co2_trend_{trend.value}" if trend is not Co2Trend.UNKNOWN else None,
    )

    threshold = float(configuration.threshold_ppm)
    if previous_demand_active and value <= threshold:
        demand_active = False
        reasons.extend(("co2_at_or_below_recovery_threshold", "co2_demand_cleared"))
        demand_rule = _rule(
            "co2_ventilation_demand",
            RuleOutcome.MATCHED,
            "co2_demand_recovered",
        )
    elif value >= threshold:
        demand_active = True
        if previous_demand_active:
            reasons.extend(("co2_above_recovery_threshold", "co2_demand_remains_active"))
            demand_code = "co2_bounded_ventilation_demand_remains_active"
        else:
            reasons.extend(("co2_activation_threshold_reached", "co2_bounded_ventilation_demand"))
            demand_code = "co2_bounded_ventilation_demand"
        demand_rule = _rule(
            "co2_ventilation_demand", RuleOutcome.MATCHED, demand_code
        )
    else:
        demand_active = False
        reasons.extend(("co2_below_activation_threshold", "co2_at_or_below_recovery_threshold"))
        demand_rule = _rule("co2_ventilation_demand", RuleOutcome.NOT_MATCHED)

    if quality.availability is Availability.ESTIMATED:
        reasons.append("co2_measurement_estimated")
    return Co2VentilationAssessment(
        status=Co2MonitoringStatus.AVAILABLE,
        demand_active=demand_active,
        trend=trend,
        indoor_co2_ppm=value,
        trend_delta_ppm=trend_delta,
        rule_results=(
            _rule("co2_monitoring", RuleOutcome.MATCHED),
            demand_rule,
            trend_rule,
        ),
        reason_codes=tuple(dict.fromkeys(reasons)),
        input_quality=(quality,),
        trend_input_quality=trend_quality,
    )


def _read_current_value(
    observation: Observation[float] | None,
    quality: InputQuality,
) -> tuple[float | None, str | None]:
    if quality.availability not in _USABLE_AVAILABILITY:
        return None, f"co2_input_{quality.reason_code or quality.availability.value}"
    if observation is None or observation.value is None:
        return None, "co2_input_missing"
    if (
        observation.validity is not Validity.VALID
        or observation.availability not in _USABLE_AVAILABILITY
        or observation.unit != "ppm"
        or isinstance(observation.value, bool)
        or not isinstance(observation.value, (int, float))
        or not isfinite(float(observation.value))
        or not MIN_CO2_PPM <= float(observation.value) <= MAX_CO2_PPM
    ):
        return None, "co2_input_invalid"
    return float(observation.value), None


def _evaluate_trend(
    inputs: ValidatedDecisionInputs,
    current: Observation[float],
    previous: Observation[float] | None,
    max_observation_age: timedelta,
) -> tuple[Co2Trend, float | None, InputQuality | None, str | None]:
    if previous is None:
        return Co2Trend.UNKNOWN, None, None, "co2_trend_previous_reading_not_provided"

    try:
        validated, quality = validate_decision_measurement(
            RuleInputMeasurement(_CO2_FIELD, previous),
            inputs.evaluated_at,
            max_observation_age,
        )
    except ValueError:
        return (
            Co2Trend.UNKNOWN,
            None,
            InputQuality(_CO2_FIELD, Availability.INVALID, "invalid_previous_reading"),
            "co2_trend_previous_reading_invalid",
        )

    old = validated.observation
    if quality.availability not in _USABLE_AVAILABILITY or old.value is None:
        reason = quality.reason_code or quality.availability.value
        return Co2Trend.UNKNOWN, None, quality, f"co2_trend_previous_reading_{reason}"
    if current.source_id != old.source_id:
        return (
            Co2Trend.UNKNOWN,
            None,
            quality,
            "co2_trend_source_mismatch",
        )
    if current.observed_at is None or old.observed_at is None or current.observed_at <= old.observed_at:
        return (
            Co2Trend.UNKNOWN,
            None,
            quality,
            "co2_trend_timestamps_not_increasing",
        )

    delta = float(current.value) - float(old.value)
    trend = (
        Co2Trend.INCREASING
        if delta > 0
        else Co2Trend.DECREASING
        if delta < 0
        else Co2Trend.STABLE
    )
    reason = "co2_trend_uses_estimated_input" if quality.availability is Availability.ESTIMATED or current.availability is Availability.ESTIMATED else None
    return trend, delta, quality, reason


def _unavailable(quality: InputQuality) -> Co2VentilationAssessment:
    reason = "co2_source_not_configured"
    return Co2VentilationAssessment(
        status=Co2MonitoringStatus.UNAVAILABLE,
        demand_active=None,
        trend=Co2Trend.UNKNOWN,
        indoor_co2_ppm=None,
        trend_delta_ppm=None,
        rule_results=(
            _rule("co2_monitoring", RuleOutcome.UNRESOLVED),
            _rule("co2_ventilation_demand", RuleOutcome.UNRESOLVED),
            _rule("co2_trend_diagnostic", RuleOutcome.UNRESOLVED),
        ),
        reason_codes=(reason,),
        input_quality=(quality,),
    )


def _unknown(quality: InputQuality, reason: str) -> Co2VentilationAssessment:
    return Co2VentilationAssessment(
        status=Co2MonitoringStatus.UNKNOWN,
        demand_active=None,
        trend=Co2Trend.UNKNOWN,
        indoor_co2_ppm=None,
        trend_delta_ppm=None,
        rule_results=(
            _rule("co2_monitoring", RuleOutcome.MATCHED),
            _rule("co2_ventilation_demand", RuleOutcome.UNRESOLVED),
            _rule("co2_trend_diagnostic", RuleOutcome.UNRESOLVED),
        ),
        reason_codes=(reason, "co2_assessment_unknown"),
        input_quality=(quality,),
    )


def _assessment(
    status: Co2MonitoringStatus,
    demand_active: bool | None,
    trend: Co2Trend,
    value: float | None,
    trend_delta: float | None,
    reason: str,
    quality: InputQuality,
    *rules: EnvironmentalRuleResult,
) -> Co2VentilationAssessment:
    return Co2VentilationAssessment(
        status=status,
        demand_active=demand_active,
        trend=trend,
        indoor_co2_ppm=value,
        trend_delta_ppm=trend_delta,
        rule_results=tuple(rules),
        reason_codes=(reason,),
        input_quality=(quality,),
    )


def _rule(
    code: str,
    outcome: RuleOutcome,
    trigger_code: str | None = None,
) -> EnvironmentalRuleResult:
    triggers = (
        (EnvironmentalTrigger(trigger_code, (_CO2_FIELD,)),)
        if trigger_code is not None
        else ()
    )
    return EnvironmentalRuleResult(code, outcome, triggers=triggers)
