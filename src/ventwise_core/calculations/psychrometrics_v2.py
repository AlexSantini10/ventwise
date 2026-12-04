"""SI psychrometric relationships for the isolated replacement core.

Saturation pressure uses ASHRAE Fundamentals Chapter 1's IAPWS-IF97 water
formulation at and above 0 C and IAPWS R14-08 ice formulation below 0 C.
Moist-air mixture relations are ideal-gas approximations at ordinary pressures.
This module intentionally does not import the legacy scoring calculations.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import exp, isfinite, log, sqrt


EPSILON = 0.621945
DEFAULT_PRESSURE_PA = 101_325.0
MIN_TEMPERATURE_C = -80.0
MAX_TEMPERATURE_C = 70.0
MIN_ATMOSPHERIC_PRESSURE_PA = 10_000.0
MAX_ATMOSPHERIC_PRESSURE_PA = 120_000.0

_IF97_N = (
    0.11670521452767e4,
    -0.72421316703206e6,
    -0.17073846940092e2,
    0.12020824702470e5,
    -0.32325550322333e7,
    0.14915108613530e2,
    -0.48232657361591e4,
    0.40511340542057e6,
    -0.23855557567849e0,
    0.65017534844798e3,
)
_ICE_A = (-0.212144006e2, 0.273203819e2, -0.610598130e1)
_ICE_B = (0.333333333e-2, 0.120666667e1, 0.170333333e1)
_TRIPLE_POINT_PRESSURE_PA = 611.657
_CRITICAL_TEMPERATURE_K = 647.096
_IF97_REFERENCE_PRESSURE_PA = 1.0e6
_ICE_REFERENCE_TEMPERATURE_K = 273.16


def saturation_vapor_pressure_pa(temperature_c: float) -> float:
    """Return pure-water saturation pressure in Pa over water/ice.

    The implementation supports -80 through 70 C, a deliberately narrower
    range than the source formulations. Exactly 0 C selects liquid water.
    """

    _check_temperature(temperature_c)
    temperature_k = temperature_c + 273.15
    if temperature_c < 0.0:
        theta = temperature_k / _ICE_REFERENCE_TEMPERATURE_K
        exponent = (_ICE_REFERENCE_TEMPERATURE_K / temperature_k) * sum(
            coefficient * theta ** power
            for coefficient, power in zip(_ICE_A, _ICE_B, strict=True)
        )
        return _TRIPLE_POINT_PRESSURE_PA * exp(exponent)

    theta = temperature_k
    n1, n2, n3, n4, n5, n6, n7, n8, n9, n10 = _IF97_N
    shifted = theta + n9 / (theta - n10)
    a = shifted * shifted + n1 * shifted + n2
    b = n3 * shifted * shifted + n4 * shifted + n5
    c = n6 * shifted * shifted + n7 * shifted + n8
    discriminant = b * b - 4.0 * a * c
    if discriminant < 0.0:
        raise ArithmeticError("IAPWS saturation-pressure polynomial left its domain")
    return (2.0 * c / (-b + sqrt(discriminant))) ** 4 * _IF97_REFERENCE_PRESSURE_PA


def vapor_pressure_pa(temperature_c: float, relative_humidity_percent: float) -> float:
    """Return water-vapor partial pressure under the ideal-mixture relation."""

    _check_humidity(relative_humidity_percent)
    return relative_humidity_percent / 100.0 * saturation_vapor_pressure_pa(temperature_c)


def humidity_ratio_kg_kg(
    temperature_c: float,
    relative_humidity_percent: float,
    pressure_pa: float = DEFAULT_PRESSURE_PA,
) -> float:
    """Return kg water / kg dry air from T, RH and absolute total pressure."""

    _check_pressure(pressure_pa)
    vapor = vapor_pressure_pa(temperature_c, relative_humidity_percent)
    if vapor >= pressure_pa:
        raise ValueError("water-vapor partial pressure must be below total pressure")
    return EPSILON * vapor / (pressure_pa - vapor)


def relative_humidity_percent_from_humidity_ratio(
    temperature_c: float,
    humidity_ratio: float,
    pressure_pa: float = DEFAULT_PRESSURE_PA,
) -> float:
    """Reconstruct RH without clipping supersaturated model states."""

    _check_temperature(temperature_c)
    _check_pressure(pressure_pa)
    if not isfinite(humidity_ratio) or humidity_ratio < 0.0:
        raise ValueError("humidity ratio must be finite and nonnegative")
    vapor = pressure_pa * humidity_ratio / (EPSILON + humidity_ratio)
    return 100.0 * vapor / saturation_vapor_pressure_pa(temperature_c)


def moist_air_enthalpy_kj_kg_dry_air(temperature_c: float, humidity_ratio: float) -> float:
    """Approximate moist-air enthalpy in kJ/kg dry air (ASHRAE relation)."""

    _check_temperature(temperature_c)
    if not isfinite(humidity_ratio) or humidity_ratio < 0.0:
        raise ValueError("humidity ratio must be finite and nonnegative")
    return 1.006 * temperature_c + humidity_ratio * (2501.0 + 1.86 * temperature_c)


@dataclass(frozen=True, slots=True)
class MixedAirState:
    temperature_c: float
    humidity_ratio_kg_kg: float
    relative_humidity_percent: float


def ideal_moist_air_mixing(
    indoor_temperature_c: float,
    indoor_relative_humidity_percent: float,
    outdoor_temperature_c: float,
    outdoor_relative_humidity_percent: float,
    outdoor_dry_air_mass_fraction: float,
    pressure_pa: float = DEFAULT_PRESSURE_PA,
) -> MixedAirState:
    """Evaluate one ideal adiabatic two-air mixture at common pressure.

    The fraction is dry-air mass fraction, not time or air changes. A returned
    RH above 100% is an explicitly supersaturated hypothetical state; callers
    must treat it as outside the supported trajectory rather than clamp it.
    """

    _check_pressure(pressure_pa)
    if (not isfinite(outdoor_dry_air_mass_fraction)
            or not 0.0 <= outdoor_dry_air_mass_fraction <= 1.0):
        raise ValueError("outdoor dry-air mass fraction must be in [0, 1]")
    wi = humidity_ratio_kg_kg(
        indoor_temperature_c, indoor_relative_humidity_percent, pressure_pa
    )
    wo = humidity_ratio_kg_kg(
        outdoor_temperature_c, outdoor_relative_humidity_percent, pressure_pa
    )
    hi = moist_air_enthalpy_kj_kg_dry_air(indoor_temperature_c, wi)
    ho = moist_air_enthalpy_kj_kg_dry_air(outdoor_temperature_c, wo)
    fraction = outdoor_dry_air_mass_fraction
    ratio = (1.0 - fraction) * wi + fraction * wo
    enthalpy = (1.0 - fraction) * hi + fraction * ho
    temperature = (enthalpy - 2501.0 * ratio) / (1.006 + 1.86 * ratio)
    _check_temperature(temperature)
    humidity = relative_humidity_percent_from_humidity_ratio(
        temperature, ratio, pressure_pa
    )
    return MixedAirState(temperature, ratio, humidity)


def saturation_log_derivative_per_c(temperature_c: float, direction: float) -> float:
    """Numerically differentiate ln(p_ws) one-sided along a local path.

    The one-sided difference follows the path direction at the water/ice phase
    boundary. The 1e-4 C step is a numerical differentiation interval only; it
    is not a physical or product tolerance.
    """

    _check_temperature(temperature_c)
    if not isfinite(direction):
        raise ValueError("direction must be finite")
    if direction == 0.0:
        return 0.0
    step = 1e-4
    if direction > 0.0:
        neighbor = min(temperature_c + step, MAX_TEMPERATURE_C)
        if neighbor == temperature_c:
            raise ValueError("cannot differentiate at upper calculation boundary")
        return (log(saturation_vapor_pressure_pa(neighbor))
                - log(saturation_vapor_pressure_pa(temperature_c))) / (neighbor - temperature_c)
    neighbor = max(temperature_c - step, MIN_TEMPERATURE_C)
    if neighbor == temperature_c:
        raise ValueError("cannot differentiate at lower calculation boundary")
    return (log(saturation_vapor_pressure_pa(temperature_c))
            - log(saturation_vapor_pressure_pa(neighbor))) / (temperature_c - neighbor)


def _check_temperature(temperature_c: float) -> None:
    if not isfinite(temperature_c) or not MIN_TEMPERATURE_C <= temperature_c <= MAX_TEMPERATURE_C:
        raise ValueError("temperature is outside the supported psychrometric domain")


def _check_humidity(relative_humidity_percent: float) -> None:
    if not isfinite(relative_humidity_percent) or not 0.0 <= relative_humidity_percent <= 100.0:
        raise ValueError("relative humidity must be finite and within [0, 100]")


def _check_pressure(pressure_pa: float) -> None:
    if (not isfinite(pressure_pa)
            or not MIN_ATMOSPHERIC_PRESSURE_PA <= pressure_pa <= MAX_ATMOSPHERIC_PRESSURE_PA):
        raise ValueError("absolute pressure is outside the supported atmospheric domain")
