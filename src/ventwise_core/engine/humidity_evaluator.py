"""Deterministic current-evidence humidity rules, independent of action selection."""

from __future__ import annotations

from datetime import datetime
from math import isclose, isfinite

from ..calculations.psychrometrics import (
    humidity_ratio_g_kg,
    pressure_hpa_or_default,
)
from ..domain.decision_contracts import Availability, Observation, Validity
from ..domain.rule_contracts import (
    DecisionInputField,
    DecisionTradeoff,
    EnvironmentalRuleResult,
    EnvironmentalTrigger,
    HumidityComfortAssessment,
    HumidityComfortConfiguration,
    HumidityEffect,
    IndoorHumidityState,
    InputQuality,
    RuleOutcome,
    ValidatedDecisionInputs,
)


_INDOOR_TEMPERATURE = DecisionInputField.INDOOR_TEMPERATURE
_INDOOR_HUMIDITY = DecisionInputField.INDOOR_HUMIDITY
_OUTDOOR_TEMPERATURE = DecisionInputField.OUTDOOR_TEMPERATURE
_OUTDOOR_HUMIDITY = DecisionInputField.OUTDOOR_HUMIDITY
_OUTDOOR_PRESSURE = DecisionInputField.OUTDOOR_PRESSURE
_REQUIRED_FIELDS = (
    _INDOOR_TEMPERATURE,
    _INDOOR_HUMIDITY,
    _OUTDOOR_TEMPERATURE,
    _OUTDOOR_HUMIDITY,
)
_USABLE = {Availability.AVAILABLE, Availability.ESTIMATED}
_PRESSURE_FALLBACK_QUALITIES = {
    Availability.MISSING,
    Availability.STALE,
    Availability.UNCONFIGURED,
    Availability.AWAITING_SOURCE,
}


def evaluate_humidity_comfort(
    inputs: ValidatedDecisionInputs,
    configuration: HumidityComfortConfiguration = HumidityComfortConfiguration(),
) -> HumidityComfortAssessment:
    """Return current RH comfort and moisture-exchange findings only.

    Moisture direction is determined from humidity ratio at the current
    observed temperatures. Reference ratios are calculated at the indoor
    temperature and are not estimates of future indoor conditions. Outdoor
    temperature can also change indoor RH, so a favorable moisture gradient
    does not guarantee a favorable final RH.
    """

    if not isinstance(inputs, ValidatedDecisionInputs):
        raise ValueError("inputs must be ValidatedDecisionInputs")
    if not isinstance(configuration, HumidityComfortConfiguration):
        raise ValueError("configuration must be HumidityComfortConfiguration")

    qualities = {item.field: item for item in inputs.input_quality}
    parsed: dict[DecisionInputField, float | None] = {}
    input_quality: list[InputQuality] = []
    reasons: list[str] = []

    for field in (*_REQUIRED_FIELDS, _OUTDOOR_PRESSURE):
        quality = qualities.get(
            field,
            InputQuality(field, Availability.UNCONFIGURED, "input_not_configured"),
        )
        observation = inputs.observation_for(field)
        value, error = _read_value(field, observation, quality)
        parsed[field] = value
        input_quality.append(quality)
        if error is not None and not (
            field is _OUTDOOR_PRESSURE
            and configuration.allow_pressure_fallback
            and quality.availability in _PRESSURE_FALLBACK_QUALITIES
        ):
            reasons.append(error)

    indoor_humidity = parsed[_INDOOR_HUMIDITY]
    indoor_state = (
        _classify_indoor(indoor_humidity, configuration)
        if indoor_humidity is not None
        else IndoorHumidityState.UNKNOWN
    )
    if indoor_state is not IndoorHumidityState.UNKNOWN:
        reasons.append(f"indoor_humidity_{indoor_state.value}")
    if indoor_state is IndoorHumidityState.WITHIN_TARGET:
        reasons.append("humidity_demand_cleared")

    pressure = parsed[_OUTDOOR_PRESSURE]
    pressure_quality = qualities.get(
        _OUTDOOR_PRESSURE,
        InputQuality(_OUTDOOR_PRESSURE, Availability.UNCONFIGURED, "input_not_configured"),
    )
    pressure_estimated = pressure is not None and pressure_quality.availability is Availability.ESTIMATED
    if pressure is None:
        if (
            configuration.allow_pressure_fallback
            and pressure_quality.availability in _PRESSURE_FALLBACK_QUALITIES
        ):
            pressure, pressure_estimated = pressure_hpa_or_default(None)
            input_quality[-1] = InputQuality(
                _OUTDOOR_PRESSURE,
                Availability.ESTIMATED,
                "standard_atmospheric_pressure_fallback",
            )
            reasons.append("standard_atmospheric_pressure_fallback_used")
        else:
            if not configuration.allow_pressure_fallback and pressure_quality.availability in _PRESSURE_FALLBACK_QUALITIES:
                reasons.append("outdoor_pressure_fallback_disabled")
            else:
                reasons.append("outdoor_pressure_invalid")

    required_missing = any(parsed[field] is None for field in _REQUIRED_FIELDS)
    if required_missing or pressure is None:
        unresolved = tuple(dict.fromkeys(reasons + ["humidity_psychrometric_inputs_incomplete"]))
        state_rule = _rule(
            "humidity_indoor_classification",
            RuleOutcome.MATCHED if indoor_state is not IndoorHumidityState.UNKNOWN else RuleOutcome.UNRESOLVED,
            f"indoor_humidity_{indoor_state.value}" if indoor_state is not IndoorHumidityState.UNKNOWN else "indoor_humidity_unknown",
            (_INDOOR_HUMIDITY,),
        )
        effect_rule = _rule(
            "humidity_outdoor_effect",
            RuleOutcome.UNRESOLVED,
            "humidity_psychrometric_inputs_incomplete",
            (*_REQUIRED_FIELDS, _OUTDOOR_PRESSURE),
        )
        return HumidityComfortAssessment(
            indoor_state=indoor_state,
            outdoor_effect=HumidityEffect.UNKNOWN,
            indoor_humidity_ratio_g_kg=None,
            outdoor_humidity_ratio_g_kg=None,
            lower_reference_humidity_ratio_g_kg=None,
            upper_reference_humidity_ratio_g_kg=None,
            pressure_hpa=pressure,
            pressure_estimated=pressure_estimated,
            rule_results=(state_rule, effect_rule),
            reason_codes=unresolved,
            input_quality=tuple(input_quality),
        )

    assert pressure is not None
    indoor_temperature = parsed[_INDOOR_TEMPERATURE]
    outdoor_temperature = parsed[_OUTDOOR_TEMPERATURE]
    assert indoor_temperature is not None and outdoor_temperature is not None
    assert indoor_humidity is not None
    outdoor_humidity = parsed[_OUTDOOR_HUMIDITY]
    assert outdoor_humidity is not None
    try:
        indoor_ratio = humidity_ratio_g_kg(indoor_temperature, indoor_humidity, pressure)
        outdoor_ratio = humidity_ratio_g_kg(outdoor_temperature, outdoor_humidity, pressure)
        lower_reference = humidity_ratio_g_kg(
            indoor_temperature,
            configuration.target_relative_humidity_percent - configuration.comfort_band_percent,
            pressure,
        )
        upper_reference = humidity_ratio_g_kg(
            indoor_temperature,
            configuration.target_relative_humidity_percent + configuration.comfort_band_percent,
            pressure,
        )
    except ValueError:
        reasons.append("humidity_psychrometric_domain_invalid")
        state_rule = _rule(
            "humidity_indoor_classification",
            RuleOutcome.MATCHED,
            f"indoor_humidity_{indoor_state.value}",
            (_INDOOR_HUMIDITY,),
        )
        effect_rule = _rule(
            "humidity_outdoor_effect",
            RuleOutcome.UNRESOLVED,
            "humidity_psychrometric_domain_invalid",
            (*_REQUIRED_FIELDS, _OUTDOOR_PRESSURE),
        )
        return HumidityComfortAssessment(
            indoor_state, HumidityEffect.UNKNOWN, None, None, None, None,
            pressure, pressure_estimated, (state_rule, effect_rule),
            tuple(dict.fromkeys(reasons)), tuple(input_quality),
        )

    effect, trigger_code, effect_reasons, tradeoff_codes = _classify_effect(
        indoor_state,
        indoor_ratio,
        outdoor_ratio,
        lower_reference,
        upper_reference,
        configuration,
    )
    reasons.extend(effect_reasons)
    reasons.append("outdoor_temperature_can_change_indoor_relative_humidity")
    if tradeoff_codes:
        reasons.append("favorable_moisture_gradient_does_not_guarantee_favorable_final_rh")
    state_rule = _rule(
        "humidity_indoor_classification",
        RuleOutcome.MATCHED,
        f"indoor_humidity_{indoor_state.value}",
        (_INDOOR_HUMIDITY,),
    )
    effect_rule = _rule(
        "humidity_outdoor_effect",
        RuleOutcome.MATCHED,
        trigger_code,
        (*_REQUIRED_FIELDS, _OUTDOOR_PRESSURE),
        tradeoff_codes,
    )
    return HumidityComfortAssessment(
        indoor_state=indoor_state,
        outdoor_effect=effect,
        indoor_humidity_ratio_g_kg=indoor_ratio,
        outdoor_humidity_ratio_g_kg=outdoor_ratio,
        lower_reference_humidity_ratio_g_kg=lower_reference,
        upper_reference_humidity_ratio_g_kg=upper_reference,
        pressure_hpa=pressure,
        pressure_estimated=pressure_estimated,
        rule_results=(state_rule, effect_rule),
        reason_codes=tuple(dict.fromkeys(reasons)),
        input_quality=tuple(input_quality),
    )


def _read_value(
    field: DecisionInputField,
    observation: Observation[float | str | datetime] | None,
    quality: InputQuality,
) -> tuple[float | None, str | None]:
    if quality.availability not in _USABLE:
        return None, f"{field.value}_{quality.reason_code or quality.availability.value}"
    if observation is None or observation.value is None:
        return None, f"{field.value}_missing_value"
    if (
        observation.validity is not Validity.VALID
        or observation.availability not in _USABLE
        or isinstance(observation.value, bool)
        or not isinstance(observation.value, (int, float))
        or not isfinite(float(observation.value))
    ):
        return None, f"{field.value}_invalid_value"
    value = float(observation.value)
    expected_unit = (
        "\N{DEGREE SIGN}C"
        if field in {_INDOOR_TEMPERATURE, _OUTDOOR_TEMPERATURE}
        else "%"
        if field in {_INDOOR_HUMIDITY, _OUTDOOR_HUMIDITY}
        else "hPa"
    )
    if observation.unit != expected_unit:
        return None, f"{field.value}_unit_mismatch"
    if field in {_INDOOR_TEMPERATURE, _OUTDOOR_TEMPERATURE} and not -80.0 <= value <= 70.0:
        return None, f"{field.value}_outside_psychrometric_domain"
    if field in {_INDOOR_HUMIDITY, _OUTDOOR_HUMIDITY} and not 0.0 <= value <= 100.0:
        return None, f"{field.value}_outside_physical_domain"
    if field is _OUTDOOR_PRESSURE and (not isfinite(value) or value <= 0.0):
        return None, "outdoor_pressure_outside_physical_domain"
    return value, None


def _classify_indoor(
    value: float, config: HumidityComfortConfiguration
) -> IndoorHumidityState:
    lower = config.target_relative_humidity_percent - config.comfort_band_percent
    upper = config.target_relative_humidity_percent + config.comfort_band_percent
    if value < lower:
        return IndoorHumidityState.TOO_DRY
    if value > upper:
        return IndoorHumidityState.TOO_HUMID
    return IndoorHumidityState.WITHIN_TARGET


def _classify_effect(
    indoor_state: IndoorHumidityState,
    indoor_ratio: float,
    outdoor_ratio: float,
    lower: float,
    upper: float,
    config: HumidityComfortConfiguration,
) -> tuple[HumidityEffect, str, tuple[str, ...], tuple[str, ...]]:
    delta = outdoor_ratio - indoor_ratio
    if indoor_state is IndoorHumidityState.WITHIN_TARGET:
        if lower <= outdoor_ratio <= upper:
            return (
                HumidityEffect.NEUTRAL,
                "no_humidity_opening_demand",
                ("outdoor_moisture_within_reference_boundaries", "no_new_humidity_opening_demand"),
                (),
            )
        reason = (
            "outdoor_moisture_below_reference_boundaries"
            if outdoor_ratio < lower
            else "outdoor_moisture_above_reference_boundaries"
        )
        return (
            HumidityEffect.ADVERSE,
            "potential_humidity_deterioration",
            (reason, "potential_humidity_deterioration", "no_new_humidity_opening_demand"),
            (),
        )

    gradient = abs(delta)
    meaningful = gradient >= config.minimum_humidity_ratio_difference_g_kg or isclose(
        gradient,
        config.minimum_humidity_ratio_difference_g_kg,
        rel_tol=1e-12,
        abs_tol=1e-12,
    )
    if not meaningful:
        reason = "moisture_gradient_below_minimum" if delta != 0 else "no_moisture_gradient"
        demand = (
            "no_drying_benefit"
            if indoor_state is IndoorHumidityState.TOO_HUMID
            else "no_humidification_benefit"
        )
        return HumidityEffect.NEUTRAL, demand, (reason, demand), ()

    drying_needed = indoor_state is IndoorHumidityState.TOO_HUMID
    beneficial_direction = delta < 0 if drying_needed else delta > 0
    if not beneficial_direction:
        reason = (
            "outdoor_moisture_worsens_too_humid_indoor"
            if drying_needed
            else "outdoor_moisture_worsens_too_dry_indoor"
        )
        return HumidityEffect.ADVERSE, "adverse_moisture_effect", (reason,), ()

    trigger = "drying_ventilation_demand" if drying_needed else "humidifying_ventilation_demand"
    reasons = ["outdoor_moisture_gradient_beneficial", trigger]
    overshoot = outdoor_ratio < lower if drying_needed else outdoor_ratio > upper
    tradeoffs = ()
    if overshoot:
        reasons.append("potential_humidity_overshoot_during_ventilation")
        tradeoffs = ("humidity_overshoot_risk_during_ventilation",)
    tradeoffs = (
        "outdoor_temperature_also_affects_indoor_relative_humidity",
        *tradeoffs,
    )
    return HumidityEffect.BENEFICIAL, trigger, tuple(reasons), tradeoffs


def _rule(
    code: str,
    outcome: RuleOutcome,
    trigger_code: str,
    fields: tuple[DecisionInputField, ...],
    tradeoff_codes: tuple[str, ...] = (),
) -> EnvironmentalRuleResult:
    triggers = (
        ()
        if outcome is RuleOutcome.UNRESOLVED
        else (EnvironmentalTrigger(trigger_code, fields),)
    )
    tradeoffs = tuple(DecisionTradeoff(item, (trigger_code,)) for item in tradeoff_codes)
    return EnvironmentalRuleResult(code, outcome, triggers=triggers, tradeoffs=tradeoffs)
