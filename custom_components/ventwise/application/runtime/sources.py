"""Map Home Assistant states to engine events.

Each watched entity has one or more *bindings*. A binding says which engine
signal (or contact) an entity feeds and how its value is extracted. The
mapping is stateless: it only turns the current ``State`` into an event.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

try:
    from ...ventwise_core import ContactUpdated, ReadingUpdated, Signal
except ImportError:  # Local source-tree development uses the standalone package.
    from ventwise_core import ContactUpdated, ReadingUpdated, Signal

from ...const import DEFAULT_TEMPERATURE_UNIT, DEFAULT_WIND_SPEED_UNIT, OUTDOOR_SOURCE_OVERRIDE
from ...units import normalize_measurement, state_unit
from .integration_runtime import IntegrationConfig, state_to_bool

_UNAVAILABLE = frozenset({"unknown", "unavailable", ""})
_FALLBACK_UNITS = {
    "temperature": DEFAULT_TEMPERATURE_UNIT,
    "humidity": "%",
    "wind_speed": DEFAULT_WIND_SPEED_UNIT,
    "pressure": "hPa",
    "co2": "ppm",
}
_MEASUREMENT = {
    Signal.INDOOR_TEMPERATURE: "temperature",
    Signal.OUTDOOR_TEMPERATURE: "temperature",
    Signal.INDOOR_HUMIDITY: "humidity",
    Signal.OUTDOOR_HUMIDITY: "humidity",
    Signal.WIND: "wind_speed",
    Signal.GUST: "wind_speed",
    Signal.OUTDOOR_PRESSURE: "pressure",
    Signal.CO2: "co2",
}
_WEATHER_ATTRIBUTES: dict[Signal, tuple[str, ...]] = {
    Signal.OUTDOOR_TEMPERATURE: ("temperature",),
    Signal.OUTDOOR_HUMIDITY: ("humidity",),
    Signal.WIND: ("wind_speed",),
    Signal.GUST: ("wind_gust_speed", "wind_gust_m_s", "wind_gust"),
    Signal.OUTDOOR_PRESSURE: ("pressure", "pressure_hpa", "atmospheric_pressure"),
}


@dataclass(frozen=True, slots=True)
class Binding:
    """One way an entity contributes to the engine."""

    signal: Signal | None  # None for a contact
    room_id: str | None
    contact_id: str | None = None
    inverted: bool = False
    unit: str | None = None
    # True when the value comes from weather-entity attributes, not its state.
    from_attributes: bool = False


def build_bindings(config: IntegrationConfig) -> dict[str, tuple[Binding, ...]]:
    """Return ``entity_id -> bindings`` for everything the engine watches."""

    bindings: dict[str, list[Binding]] = {}

    def add(entity_id: str | None, binding: Binding) -> None:
        if entity_id:
            bindings.setdefault(entity_id, []).append(binding)

    weather = config.outdoor_weather_entity_id
    override = OUTDOOR_SOURCE_OVERRIDE
    outdoor = (
        (Signal.OUTDOOR_TEMPERATURE, config.outdoor_temperature_source, config.outdoor_temperature_entity_id, config.outdoor_temperature_unit),
        (Signal.OUTDOOR_HUMIDITY, config.outdoor_humidity_source, config.outdoor_humidity_entity_id, config.outdoor_humidity_unit),
        (Signal.WIND, config.wind_speed_source, config.wind_speed_entity_id, config.outdoor_wind_speed_unit),
    )
    for signal, source, entity_id, unit in outdoor:
        if source == override and entity_id:
            add(entity_id, Binding(signal, None, unit=unit))
        else:
            add(weather, Binding(signal, None, unit=unit, from_attributes=True))
    add(weather, Binding(Signal.GUST, None, unit=config.outdoor_wind_speed_unit, from_attributes=True))
    add(weather, Binding(Signal.OUTDOOR_PRESSURE, None, from_attributes=True))
    add(weather, Binding(Signal.WEATHER, None))

    for room in config.rooms:
        if not room.enabled:
            continue
        room_id = room.room_id or room.name
        add(room.temperature_entity_id, Binding(Signal.INDOOR_TEMPERATURE, room_id, unit=room.temperature_unit))
        add(room.humidity_entity_id, Binding(Signal.INDOOR_HUMIDITY, room_id, unit=room.humidity_unit))
        if room.co2_enabled:
            add(room.co2_entity_id, Binding(Signal.CO2, room_id, unit=room.co2_unit))
        inverted = set(room.window_sensor_inverted_entity_ids)
        for contact in room.window_sensor_entity_ids:
            add(contact, Binding(None, room_id, contact_id=contact, inverted=contact in inverted))
    return {entity_id: tuple(items) for entity_id, items in bindings.items()}


def event_for(binding: Binding, state: Any, at: datetime):
    """Build the engine event for ``binding`` from a Home Assistant state.

    An available entity that does not carry an optional weather attribute
    yields a *clearing* reading (``value=None`` and ``available=True``): the
    signal is missing, not broken.
    """

    if binding.signal is None:
        return _contact_event(binding, state, at)
    observed, reported = _timestamps(state, at)
    raw = None if state is None else getattr(state, "state", None)
    entity_down = state is None or raw is None or str(raw) in _UNAVAILABLE

    if binding.signal is Signal.WEATHER:
        value = None if entity_down else str(raw).strip() or None
        return ReadingUpdated(at, None, Signal.WEATHER, value, value is not None, observed, reported)

    measurement = _MEASUREMENT[binding.signal]
    if binding.from_attributes:
        if entity_down:
            return ReadingUpdated(at, binding.room_id, binding.signal, None, False, observed, reported)
        attributes = getattr(state, "attributes", {}) or {}
        key = next((k for k in _WEATHER_ATTRIBUTES[binding.signal] if attributes.get(k) is not None), None)
        if key is None:
            # The source is up but no longer provides this optional signal:
            # tell the engine to forget a previous (possibly "unavailable")
            # reading instead of leaving it behind.
            return ReadingUpdated(at, binding.room_id, binding.signal, None, True, observed, reported)
        number: Any = attributes[key]
    else:
        if entity_down:
            return ReadingUpdated(at, binding.room_id, binding.signal, None, False, observed, reported)
        number = raw
    unit = binding.unit or state_unit(state, _FALLBACK_UNITS[measurement], measurement)
    value, _, reason = normalize_measurement(number, unit, measurement)
    available = reason is None and value is not None
    return ReadingUpdated(at, binding.room_id, binding.signal, value if available else None, available, observed, reported)


def _contact_event(binding: Binding, state: Any, at: datetime) -> ContactUpdated:
    is_open = state_to_bool(state)
    if is_open is not None and binding.inverted:
        is_open = not is_open
    changed_at = (getattr(state, "last_changed", None) if state is not None else None) or at
    return ContactUpdated(at, binding.room_id, binding.contact_id, is_open, changed_at)


def _timestamps(state: Any, at: datetime) -> tuple[datetime, datetime]:
    if state is None:
        return at, at
    updated = getattr(state, "last_updated", None) or at
    reported = getattr(state, "last_reported", None) or updated
    return updated, max(updated, reported)
