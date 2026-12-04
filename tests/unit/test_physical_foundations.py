"""Independent physical reference cases for the replacement core."""

from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core.calculations.physical_effects import (
    assess_goal, co2_contribution, humidity_ratio_interval, moisture_contribution,
    pressure_basis, relative_humidity_at_temperature, thermal_contribution,
)
from ventwise_core.calculations.psychrometrics import (
    humidity_ratio_g_kg, saturation_vapor_pressure_hpa, vapor_pressure_hpa,
)
from ventwise_core.domain.physical_contracts import (
    DataStatus, EffectDirection, EnvironmentSnapshot, EnvironmentState,
    EnvironmentalNeed, GlobalConfiguration, GoalEffect, NeedKind, NeedSeverity,
    NumericRange, Observation, RoomConfiguration, RoomState, VentilationStrategy,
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
    assert thermal_contribution(inside, outside).direction is EffectDirection.UNKNOWN
    assert thermal_contribution(inside, None).direction is EffectDirection.UNKNOWN


def test_reference_psychrometrics_at_20_c_and_50_percent_rh():
    # Rounded reference for the explicitly selected Magnus equation, then
    # Dalton/ideal-gas relations at standard pressure. Other saturation
    # formulations differ slightly; do not silently substitute one.
    assert saturation_vapor_pressure_hpa(20) == pytest.approx(23.326, abs=0.003)
    assert vapor_pressure_hpa(20, 50) == pytest.approx(11.663, abs=0.003)
    assert humidity_ratio_g_kg(20, 50, 1013.25) == pytest.approx(7.24, abs=0.02)


def test_same_rh_at_different_temperatures_has_different_water_content():
    result = moisture_contribution(measured(25, "degC"), measured(50, "%"),
                                   measured(15, "degC"), measured(50, "%"), pressure_basis(None))
    assert result.direction is EffectDirection.DECREASE
    assert result.evidence == ("estimated_pressure",)


def test_lower_water_content_can_raise_rh_after_cooling():
    pressure = pressure_basis(measured(1013.25, "hPa"))
    w_initial = humidity_ratio_g_kg(25, 50, pressure.hpa)
    w_reduced = w_initial * 0.9
    assert w_reduced < w_initial
    assert relative_humidity_at_temperature(w_reduced, 20, pressure) > 50


def test_outdoor_co2_assumption_is_visible_and_direction_depends_on_concentration():
    inside = measured(1100, "ppm")
    outside = Observation(450, "ppm", DataStatus.ESTIMATED, NOW, "assumption")
    result = co2_contribution(inside, outside)
    assert result.direction is EffectDirection.DECREASE
    assert result.evidence == ("estimated_outdoor_co2",)
    assert co2_contribution(inside, measured(1300, "ppm")).direction is EffectDirection.INCREASE
    assert co2_contribution(inside, None).direction is EffectDirection.UNKNOWN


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


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1])
def test_invalid_humidity_or_pressure_rejected(bad):
    with pytest.raises(ValueError):
        humidity_ratio_interval(measured(20, "degC"), measured(bad, "%"), pressure_basis(None))
    with pytest.raises(ValueError):
        pressure_basis(measured(bad, "hPa"))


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
