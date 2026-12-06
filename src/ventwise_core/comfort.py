"""Comfort objectives: thermal, moisture and CO2, evaluated per candidate action.

Benefits are non-negative numbers comparable across actions. Exchange effects
are directional estimates (uniform mixing), not forecasts.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import constants as c
from .calculations.psychrometrics import (
    absolute_humidity_g_m3,
    perceived_temperature_c,
    relative_humidity_percent_from_absolute,
)
from .model import Action


@dataclass(frozen=True, slots=True)
class ComfortInput:
    indoor_c: float
    outdoor_c: float
    target_c: float
    target_humidity: float
    indoor_humidity: float | None = None
    outdoor_humidity: float | None = None
    pressure_hpa: float | None = None
    co2_ppm: float | None = None
    co2_enabled: bool = False
    co2_threshold_ppm: float = c.DEFAULT_CO2_THRESHOLD_PPM
    wind_m_s: float | None = None
    band_c: float = c.DEFAULT_COMFORT_BAND_C
    wind_preference_m_s: float = c.DEFAULT_WIND_PREFERENCE_M_S
    wind_block_m_s: float = c.DEFAULT_WIND_BLOCK_M_S


@dataclass(frozen=True, slots=True)
class Assessment:
    benefits: dict[Action, float]
    indoor_perceived_c: float
    outdoor_perceived_c: float
    target_perceived_c: float
    moisture_delta_g_m3: float | None
    trace: tuple[str, ...] = field(default=())


def smoothstep(value: float, low: float, high: float) -> float:
    if high <= low:
        return 1.0 if value >= high else 0.0
    x = max(0.0, min(1.0, (value - low) / (high - low)))
    return x * x * (3.0 - 2.0 * x)


def suggested_temperature(target_c: float, outdoor_perceived_c: float) -> float:
    adjustment = max(
        -c.COMFORT_ADJUSTMENT_LIMIT_C,
        min(c.COMFORT_ADJUSTMENT_LIMIT_C, (outdoor_perceived_c - c.COMFORT_OUTDOOR_REFERENCE_C) * 0.25),
    )
    return round(max(c.MIN_COMFORT_TEMPERATURE_C, min(c.MAX_COMFORT_TEMPERATURE_C, target_c + adjustment)), 1)


def assess(data: ComfortInput, *, open_factor: float = 1.0) -> Assessment:
    """Score OPEN, VENTILATE and CLOSE for one room.

    Every action is scored as the *net* change it causes: thermal gain plus
    moisture gain (each negative when the action makes things worse) plus the
    air-quality gain. ``open_factor`` is the exchange fraction assumed while an
    already open window stays open; it is below one after an advised short
    ventilation. CLOSE is the mirror image: what is avoided by not staying open.
    """

    tp = perceived_temperature_c(data.target_c, data.target_humidity, data.target_c, data.target_humidity)
    ip = perceived_temperature_c(data.indoor_c, data.indoor_humidity, data.target_c, data.target_humidity)
    op = perceived_temperature_c(data.outdoor_c, data.outdoor_humidity, data.target_c, data.target_humidity)
    trace: list[str] = []

    def thermal_distance(value: float) -> float:
        return max(0.0, abs(value - tp) - data.band_c)

    def thermal_gain(factor: float) -> float:
        return thermal_distance(ip) - thermal_distance(ip + (op - ip) * factor)

    humidity = _humidity(data)

    def net_gain(factor: float) -> float:
        return thermal_gain(factor) + humidity.gain(factor)

    co2_gain = 0.0
    if data.co2_enabled and data.co2_ppm is not None and data.co2_ppm >= data.co2_threshold_ppm:
        excess = (data.co2_ppm - data.co2_threshold_ppm) / max(data.co2_threshold_ppm, 1.0)
        # Air quality is dominant: it outweighs a marginal thermal cost.
        co2_gain = (c.DEFAULT_MEANINGFUL_BENEFIT + min(0.65, excess)) * c.CO2_WEIGHT
        trace.append("objective.co2")

    open_gain = net_gain(1.0)
    if data.wind_m_s is not None and open_gain > 0.0:
        if data.wind_m_s <= data.wind_preference_m_s:
            open_gain *= 1.0 + data.wind_m_s * c.WIND_OPEN_BONUS_PER_M_S
            trace.append("modifier.wind_supports_opening")
        else:
            open_gain *= 1.0 - smoothstep(data.wind_m_s, data.wind_preference_m_s, data.wind_block_m_s)
            trace.append("modifier.wind_reduces_opening")

    benefits = {
        Action.OPEN: open_gain,
        Action.VENTILATE: net_gain(c.VENTILATE_EXCHANGE_FACTOR) + co2_gain,
        # Closing forfeits whatever staying open would still deliver.
        Action.CLOSE: -(net_gain(open_factor) + co2_gain),
    }
    trace.extend(humidity.trace)
    return Assessment(benefits, ip, op, tp, humidity.delta_g_m3, tuple(trace))


@dataclass(frozen=True, slots=True)
class _Humidity:
    """Relative humidity the occupants would feel after an exchange."""

    delta_g_m3: float | None = None
    indoor_c: float = 0.0
    outdoor_c: float = 0.0
    indoor_abs: float = 0.0
    outdoor_abs: float = 0.0
    indoor_rh: float = 0.0
    target_rh: float = 0.0
    trace: tuple[str, ...] = ()

    @property
    def known(self) -> bool:
        return self.delta_g_m3 is not None

    def _error(self, rh: float) -> float:
        return max(0.0, abs(rh - self.target_rh) - c.HUMIDITY_BAND_PERCENT) / c.HUMIDITY_SCALE_PERCENT

    def gain(self, factor: float) -> float:
        if not self.known or abs(self.delta_g_m3) <= c.MOISTURE_DEADBAND_G_M3:
            return 0.0
        temperature = self.indoor_c + (self.outdoor_c - self.indoor_c) * factor
        absolute = self.indoor_abs + (self.outdoor_abs - self.indoor_abs) * factor
        after = relative_humidity_percent_from_absolute(temperature, absolute)
        return self._error(self.indoor_rh) - self._error(after)


def _humidity(data: ComfortInput) -> _Humidity:
    if data.indoor_humidity is None or data.outdoor_humidity is None:
        return _Humidity()
    indoor_abs = absolute_humidity_g_m3(data.indoor_c, data.indoor_humidity)
    outdoor_abs = absolute_humidity_g_m3(data.outdoor_c, data.outdoor_humidity)
    trace: tuple[str, ...] = ()
    if data.pressure_hpa is None:
        trace = ("quality.pressure_estimated",)
    return _Humidity(
        outdoor_abs - indoor_abs, data.indoor_c, data.outdoor_c, indoor_abs, outdoor_abs,
        data.indoor_humidity, data.target_humidity, trace,
    )
