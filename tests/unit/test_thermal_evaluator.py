"""Table-driven tests for independent deterministic thermal rules."""

from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core import (
    Availability,
    DecisionConfiguration,
    DecisionInputField,
    DecisionInputs,
    IndoorTemperatureState,
    Observation,
    OutdoorThermalEffect,
    RuleInputMeasurement,
    RuleOutcome,
    ThermalComfortAssessment,
    ThermalComfortConfiguration,
    ThermalOpeningSuitability,
    Validity,
    WindowState,
    evaluate_thermal_comfort,
    validate_decision_inputs,
)


NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
REQUIRED_FIELDS = frozenset(
    {DecisionInputField.INDOOR_TEMPERATURE, DecisionInputField.OUTDOOR_TEMPERATURE}
)
CONFIG = DecisionConfiguration(
    configured_inputs=REQUIRED_FIELDS,
    max_observation_age=timedelta(minutes=15),
    ventilation_duration_minutes=10,
    co2_enabled=False,
)
THERMAL = ThermalComfortConfiguration()


def _validated_inputs(
    indoor: float | None,
    outdoor: float | None,
    *,
    field_quality: dict[DecisionInputField, tuple[Availability, Validity, datetime]] | None = None,
):
    qualities = field_quality or {}
    measurements = []
    for field, value in (
        (DecisionInputField.INDOOR_TEMPERATURE, indoor),
        (DecisionInputField.OUTDOOR_TEMPERATURE, outdoor),
    ):
        if value is None and field not in qualities:
            continue
        availability, validity, observed_at = qualities.get(
            field, (Availability.AVAILABLE, Validity.VALID, NOW)
        )
        measurements.append(
            RuleInputMeasurement(
                field,
                Observation(
                    value,
                    "°C",
                    observed_at,
                    "sensor.test",
                    availability=availability,
                    validity=validity,
                ),
            )
        )
    return validate_decision_inputs(
        DecisionInputs("living_room", NOW, WindowState.UNKNOWN, tuple(measurements)),
        CONFIG,
    )


@pytest.mark.parametrize(
    ("indoor", "expected"),
    (
        (20.999, IndoorTemperatureState.TOO_COLD),
        (21.0, IndoorTemperatureState.WITHIN_TARGET),
        (22.0, IndoorTemperatureState.WITHIN_TARGET),
        (23.0, IndoorTemperatureState.WITHIN_TARGET),
        (23.001, IndoorTemperatureState.TOO_HOT),
    ),
)
def test_comfort_band_boundaries_are_inclusive(indoor, expected) -> None:
    result = evaluate_thermal_comfort(_validated_inputs(indoor, indoor), THERMAL)

    assert result.indoor_state is expected


@pytest.mark.parametrize(
    (
        "indoor",
        "outdoor",
        "indoor_state",
        "effect",
        "suitability",
        "reason",
    ),
    (
        # Too hot: suitable continuous cooling, cooling without reaching target,
        # overshoot risk, adverse heating, and an insignificant gradient.
        (
            28.0,
            22.0,
            IndoorTemperatureState.TOO_HOT,
            OutdoorThermalEffect.BENEFICIAL,
            ThermalOpeningSuitability.CONTINUOUS,
            "outdoor_air_cooling_beneficial",
        ),
        (
            28.0,
            24.0,
            IndoorTemperatureState.TOO_HOT,
            OutdoorThermalEffect.BENEFICIAL,
            ThermalOpeningSuitability.CONTINUOUS,
            "cooling_will_not_reach_target_band",
        ),
        (
            28.0,
            12.0,
            IndoorTemperatureState.TOO_HOT,
            OutdoorThermalEffect.BENEFICIAL,
            ThermalOpeningSuitability.BOUNDED,
            "cooling_overshoot_risk",
        ),
        (
            28.0,
            30.0,
            IndoorTemperatureState.TOO_HOT,
            OutdoorThermalEffect.ADVERSE,
            ThermalOpeningSuitability.NOT_INDICATED,
            "outdoor_air_worsens_too_hot_indoor",
        ),
        (
            28.0,
            27.5,
            IndoorTemperatureState.TOO_HOT,
            OutdoorThermalEffect.NEUTRAL,
            ThermalOpeningSuitability.NOT_INDICATED,
            "temperature_gradient_below_minimum",
        ),
        # Symmetric too-cold cases.
        (
            16.0,
            22.0,
            IndoorTemperatureState.TOO_COLD,
            OutdoorThermalEffect.BENEFICIAL,
            ThermalOpeningSuitability.CONTINUOUS,
            "outdoor_air_warming_beneficial",
        ),
        (
            16.0,
            20.0,
            IndoorTemperatureState.TOO_COLD,
            OutdoorThermalEffect.BENEFICIAL,
            ThermalOpeningSuitability.CONTINUOUS,
            "warming_will_not_reach_target_band",
        ),
        (
            16.0,
            30.0,
            IndoorTemperatureState.TOO_COLD,
            OutdoorThermalEffect.BENEFICIAL,
            ThermalOpeningSuitability.BOUNDED,
            "warming_overshoot_risk",
        ),
        (
            16.0,
            14.0,
            IndoorTemperatureState.TOO_COLD,
            OutdoorThermalEffect.ADVERSE,
            ThermalOpeningSuitability.NOT_INDICATED,
            "outdoor_air_worsens_too_cold_indoor",
        ),
        (
            16.0,
            16.5,
            IndoorTemperatureState.TOO_COLD,
            OutdoorThermalEffect.NEUTRAL,
            ThermalOpeningSuitability.NOT_INDICATED,
            "temperature_gradient_below_minimum",
        ),
        # In-band conditions have no thermal opening demand; outside air can
        # instead threaten the current comfort band.
        (
            22.0,
            22.0,
            IndoorTemperatureState.WITHIN_TARGET,
            OutdoorThermalEffect.NEUTRAL,
            ThermalOpeningSuitability.NOT_INDICATED,
            "thermal_demand_cleared",
        ),
        (
            22.0,
            24.0,
            IndoorTemperatureState.WITHIN_TARGET,
            OutdoorThermalEffect.ADVERSE,
            ThermalOpeningSuitability.NOT_INDICATED,
            "thermal_preservation_condition",
        ),
        (
            22.0,
            20.0,
            IndoorTemperatureState.WITHIN_TARGET,
            OutdoorThermalEffect.ADVERSE,
            ThermalOpeningSuitability.NOT_INDICATED,
            "thermal_preservation_condition",
        ),
    ),
)
def test_hot_cold_and_in_band_rules(
    indoor,
    outdoor,
    indoor_state,
    effect,
    suitability,
    reason,
) -> None:
    result = evaluate_thermal_comfort(_validated_inputs(indoor, outdoor), THERMAL)

    assert result.indoor_state is indoor_state
    assert result.outdoor_effect is effect
    assert result.opening_suitability is suitability
    assert reason in result.reason_codes
    assert all(item.outcome is RuleOutcome.MATCHED for item in result.rule_results)
    assert len(result.rule_results) == 3


@pytest.mark.parametrize(
    ("outdoor", "effect", "suitability"),
    (
        (27.0, OutdoorThermalEffect.BENEFICIAL, ThermalOpeningSuitability.CONTINUOUS),
        (27.001, OutdoorThermalEffect.NEUTRAL, ThermalOpeningSuitability.NOT_INDICATED),
    ),
)
def test_minimum_gradient_boundary_is_inclusive(outdoor, effect, suitability) -> None:
    result = evaluate_thermal_comfort(_validated_inputs(28.0, outdoor), THERMAL)

    assert result.outdoor_effect is effect
    assert result.opening_suitability is suitability


@pytest.mark.parametrize(
    ("indoor", "outdoor", "unknown_state"),
    (
        (None, 22.0, IndoorTemperatureState.UNKNOWN),
        (22.0, None, IndoorTemperatureState.WITHIN_TARGET),
    ),
)
def test_omitted_temperature_observation_does_not_infer_thermal_effect(
    indoor, outdoor, unknown_state
) -> None:
    result = evaluate_thermal_comfort(_validated_inputs(indoor, outdoor), THERMAL)

    assert result.indoor_state is unknown_state
    assert result.outdoor_effect is OutdoorThermalEffect.UNKNOWN
    assert result.opening_suitability is ThermalOpeningSuitability.UNKNOWN
    assert result.rule_results[1].outcome is RuleOutcome.UNRESOLVED


@pytest.mark.parametrize("field", tuple(REQUIRED_FIELDS))
@pytest.mark.parametrize(
    ("availability", "validity", "observed_at", "reason"),
    (
        (Availability.MISSING, Validity.INVALID, NOW, "missing"),
        (Availability.STALE, Validity.INVALID, NOW - timedelta(minutes=16), "stale"),
        (Availability.INVALID, Validity.INVALID, NOW, "invalid"),
    ),
)
def test_missing_stale_and_invalid_temperature_evidence_is_unknown(
    field, availability, validity, observed_at, reason
) -> None:
    other_field = next(item for item in REQUIRED_FIELDS if item is not field)
    values = {DecisionInputField.INDOOR_TEMPERATURE: 28.0, DecisionInputField.OUTDOOR_TEMPERATURE: 18.0}
    values[field] = 18.0
    values[other_field] = 28.0
    result = evaluate_thermal_comfort(
        _validated_inputs(
            values[DecisionInputField.INDOOR_TEMPERATURE],
            values[DecisionInputField.OUTDOOR_TEMPERATURE],
            field_quality={field: (availability, validity, observed_at)},
        ),
        THERMAL,
    )

    assert result.indoor_state is (
        IndoorTemperatureState.UNKNOWN
        if field is DecisionInputField.INDOOR_TEMPERATURE
        else IndoorTemperatureState.TOO_HOT
    )
    assert result.outdoor_effect is OutdoorThermalEffect.UNKNOWN
    assert result.opening_suitability is ThermalOpeningSuitability.UNKNOWN
    expected_reason = f"{field.value}_{reason}"
    assert expected_reason in result.reason_codes
    assert result.rule_results[0].outcome is (
        RuleOutcome.UNRESOLVED
        if field is DecisionInputField.INDOOR_TEMPERATURE
        else RuleOutcome.MATCHED
    )
    assert result.rule_results[1].outcome is RuleOutcome.UNRESOLVED


def test_thermal_output_is_a_rule_assessment_not_an_action() -> None:
    result = evaluate_thermal_comfort(_validated_inputs(28.0, 22.0))

    assert isinstance(result, ThermalComfortAssessment)
    assert not hasattr(result, "action")
    assert {item.rule_code for item in result.rule_results} == {
        "thermal_indoor_classification",
        "thermal_outdoor_effect",
        "thermal_opening_suitability",
    }


def test_current_temperature_reassessment_identifies_adverse_direction_after_band_crossing() -> None:
    initial = evaluate_thermal_comfort(_validated_inputs(24.0, 18.0), THERMAL)
    after_crossing = evaluate_thermal_comfort(_validated_inputs(20.0, 18.0), THERMAL)

    assert initial.indoor_state is IndoorTemperatureState.TOO_HOT
    assert initial.outdoor_effect is OutdoorThermalEffect.BENEFICIAL
    assert after_crossing.indoor_state is IndoorTemperatureState.TOO_COLD
    assert after_crossing.outdoor_effect is OutdoorThermalEffect.ADVERSE
    assert "outdoor_air_worsens_too_cold_indoor" in after_crossing.reason_codes


def test_custom_thermal_thresholds_are_used() -> None:
    configuration = ThermalComfortConfiguration(
        target_temperature_c=25.0,
        comfort_band_c=2.0,
        minimum_temperature_difference_c=2.0,
    )
    result = evaluate_thermal_comfort(
        _validated_inputs(28.0, 26.0),
        configuration,
    )

    assert result.indoor_state is IndoorTemperatureState.TOO_HOT
    assert result.outdoor_effect is OutdoorThermalEffect.BENEFICIAL
    assert result.opening_suitability is ThermalOpeningSuitability.CONTINUOUS


@pytest.mark.parametrize(
    ("kwargs", "message"),
    (
        ({"target_temperature_c": float("nan")}, "finite"),
        ({"comfort_band_c": -0.1}, "not be negative"),
        ({"minimum_temperature_difference_c": 0.0}, "positive"),
    ),
)
def test_thermal_configuration_rejects_invalid_thresholds(kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        ThermalComfortConfiguration(**kwargs)
