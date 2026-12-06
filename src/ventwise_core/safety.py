"""Hard safety assessment: weather, wind, gusts and the short-term forecast.

Safety is a veto, never a score. The verdict has three values:

* ``hazard``     - a verified hazard exists now or within the forecast window.
* ``unverified`` - configured safety evidence is missing, stale or invalid.
                   New openings are blocked; an open window is not closed on
                   the strength of absent evidence alone.
* ``safe``       - evidence is present and shows no hazard.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from . import constants as c
from .config import EngineConfig
from .evidence import Evidence
from .model import Forecast, Signal

SAFE = "safe"
UNVERIFIED = "unverified"
HAZARD = "hazard"


@dataclass(frozen=True, slots=True)
class Safety:
    verdict: str = SAFE
    reason: str | None = None
    expires_at: tuple[datetime, ...] = ()


def assess(
    outdoor: Mapping[Signal, Evidence],
    forecast: Forecast | None,
    config: EngineConfig,
    now: datetime,
) -> Safety:
    weather = outdoor[Signal.WEATHER]
    wind = outdoor[Signal.WIND]
    gust = outdoor[Signal.GUST]
    expiries = tuple(e.expires_at for e in (weather, wind, gust) if e.expires_at is not None)

    if weather.ok and any(token in str(weather.value).lower() for token in c.SEVERE_WEATHER_TOKENS):
        return Safety(HAZARD, "severe_weather", expiries)
    if (wind.ok and float(wind.value) >= config.wind_block_m_s) or (
        gust.ok and float(gust.value) >= config.gust_block_m_s
    ):
        return Safety(HAZARD, "unsafe_wind", expiries)

    forecast_reason, forecast_expiry = _forecast(forecast, config, now)
    if forecast_expiry is not None:
        expiries += (forecast_expiry,)
    if forecast_reason in ("forecast_weather", "forecast_precipitation", "forecast_wind"):
        return Safety(HAZARD, forecast_reason, expiries)

    if config.safety_configured:
        evidence = (weather, wind, gust)
        if any(e.bad for e in evidence) or not any(e.ok for e in evidence):
            return Safety(UNVERIFIED, "safety_unverified", expiries)
        if forecast_reason is not None:
            return Safety(UNVERIFIED, forecast_reason, expiries)
    return Safety(SAFE, None, expiries)


def _forecast(
    forecast: Forecast | None, config: EngineConfig, now: datetime
) -> tuple[str | None, datetime | None]:
    """Return ``(reason, expiry)``; reason is a hazard or ``forecast_uncertain``."""

    if not config.safety_configured:
        return None, None
    if forecast is None:
        return "forecast_uncertain", None
    expiry = forecast.fetched_at + c.FORECAST_MAX_AGE
    if forecast.fetched_at - now > c.FUTURE_SKEW or now >= expiry:
        return "forecast_uncertain", None
    relevant = [
        entry
        for entry in forecast.entries
        if entry.at + c.FORECAST_ENTRY_SPAN > now and entry.at <= now + c.FORECAST_LOOKAHEAD
    ]
    if not relevant:
        return "forecast_uncertain", expiry
    for entry in relevant:
        condition = (entry.condition or "").lower()
        if any(token in condition for token in c.FORECAST_HAZARD_TOKENS):
            return "forecast_weather", expiry
    for entry in relevant:
        if (entry.precipitation_probability or 0.0) >= config.precipitation_block_percent:
            return "forecast_precipitation", expiry
    for entry in relevant:
        if (entry.wind_speed_m_s is not None and entry.wind_speed_m_s >= config.wind_block_m_s) or (
            entry.wind_gust_m_s is not None and entry.wind_gust_m_s >= config.gust_block_m_s
        ):
            return "forecast_wind", expiry
    # Entries that start later also matter when their window begins inside the horizon.
    return None, expiry
