"""Directional ventilation physics without a decision policy or flow estimate."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from ..domain.physical_contracts import (
    DataStatus, EffectDirection, GoalAssessment, GoalEffect, NeedKind,
    EnvironmentalNeed, NumericRange, Observation, PhysicalEffect,
)
from .psychrometrics import (
    DEFAULT_PRESSURE_HPA, humidity_ratio_g_kg,
    relative_humidity_percent_from_humidity_ratio,
)


def _interval(reading: Observation[float] | None, unit: str) -> NumericRange | None:
    if reading is None or reading.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
        return None
    if reading.unit != unit or reading.value is None or not isfinite(reading.value):
        raise ValueError(f"expected finite {unit} observation")
    interval = reading.uncertainty or NumericRange(reading.value, reading.value)
    if unit == "degC" and not -80 <= interval.low <= interval.high <= 70:
        raise ValueError("temperature is outside supported calculation domain")
    return interval


def _difference_direction(indoor: NumericRange | None, outdoor: NumericRange | None) -> EffectDirection:
    if indoor is None or outdoor is None:
        return EffectDirection.UNKNOWN
    if outdoor.low > indoor.high:
        return EffectDirection.INCREASE
    if outdoor.high < indoor.low:
        return EffectDirection.DECREASE
    if indoor.low == indoor.high == outdoor.low == outdoor.high:
        return EffectDirection.NEUTRAL
    return EffectDirection.UNKNOWN


def thermal_contribution(
    indoor: Observation[float] | None,
    outdoor: Observation[float] | None,
) -> PhysicalEffect:
    """Direction of the ventilation term, not net indoor temperature change."""

    direction = _difference_direction(_interval(indoor, "degC"), _interval(outdoor, "degC"))
    return PhysicalEffect("temperature_c", direction, reason_code="ventilation_thermal_gradient")


@dataclass(frozen=True, slots=True)
class PressureBasis:
    hpa: float
    status: DataStatus

    def __post_init__(self) -> None:
        if not isfinite(self.hpa) or self.hpa <= 0:
            raise ValueError("pressure must be finite and positive")
        if self.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            raise ValueError("pressure basis must be measured or estimated")


def pressure_basis(pressure: Observation[float] | None) -> PressureBasis:
    """Use standard pressure only as a visibly estimated computational basis."""

    if pressure is None or pressure.status in (DataStatus.MISSING, DataStatus.UNCONFIGURED):
        return PressureBasis(DEFAULT_PRESSURE_HPA, DataStatus.ESTIMATED)
    interval = _interval(pressure, "hPa")
    if interval is None:
        raise ValueError("invalid or stale pressure cannot be silently replaced")
    if interval.low <= 0:
        raise ValueError("pressure must be positive")
    return PressureBasis(pressure.value, pressure.status)


def humidity_ratio_interval(
    temperature: Observation[float] | None,
    humidity: Observation[float] | None,
    pressure: PressureBasis,
) -> NumericRange | None:
    """Conservative interval in g/kg dry air for fixed pressure basis."""

    t = _interval(temperature, "degC")
    rh = _interval(humidity, "%")
    if t is None or rh is None:
        return None
    if not 0 <= rh.low <= rh.high <= 100:
        raise ValueError("relative humidity must be in [0, 100]")
    return NumericRange(
        humidity_ratio_g_kg(t.low, rh.low, pressure.hpa),
        humidity_ratio_g_kg(t.high, rh.high, pressure.hpa),
    )


def moisture_contribution(
    indoor_temperature: Observation[float] | None,
    indoor_humidity: Observation[float] | None,
    outdoor_temperature: Observation[float] | None,
    outdoor_humidity: Observation[float] | None,
    pressure: PressureBasis,
) -> PhysicalEffect:
    """Direction of water-content exchange; makes no claim about resulting RH."""

    inside = humidity_ratio_interval(indoor_temperature, indoor_humidity, pressure)
    outside = humidity_ratio_interval(outdoor_temperature, outdoor_humidity, pressure)
    return PhysicalEffect("humidity_ratio_g_kg", _difference_direction(inside, outside),
                          ("estimated_pressure",) if pressure.status is DataStatus.ESTIMATED else (),
                          "ventilation_moisture_gradient")


def co2_contribution(
    indoor: Observation[float] | None,
    outdoor: Observation[float] | None,
) -> PhysicalEffect:
    """Direction of CO2 exchange; outdoor assumption must be tagged estimated."""

    inside = _interval(indoor, "ppm")
    outside = _interval(outdoor, "ppm")
    if any(v is not None and v.low < 0 for v in (inside, outside)):
        raise ValueError("CO2 concentration must be nonnegative")
    evidence = ("estimated_outdoor_co2",) if outdoor and outdoor.status is DataStatus.ESTIMATED else ()
    return PhysicalEffect("co2_ppm", _difference_direction(inside, outside), evidence,
                          "ventilation_co2_gradient")


def assess_goal(need: EnvironmentalNeed, effect: PhysicalEffect) -> GoalAssessment:
    """Map a direction to a declared goal, without ranking goals or selecting actions."""

    expected = {
        NeedKind.COOLING: ("temperature_c", EffectDirection.DECREASE),
        NeedKind.WARMING: ("temperature_c", EffectDirection.INCREASE),
        NeedKind.DRYING: ("humidity_ratio_g_kg", EffectDirection.DECREASE),
        NeedKind.HUMIDIFYING: ("humidity_ratio_g_kg", EffectDirection.INCREASE),
        NeedKind.CO2_DILUTION: ("co2_ppm", EffectDirection.DECREASE),
    }[need.kind]
    if effect.quantity != expected[0]:
        raise ValueError("effect quantity does not match goal")
    outcome = (GoalEffect.UNKNOWN if effect.direction is EffectDirection.UNKNOWN else
               GoalEffect.NEUTRAL if effect.direction is EffectDirection.NEUTRAL else
               GoalEffect.IMPROVES if effect.direction is expected[1] else GoalEffect.WORSENS)
    return GoalAssessment(need, effect, outcome)


def relative_humidity_at_temperature(
    humidity_ratio_g_kg: float, temperature_c: float, pressure: PressureBasis,
) -> float:
    """RH after a temperature change at constant water content and pressure.

    An idealized diagnostic calculation, not a forecast of a ventilated room.
    Values above 100% are retained to expose supersaturation.
    """

    return relative_humidity_percent_from_humidity_ratio(
        temperature_c, humidity_ratio_g_kg, pressure.hpa
    )
