"""Parse a Home Assistant hourly forecast into the core ``Forecast``."""

from __future__ import annotations

from datetime import datetime
from typing import Any

try:
    from ...ventwise_core import Forecast, ForecastEntry
except ImportError:  # Local source-tree development uses the standalone package.
    from ventwise_core import Forecast, ForecastEntry

from ...const import DEFAULT_WIND_SPEED_UNIT
from ...units import normalize_measurement


def parse_forecast(
    items: Any,
    fetched_at: datetime,
    *,
    wind_speed_unit: str = DEFAULT_WIND_SPEED_UNIT,
) -> Forecast | None:
    """Return the forecast, or ``None`` when the payload is unusable.

    Entries without a parseable ``datetime`` are skipped. Precipitation
    probability (percent) and wind (m/s) stay separate fields; they are never
    compared with each other.
    """

    if not isinstance(items, list):
        return None
    entries: list[ForecastEntry] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            at = datetime.fromisoformat(str(item["datetime"]))
        except (KeyError, TypeError, ValueError):
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=fetched_at.tzinfo)
        entries.append(
            ForecastEntry(
                at=at,
                condition=_text(item.get("condition")),
                precipitation_probability=_number(item.get("precipitation_probability")),
                wind_speed_m_s=_wind(item.get("wind_speed"), wind_speed_unit),
                wind_gust_m_s=_wind(item.get("wind_gust_speed"), wind_speed_unit),
            )
        )
    if not entries:
        return None
    entries.sort(key=lambda entry: entry.at)
    return Forecast(fetched_at, tuple(entries))


def first_temperature_c(items: Any, now: datetime, temperature_unit: str) -> float | None:
    """Temperature of the first forecast entry that has not yet ended."""

    if not isinstance(items, list):
        return None
    best: tuple[datetime, float] | None = None
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            at = datetime.fromisoformat(str(item["datetime"]))
        except (KeyError, TypeError, ValueError):
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=now.tzinfo)
        value, _, reason = normalize_measurement(item.get("temperature"), temperature_unit, "temperature")
        if reason is None and value is not None and at >= now and (best is None or at < best[0]):
            best = (at, value)
    return None if best is None else best[1]


def _number(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _wind(value: Any, unit: str) -> float | None:
    if value is None:
        return None
    normalized, _, reason = normalize_measurement(value, unit, "wind_speed")
    return normalized if reason is None else None
