"""Comfort objectives: thermal and moisture, evaluated per candidate action.

CO2 is not part of comfort; ``air`` judges it, together with moisture needs.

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
    moisture gain (each negative when the action makes things worse). ``open_factor`` is the exchange fraction assumed while an
    already open window stays open; it is below one after an advised short
    ventilation. CLOSE is the mirror image: what is avoided by not staying open.
    """

    tp = perceived_temperature_c(data.target_c, data.target_humidity, data.target_c, data.target_humidity)
    ip = perceived_temperature_c(data.indoor_c, data.indoor_humidity, data.target_c, data.target_humidity)
    op = perceived_temperature_c(data.outdoor_c, data.outdoor_humidity, data.target_c, data.target_humidity)
    trace: list[str] = []

    def thermal_distance(value: float) -> float:
        return max(0.0, abs(value - tp) - data.band_c)

    humidity = _humidity(data)

    def thermal_gain(factor: float, humidity_gain: float) -> float:
        before = thermal_distance(ip)
        after_value = ip + (op - ip) * factor
        after = thermal_distance(after_value)
        # Crossing the target and ending outside the band on the opposite side
        # (a cold room after "cooling", a hot one after "warming") is charged
        # more than the same distance on the starting side. Without this, a
        # room 3 degrees too warm would still gain from 10 minutes of freezing
        # air because it ends up merely 2 degrees too cold. The extra charge
        # fades out when the exchange has a real moisture benefit, which is
        # then the actual reason to ventilate.
        if before > 0.0 and (after_value - tp) * (ip - tp) < 0.0:
            relief = smoothstep(humidity_gain, c.OVERSHOOT_RELIEF_START, c.OVERSHOOT_RELIEF_FULL)
            after *= 1.0 + (c.OVERSHOOT_WEIGHT - 1.0) * (1.0 - relief)
        return before - after

    def net_gain(factor: float) -> float:
        moisture = humidity.gain(factor)
        return thermal_gain(factor, moisture) + moisture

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
        Action.VENTILATE: net_gain(c.VENTILATE_EXCHANGE_FACTOR),
        # Closing forfeits whatever staying open would still deliver.
        Action.CLOSE: -net_gain(open_factor),
    }
    trace.extend(humidity.trace)
    return Assessment(benefits, ip, op, tp, humidity.delta_g_m3, tuple(trace))


@dataclass(frozen=True, slots=True)
class _Humidity:
    """Relative humidity the occupants would feel once the room settles after an exchange."""

    delta_g_m3: float | None = None
    indoor_c: float = 0.0
    outdoor_c: float = 0.0
    indoor_abs: float = 0.0
    outdoor_abs: float = 0.0
    indoor_rh: float = 0.0
    target_rh: float = 0.0
    target_c: float = 0.0
    trace: tuple[str, ...] = ()

    @property
    def known(self) -> bool:
        return self.delta_g_m3 is not None

    def _error(self, rh: float) -> float:
        """Moisture shortfall: dry air is light, humid air full, mould-risk air heavy."""

        if rh < self.target_rh:
            dry = max(0.0, self.target_rh - rh - c.HUMIDITY_BAND_PERCENT)
            return c.HUMIDITY_DRY_WEIGHT * dry / c.HUMIDITY_SCALE_PERCENT
        humid = max(0.0, rh - self.target_rh - c.HUMIDITY_BAND_PERCENT)
        mould = max(0.0, rh - c.HUMIDITY_MOULD_RISK_PERCENT)
        return (humid + c.HUMIDITY_MOULD_RISK_WEIGHT * mould) / c.HUMIDITY_SCALE_PERCENT

    def gain(self, factor: float) -> float:
        if not self.known or abs(self.delta_g_m3) <= c.MOISTURE_DEADBAND_G_M3:
            return 0.0
        mixed = self.indoor_c + (self.outdoor_c - self.indoor_c) * factor
        absolute = self.indoor_abs + (self.outdoor_abs - self.indoor_abs) * factor
        # The room does not stay at the mixed temperature: heating and the
        # building mass bring it back towards the comfort target (never above
        # where it started). Judging the humidity at the mixed temperature
        # would count the cooling a second time, because the thermal objective
        # already charges for it, and would make cold, dry outdoor air look
        # humidifying.
        settled = max(mixed, min(self.indoor_c, self.target_c))
        after = relative_humidity_percent_from_absolute(settled, absolute)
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
        data.indoor_humidity, data.target_humidity, data.target_c, trace,
    )
