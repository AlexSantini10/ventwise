"""Decision-table coverage for the deterministic action resolver."""

from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core import (
    Availability,
    BlockingCondition,
    Co2MonitoringStatus,
    Co2Trend,
    Co2VentilationAssessment,
    DecisionDisposition,
    DecisionInputField,
    DecisionTradeoff,
    EnvironmentalRuleResult,
    EnvironmentalTrigger,
    ForecastRestriction,
    ForecastSafetyAssessment,
    HumidityComfortAssessment,
    HumidityEffect,
    IndoorHumidityState,
    IndoorTemperatureState,
    InputQuality,
    OutdoorThermalEffect,
    RecommendationAction,
    RuleOutcome,
    SafetyAssessment,
    SafetyStatus,
    ThermalComfortAssessment,
    ThermalOpeningSuitability,
    ValidatedDecisionInputs,
    WindowState,
    resolve_environmental_decision,
)


NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
DEFAULT_DURATION = 10
WINDOW_STATES = (
    WindowState.OPEN,
    WindowState.CLOSED,
    WindowState.UNKNOWN,
    WindowState.NOT_CONFIGURED,
    WindowState.UNAVAILABLE,
)


def _inputs(window: WindowState) -> ValidatedDecisionInputs:
    return ValidatedDecisionInputs(
        room_id="living_room",
        evaluated_at=NOW,
        window_state=window,
        measurements=(),
        input_quality=(),
        blocking_conditions=(),
    )


def _safety(status: SafetyStatus, window: WindowState) -> SafetyAssessment:
    if status is SafetyStatus.UNSAFE:
        block = BlockingCondition("unsafe_wind", DecisionInputField.OUTDOOR_WIND_SPEED)
        should_close = window is WindowState.OPEN
        return SafetyAssessment(
            status=status,
            blocking_conditions=(block,),
            reason_codes=("unsafe_wind",),
            close_requested=should_close,
            urgent=should_close,
        )
    if status is SafetyStatus.UNKNOWN:
        quality = InputQuality(
            DecisionInputField.OUTDOOR_WIND_SPEED,
            Availability.MISSING,
            "configured_input_missing",
        )
        return SafetyAssessment(
            status=status,
            unresolved_inputs=(quality,),
            reason_codes=("safety_outdoor_wind_speed_missing",),
        )
    return SafetyAssessment(
        SafetyStatus.SAFE, reason_codes=("weather_within_safety_limits",)
    )


def _forecast(
    safety: SafetyAssessment,
    window: WindowState,
    *,
    restricted: bool = False,
    duration_allowed: bool = True,
) -> ForecastSafetyAssessment:
    restriction = (
        ForecastRestriction(
            NOW + timedelta(minutes=30),
            ("forecast_wind", "forecast_restriction_after_buffer"),
        )
        if restricted
        else None
    )
    reasons = (
        ("forecast_restriction_after_buffer",)
        if restricted
        else ("forecast_safe_interval",)
    )
    if not duration_allowed:
        reasons = ("forecast_coverage_incomplete",)
    quality = InputQuality(
        DecisionInputField.FORECAST_VALID_AT,
        Availability.AVAILABLE if duration_allowed else Availability.MISSING,
        None if duration_allowed else "forecast_coverage_incomplete",
    )
    return ForecastSafetyAssessment(
        continuous_opening_admissible=not restricted and duration_allowed,
        admissible_durations_minutes=(DEFAULT_DURATION,) if duration_allowed else (),
        next_restriction=restriction,
        close_required=window is WindowState.OPEN and restricted,
        current_safety=safety,
        input_quality=(quality,),
        reason_codes=reasons,
    )


def _co2(active: bool) -> Co2VentilationAssessment:
    demand = EnvironmentalRuleResult(
        "co2_ventilation_demand",
        RuleOutcome.MATCHED if active else RuleOutcome.NOT_MATCHED,
        triggers=(
            (EnvironmentalTrigger("co2_bounded_ventilation_demand"),) if active else ()
        ),
    )
    return Co2VentilationAssessment(
        status=Co2MonitoringStatus.AVAILABLE
        if active
        else Co2MonitoringStatus.DISABLED,
        demand_active=active,
        trend=Co2Trend.UNKNOWN,
        indoor_co2_ppm=1200.0 if active else None,
        trend_delta_ppm=None,
        rule_results=(demand,),
        reason_codes=("co2_bounded_ventilation_demand",)
        if active
        else ("co2_monitoring_disabled",),
        input_quality=(
            InputQuality(DecisionInputField.INDOOR_CO2, Availability.AVAILABLE),
        ),
    )


def _humidity(effect: HumidityEffect) -> HumidityComfortAssessment:
    state = (
        IndoorHumidityState.TOO_HUMID
        if effect is HumidityEffect.BENEFICIAL
        else IndoorHumidityState.UNKNOWN
        if effect is HumidityEffect.UNKNOWN
        else IndoorHumidityState.WITHIN_TARGET
    )
    trigger = (
        "drying_ventilation_demand"
        if effect is HumidityEffect.BENEFICIAL
        else "potential_humidity_deterioration"
        if effect is HumidityEffect.ADVERSE
        else "no_humidity_opening_demand"
    )
    outcome = (
        RuleOutcome.UNRESOLVED
        if effect is HumidityEffect.UNKNOWN
        else RuleOutcome.MATCHED
    )
    rule = EnvironmentalRuleResult(
        "humidity_outdoor_effect",
        outcome,
        triggers=()
        if outcome is RuleOutcome.UNRESOLVED
        else (EnvironmentalTrigger(trigger),),
        tradeoffs=(
            (DecisionTradeoff("outdoor_temperature_affects_rh", (trigger,)),)
            if effect is HumidityEffect.BENEFICIAL
            else ()
        ),
    )
    return HumidityComfortAssessment(
        indoor_state=state,
        outdoor_effect=effect,
        indoor_humidity_ratio_g_kg=None,
        outdoor_humidity_ratio_g_kg=None,
        lower_reference_humidity_ratio_g_kg=None,
        upper_reference_humidity_ratio_g_kg=None,
        pressure_hpa=None,
        pressure_estimated=False,
        rule_results=(rule,),
        reason_codes=(trigger,),
        input_quality=(
            InputQuality(DecisionInputField.INDOOR_HUMIDITY, Availability.AVAILABLE),
        ),
    )


def _thermal(
    effect: OutdoorThermalEffect,
    suitability: ThermalOpeningSuitability | None = None,
) -> ThermalComfortAssessment:
    state = (
        IndoorTemperatureState.TOO_HOT
        if effect is OutdoorThermalEffect.BENEFICIAL
        else IndoorTemperatureState.UNKNOWN
        if effect is OutdoorThermalEffect.UNKNOWN
        else IndoorTemperatureState.WITHIN_TARGET
    )
    opening = suitability or (
        ThermalOpeningSuitability.CONTINUOUS
        if effect is OutdoorThermalEffect.BENEFICIAL
        else ThermalOpeningSuitability.UNKNOWN
        if effect is OutdoorThermalEffect.UNKNOWN
        else ThermalOpeningSuitability.NOT_INDICATED
    )
    trigger = (
        "outdoor_air_cooling_beneficial"
        if effect is OutdoorThermalEffect.BENEFICIAL
        else "outdoor_air_adverse_to_comfort_band"
        if effect is OutdoorThermalEffect.ADVERSE
        else f"outdoor_thermal_effect_{effect.value}"
    )
    suitable_trigger = {
        ThermalOpeningSuitability.CONTINUOUS: "continuous_opening_suitable",
        ThermalOpeningSuitability.BOUNDED: "bounded_opening_suitable",
        ThermalOpeningSuitability.NOT_INDICATED: "continuous_opening_not_indicated",
        ThermalOpeningSuitability.UNKNOWN: "opening_suitability_unknown",
    }[opening]
    effect_outcome = (
        RuleOutcome.UNRESOLVED
        if effect is OutdoorThermalEffect.UNKNOWN
        else RuleOutcome.MATCHED
    )
    rules = (
        EnvironmentalRuleResult(
            "thermal_outdoor_effect",
            effect_outcome,
            triggers=()
            if effect_outcome is RuleOutcome.UNRESOLVED
            else (EnvironmentalTrigger(trigger),),
        ),
        EnvironmentalRuleResult(
            "thermal_opening_suitability",
            RuleOutcome.UNRESOLVED
            if opening is ThermalOpeningSuitability.UNKNOWN
            else RuleOutcome.MATCHED,
            triggers=()
            if opening is ThermalOpeningSuitability.UNKNOWN
            else (EnvironmentalTrigger(suitable_trigger),),
        ),
    )
    reasons = (trigger, suitable_trigger)
    if opening is ThermalOpeningSuitability.BOUNDED:
        reasons = (trigger, "bounded_opening_suitable")
    return ThermalComfortAssessment(
        indoor_state=state,
        outdoor_effect=effect,
        opening_suitability=opening,
        rule_results=rules,
        reason_codes=reasons,
        input_quality=(
            InputQuality(
                DecisionInputField.OUTDOOR_TEMPERATURE, Availability.AVAILABLE
            ),
        ),
    )


@pytest.mark.parametrize("thermal_effect", tuple(OutdoorThermalEffect))
@pytest.mark.parametrize("humidity_effect", tuple(HumidityEffect))
@pytest.mark.parametrize("co2_demand", (False, True))
@pytest.mark.parametrize("window_state", WINDOW_STATES)
@pytest.mark.parametrize("safety_status", tuple(SafetyStatus))
@pytest.mark.parametrize("forecast_restricted", (False, True))
def test_decision_table_covers_independent_effect_combinations(
    thermal_effect,
    humidity_effect,
    co2_demand,
    window_state,
    safety_status,
    forecast_restricted,
) -> None:
    safety = _safety(safety_status, window_state)
    forecast = _forecast(safety, window_state, restricted=forecast_restricted)
    result = resolve_environmental_decision(
        safety,
        forecast,
        _co2(co2_demand),
        _humidity(humidity_effect),
        _thermal(thermal_effect),
        _inputs(window_state),
    )

    if safety_status is SafetyStatus.UNSAFE:
        assert result.action is (
            RecommendationAction.CLOSE
            if window_state is WindowState.OPEN
            else RecommendationAction.NONE
        )
        assert result.disposition is (
            DecisionDisposition.RECOMMENDED
            if window_state is WindowState.OPEN
            else DecisionDisposition.BLOCKED
        )
    elif safety_status is SafetyStatus.UNKNOWN:
        assert result.action is RecommendationAction.NONE
        assert result.disposition is DecisionDisposition.INSUFFICIENT_DATA
    elif co2_demand or humidity_effect is HumidityEffect.BENEFICIAL:
        assert result.action is RecommendationAction.VENTILATE
        assert result.ventilation_duration_minutes == DEFAULT_DURATION
    elif (
        thermal_effect is OutdoorThermalEffect.BENEFICIAL
        and humidity_effect is HumidityEffect.ADVERSE
    ):
        assert result.action is RecommendationAction.VENTILATE
    elif thermal_effect is OutdoorThermalEffect.BENEFICIAL and forecast_restricted:
        assert result.action is RecommendationAction.VENTILATE
    elif (
        thermal_effect is OutdoorThermalEffect.BENEFICIAL
        and window_state is WindowState.OPEN
    ):
        assert result.action is RecommendationAction.NONE
    elif thermal_effect is OutdoorThermalEffect.BENEFICIAL:
        assert result.action is RecommendationAction.OPEN
    elif window_state is WindowState.OPEN and (
        forecast_restricted
        or thermal_effect is OutdoorThermalEffect.ADVERSE
        or humidity_effect is HumidityEffect.ADVERSE
    ):
        assert result.action is RecommendationAction.CLOSE
    else:
        assert result.action is RecommendationAction.NONE

    assert result.primary_reason_code == result.reason_codes[0]
    assert len(result.reason_codes) == len(set(result.reason_codes))
    assert len(result.evaluated_rule_results) == 4


def test_hard_safety_block_is_first_and_retains_blocked_demands() -> None:
    safety = _safety(SafetyStatus.UNSAFE, WindowState.OPEN)
    result = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.OPEN),
        _co2(True),
        _humidity(HumidityEffect.BENEFICIAL),
        _thermal(OutdoorThermalEffect.BENEFICIAL),
        _inputs(WindowState.OPEN),
    )

    assert result.action is RecommendationAction.CLOSE
    assert result.urgent
    assert "co2_bounded_ventilation_demand" in result.reason_codes
    assert "drying_ventilation_demand" in result.reason_codes
    assert "outdoor_air_cooling_beneficial" in result.reason_codes


def test_safety_unknown_does_not_close_an_open_window_or_erase_other_triggers() -> None:
    safety = _safety(SafetyStatus.UNKNOWN, WindowState.OPEN)
    result = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.OPEN),
        _co2(True),
        _humidity(HumidityEffect.NEUTRAL),
        _thermal(OutdoorThermalEffect.BENEFICIAL),
        _inputs(WindowState.OPEN),
    )

    assert result.action is RecommendationAction.NONE
    assert result.disposition is DecisionDisposition.INSUFFICIENT_DATA
    assert not result.urgent
    assert "co2_bounded_ventilation_demand" in result.reason_codes


def test_missing_required_forecast_evidence_blocks_opening_without_closure() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.OPEN)
    forecast = _forecast(safety, WindowState.OPEN, duration_allowed=False)
    result = resolve_environmental_decision(
        safety,
        forecast,
        _co2(True),
        _humidity(HumidityEffect.NEUTRAL),
        _thermal(OutdoorThermalEffect.NEUTRAL),
        _inputs(WindowState.OPEN),
    )

    assert result.action is RecommendationAction.NONE
    assert result.disposition is DecisionDisposition.INSUFFICIENT_DATA
    assert result.unresolved_triggers[0].code == "forecast_safety_evidence_unavailable"


def test_co2_and_humidity_demands_share_one_ventilation_result() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    result = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.CLOSED),
        _co2(True),
        _humidity(HumidityEffect.BENEFICIAL),
        _thermal(OutdoorThermalEffect.ADVERSE),
        _inputs(WindowState.CLOSED),
    )

    assert result.action is RecommendationAction.VENTILATE
    assert result.reason_codes.index(
        "co2_bounded_ventilation_demand"
    ) < result.reason_codes.index("drying_ventilation_demand")
    assert {item.code for item in result.tradeoffs} == {
        "thermal_adverse_outdoor_effect"
    }


def test_humidity_demand_overrides_ordinary_thermal_closure_and_adds_tradeoff() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    result = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.CLOSED),
        _co2(False),
        _humidity(HumidityEffect.BENEFICIAL),
        _thermal(OutdoorThermalEffect.ADVERSE),
        _inputs(WindowState.CLOSED),
    )

    assert result.action is RecommendationAction.VENTILATE
    assert {item.code for item in result.tradeoffs} == {
        "thermal_adverse_outdoor_effect"
    }


def test_adverse_humidity_bounds_continuous_thermal_benefit() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    result = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.CLOSED),
        _co2(False),
        _humidity(HumidityEffect.ADVERSE),
        _thermal(OutdoorThermalEffect.BENEFICIAL),
        _inputs(WindowState.CLOSED),
    )

    assert result.action is RecommendationAction.VENTILATE
    assert (
        "continuous_thermal_demand_bounded_by_humidity_tradeoff" in result.reason_codes
    )
    assert {item.code for item in result.tradeoffs} == {
        "humidity_adverse_moisture_effect"
    }


def test_adverse_humidity_suppresses_continuous_thermal_benefit_without_duration() -> (
    None
):
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    forecast = _forecast(safety, WindowState.CLOSED, duration_allowed=False)
    result = resolve_environmental_decision(
        safety,
        forecast,
        _co2(False),
        _humidity(HumidityEffect.ADVERSE),
        _thermal(OutdoorThermalEffect.BENEFICIAL),
        _inputs(WindowState.CLOSED),
    )

    assert result.action is RecommendationAction.NONE
    assert "outdoor_air_cooling_beneficial" in result.reason_codes


def test_thermal_bounded_demand_uses_admissible_duration() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    result = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.CLOSED),
        _co2(False),
        _humidity(HumidityEffect.NEUTRAL),
        _thermal(OutdoorThermalEffect.BENEFICIAL, ThermalOpeningSuitability.BOUNDED),
        _inputs(WindowState.CLOSED),
    )

    assert result.action is RecommendationAction.VENTILATE
    assert result.ventilation_duration_minutes == DEFAULT_DURATION


@pytest.mark.parametrize(
    ("durations", "expected"),
    [
        ((5, 10), 10),
        ((5, 7), 7),
        ((5, 15), 5),
        ((11, 15), None),
        ((), None),
    ],
)
def test_bounded_duration_prefers_default_then_longest_shorter(
    durations, expected
) -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    forecast = _forecast(safety, WindowState.CLOSED)
    forecast = ForecastSafetyAssessment(
        forecast.continuous_opening_admissible,
        tuple(durations),
        forecast.next_restriction,
        forecast.close_required,
        safety,
        forecast.input_quality,
        forecast.reason_codes,
    )
    result = resolve_environmental_decision(
        safety,
        forecast,
        _co2(True),
        _humidity(HumidityEffect.NEUTRAL),
        _thermal(OutdoorThermalEffect.NEUTRAL),
        _inputs(WindowState.CLOSED),
    )

    if expected is None:
        assert result.action is RecommendationAction.NONE
    else:
        assert result.action is RecommendationAction.VENTILATE
        assert result.ventilation_duration_minutes == expected


def test_no_admissible_duration_never_recommends_opening() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    forecast = _forecast(
        safety, WindowState.CLOSED, restricted=True, duration_allowed=False
    )
    result = resolve_environmental_decision(
        safety,
        forecast,
        _co2(True),
        _humidity(HumidityEffect.NEUTRAL),
        _thermal(OutdoorThermalEffect.NEUTRAL),
        _inputs(WindowState.CLOSED),
    )

    assert result.action is RecommendationAction.NONE
    assert result.disposition is DecisionDisposition.INSUFFICIENT_DATA


def test_open_window_closes_for_forecast_restriction_or_environmental_adversity() -> (
    None
):
    safety = _safety(SafetyStatus.SAFE, WindowState.OPEN)
    forecast_close = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.OPEN, restricted=True),
        _co2(False),
        _humidity(HumidityEffect.NEUTRAL),
        _thermal(OutdoorThermalEffect.NEUTRAL),
        _inputs(WindowState.OPEN),
    )
    ordinary_close = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.OPEN),
        _co2(False),
        _humidity(HumidityEffect.ADVERSE),
        _thermal(OutdoorThermalEffect.NEUTRAL),
        _inputs(WindowState.OPEN),
    )

    assert forecast_close.action is RecommendationAction.CLOSE
    assert not forecast_close.urgent
    assert ordinary_close.action is RecommendationAction.CLOSE
    assert not ordinary_close.blocking_conditions


def test_manual_open_with_neutral_conditions_returns_none() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.OPEN)
    result = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.OPEN),
        _co2(False),
        _humidity(HumidityEffect.NEUTRAL),
        _thermal(OutdoorThermalEffect.NEUTRAL),
        _inputs(WindowState.OPEN),
    )

    assert result.action is RecommendationAction.NONE
    assert result.disposition is DecisionDisposition.NO_CHANGE


def test_unknown_window_state_is_not_treated_as_open_or_closed() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.UNKNOWN)
    result = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.UNKNOWN),
        _co2(False),
        _humidity(HumidityEffect.NEUTRAL),
        _thermal(OutdoorThermalEffect.BENEFICIAL),
        _inputs(WindowState.UNKNOWN),
    )

    assert result.action is RecommendationAction.OPEN


def test_optional_humidity_failure_does_not_invalidate_co2_demand() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    humidity = _humidity(HumidityEffect.UNKNOWN)
    result = resolve_environmental_decision(
        safety,
        _forecast(safety, WindowState.CLOSED),
        _co2(True),
        humidity,
        _thermal(OutdoorThermalEffect.UNKNOWN),
        _inputs(WindowState.CLOSED),
    )

    assert result.action is RecommendationAction.VENTILATE
    assert any(
        rule.rule_code == "humidity_outdoor_effect"
        and rule.outcome is RuleOutcome.UNRESOLVED
        for rule in result.evaluated_rule_results
    )


def test_forecast_restriction_can_bound_continuous_thermal_opening() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    forecast = _forecast(safety, WindowState.CLOSED, restricted=True)
    result = resolve_environmental_decision(
        safety,
        forecast,
        _co2(False),
        _humidity(HumidityEffect.NEUTRAL),
        _thermal(OutdoorThermalEffect.BENEFICIAL),
        _inputs(WindowState.CLOSED),
    )

    assert result.action is RecommendationAction.VENTILATE
    assert result.ventilation_duration_minutes == DEFAULT_DURATION
    assert "continuous_thermal_demand_bounded_by_forecast" in result.reason_codes


def test_final_invariant_rejects_mismatched_current_safety_assessment() -> None:
    safety = _safety(SafetyStatus.SAFE, WindowState.CLOSED)
    mismatched = _safety(SafetyStatus.UNKNOWN, WindowState.CLOSED)

    with pytest.raises(ValueError, match="must match"):
        resolve_environmental_decision(
            safety,
            _forecast(mismatched, WindowState.CLOSED),
            _co2(False),
            _humidity(HumidityEffect.NEUTRAL),
            _thermal(OutdoorThermalEffect.NEUTRAL),
            _inputs(WindowState.CLOSED),
        )
