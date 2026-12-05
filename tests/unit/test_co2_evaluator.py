"""Table-driven tests for independent deterministic CO2 ventilation rules."""

from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core import (
    Availability,
    Co2MonitoringStatus,
    Co2Trend,
    Co2VentilationConfiguration,
    DecisionConfiguration,
    DecisionInputField,
    DecisionInputs,
    Observation,
    RuleInputMeasurement,
    RuleOutcome,
    Validity,
    WindowState,
    evaluate_co2_ventilation,
    validate_decision_inputs,
)


NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
BASE_FIELDS = frozenset(
    {
        DecisionInputField.INDOOR_TEMPERATURE,
        DecisionInputField.OUTDOOR_TEMPERATURE,
    }
)
CO2_FIELD = DecisionInputField.INDOOR_CO2
CO2_RULE = Co2VentilationConfiguration(enabled=True)


def _validated(
    value: float | None = 900.0,
    *,
    configured: bool = True,
    availability: Availability = Availability.AVAILABLE,
    validity: Validity = Validity.VALID,
    observed_at: datetime = NOW,
    outside_temperature: float = 20.0,
    monitoring_enabled: bool | None = None,
):
    configured_fields = BASE_FIELDS | ({CO2_FIELD} if configured else set())
    decision_config = DecisionConfiguration(
        frozenset(configured_fields),
        timedelta(minutes=15),
        10,
        co2_enabled=configured if monitoring_enabled is None else monitoring_enabled,
    )
    measurements = [
        RuleInputMeasurement(
            DecisionInputField.INDOOR_TEMPERATURE,
            Observation(22.0, "\N{DEGREE SIGN}C", NOW, "sensor.indoor_temperature"),
        ),
        RuleInputMeasurement(
            DecisionInputField.OUTDOOR_TEMPERATURE,
            Observation(outside_temperature, "\N{DEGREE SIGN}C", NOW, "weather.outdoor"),
        ),
    ]
    if configured and (value is not None or availability is not Availability.AVAILABLE):
        measurements.append(
            RuleInputMeasurement(
                CO2_FIELD,
                Observation(
                    value,
                    "ppm",
                    observed_at,
                    "sensor.room_co2",
                    validity=validity,
                    availability=availability,
                ),
            )
        )
    return validate_decision_inputs(
        DecisionInputs("room", NOW, WindowState.UNKNOWN, tuple(measurements)),
        decision_config,
    )


def _previous(value: float, *, source: str = "sensor.room_co2", observed_at: datetime = NOW - timedelta(minutes=5), availability=Availability.AVAILABLE, validity=Validity.VALID):
    return Observation(value, "ppm", observed_at, source, availability=availability, validity=validity)


def test_monitoring_disabled_has_no_co2_trigger_even_with_high_measurement() -> None:
    result = evaluate_co2_ventilation(
        _validated(1800.0), Co2VentilationConfiguration(enabled=False)
    )

    assert result.status is Co2MonitoringStatus.DISABLED
    assert result.demand_active is False
    assert not any(rule.triggers for rule in result.rule_results)
    assert "co2_monitoring_disabled" in result.reason_codes


def test_enabled_monitoring_without_a_configured_source_is_unavailable() -> None:
    result = evaluate_co2_ventilation(
        _validated(configured=False, monitoring_enabled=True), CO2_RULE
    )

    assert result.status is Co2MonitoringStatus.UNAVAILABLE
    assert result.demand_active is None
    assert "co2_source_not_configured" in result.reason_codes
    assert result.rule_results[1].outcome is RuleOutcome.UNRESOLVED


@pytest.mark.parametrize(
    ("availability", "validity", "observed_at", "reason"),
    (
        (Availability.MISSING, Validity.INVALID, NOW, "co2_input_missing"),
        (Availability.INVALID, Validity.INVALID, NOW, "co2_input_invalid"),
        (Availability.STALE, Validity.INVALID, NOW - timedelta(minutes=16), "co2_input_stale"),
    ),
)
def test_missing_invalid_or_stale_measurement_is_unknown(
    availability, validity, observed_at, reason
) -> None:
    result = evaluate_co2_ventilation(
        _validated(
            None if availability is Availability.MISSING else 100001.0 if availability is Availability.INVALID else 1400.0,
            availability=availability,
            validity=validity,
            observed_at=observed_at,
        ),
        CO2_RULE,
    )

    assert result.status is Co2MonitoringStatus.UNKNOWN
    assert result.demand_active is None
    assert result.rule_results[1].outcome is RuleOutcome.UNRESOLVED
    assert reason in result.reason_codes


@pytest.mark.parametrize(
    ("ppm", "previously_active", "expected_demand", "reason"),
    (
        (999.0, False, False, "co2_below_activation_threshold"),
        (1000.0, False, True, "co2_activation_threshold_reached"),
        (1001.0, False, True, "co2_activation_threshold_reached"),
        (1001.0, True, True, "co2_demand_remains_active"),
        (1000.0, True, False, "co2_demand_cleared"),
        (999.0, True, False, "co2_demand_cleared"),
    ),
)
def test_activation_recovery_and_exact_threshold_state(
    ppm, previously_active, expected_demand, reason
) -> None:
    result = evaluate_co2_ventilation(
        _validated(ppm),
        CO2_RULE,
        previous_demand_active=previously_active,
    )

    assert result.status is Co2MonitoringStatus.AVAILABLE
    assert result.demand_active is expected_demand
    assert reason in result.reason_codes
    if expected_demand:
        assert result.rule_results[1].outcome is RuleOutcome.MATCHED
    elif previously_active:
        assert result.rule_results[1].triggers[0].code == "co2_demand_recovered"
    else:
        assert result.rule_results[1].outcome is RuleOutcome.NOT_MATCHED


@pytest.mark.parametrize(
    ("current", "previous", "trend"),
    (
        (1300.0, 1200.0, Co2Trend.INCREASING),
        (1100.0, 1200.0, Co2Trend.DECREASING),
        (1200.0, 1200.0, Co2Trend.STABLE),
    ),
)
def test_reliable_trends_are_exposed_diagnostically_without_changing_demand(
    current, previous, trend
) -> None:
    result = evaluate_co2_ventilation(
        _validated(current),
        CO2_RULE,
        previous_demand_active=True,
        previous_observation=_previous(previous),
    )

    assert result.trend is trend
    assert result.demand_active is True
    assert result.rule_results[1].triggers[0].code == "co2_bounded_ventilation_demand_remains_active"
    assert result.rule_results[2].triggers[0].code == f"co2_trend_{trend.value}"


def test_increasing_trend_below_activation_threshold_does_not_activate_demand() -> None:
    result = evaluate_co2_ventilation(
        _validated(950.0),
        CO2_RULE,
        previous_observation=_previous(900.0),
    )

    assert result.trend is Co2Trend.INCREASING
    assert result.demand_active is False
    assert result.rule_results[1].outcome is RuleOutcome.NOT_MATCHED


@pytest.mark.parametrize(
    ("previous", "reason"),
    (
        (_previous(1100.0, source="sensor.other"), "co2_trend_source_mismatch"),
        (_previous(1100.0, observed_at=NOW), "co2_trend_timestamps_not_increasing"),
        (_previous(1100.0, observed_at=NOW - timedelta(minutes=16)), "co2_trend_previous_reading_stale_observation"),
    ),
)
def test_unreliable_trend_is_unknown_and_does_not_change_co2_demand(previous, reason) -> None:
    result = evaluate_co2_ventilation(
        _validated(1300.0),
        CO2_RULE,
        previous_demand_active=True,
        previous_observation=previous,
    )

    assert result.trend is Co2Trend.UNKNOWN
    assert result.demand_active is True
    assert reason in result.reason_codes


def test_thermally_unfavorable_outdoor_temperature_does_not_cancel_co2_demand() -> None:
    result = evaluate_co2_ventilation(
        _validated(1400.0, outside_temperature=-10.0), CO2_RULE
    )

    assert result.demand_active is True
    assert "co2_bounded_ventilation_demand" == result.rule_results[1].triggers[0].code


def test_custom_configured_threshold_is_used_for_activation_and_recovery() -> None:
    configuration = Co2VentilationConfiguration(enabled=True, threshold_ppm=1200.0)
    below = evaluate_co2_ventilation(_validated(1199.0), configuration)
    at_threshold = evaluate_co2_ventilation(_validated(1200.0), configuration)
    recovered = evaluate_co2_ventilation(
        _validated(1200.0), configuration, previous_demand_active=True
    )

    assert below.demand_active is False
    assert at_threshold.demand_active is True
    assert recovered.demand_active is False


@pytest.mark.parametrize(
    ("kwargs", "message"),
    (
        ({"enabled": 1}, "enabled must be a bool"),
        ({"threshold_ppm": float("nan")}, "finite"),
        ({"threshold_ppm": -1.0}, "supported CO2 range"),
        ({"threshold_ppm": 100001.0}, "supported CO2 range"),
    ),
)
def test_invalid_co2_configuration_is_rejected(kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        Co2VentilationConfiguration(**kwargs)


def test_co2_recovery_is_independent_and_does_not_select_an_action() -> None:
    result = evaluate_co2_ventilation(
        _validated(900.0), CO2_RULE, previous_demand_active=True
    )

    assert result.demand_active is False
    assert {rule.rule_code for rule in result.rule_results} == {
        "co2_monitoring",
        "co2_ventilation_demand",
        "co2_trend_diagnostic",
    }
    assert not hasattr(result, "action")
