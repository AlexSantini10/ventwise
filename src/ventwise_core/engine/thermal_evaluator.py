"""Deterministic current-temperature rules, independent of action selection."""

from __future__ import annotations

from math import isfinite

from ..domain.decision_contracts import Availability, Validity
from ..domain.rule_contracts import (
    DecisionInputField,
    EnvironmentalRuleResult,
    EnvironmentalTrigger,
    IndoorTemperatureState,
    InputQuality,
    OutdoorThermalEffect,
    RuleOutcome,
    ThermalComfortAssessment,
    ThermalComfortConfiguration,
    ThermalOpeningSuitability,
    ValidatedDecisionInputs,
)


_THERMAL_FIELDS = (
    DecisionInputField.INDOOR_TEMPERATURE,
    DecisionInputField.OUTDOOR_TEMPERATURE,
)
_USABLE_AVAILABILITY = {Availability.AVAILABLE, Availability.ESTIMATED}


def evaluate_thermal_comfort(
    inputs: ValidatedDecisionInputs,
    configuration: ThermalComfortConfiguration = ThermalComfortConfiguration(),
) -> ThermalComfortAssessment:
    """Classify indoor comfort and outdoor-air effects without choosing an action.

    The comfort band includes both boundaries. A non-zero indoor/outdoor
    gradient is meaningful when its absolute difference is at least the
    configured minimum. Values are already normalized to Celsius by the input
    validation boundary.
    """

    if not isinstance(inputs, ValidatedDecisionInputs):
        raise ValueError("inputs must be ValidatedDecisionInputs")
    if not isinstance(configuration, ThermalComfortConfiguration):
        raise ValueError("configuration must be ThermalComfortConfiguration")

    quality_by_field = {item.field: item for item in inputs.input_quality}
    readings = {
        field: _validated_temperature(inputs, field, quality_by_field)
        for field in _THERMAL_FIELDS
    }
    indoor_value, indoor_quality, indoor_error = readings[
        DecisionInputField.INDOOR_TEMPERATURE
    ]
    outdoor_value, outdoor_quality, outdoor_error = readings[
        DecisionInputField.OUTDOOR_TEMPERATURE
    ]
    input_quality = (indoor_quality, outdoor_quality)
    reasons: list[str] = []

    if indoor_error:
        reasons.append(indoor_error)
        indoor_state = IndoorTemperatureState.UNKNOWN
    else:
        indoor_state = _classify_indoor(indoor_value, configuration)
        reasons.append(f"indoor_temperature_{indoor_state.value}")
        if indoor_state is IndoorTemperatureState.WITHIN_TARGET:
            reasons.append("thermal_demand_cleared")

    state_rule = _rule_result(
        "thermal_indoor_classification",
        RuleOutcome.UNRESOLVED if indoor_error else RuleOutcome.MATCHED,
        indoor_error or f"indoor_temperature_{indoor_state.value}",
        (DecisionInputField.INDOOR_TEMPERATURE,),
    )

    if outdoor_error:
        reasons.append(outdoor_error)

    if indoor_value is None or outdoor_value is None:
        effect = OutdoorThermalEffect.UNKNOWN
        suitability = ThermalOpeningSuitability.UNKNOWN
        reasons.extend(("outdoor_thermal_effect_unknown", "opening_suitability_unknown"))
        effect_rule = _rule_result(
            "thermal_outdoor_effect",
            RuleOutcome.UNRESOLVED,
            "thermal_temperature_evidence_incomplete",
            _THERMAL_FIELDS,
        )
        suitability_rule = _rule_result(
            "thermal_opening_suitability",
            RuleOutcome.UNRESOLVED,
            "thermal_temperature_evidence_incomplete",
            _THERMAL_FIELDS,
        )
    else:
        effect, suitability, effect_reasons, suitability_reasons = _classify_effect(
            indoor_value,
            outdoor_value,
            indoor_state,
            configuration,
        )
        reasons.extend(effect_reasons)
        reasons.extend(suitability_reasons)
        effect_rule = _rule_result(
            "thermal_outdoor_effect",
            RuleOutcome.MATCHED,
            f"outdoor_thermal_effect_{effect.value}",
            _THERMAL_FIELDS,
        )
        suitability_code = {
            ThermalOpeningSuitability.CONTINUOUS: "continuous_opening_suitable",
            ThermalOpeningSuitability.BOUNDED: "bounded_opening_suitable",
            ThermalOpeningSuitability.NOT_INDICATED: "continuous_opening_not_indicated",
            ThermalOpeningSuitability.UNKNOWN: "opening_suitability_unknown",
        }[suitability]
        suitability_rule = _rule_result(
            "thermal_opening_suitability",
            RuleOutcome.MATCHED,
            suitability_code,
            _THERMAL_FIELDS,
        )

    unique_reasons = tuple(dict.fromkeys(reasons))
    return ThermalComfortAssessment(
        indoor_state=indoor_state,
        outdoor_effect=effect,
        opening_suitability=suitability,
        rule_results=(state_rule, effect_rule, suitability_rule),
        reason_codes=unique_reasons,
        input_quality=input_quality,
    )


def _validated_temperature(
    inputs: ValidatedDecisionInputs,
    field: DecisionInputField,
    quality_by_field: dict[DecisionInputField, InputQuality],
) -> tuple[float | None, InputQuality, str | None]:
    quality = quality_by_field.get(
        field,
        InputQuality(field, Availability.UNCONFIGURED, "input_not_configured"),
    )
    observation = inputs.observation_for(field)
    error = None
    if quality.availability not in _USABLE_AVAILABILITY:
        error = _input_reason(field, quality.reason_code or quality.availability.value)
    elif observation is None or observation.value is None:
        error = _input_reason(field, quality.reason_code or "missing_value")
    elif (
        observation.validity is not Validity.VALID
        or observation.availability not in _USABLE_AVAILABILITY
        or observation.unit != "°C"
        or isinstance(observation.value, bool)
        or not isinstance(observation.value, (int, float))
        or not isfinite(float(observation.value))
    ):
        error = _input_reason(field, quality.reason_code or "invalid_value")
    return (
        None if error else float(observation.value),
        quality,
        error,
    )


def _input_reason(field: DecisionInputField, reason: str) -> str:
    suffix = reason.removeprefix("input_").replace(" ", "_")
    return f"{field.value}_{suffix}"


def _classify_indoor(
    indoor: float, configuration: ThermalComfortConfiguration
) -> IndoorTemperatureState:
    lower = configuration.target_temperature_c - configuration.comfort_band_c
    upper = configuration.target_temperature_c + configuration.comfort_band_c
    if indoor < lower:
        return IndoorTemperatureState.TOO_COLD
    if indoor > upper:
        return IndoorTemperatureState.TOO_HOT
    return IndoorTemperatureState.WITHIN_TARGET


def _classify_effect(
    indoor: float,
    outdoor: float,
    indoor_state: IndoorTemperatureState,
    configuration: ThermalComfortConfiguration,
) -> tuple[
    OutdoorThermalEffect,
    ThermalOpeningSuitability,
    tuple[str, ...],
    tuple[str, ...],
]:
    lower = configuration.target_temperature_c - configuration.comfort_band_c
    upper = configuration.target_temperature_c + configuration.comfort_band_c
    difference = outdoor - indoor
    meaningful = difference != 0 and abs(difference) >= configuration.minimum_temperature_difference_c

    if indoor_state is IndoorTemperatureState.WITHIN_TARGET:
        if meaningful and (outdoor < lower or outdoor > upper):
            return (
                OutdoorThermalEffect.ADVERSE,
                ThermalOpeningSuitability.NOT_INDICATED,
                ("outdoor_air_adverse_to_comfort_band", "thermal_preservation_condition"),
                ("continuous_opening_not_indicated",),
            )
        reason = (
            "temperature_gradient_below_minimum"
            if difference != 0 and not meaningful
            else "outdoor_air_within_comfort_band"
        )
        return (
            OutdoorThermalEffect.NEUTRAL,
            ThermalOpeningSuitability.NOT_INDICATED,
            ("no_new_thermal_opening_demand", reason),
            ("continuous_opening_not_indicated",),
        )

    cooling_needed = indoor_state is IndoorTemperatureState.TOO_HOT
    beneficial_direction = difference < 0 if cooling_needed else difference > 0
    if not meaningful:
        return (
            OutdoorThermalEffect.NEUTRAL,
            ThermalOpeningSuitability.NOT_INDICATED,
            ("temperature_gradient_below_minimum",),
            ("continuous_opening_not_indicated",),
        )
    if not beneficial_direction:
        adverse_reason = (
            "outdoor_air_worsens_too_hot_indoor"
            if cooling_needed
            else "outdoor_air_worsens_too_cold_indoor"
        )
        return (
            OutdoorThermalEffect.ADVERSE,
            ThermalOpeningSuitability.NOT_INDICATED,
            (adverse_reason,),
            ("continuous_opening_not_indicated",),
        )

    if cooling_needed:
        if outdoor < lower:
            return (
                OutdoorThermalEffect.BENEFICIAL,
                ThermalOpeningSuitability.BOUNDED,
                ("outdoor_air_cooling_beneficial", "outdoor_below_comfort_band"),
                ("cooling_overshoot_risk", "bounded_opening_suitable"),
            )
        if outdoor > upper:
            return (
                OutdoorThermalEffect.BENEFICIAL,
                ThermalOpeningSuitability.CONTINUOUS,
                ("outdoor_air_cooling_beneficial", "outdoor_above_comfort_band"),
                ("cooling_will_not_reach_target_band", "continuous_opening_suitable"),
            )
        return (
            OutdoorThermalEffect.BENEFICIAL,
            ThermalOpeningSuitability.CONTINUOUS,
            ("outdoor_air_cooling_beneficial", "outdoor_within_comfort_band"),
            ("continuous_opening_suitable",),
        )

    if outdoor > upper:
        return (
            OutdoorThermalEffect.BENEFICIAL,
            ThermalOpeningSuitability.BOUNDED,
            ("outdoor_air_warming_beneficial", "outdoor_above_comfort_band"),
            ("warming_overshoot_risk", "bounded_opening_suitable"),
        )
    if outdoor < lower:
        return (
            OutdoorThermalEffect.BENEFICIAL,
            ThermalOpeningSuitability.CONTINUOUS,
            ("outdoor_air_warming_beneficial", "outdoor_below_comfort_band"),
            ("warming_will_not_reach_target_band", "continuous_opening_suitable"),
        )
    return (
        OutdoorThermalEffect.BENEFICIAL,
        ThermalOpeningSuitability.CONTINUOUS,
        ("outdoor_air_warming_beneficial", "outdoor_within_comfort_band"),
        ("continuous_opening_suitable",),
    )


def _rule_result(
    code: str,
    outcome: RuleOutcome,
    trigger_code: str,
    fields: tuple[DecisionInputField, ...],
) -> EnvironmentalRuleResult:
    return EnvironmentalRuleResult(
        rule_code=code,
        outcome=outcome,
        triggers=(EnvironmentalTrigger(trigger_code, fields),),
    )
