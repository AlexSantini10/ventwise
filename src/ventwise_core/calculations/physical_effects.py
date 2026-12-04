"""Directional ventilation physics without a decision policy or flow estimate."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from ..domain.physical_contracts import (
    DataStatus,
    EffectDirection,
    EnvironmentalNeed,
    GoalAssessment,
    GoalEffect,
    NeedKind,
    NumericRange,
    Observation,
    PhysicalEffect,
    PressureReference,
)
from .psychrometrics_v2 import (
    DEFAULT_PRESSURE_PA,
    EPSILON,
    humidity_ratio_kg_kg,
    relative_humidity_percent_from_humidity_ratio,
    saturation_log_derivative_per_c,
    saturation_vapor_pressure_pa,
)


@dataclass(frozen=True, slots=True)
class PhysicalTolerances:
    """Explicit comparison defaults adopted from master section 7.

    They are product/measurement comparison policy, not physical constants.
    """

    temperature_c: float = 0.5
    humidity_ratio_kg_kg: float = 0.0005
    co2_ppmv: float = 100.0

    def __post_init__(self) -> None:
        if any(not isfinite(value) or value < 0.0 for value in (
            self.temperature_c, self.humidity_ratio_kg_kg, self.co2_ppmv
        )):
            raise ValueError("physical comparison tolerances must be finite and nonnegative")


DEFAULT_TOLERANCES = PhysicalTolerances()


def _interval(reading: Observation[float] | None, unit: str) -> NumericRange | None:
    if reading is None or reading.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
        return None
    if reading.unit != unit or reading.value is None or not isfinite(reading.value):
        raise ValueError(f"expected finite {unit} observation")
    return reading.uncertainty or NumericRange(reading.value, reading.value)


def _direction_from_delta(delta: NumericRange | None, deadband: float) -> EffectDirection:
    if delta is None:
        return EffectDirection.UNKNOWN
    if delta.low > deadband:
        return EffectDirection.INCREASE
    if delta.high < -deadband:
        return EffectDirection.DECREASE
    if delta.low >= -deadband and delta.high <= deadband:
        return EffectDirection.NEUTRAL
    return EffectDirection.UNKNOWN


def _difference(indoor: NumericRange | None, outdoor: NumericRange | None) -> NumericRange | None:
    if indoor is None or outdoor is None:
        return None
    return NumericRange(outdoor.low - indoor.high, outdoor.high - indoor.low)


def thermal_contribution(
    indoor: Observation[float] | None,
    outdoor: Observation[float] | None,
    tolerances: PhysicalTolerances = DEFAULT_TOLERANCES,
) -> PhysicalEffect:
    """Direction of the ventilation sensible-heat term, not net room change."""

    delta = _difference(_interval(indoor, "degC"), _interval(outdoor, "degC"))
    return PhysicalEffect(
        "temperature_c",
        _direction_from_delta(delta, tolerances.temperature_c),
        reason_code="ventilation_thermal_gradient",
        difference=delta,
    )


@dataclass(frozen=True, slots=True)
class PressureBasis:
    """Shared absolute pressure interval and its measured/estimated status."""

    pressure_pa: NumericRange
    status: DataStatus
    reference: PressureReference

    def __post_init__(self) -> None:
        if self.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            raise ValueError("pressure basis must be measured or estimated")
        if (self.pressure_pa.low < 10_000.0 or self.pressure_pa.high > 120_000.0):
            raise ValueError("pressure basis is outside the supported atmospheric domain")
        if self.reference is not PressureReference.LOCAL_ABSOLUTE:
            raise ValueError("pressure basis must be local absolute pressure")


def pressure_basis(
    pressure: Observation[float] | None,
    reference: PressureReference | None = None,
) -> PressureBasis:
    """Use 101325 Pa only as an explicit estimated computational reference.

    Missing or unconfigured pressure may use this shared reference. Stale,
    invalid, or disabled configured pressure is not replaced.
    """

    if pressure is None or pressure.status in (DataStatus.MISSING, DataStatus.NOT_CONFIGURED):
        return PressureBasis(
            NumericRange(DEFAULT_PRESSURE_PA, DEFAULT_PRESSURE_PA),
            DataStatus.ESTIMATED,
            PressureReference.LOCAL_ABSOLUTE,
        )
    interval = _interval(pressure, "Pa")
    if interval is None:
        raise ValueError("invalid, stale, or disabled pressure cannot be silently replaced")
    if reference is not PressureReference.LOCAL_ABSOLUTE:
        raise ValueError("psychrometrics requires local absolute pressure, not sea-level corrected pressure")
    return PressureBasis(interval, pressure.status, reference)


def _humidity_interval(
    temperature: NumericRange | None,
    humidity: NumericRange | None,
    pressure: NumericRange,
) -> NumericRange | None:
    if temperature is None or humidity is None:
        return None
    if not 0.0 <= humidity.low <= humidity.high <= 100.0:
        raise ValueError("relative humidity must be in [0, 100]")
    # In the supported atmospheric domain, w increases monotonically with T
    # and RH, and decreases monotonically with total pressure.
    minimum = humidity_ratio_kg_kg(temperature.low, humidity.low, pressure.high)
    maximum = humidity_ratio_kg_kg(temperature.high, humidity.high, pressure.low)
    return NumericRange(minimum, maximum)


def humidity_ratio_interval(
    temperature: Observation[float] | None,
    humidity: Observation[float] | None,
    pressure: PressureBasis,
) -> NumericRange | None:
    """Conservative humidity-ratio interval in kg water/kg dry air."""

    return _humidity_interval(
        _interval(temperature, "degC"), _interval(humidity, "%"), pressure.pressure_pa
    )


def moisture_contribution(
    indoor_temperature: Observation[float] | None,
    indoor_humidity: Observation[float] | None,
    outdoor_temperature: Observation[float] | None,
    outdoor_humidity: Observation[float] | None,
    pressure: PressureBasis,
    tolerances: PhysicalTolerances = DEFAULT_TOLERANCES,
) -> PhysicalEffect:
    """Direction of water-content exchange; not a prediction of indoor RH."""

    inside = humidity_ratio_interval(indoor_temperature, indoor_humidity, pressure)
    outside = humidity_ratio_interval(outdoor_temperature, outdoor_humidity, pressure)
    delta = _difference(inside, outside)
    evidence = ("estimated_pressure",) if pressure.status is DataStatus.ESTIMATED else ()
    return PhysicalEffect(
        "humidity_ratio_kg_kg",
        _direction_from_delta(delta, tolerances.humidity_ratio_kg_kg),
        evidence,
        "ventilation_moisture_gradient",
        delta,
    )


def co2_contribution(
    indoor: Observation[float] | None,
    outdoor: Observation[float] | None,
    tolerances: PhysicalTolerances = DEFAULT_TOLERANCES,
) -> PhysicalEffect:
    """Direction of CO2 exchange; estimated outdoor concentration stays labeled."""

    inside = _interval(indoor, "ppmv") if indoor and indoor.unit == "ppmv" else _interval(indoor, "ppm")
    outside = _interval(outdoor, "ppmv") if outdoor and outdoor.unit == "ppmv" else _interval(outdoor, "ppm")
    delta = _difference(inside, outside)
    evidence = ("estimated_outdoor_co2",) if outdoor and outdoor.status is DataStatus.ESTIMATED else ()
    return PhysicalEffect(
        "co2_ppmv", _direction_from_delta(delta, tolerances.co2_ppmv), evidence,
        "ventilation_co2_gradient", delta,
    )


def assess_goal(need: EnvironmentalNeed, effect: PhysicalEffect) -> GoalAssessment:
    """Map a directional contribution to a goal without ranking or selecting."""

    expected = {
        NeedKind.COOLING: ("temperature_c", EffectDirection.DECREASE),
        NeedKind.WARMING: ("temperature_c", EffectDirection.INCREASE),
        NeedKind.DRYING: (effect.quantity, EffectDirection.DECREASE),
        NeedKind.HUMIDIFYING: (effect.quantity, EffectDirection.INCREASE),
        NeedKind.CO2_DILUTION: ("co2_ppmv", EffectDirection.DECREASE),
    }[need.kind]
    if effect.quantity != expected[0]:
        raise ValueError("effect quantity does not match goal")
    if need.kind in (NeedKind.DRYING, NeedKind.HUMIDIFYING) and effect.quantity not in (
        "humidity_ratio_kg_kg", "relative_humidity_percent"
    ):
        raise ValueError("humidity goal requires a humidity ratio or relative humidity effect")
    outcome = (
        GoalEffect.UNKNOWN if effect.direction is EffectDirection.UNKNOWN else
        GoalEffect.NEUTRAL if effect.direction is EffectDirection.NEUTRAL else
        GoalEffect.IMPROVES if effect.direction is expected[1] else GoalEffect.WORSENS
    )
    return GoalAssessment(need, effect, outcome)


def relative_humidity_at_temperature(
    humidity_ratio: float,
    temperature_c: float,
    pressure: PressureBasis,
) -> NumericRange:
    """RH interval at a temperature/pressure basis with fixed water content."""

    low = relative_humidity_percent_from_humidity_ratio(
        temperature_c, humidity_ratio, pressure.pressure_pa.low
    )
    high = relative_humidity_percent_from_humidity_ratio(
        temperature_c, humidity_ratio, pressure.pressure_pa.high
    )
    return NumericRange(min(low, high), max(low, high))


def _local_mixing_rh_derivative(
    indoor_t: float,
    indoor_rh: float,
    outdoor_t: float,
    outdoor_rh: float,
    pressure_pa: float,
) -> float:
    """Percent-RH derivative per unit outdoor dry-air mass fraction at 0+."""

    wi = humidity_ratio_kg_kg(indoor_t, indoor_rh, pressure_pa)
    wo = humidity_ratio_kg_kg(outdoor_t, outdoor_rh, pressure_pa)
    dw = wo - wi
    hi = 1.006 * indoor_t + wi * (2501.0 + 1.86 * indoor_t)
    ho = 1.006 * outdoor_t + wo * (2501.0 + 1.86 * outdoor_t)
    d_temperature = ((ho - hi) - (2501.0 + 1.86 * indoor_t) * dw) / (1.006 + 1.86 * wi)
    if d_temperature == 0.0 and dw == 0.0:
        return 0.0
    vapor = pressure_pa * wi / (EPSILON + wi)
    d_vapor = pressure_pa * EPSILON * dw / ((EPSILON + wi) ** 2)
    saturation = saturation_vapor_pressure_pa(indoor_t)
    rh_fraction = vapor / saturation
    d_log_saturation = saturation_log_derivative_per_c(indoor_t, d_temperature)
    d_rh_fraction = d_vapor / saturation - rh_fraction * d_log_saturation * d_temperature
    return 100.0 * d_rh_fraction


def coupled_relative_humidity_contribution(
    indoor_temperature: Observation[float] | None,
    indoor_humidity: Observation[float] | None,
    outdoor_temperature: Observation[float] | None,
    outdoor_humidity: Observation[float] | None,
    pressure: PressureBasis,
) -> PhysicalEffect:
    """Classify local RH response on the idealized adiabatic mixing path.

    The local derivative is nonlinear in its inputs. To avoid presenting
    endpoint sampling as a rigorous interval bound, any non-point uncertainty
    interval yields UNKNOWN. The difference field is a derivative, not an
    accumulated room change.
    """

    ti, rhi = _interval(indoor_temperature, "degC"), _interval(indoor_humidity, "%")
    to, rho = _interval(outdoor_temperature, "degC"), _interval(outdoor_humidity, "%")
    if any(value is None for value in (ti, rhi, to, rho)):
        return PhysicalEffect("relative_humidity_percent", EffectDirection.UNKNOWN,
                              reason_code="insufficient_mixing_evidence")
    assert ti is not None and rhi is not None and to is not None and rho is not None
    if not (0.0 <= rhi.low <= rhi.high <= 100.0 and 0.0 <= rho.low <= rho.high <= 100.0):
        raise ValueError("relative humidity must be in [0, 100]")
    input_intervals = (ti, rhi, to, rho, pressure.pressure_pa)
    if any(interval.low != interval.high for interval in input_intervals):
        return PhysicalEffect(
            "relative_humidity_percent", EffectDirection.UNKNOWN,
            ("uncertainty_interval_not_bounded",), "mixing_path_uncertainty",
        )
    try:
        derivative = _local_mixing_rh_derivative(
            ti.low, rhi.low, to.low, rho.low, pressure.pressure_pa.low
        )
    except (ValueError, ArithmeticError):
        return PhysicalEffect("relative_humidity_percent", EffectDirection.UNKNOWN,
                              ("estimated_pressure",) if pressure.status is DataStatus.ESTIMATED else (),
                              "mixing_path_outside_domain")
    bounds = NumericRange(derivative, derivative)
    if derivative > 0.0:
        direction = EffectDirection.INCREASE
    elif derivative < 0.0:
        direction = EffectDirection.DECREASE
    else:
        direction = EffectDirection.NEUTRAL
    evidence = ("ideal_adiabatic_mixing_local_derivative",)
    if pressure.status is DataStatus.ESTIMATED:
        evidence += ("estimated_pressure",)
    return PhysicalEffect("relative_humidity_percent", direction, evidence,
                          "local_mixing_relative_humidity_response", bounds)
