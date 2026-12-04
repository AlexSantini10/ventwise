"""Independent physical reference cases for the replacement core."""

from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core.calculations.physical_effects import (
    PhysicalTolerances, assess_goal, co2_contribution,
    coupled_relative_humidity_contribution, humidity_ratio_interval,
    moisture_contribution, pressure_basis, relative_humidity_at_temperature,
    thermal_contribution,
)
from ventwise_core.calculations.psychrometrics_v2 import (
    DEFAULT_PRESSURE_PA, humidity_ratio_kg_kg, ideal_moist_air_mixing,
    relative_humidity_percent_from_humidity_ratio, saturation_vapor_pressure_pa,
    vapor_pressure_pa,
)
from ventwise_core.domain.physical_contracts import (
    DataStatus, EffectDirection, EnvironmentSnapshot, EnvironmentState,
    EnvironmentalNeed, GlobalConfiguration, GoalEffect, NeedKind, NeedSeverity,
    NumericRange, Observation, RoomConfiguration, RoomConfigurationOverride,
    PressureReference, RoomState, VentilationStrategy,
    TemporalState,
)

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def measured(value, unit, uncertainty=None):
    return Observation(value, unit, DataStatus.MEASURED, NOW, "test", uncertainty=uncertainty)


@pytest.mark.parametrize("inside,outside,expected", [
    (25, 20, EffectDirection.DECREASE),
    (18, 22, EffectDirection.INCREASE),
    (20, 20, EffectDirection.NEUTRAL),
])
def test_thermal_gradient_is_directional_in_both_seasons(inside, outside, expected):
    assert thermal_contribution(measured(inside, "degC"), measured(outside, "degC")).direction is expected


def test_overlapping_thermal_uncertainty_does_not_invent_direction():
    inside = measured(20, "degC", NumericRange(19.8, 20.2))
    outside = measured(20.1, "degC", NumericRange(19.9, 20.3))
    assert thermal_contribution(inside, outside).direction is EffectDirection.NEUTRAL
    assert thermal_contribution(inside, None).direction is EffectDirection.UNKNOWN


def test_reference_psychrometrics_at_20_c_and_50_percent_rh():
    # ASHRAE table pressure and ideal-mixture humidity relations at 101.325 kPa.
    assert saturation_vapor_pressure_pa(20) == pytest.approx(2339.2, abs=0.05)
    assert vapor_pressure_pa(20, 50) == pytest.approx(1169.6, abs=0.05)
    assert humidity_ratio_kg_kg(20, 50, DEFAULT_PRESSURE_PA) == pytest.approx(0.007263, abs=0.000002)
    assert humidity_ratio_kg_kg(5, 90, DEFAULT_PRESSURE_PA) == pytest.approx(0.004858, abs=0.000002)


@pytest.mark.parametrize("temperature,expected_pa", [
    (-10.0, 259.9),
    (-0.001, 611.1),
    (0.0, 611.21),
    (5.0, 872.57),
    (20.0, 2339.2),
])
def test_ashrae_iapws_water_and_ice_saturation_reference(temperature, expected_pa):
    assert saturation_vapor_pressure_pa(temperature) == pytest.approx(expected_pa, abs=0.15)


def test_same_rh_at_different_temperatures_has_different_water_content():
    result = moisture_contribution(measured(25, "degC"), measured(50, "%"),
                                   measured(15, "degC"), measured(50, "%"), pressure_basis(None))
    assert result.direction is EffectDirection.DECREASE
    assert result.evidence == ("estimated_pressure",)


def test_lower_water_content_can_raise_rh_after_cooling():
    pressure = pressure_basis(measured(101325, "Pa"), PressureReference.LOCAL_ABSOLUTE)
    w_initial = humidity_ratio_kg_kg(25, 50, pressure.pressure_pa.low)
    w_reduced = w_initial * 0.9
    assert w_reduced < w_initial
    assert relative_humidity_at_temperature(w_reduced, 20, pressure).low > 50
    assert relative_humidity_percent_from_humidity_ratio(20, w_reduced) > 50


def test_ideal_mixing_path_does_not_equate_lower_water_ratio_with_lower_rh():
    mixed = ideal_moist_air_mixing(20, 65, 5, 90, 0.01)
    assert mixed.humidity_ratio_kg_kg < humidity_ratio_kg_kg(20, 65)
    assert mixed.relative_humidity_percent > 65


@pytest.mark.parametrize("temperature", [-80.0, -0.001, 0.0, 70.0])
def test_saturation_pressure_is_finite_and_positive_at_supported_boundaries(temperature):
    value = saturation_vapor_pressure_pa(temperature)
    assert 0 < value < DEFAULT_PRESSURE_PA


@pytest.mark.parametrize("bad", [-80.001, 70.001, float("nan"), float("inf")])
def test_saturation_pressure_rejects_out_of_domain_temperature(bad):
    with pytest.raises(ValueError):
        saturation_vapor_pressure_pa(bad)


@pytest.mark.parametrize("temperature,rh,pressure", [
    (0.0, 20.0, 101325.0),
    (20.0, 50.0, 101325.0),
    (35.0, 80.0, 90000.0),
])
def test_humidity_ratio_monotonicity_respects_units_and_pressure(
    temperature, rh, pressure
):
    base = humidity_ratio_kg_kg(temperature, rh, pressure)
    assert humidity_ratio_kg_kg(temperature, rh + 1.0, pressure) > base
    assert humidity_ratio_kg_kg(temperature + 1.0, rh, pressure) > base
    assert humidity_ratio_kg_kg(temperature, rh, pressure + 100.0) < base


def test_outdoor_co2_assumption_is_visible_and_direction_depends_on_concentration():
    inside = measured(1100, "ppmv")
    outside = Observation(450, "ppmv", DataStatus.ESTIMATED, NOW, "assumption")
    result = co2_contribution(inside, outside)
    assert result.direction is EffectDirection.DECREASE
    assert result.evidence == ("estimated_outdoor_co2",)
    assert co2_contribution(inside, measured(1300, "ppmv")).direction is EffectDirection.INCREASE
    assert co2_contribution(inside, None).direction is EffectDirection.UNKNOWN
    assert co2_contribution(inside, measured(1000, "ppmv")).direction is EffectDirection.NEUTRAL
    assert co2_contribution(inside, measured(999, "ppmv")).direction is EffectDirection.DECREASE


def test_goal_assessment_is_categorical_and_never_uses_a_score():
    need = EnvironmentalNeed(NeedKind.COOLING, NeedSeverity.PRESENT, "above_target")
    assert assess_goal(need, thermal_contribution(measured(26, "degC"), measured(21, "degC"))).outcome is GoalEffect.IMPROVES
    assert assess_goal(need, thermal_contribution(measured(20, "degC"), measured(25, "degC"))).outcome is GoalEffect.WORSENS


def test_observation_status_freshness_and_immutability():
    reading = measured(21, "degC")
    assert reading.at(NOW + timedelta(minutes=5), timedelta(minutes=5)) is reading
    stale = reading.at(NOW + timedelta(minutes=6), timedelta(minutes=5))
    assert stale.status is DataStatus.STALE and stale.value == 21
    assert thermal_contribution(stale, measured(19, "degC")).direction is EffectDirection.UNKNOWN
    with pytest.raises(FrozenInstanceError):
        reading.value = 0
    with pytest.raises(ValueError):
        Observation(None, "degC", DataStatus.MEASURED)
    with pytest.raises(ValueError):
        Observation(0, "degC", DataStatus.MISSING)


def test_future_or_untimestamped_observation_is_invalid_not_fresh():
    assert measured(21, "degC").at(NOW - timedelta(seconds=1), timedelta(minutes=5)).status is DataStatus.INVALID
    untimed = Observation(21, "degC", DataStatus.MEASURED, None, "sensor")
    assert untimed.at(NOW, timedelta(minutes=5)).status is DataStatus.INVALID


@pytest.mark.parametrize("status", [
    DataStatus.MISSING, DataStatus.INVALID, DataStatus.NOT_CONFIGURED, DataStatus.DISABLED,
])
def test_unavailable_observation_states_have_no_numeric_sentinel(status):
    observation = Observation(None, "degC", status, reason_code="source_unavailable")
    assert observation.value is None
    assert observation.status is status


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1])
def test_invalid_humidity_or_pressure_rejected(bad):
    with pytest.raises(ValueError):
        humidity_ratio_interval(measured(20, "degC"), measured(bad, "%"), pressure_basis(None))
    with pytest.raises(ValueError):
        pressure_basis(measured(bad, "Pa"))


def test_snapshot_and_configuration_are_immutable_and_validated():
    room = RoomConfiguration("room-a", target_temperature_c=21, target_humidity_percent=50)
    config = GlobalConfiguration((room,))
    state = EnvironmentState(measured(21, "degC"))
    snapshot = EnvironmentSnapshot(NOW, (RoomState("room-a", state),), state)
    assert snapshot.rooms[0].environment.temperature_c.value == 21
    assert replace(config, rooms=(room,)) == config
    with pytest.raises(FrozenInstanceError):
        snapshot.outdoors = state
    with pytest.raises(ValueError):
        GlobalConfiguration((room, room))
    with pytest.raises(ValueError):
        RoomConfiguration("room-b", target_humidity_percent=101)
    with pytest.raises(ValueError):
        RoomConfiguration("room-b", target_temperature_c=-100)
    with pytest.raises(ValueError):
        TemporalState(VentilationStrategy.BOUNDED, NOW, NOW - timedelta(seconds=1))


def test_configuration_overrides_inherit_without_numeric_sentinels():
    default = RoomConfiguration("defaults", target_temperature_c=22, target_humidity_percent=50,
                                co2_limit_ppm=1000)
    room = RoomConfiguration("room-a", target_temperature_c=23)
    config = GlobalConfiguration((room,), default_room=default)
    effective = config.effective_room("room-a")
    assert (effective.target_temperature_c, effective.target_humidity_percent,
            effective.co2_limit_ppm) == (23, 50, 1000)
    with pytest.raises(KeyError):
        config.effective_room("unknown")
    disabled = GlobalConfiguration(
        (RoomConfiguration("room-b"),), default_room=default,
        room_overrides=(RoomConfigurationOverride("room-b", co2_enabled=False),),
    )
    assert disabled.effective_room("room-b").co2_limit_ppm is None
    with pytest.raises(ValueError, match="requires an effective threshold"):
        GlobalConfiguration(
            (RoomConfiguration("room-c"),),
            room_overrides=(RoomConfigurationOverride("room-c", co2_enabled=True),),
        ).effective_room("room-c")


def test_physical_comparison_tolerance_and_uncertainty_are_not_scores():
    assert thermal_contribution(measured(20, "degC"), measured(20.5, "degC")).direction is EffectDirection.NEUTRAL
    assert thermal_contribution(measured(20, "degC"), measured(20.5001, "degC")).direction is EffectDirection.INCREASE
    assert thermal_contribution(
        measured(20, "degC", NumericRange(19.9, 20.1)),
        measured(20.8, "degC", NumericRange(20.7, 20.9)),
    ).direction is EffectDirection.INCREASE


def test_stale_pressure_is_not_replaced_by_the_estimated_reference():
    stale = Observation(101000, "Pa", DataStatus.STALE, NOW, "sensor")
    with pytest.raises(ValueError, match="cannot be silently replaced"):
        pressure_basis(stale)


def test_sea_level_corrected_pressure_is_not_used_as_local_absolute_pressure():
    pressure = measured(101325, "Pa")
    with pytest.raises(ValueError, match="local absolute pressure"):
        pressure_basis(pressure, PressureReference.SEA_LEVEL_CORRECTED)
    with pytest.raises(ValueError, match="explicit pressure reference"):
        EnvironmentState(measured(21, "degC"), pressure_pa=pressure)


def test_pressure_uncertainty_propagates_through_humidity_ratio():
    pressure = pressure_basis(
        measured(101325, "Pa", NumericRange(100000, 102000)),
        PressureReference.LOCAL_ABSOLUTE,
    )
    ratio = humidity_ratio_interval(measured(20, "degC"), measured(50, "%"), pressure)
    assert ratio is not None
    assert ratio.low < humidity_ratio_kg_kg(20, 50, 101325) < ratio.high


def test_temperature_humidity_pressure_and_unit_boundaries_are_explicit():
    with pytest.raises(ValueError, match="expected finite Pa"):
        pressure_basis(measured(1013.25, "hPa"), PressureReference.LOCAL_ABSOLUTE)
    with pytest.raises(ValueError, match="absolute pressure"):
        pressure_basis(measured(101325, "Pa"), PressureReference.SEA_LEVEL_CORRECTED)
    with pytest.raises(ValueError):
        humidity_ratio_kg_kg(20, 50, 500.0)
    with pytest.raises(ValueError):
        RoomConfiguration("room", target_temperature_c=True)
    with pytest.raises(TypeError):
        GlobalConfiguration([RoomConfiguration("room")])


def test_coupled_rh_effect_is_separate_from_water_content_effect():
    pressure = pressure_basis(None)
    humidity_ratio_effect = moisture_contribution(
        measured(20, "degC"), measured(65, "%"),
        measured(5, "degC"), measured(90, "%"), pressure,
    )
    relative_humidity_effect = coupled_relative_humidity_contribution(
        measured(20, "degC"), measured(65, "%"),
        measured(5, "degC"), measured(90, "%"), pressure,
    )
    assert humidity_ratio_effect.direction is EffectDirection.DECREASE
    assert relative_humidity_effect.quantity == "relative_humidity_percent"
    assert relative_humidity_effect.direction is EffectDirection.INCREASE


def test_coupled_relative_humidity_with_uncertain_inputs_is_not_overstated():
    pressure = pressure_basis(None)
    result = coupled_relative_humidity_contribution(
        measured(20, "degC", NumericRange(19.9, 20.1)), measured(65, "%"),
        measured(5, "degC"), measured(90, "%"), pressure,
    )
    assert result.direction is EffectDirection.UNKNOWN
