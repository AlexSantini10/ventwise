"""Deterministic final action resolution over independent environmental rules."""

from __future__ import annotations

from ..domain.constants import DEFAULT_VENTILATION_DURATION_MINUTES
from ..domain.rule_contracts import (
    BlockingCondition,
    Co2VentilationAssessment,
    DecisionDisposition,
    DecisionInputField,
    DecisionTradeoff,
    EnvironmentalTrigger,
    ForecastSafetyAssessment,
    HumidityComfortAssessment,
    HumidityEffect,
    IndoorHumidityState,
    IndoorTemperatureState,
    OutdoorThermalEffect,
    RuleDecisionResult,
    RuleOutcome,
    SafetyAssessment,
    SafetyStatus,
    ThermalComfortAssessment,
    ThermalOpeningSuitability,
    ValidatedDecisionInputs,
    WindowState,
)
from ..domain.decision_contracts import RecommendationAction


_REQUIRED_FORECAST_FAILURES = frozenset(
    {
        "forecast_missing",
        "forecast_stale",
        "forecast_sample_invalid",
        "forecast_coverage_incomplete",
        "safety_buffer_not_configured",
    }
)


def resolve_environmental_decision(
    safety: SafetyAssessment,
    forecast: ForecastSafetyAssessment,
    co2: Co2VentilationAssessment,
    humidity: HumidityComfortAssessment,
    thermal: ThermalComfortAssessment,
    inputs: ValidatedDecisionInputs,
    *,
    default_ventilation_duration_minutes: int = DEFAULT_VENTILATION_DURATION_MINUTES,
) -> RuleDecisionResult:
    """Resolve one action from complete independent rule assessments.

    The resolver applies ordered, qualitative rules only. It retains all input
    rule results and reasons, including demands that a higher-priority safety
    or forecast rule prevents from acting.
    """

    _validate_inputs(safety, forecast, co2, humidity, thermal, inputs)
    _validate_default_duration(default_ventilation_duration_minutes)

    window = inputs.window_state
    evaluated_at = inputs.evaluated_at
    evaluated_rules = (
        *co2.rule_results,
        *humidity.rule_results,
        *thermal.rule_results,
    )
    qualities = _ordered_unique(
        (
            *safety.input_quality,
            *forecast.input_quality,
            *co2.input_quality,
            *humidity.input_quality,
            *thermal.input_quality,
            *inputs.input_quality,
        )
    )
    diagnostics = _ordered_unique(
        (
            *safety.reason_codes,
            *forecast.reason_codes,
            *co2.reason_codes,
            *humidity.reason_codes,
            *thermal.reason_codes,
        )
    )

    # 1. Known current hard safety blocks always prohibit new openings.
    if safety.status is SafetyStatus.UNSAFE:
        if window is WindowState.OPEN:
            return _result(
                RecommendationAction.CLOSE,
                DecisionDisposition.RECOMMENDED,
                safety.blocking_conditions[0].code,
                (*diagnostics, "hard_safety_block_close"),
                safety.blocking_conditions,
                (),
                None,
                safety.urgent,
                qualities,
                evaluated_at,
                window,
                safety,
                forecast,
                evaluated_rules,
            )
        return _result(
            RecommendationAction.NONE,
            DecisionDisposition.BLOCKED,
            safety.blocking_conditions[0].code,
            (*diagnostics, "hard_safety_block_prevents_opening"),
            safety.blocking_conditions,
            (),
            None,
            False,
            qualities,
            evaluated_at,
            window,
            safety,
            forecast,
            evaluated_rules,
        )

    # 2. Unknown required safety evidence blocks new actions. Missing evidence
    # alone never produces a closure recommendation.
    if safety.status is SafetyStatus.UNKNOWN:
        unresolved = _safety_unresolved_triggers(safety)
        return _result(
            RecommendationAction.NONE,
            DecisionDisposition.INSUFFICIENT_DATA,
            "safety_evidence_unavailable",
            (*diagnostics, "new_opening_prevented_by_safety_uncertainty"),
            (),
            unresolved,
            None,
            False,
            qualities,
            evaluated_at,
            window,
            safety,
            forecast,
            evaluated_rules,
        )

    forecast_failure = _required_forecast_failure(forecast)
    if forecast_failure is not None:
        return _result(
            RecommendationAction.NONE,
            DecisionDisposition.INSUFFICIENT_DATA,
            "forecast_safety_evidence_unavailable",
            (*diagnostics, "new_opening_prevented_by_forecast_uncertainty"),
            (),
            (
                EnvironmentalTrigger(
                    "forecast_safety_evidence_unavailable",
                    (DecisionInputField.FORECAST_VALID_AT,),
                ),
            ),
            None,
            False,
            qualities,
            evaluated_at,
            window,
            safety,
            forecast,
            evaluated_rules,
        )

    # Environmental demands stay independent. Optional unknown axes contribute
    # diagnostics but do not erase a valid demand from another axis.
    co2_demand = co2.demand_active is True
    humidity_demand = _humidity_demand(humidity)
    thermal_bounded = _thermal_demand(thermal, ThermalOpeningSuitability.BOUNDED)
    thermal_continuous = _thermal_demand(thermal, ThermalOpeningSuitability.CONTINUOUS)
    humidity_adverse = humidity.outdoor_effect is HumidityEffect.ADVERSE
    thermal_adverse = thermal.outdoor_effect is OutdoorThermalEffect.ADVERSE

    duration = _admissible_duration(
        forecast.admissible_durations_minutes,
        default_ventilation_duration_minutes,
    )
    optional_forecast_unavailable = (
        "optional_forecast_unavailable" in forecast.reason_codes
    )
    continuous_forecast_allowed = (
        forecast.continuous_opening_admissible or optional_forecast_unavailable
    )

    ventilation_reasons: list[str] = []
    if co2_demand:
        ventilation_reasons.extend(co2.reason_codes)
    if humidity_demand:
        ventilation_reasons.extend(humidity.reason_codes)
    if thermal_bounded:
        ventilation_reasons.extend(thermal.reason_codes)
    if thermal_continuous and (not continuous_forecast_allowed or humidity_adverse):
        ventilation_reasons.extend(thermal.reason_codes)

    bounded_request = co2_demand or humidity_demand or thermal_bounded
    continuous_needs_bounding = thermal_continuous and (
        not continuous_forecast_allowed or humidity_adverse
    )
    ventilation_requested = bounded_request or continuous_needs_bounding

    # 3. Forecast admissibility constrains bounded demands before environmental
    # triggers are allowed to produce an opening.
    if ventilation_requested and duration is not None:
        primary = _ventilation_primary_reason(
            co2,
            humidity,
            co2_demand,
            humidity_demand,
            thermal_bounded,
            continuous_needs_bounding,
        )
        reasons = [*ventilation_reasons]
        if continuous_needs_bounding and humidity_adverse:
            reasons.append("continuous_thermal_demand_bounded_by_humidity_tradeoff")
        if continuous_needs_bounding and not continuous_forecast_allowed:
            reasons.append("continuous_thermal_demand_bounded_by_forecast")
        reasons.append("admissible_ventilation_duration_selected")
        tradeoffs = _ventilation_tradeoffs(
            co2_demand,
            humidity_demand,
            thermal_bounded,
            thermal_continuous,
            humidity_adverse,
            thermal_adverse,
        )
        return _result(
            RecommendationAction.VENTILATE,
            DecisionDisposition.RECOMMENDED,
            primary,
            (*diagnostics, *reasons),
            (),
            (),
            duration,
            False,
            qualities,
            evaluated_at,
            window,
            safety,
            forecast,
            evaluated_rules,
            tradeoffs,
        )

    if ventilation_requested:
        if window is WindowState.OPEN and forecast.close_required:
            return _result(
                RecommendationAction.CLOSE,
                DecisionDisposition.RECOMMENDED,
                "forecast_close_required",
                (
                    *diagnostics,
                    *ventilation_reasons,
                    "forecast_restriction_requires_closure",
                ),
                _forecast_blocking_conditions(forecast),
                (),
                None,
                False,
                qualities,
                evaluated_at,
                window,
                safety,
                forecast,
                evaluated_rules,
            )
        if _required_forecast_failure(forecast) is not None:
            # Normally handled above. Keep this invariant local if failure
            # classifications are extended later.
            return _forecast_unknown_result(
                safety, forecast, inputs, qualities, diagnostics, evaluated_rules
            )
        if forecast.next_restriction is not None:
            blocks = _forecast_blocking_conditions(forecast)
            return _result(
                RecommendationAction.NONE,
                DecisionDisposition.BLOCKED,
                "no_admissible_ventilation_duration",
                (
                    *diagnostics,
                    *ventilation_reasons,
                    "forecast_restriction_blocks_opening",
                ),
                blocks
                or (
                    BlockingCondition(
                        "no_admissible_ventilation_duration",
                        DecisionInputField.FORECAST_VALID_AT,
                    ),
                ),
                (),
                None,
                False,
                qualities,
                evaluated_at,
                window,
                safety,
                forecast,
                evaluated_rules,
            )
        return _forecast_unknown_result(
            safety,
            forecast,
            inputs,
            qualities,
            (*diagnostics, *ventilation_reasons),
            evaluated_rules,
        )

    # 4-7. Ventilation demands have already taken precedence. A purely
    # continuous thermal benefit may now request OPEN if policy allows it.
    if thermal_continuous and not humidity_adverse and continuous_forecast_allowed:
        if window is WindowState.OPEN:
            return _result(
                RecommendationAction.NONE,
                DecisionDisposition.NO_CHANGE,
                "continuous_thermal_opening_already_in_effect",
                (*diagnostics, "continuous_thermal_opening_already_in_effect"),
                (),
                (),
                None,
                False,
                qualities,
                evaluated_at,
                window,
                safety,
                forecast,
                evaluated_rules,
            )
        return _result(
            RecommendationAction.OPEN,
            DecisionDisposition.RECOMMENDED,
            _thermal_primary_reason(thermal),
            (*diagnostics, "continuous_thermal_opening_admissible"),
            (),
            (),
            None,
            False,
            qualities,
            evaluated_at,
            window,
            safety,
            forecast,
            evaluated_rules,
        )

    # 8. Close an open window only for a known forecast restriction or a
    # supported adverse environmental condition, never for missing data alone.
    if window is WindowState.OPEN and forecast.close_required:
        return _result(
            RecommendationAction.CLOSE,
            DecisionDisposition.RECOMMENDED,
            "forecast_close_required",
            (*diagnostics, "forecast_restriction_requires_closure"),
            _forecast_blocking_conditions(forecast),
            (),
            None,
            False,
            qualities,
            evaluated_at,
            window,
            safety,
            forecast,
            evaluated_rules,
        )
    if window is WindowState.OPEN and (thermal_adverse or humidity_adverse):
        return _result(
            RecommendationAction.CLOSE,
            DecisionDisposition.RECOMMENDED,
            "environmental_preservation_condition",
            (*diagnostics, "environmental_preservation_condition"),
            (),
            (),
            None,
            False,
            qualities,
            evaluated_at,
            window,
            safety,
            forecast,
            evaluated_rules,
        )

    # 9. Neutral, unknown-window, and unsupported cases do not infer physical
    # state or manufacture a reason to act.
    primary = (
        "thermal_opening_suppressed_by_adverse_humidity"
        if thermal_continuous and humidity_adverse
        else "no_supported_environmental_demand"
    )
    return _result(
        RecommendationAction.NONE,
        DecisionDisposition.NO_CHANGE,
        primary,
        (*diagnostics, primary),
        (),
        (),
        None,
        False,
        qualities,
        evaluated_at,
        window,
        safety,
        forecast,
        evaluated_rules,
    )


def _validate_inputs(safety, forecast, co2, humidity, thermal, inputs) -> None:
    expected = (
        (safety, SafetyAssessment, "safety"),
        (forecast, ForecastSafetyAssessment, "forecast"),
        (co2, Co2VentilationAssessment, "co2"),
        (humidity, HumidityComfortAssessment, "humidity"),
        (thermal, ThermalComfortAssessment, "thermal"),
        (inputs, ValidatedDecisionInputs, "inputs"),
    )
    for value, expected_type, name in expected:
        if not isinstance(value, expected_type):
            raise ValueError(f"{name} must be {expected_type.__name__}")
    if forecast.current_safety != safety:
        raise ValueError("forecast current safety must match the safety assessment")


def _validate_default_duration(value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("default_ventilation_duration_minutes must be positive")


def _required_forecast_failure(forecast: ForecastSafetyAssessment) -> str | None:
    if "optional_forecast_unavailable" in forecast.reason_codes:
        return None
    return next(
        (code for code in forecast.reason_codes if code in _REQUIRED_FORECAST_FAILURES),
        None,
    )


def _humidity_demand(assessment: HumidityComfortAssessment) -> bool:
    if assessment.outdoor_effect is not HumidityEffect.BENEFICIAL:
        return False
    if assessment.indoor_state not in {
        IndoorHumidityState.TOO_DRY,
        IndoorHumidityState.TOO_HUMID,
    }:
        return False
    return any(
        rule.outcome is RuleOutcome.MATCHED
        and any(
            trigger.code
            in {"drying_ventilation_demand", "humidifying_ventilation_demand"}
            for trigger in rule.triggers
        )
        for rule in assessment.rule_results
    )


def _thermal_demand(
    assessment: ThermalComfortAssessment,
    suitability: ThermalOpeningSuitability,
) -> bool:
    if (
        assessment.outdoor_effect is not OutdoorThermalEffect.BENEFICIAL
        or assessment.indoor_state
        not in {
            IndoorTemperatureState.TOO_COLD,
            IndoorTemperatureState.TOO_HOT,
        }
        or assessment.opening_suitability is not suitability
    ):
        return False
    return any(
        rule.outcome is RuleOutcome.MATCHED
        and any(
            trigger.code
            == {
                ThermalOpeningSuitability.BOUNDED: "bounded_opening_suitable",
                ThermalOpeningSuitability.CONTINUOUS: "continuous_opening_suitable",
            }[suitability]
            for trigger in rule.triggers
        )
        for rule in assessment.rule_results
    )


def _admissible_duration(durations: tuple[int, ...], default: int) -> int | None:
    if default in durations:
        return default
    shorter = (duration for duration in durations if 0 < duration < default)
    return max(shorter, default=None)


def _ventilation_primary_reason(
    co2_assessment,
    humidity_assessment,
    co2_demand,
    humidity_demand,
    thermal_bounded,
    thermal_bounded_by_other,
) -> str:
    if co2_demand:
        return (
            _trigger_code(co2_assessment, "co2_ventilation_demand")
            or "co2_bounded_ventilation_demand"
        )
    if humidity_demand:
        return (
            _trigger_code(humidity_assessment, "humidity_outdoor_effect")
            or "humidity_ventilation_demand"
        )
    if thermal_bounded:
        return "thermal_bounded_ventilation_demand"
    if thermal_bounded_by_other:
        return "thermal_benefit_bounded_by_environmental_tradeoff"
    return "bounded_ventilation_demand"


def _trigger_code(assessment, rule_code: str) -> str | None:
    for rule in assessment.rule_results:
        if rule.rule_code == rule_code and rule.outcome is RuleOutcome.MATCHED:
            if rule.triggers:
                return rule.triggers[0].code
    return None


def _thermal_primary_reason(thermal: ThermalComfortAssessment) -> str:
    for code in thermal.reason_codes:
        if code in {"outdoor_air_cooling_beneficial", "outdoor_air_warming_beneficial"}:
            return code
    return "continuous_thermal_opening_benefit"


def _ventilation_tradeoffs(
    co2_demand,
    humidity_demand,
    thermal_bounded,
    thermal_continuous,
    humidity_adverse,
    thermal_adverse,
) -> tuple[DecisionTradeoff, ...]:
    causes = tuple(
        code
        for code, active in (
            ("co2_ventilation_demand", co2_demand),
            ("humidity_ventilation_demand", humidity_demand),
            ("thermal_ventilation_demand", thermal_bounded or thermal_continuous),
        )
        if active
    )
    tradeoffs: list[DecisionTradeoff] = []
    if thermal_adverse:
        tradeoffs.append(DecisionTradeoff("thermal_adverse_outdoor_effect", causes))
    if humidity_adverse:
        tradeoffs.append(DecisionTradeoff("humidity_adverse_moisture_effect", causes))
    return tuple(tradeoffs)


def _safety_unresolved_triggers(
    safety: SafetyAssessment,
) -> tuple[EnvironmentalTrigger, ...]:
    if safety.unresolved_inputs:
        return tuple(
            EnvironmentalTrigger("safety_evidence_unavailable", (quality.field,))
            for quality in safety.unresolved_inputs
        )
    return (EnvironmentalTrigger("safety_evidence_unavailable"),)


def _forecast_unknown_result(
    safety, forecast, inputs, qualities, reasons, evaluated_rules
):
    return _result(
        RecommendationAction.NONE,
        DecisionDisposition.INSUFFICIENT_DATA,
        "forecast_admissibility_unavailable",
        (*reasons, "forecast_admissibility_unavailable"),
        (),
        (
            EnvironmentalTrigger(
                "forecast_admissibility_unavailable",
                (DecisionInputField.FORECAST_VALID_AT,),
            ),
        ),
        None,
        False,
        qualities,
        inputs.evaluated_at,
        inputs.window_state,
        safety,
        forecast,
        evaluated_rules,
    )


def _forecast_blocking_conditions(
    forecast: ForecastSafetyAssessment,
) -> tuple[BlockingCondition, ...]:
    restriction = forecast.next_restriction
    if restriction is None:
        return ()
    return tuple(
        BlockingCondition(code, DecisionInputField.FORECAST_VALID_AT)
        for code in restriction.reason_codes
    )


def _result(
    action,
    disposition,
    primary,
    reasons,
    blocks,
    unresolved,
    duration,
    urgent,
    qualities,
    evaluated_at,
    window,
    safety,
    forecast,
    evaluated_rules,
    tradeoffs=(),
):
    codes = tuple(dict.fromkeys((primary, *reasons)))
    result = RuleDecisionResult(
        action=action,
        disposition=disposition,
        primary_reason_code=primary,
        reason_codes=codes,
        blocking_conditions=tuple(blocks),
        unresolved_triggers=tuple(unresolved),
        ventilation_duration_minutes=duration,
        urgent=urgent,
        input_quality=tuple(qualities),
        evaluated_at=evaluated_at,
        window_state=window,
        tradeoffs=tuple(tradeoffs),
        evaluated_rule_results=tuple(evaluated_rules),
        safety_assessment=safety,
        forecast_assessment=forecast,
    )
    _assert_final_safety_invariant(result)
    return result


def _assert_final_safety_invariant(result: RuleDecisionResult) -> None:
    if result.safety_assessment is None or result.forecast_assessment is None:
        raise AssertionError("resolved decisions must retain safety assessments")
    if result.safety_assessment.status is not SafetyStatus.SAFE and result.action in {
        RecommendationAction.OPEN,
        RecommendationAction.VENTILATE,
    }:
        raise AssertionError(
            "unsafe or unknown current safety cannot permit an opening"
        )
    if result.action is RecommendationAction.VENTILATE and (
        result.ventilation_duration_minutes
        not in result.forecast_assessment.admissible_durations_minutes
    ):
        raise AssertionError(
            "VENTILATE requires a forecast-admissible configured duration"
        )
    if result.action is RecommendationAction.OPEN:
        optional_missing = (
            "optional_forecast_unavailable" in result.forecast_assessment.reason_codes
        )
        if (
            not result.forecast_assessment.continuous_opening_admissible
            and not optional_missing
        ):
            raise AssertionError("OPEN requires continuous forecast admissibility")
        if _required_forecast_failure(result.forecast_assessment) is not None:
            raise AssertionError("OPEN cannot bypass required forecast evidence")
    if (
        result.action is RecommendationAction.CLOSE
        and result.window_state is not WindowState.OPEN
    ):
        raise AssertionError("CLOSE requires a confirmed open window")


def _ordered_unique(items):
    return tuple(dict.fromkeys(items))
