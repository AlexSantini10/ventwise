"""Table-driven tests for independent deterministic humidity rules."""

from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core import (
    Availability,
    DecisionConfiguration,
    DecisionInputField,
    DecisionInputs,
    HumidityComfortAssessment,
    HumidityComfortConfiguration,
    HumidityEffect,
    IndoorHumidityState,
    Observation,
    RuleInputMeasurement,
    RuleOutcome,
    Validity,
    WindowState,
    evaluate_humidity_comfort,
    humidity_ratio_g_kg,
    relative_humidity_percent_from_humidity_ratio,
    validate_decision_inputs,
)


NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
CONFIGURED = frozenset(
    {
        DecisionInputField.INDOOR_TEMPERATURE,
        DecisionInputField.INDOOR_HUMIDITY,
        DecisionInputField.OUTDOOR_TEMPERATURE,
        DecisionInputField.OUTDOOR_HUMIDITY,
        DecisionInputField.OUTDOOR_PRESSURE,
    }
)
DECISION_CONFIG = DecisionConfiguration(CONFIGURED, timedelta(minutes=15), 10, False)
HUMIDITY = HumidityComfortConfiguration()


def _validated(
    indoor_temperature=20.0,
    indoor_humidity=50.0,
    outdoor_temperature=20.0,
    outdoor_humidity=50.0,
    pressure=None,
    *,
    overrides=None,
):
    values = {
        DecisionInputField.INDOOR_TEMPERATURE: (indoor_temperature, "\N{DEGREE SIGN}C"),
        DecisionInputField.INDOOR_HUMIDITY: (indoor_humidity, "%"),
        DecisionInputField.OUTDOOR_TEMPERATURE: (outdoor_temperature, "\N{DEGREE SIGN}C"),
        DecisionInputField.OUTDOOR_HUMIDITY: (outdoor_humidity, "%"),
        DecisionInputField.OUTDOOR_PRESSURE: (pressure, "hPa"),
    }
    measurements = []
    for field, (value, unit) in values.items():
        if value is None and (overrides is None or field not in overrides):
            continue
        availability, validity, observed_at = (overrides or {}).get(
            field, (Availability.AVAILABLE, Validity.VALID, NOW)
        )
        measurements.append(
            RuleInputMeasurement(
                field,
                Observation(value, unit, observed_at, "sensor.test", availability=availability, validity=validity),
            )
        )
    return validate_decision_inputs(
        DecisionInputs("room", NOW, WindowState.UNKNOWN, tuple(measurements)),
        DECISION_CONFIG,
    )


@pytest.mark.parametrize(
    ("indoor_rh", "outdoor_rh", "expected_state", "expected_effect", "reason"),
    (
        (70.0, 40.0, IndoorHumidityState.TOO_HUMID, HumidityEffect.BENEFICIAL, "drying_ventilation_demand"),
        (70.0, 90.0, IndoorHumidityState.TOO_HUMID, HumidityEffect.ADVERSE, "outdoor_moisture_worsens_too_humid_indoor"),
        (70.0, 71.0, IndoorHumidityState.TOO_HUMID, HumidityEffect.NEUTRAL, "no_drying_benefit"),
        (30.0, 70.0, IndoorHumidityState.TOO_DRY, HumidityEffect.BENEFICIAL, "humidifying_ventilation_demand"),
        (30.0, 10.0, IndoorHumidityState.TOO_DRY, HumidityEffect.ADVERSE, "outdoor_moisture_worsens_too_dry_indoor"),
        (30.0, 29.0, IndoorHumidityState.TOO_DRY, HumidityEffect.NEUTRAL, "no_humidification_benefit"),
        (50.0, 50.0, IndoorHumidityState.WITHIN_TARGET, HumidityEffect.NEUTRAL, "no_new_humidity_opening_demand"),
        (50.0, 80.0, IndoorHumidityState.WITHIN_TARGET, HumidityEffect.ADVERSE, "potential_humidity_deterioration"),
    ),
)
def test_humidity_rule_combinations(indoor_rh, outdoor_rh, expected_state, expected_effect, reason) -> None:
    result = evaluate_humidity_comfort(
        _validated(indoor_humidity=indoor_rh, outdoor_humidity=outdoor_rh), HUMIDITY
    )

    assert result.indoor_state is expected_state
    assert result.outdoor_effect is expected_effect
    assert reason in result.reason_codes
    assert all(rule.outcome is RuleOutcome.MATCHED for rule in result.rule_results)
    assert len(result.rule_results) == 2
    assert not hasattr(result, "action")


def test_cold_outdoor_high_rh_can_still_have_drying_humidity_ratio() -> None:
    result = evaluate_humidity_comfort(
        _validated(indoor_temperature=20.0, indoor_humidity=60.0, outdoor_temperature=5.0, outdoor_humidity=90.0)
    )

    assert result.outdoor_humidity_ratio_g_kg < result.indoor_humidity_ratio_g_kg
    assert result.outdoor_effect is HumidityEffect.BENEFICIAL
    assert "drying_ventilation_demand" in result.reason_codes
    assert "outdoor_temperature_can_change_indoor_relative_humidity" in result.reason_codes
    assert "favorable_moisture_gradient_does_not_guarantee_favorable_final_rh" in result.reason_codes


@pytest.mark.parametrize("direction", (-1.0, 1.0))
def test_minimum_moisture_gradient_boundary_is_inclusive(direction) -> None:
    indoor_ratio = humidity_ratio_g_kg(20.0, 70.0 if direction < 0 else 30.0)
    outdoor_ratio = indoor_ratio + direction * 0.5
    outdoor_rh = relative_humidity_percent_from_humidity_ratio(20.0, outdoor_ratio)
    result = evaluate_humidity_comfort(
        _validated(indoor_humidity=70.0 if direction < 0 else 30.0, outdoor_humidity=outdoor_rh)
    )

    assert result.outdoor_effect is HumidityEffect.BENEFICIAL


@pytest.mark.parametrize("delta", (0.499, -0.499))
def test_gradient_just_below_minimum_is_neutral(delta) -> None:
    indoor_rh = 70.0 if delta < 0 else 30.0
    indoor_ratio = humidity_ratio_g_kg(20.0, indoor_rh)
    outdoor_rh = relative_humidity_percent_from_humidity_ratio(20.0, indoor_ratio + delta)
    result = evaluate_humidity_comfort(
        _validated(indoor_humidity=indoor_rh, outdoor_humidity=outdoor_rh)
    )

    assert result.outdoor_effect is HumidityEffect.NEUTRAL
    assert "moisture_gradient_below_minimum" in result.reason_codes


@pytest.mark.parametrize("outdoor_rh", (45.0, 55.0))
def test_outdoor_ratio_on_either_reference_boundary_is_compatible(outdoor_rh) -> None:
    result = evaluate_humidity_comfort(
        _validated(indoor_humidity=50.0, outdoor_humidity=outdoor_rh)
    )

    assert result.outdoor_effect is HumidityEffect.NEUTRAL
    assert "outdoor_moisture_within_reference_boundaries" in result.reason_codes


@pytest.mark.parametrize(
    ("indoor_rh", "expected"),
    (
        (44.99, IndoorHumidityState.TOO_DRY),
        (45.0, IndoorHumidityState.WITHIN_TARGET),
        (55.0, IndoorHumidityState.WITHIN_TARGET),
        (55.01, IndoorHumidityState.TOO_HUMID),
    ),
)
def test_indoor_comfort_band_boundaries_are_inclusive(indoor_rh, expected) -> None:
    result = evaluate_humidity_comfort(
        _validated(indoor_humidity=indoor_rh, outdoor_humidity=indoor_rh)
    )

    assert result.indoor_state is expected
    if expected is IndoorHumidityState.WITHIN_TARGET:
        assert "humidity_demand_cleared" in result.reason_codes


@pytest.mark.parametrize("outdoor_rh", (44.99, 55.01))
def test_outdoor_ratio_outside_reference_boundary_can_deteriorate_in_band(outdoor_rh) -> None:
    result = evaluate_humidity_comfort(
        _validated(indoor_humidity=50.0, outdoor_humidity=outdoor_rh)
    )

    assert result.outdoor_effect is HumidityEffect.ADVERSE
    assert "potential_humidity_deterioration" in result.reason_codes


@pytest.mark.parametrize(
    ("indoor_rh", "outdoor_rh", "overshoot"),
    ((70.0, 20.0, True), (70.0, 60.0, False), (30.0, 80.0, True), (30.0, 40.0, False)),
)
def test_directional_ventilation_reports_opposite_boundary_overshoot(indoor_rh, outdoor_rh, overshoot) -> None:
    result = evaluate_humidity_comfort(
        _validated(indoor_humidity=indoor_rh, outdoor_humidity=outdoor_rh)
    )

    assert ("potential_humidity_overshoot_during_ventilation" in result.reason_codes) is overshoot


def test_missing_pressure_uses_documented_fallback_with_estimated_provenance() -> None:
    result = evaluate_humidity_comfort(_validated(pressure=None))

    assert isinstance(result, HumidityComfortAssessment)
    assert result.pressure_hpa == pytest.approx(1013.25)
    assert result.pressure_estimated is True
    assert result.input_quality[-1].availability is Availability.ESTIMATED
    assert result.input_quality[-1].reason_code == "standard_atmospheric_pressure_fallback"
    assert "standard_atmospheric_pressure_fallback_used" in result.reason_codes


def test_measured_pressure_quality_and_provenance_are_retained_when_estimated() -> None:
    result = evaluate_humidity_comfort(
        _validated(pressure=1000.0, overrides={
            DecisionInputField.OUTDOOR_PRESSURE: (
                Availability.ESTIMATED,
                Validity.VALID,
                NOW,
            )
        })
    )

    assert result.pressure_hpa == pytest.approx(1000.0)
    assert result.pressure_estimated is True
    assert result.input_quality[-1].availability is Availability.ESTIMATED


def test_pressure_fallback_can_be_disabled() -> None:
    config = HumidityComfortConfiguration(allow_pressure_fallback=False)
    result = evaluate_humidity_comfort(_validated(pressure=None), config)

    assert result.outdoor_effect is HumidityEffect.UNKNOWN
    assert result.pressure_hpa is None
    assert "outdoor_pressure_fallback_disabled" in result.reason_codes


@pytest.mark.parametrize(
    ("field", "value", "unit", "expected_reason"),
    (
        (DecisionInputField.INDOOR_TEMPERATURE, -81.0, "\N{DEGREE SIGN}C", "indoor_temperature_outside_psychrometric_domain"),
        (DecisionInputField.OUTDOOR_TEMPERATURE, 71.0, "\N{DEGREE SIGN}C", "outdoor_temperature_value_out_of_range"),
        (DecisionInputField.INDOOR_HUMIDITY, 101.0, "%", "indoor_humidity_value_out_of_range"),
        (DecisionInputField.OUTDOOR_HUMIDITY, -1.0, "%", "outdoor_humidity_value_out_of_range"),
        (DecisionInputField.INDOOR_HUMIDITY, 50.0, "fraction", "indoor_humidity_unit_mismatch"),
        (DecisionInputField.OUTDOOR_PRESSURE, 0.0, "hPa", "outdoor_pressure_value_out_of_range"),
    ),
)
def test_invalid_psychrometric_domains_are_unresolved(field, value, unit, expected_reason) -> None:
    base = _validated()
    measurements = [item for item in base.measurements if item.field is not field]
    measurements.append(
        RuleInputMeasurement(field, Observation(value, unit, NOW, "sensor.invalid"))
    )
    validated = validate_decision_inputs(
        DecisionInputs("room", NOW, WindowState.UNKNOWN, tuple(measurements)), DECISION_CONFIG
    )
    result = evaluate_humidity_comfort(validated)

    assert result.outdoor_effect is HumidityEffect.UNKNOWN
    assert expected_reason in result.reason_codes
    assert result.rule_results[-1].outcome is RuleOutcome.UNRESOLVED


@pytest.mark.parametrize("field", (DecisionInputField.INDOOR_TEMPERATURE, DecisionInputField.INDOOR_HUMIDITY, DecisionInputField.OUTDOOR_TEMPERATURE, DecisionInputField.OUTDOOR_HUMIDITY))
@pytest.mark.parametrize("availability", (Availability.MISSING, Availability.STALE, Availability.INVALID))
def test_missing_stale_or_invalid_required_inputs_make_effect_unknown(field, availability) -> None:
    result = evaluate_humidity_comfort(
        _validated(overrides={field: (availability, Validity.INVALID, NOW - timedelta(minutes=16))})
    )

    assert result.outdoor_effect is HumidityEffect.UNKNOWN
    assert result.rule_results[-1].outcome is RuleOutcome.UNRESOLVED


@pytest.mark.parametrize(
    ("kwargs", "message"),
    (
        ({"target_relative_humidity_percent": float("nan")}, "finite"),
        ({"target_relative_humidity_percent": 2.0}, "band must remain"),
        ({"comfort_band_percent": -1.0}, "must not be negative"),
        ({"minimum_humidity_ratio_difference_g_kg": 0.0}, "must be positive"),
        ({"allow_pressure_fallback": 1}, "must be a bool"),
    ),
)
def test_invalid_humidity_configuration_is_rejected(kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        HumidityComfortConfiguration(**kwargs)
