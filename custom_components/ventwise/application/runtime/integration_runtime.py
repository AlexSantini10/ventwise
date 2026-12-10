"""Integration configuration models and Home Assistant state helpers."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time
from typing import Any

from ...units import temperature_unit, wind_speed_unit
from ...const import (
    CONF_AUTO_COMFORT_TEMPERATURE,
    CONF_CO2_ENABLED,
    CONF_CO2_ENTITY_ID,
    CONF_CO2_THRESHOLD_PPM,
    CONF_COOLDOWN_MINUTES,
    CONF_ENABLED,
    CONF_MINIMUM_SCORE,
    CONF_NOTIFICATION_DEVICE_ID,
    CONF_NOTIFICATION_ENABLED,
    CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED,
    CONF_DIAGNOSTIC_NOTIFICATION_LEVEL,
    CONF_DEBUG_MODE_ENABLED,
    CONF_OUTDOOR_WEATHER_ENTITY_ID,
    CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
    CONF_OUTDOOR_HUMIDITY_SOURCE,
    CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
    CONF_OUTDOOR_TEMPERATURE_UNIT,
    CONF_OUTDOOR_TEMPERATURE_SOURCE,
    CONF_OUTDOOR_HUMIDITY_UNIT,
    CONF_QUIET_HOURS_ENABLED,
    CONF_QUIET_HOURS_END,
    CONF_QUIET_HOURS_START,
    CONF_SAFETY_BYPASS_QUIET_HOURS,
    CONF_ROOM_KIND,
    CONF_ROOM_ENABLED,
    CONF_ROOM_ID,
    CONF_ROOM_HUMIDITY_ENTITY_ID,
    CONF_ROOM_CO2_ENABLED,
    CONF_ROOM_CO2_ENTITY_ID,
    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS,
    CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS,
    CONF_ROOM_NAME,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
    CONF_ROOM_TEMPERATURE_UNIT,
    CONF_ROOM_HUMIDITY_UNIT,
    CONF_ROOM_CO2_UNIT,
    CONF_OUTDOOR_WIND_SPEED_UNIT,
    CONF_ROOM_ACTION_CHANGE_HOLD_MINUTES,
    CONF_ROOM_ACTION_LOCKOUT_MINUTES,
    CONF_ROOMS,
    CONF_SOFT_OUTDOOR_THRESHOLD_C,
    CONF_STABILITY_MINUTES,
    CONF_TARGET_HUMIDITY_PERCENT,
    CONF_TARGET_TEMPERATURE_C,
    CONF_TEMPERATURE_UNIT,
    CONF_WIND_SPEED_UNIT,
    CONF_WIND_SPEED_ENTITY_ID,
    CONF_WIND_SPEED_SOURCE,
    DEFAULT_COOLDOWN_MINUTES,
    DEFAULT_CO2_THRESHOLD_PPM,
    DEFAULT_DIAGNOSTIC_NOTIFICATION_LEVEL,
    DEFAULT_DEBUG_MODE_ENABLED,
    DIAGNOSTIC_NOTIFICATION_LEVEL_DIAGNOSTIC,
    DEFAULT_AUTO_COMFORT_TEMPERATURE,
    DEFAULT_MINIMUM_SCORE,
    DEFAULT_QUIET_HOURS_END,
    DEFAULT_QUIET_HOURS_START,
    DEFAULT_SAFETY_BYPASS_QUIET_HOURS,
    DEFAULT_SOFT_OUTDOOR_THRESHOLD_C,
    DEFAULT_STABILITY_MINUTES,
    DEFAULT_ROOM_ACTION_CHANGE_HOLD_MINUTES,
    DEFAULT_ROOM_ACTION_LOCKOUT_MINUTES,
    DEFAULT_TARGET_TEMPERATURE_C,
    DEFAULT_TEMPERATURE_UNIT,
    DEFAULT_WIND_SPEED_UNIT,
    OUTDOOR_SOURCE_FORECAST,
    OUTDOOR_SOURCE_OVERRIDE,
)
from ..constants import DEFAULT_TARGET_HUMIDITY_PERCENT, STATE_OFF_VALUES, STATE_ON_VALUES


@dataclass(frozen=True, slots=True)
class RoomConfig:
    """Serializable room configuration stored in the config entry."""

    room_id: str | None
    name: str
    temperature_entity_id: str
    temperature_unit: str | None = None
    kind: str = "room"
    enabled: bool = True
    target_temperature_c_override_enabled: bool = False
    target_temperature_c_override: float | None = None
    target_humidity_percent_override_enabled: bool = False
    target_humidity_percent_override: float | None = None
    humidity_entity_id: str | None = None
    humidity_unit: str | None = None
    co2_enabled: bool = False
    co2_entity_id: str | None = None
    co2_unit: str | None = None
    window_sensor_entity_ids: tuple[str, ...] = ()
    window_sensor_inverted_entity_ids: tuple[str, ...] = ()
    action_change_hold_minutes: int = DEFAULT_ROOM_ACTION_CHANGE_HOLD_MINUTES
    action_lockout_minutes: int = DEFAULT_ROOM_ACTION_LOCKOUT_MINUTES


@dataclass(frozen=True, slots=True)
class IntegrationConfig:
    """Normalised configuration for the integration runtime."""

    outdoor_weather_entity_id: str | None = None
    target_temperature_c: float = DEFAULT_TARGET_TEMPERATURE_C
    temperature_unit: str = DEFAULT_TEMPERATURE_UNIT
    wind_speed_unit: str = DEFAULT_WIND_SPEED_UNIT
    auto_comfort_temperature_enabled: bool = DEFAULT_AUTO_COMFORT_TEMPERATURE
    target_humidity_percent: float = DEFAULT_TARGET_HUMIDITY_PERCENT
    soft_outdoor_threshold_c: float = DEFAULT_SOFT_OUTDOOR_THRESHOLD_C
    minimum_score: float = DEFAULT_MINIMUM_SCORE
    cooldown_minutes: int = DEFAULT_COOLDOWN_MINUTES
    stability_minutes: int = DEFAULT_STABILITY_MINUTES
    quiet_hours_enabled: bool = True
    quiet_hours_start: str = DEFAULT_QUIET_HOURS_START
    quiet_hours_end: str = DEFAULT_QUIET_HOURS_END
    safety_bypass_quiet_hours: bool = DEFAULT_SAFETY_BYPASS_QUIET_HOURS
    enabled: bool = True
    outdoor_temperature_source: str = OUTDOOR_SOURCE_FORECAST
    outdoor_temperature_entity_id: str | None = None
    outdoor_temperature_unit: str | None = None
    outdoor_humidity_source: str = OUTDOOR_SOURCE_FORECAST
    outdoor_humidity_entity_id: str | None = None
    outdoor_humidity_unit: str | None = None
    wind_speed_source: str = OUTDOOR_SOURCE_FORECAST
    wind_speed_entity_id: str | None = None
    outdoor_wind_speed_unit: str | None = None
    notification_enabled: bool = True
    home_assistant_notification_enabled: bool = False
    diagnostic_notification_level: str = DEFAULT_DIAGNOSTIC_NOTIFICATION_LEVEL
    debug_mode_enabled: bool = DEFAULT_DEBUG_MODE_ENABLED
    co2_enabled: bool = False
    co2_entity_id: str | None = None
    co2_threshold_ppm: float = DEFAULT_CO2_THRESHOLD_PPM
    notification_device_ids: tuple[str, ...] = ()
    rooms: tuple[RoomConfig, ...] = ()


def build_integration_config(data: Mapping[str, Any]) -> IntegrationConfig:
    """Convert raw config entry data into a runtime config object."""

    legacy_co2_enabled = bool(data.get(CONF_CO2_ENABLED, False))
    legacy_co2_entity_id = _string_or_none(data.get(CONF_CO2_ENTITY_ID))
    rooms = tuple(
        RoomConfig(
            room_id=_string_or_none(room.get(CONF_ROOM_ID)),
            kind=str(room.get(CONF_ROOM_KIND, "room")),
            name=str(room[CONF_ROOM_NAME]),
            temperature_entity_id=str(room[CONF_ROOM_TEMPERATURE_ENTITY_ID]),
            temperature_unit=_string_or_none(room.get(CONF_ROOM_TEMPERATURE_UNIT)),
            enabled=bool(room.get(CONF_ROOM_ENABLED, True)),
            target_temperature_c_override_enabled=bool(
                room.get(
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
                    room.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C) is not None
                    and str(room.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C)).strip() != "",
                )
            ),
            target_temperature_c_override=_float_or_none(
                room.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C)
            ),
            target_humidity_percent_override_enabled=bool(
                room.get(
                    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
                    room.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE) is not None
                    and str(room.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE)).strip() != "",
                )
            ),
            target_humidity_percent_override=_float_or_none(
                room.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE)
            ),
            humidity_entity_id=_string_or_none(room.get(CONF_ROOM_HUMIDITY_ENTITY_ID)),
            humidity_unit=_string_or_none(room.get(CONF_ROOM_HUMIDITY_UNIT)),
            co2_enabled=bool(
                room.get(
                    CONF_ROOM_CO2_ENABLED,
                    legacy_co2_enabled
                    and bool(
                        _string_or_none(room.get(CONF_ROOM_CO2_ENTITY_ID))
                        or legacy_co2_entity_id
                    ),
                )
            ),
            co2_entity_id=(
                _string_or_none(room.get(CONF_ROOM_CO2_ENTITY_ID))
                or (legacy_co2_entity_id if legacy_co2_enabled else None)
            ),
            co2_unit=_string_or_none(room.get(CONF_ROOM_CO2_UNIT)),
            window_sensor_entity_ids=_string_list(
                room.get(CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS)
            ),
            window_sensor_inverted_entity_ids=_string_list(
                room.get(CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS)
            ),
            action_change_hold_minutes=int(
                room.get(
                    CONF_ROOM_ACTION_CHANGE_HOLD_MINUTES,
                    DEFAULT_ROOM_ACTION_CHANGE_HOLD_MINUTES,
                )
            ),
            action_lockout_minutes=int(
                room.get(
                    CONF_ROOM_ACTION_LOCKOUT_MINUTES,
                    DEFAULT_ROOM_ACTION_LOCKOUT_MINUTES,
                )
            ),
        )
        for room in data.get(CONF_ROOMS, [])
    )
    return IntegrationConfig(
        outdoor_weather_entity_id=_string_or_none(data.get(CONF_OUTDOOR_WEATHER_ENTITY_ID)),
        target_temperature_c=float(data.get(CONF_TARGET_TEMPERATURE_C, DEFAULT_TARGET_TEMPERATURE_C)),
        temperature_unit=temperature_unit(data.get(CONF_TEMPERATURE_UNIT)),
        wind_speed_unit=wind_speed_unit(data.get(CONF_WIND_SPEED_UNIT)),
        auto_comfort_temperature_enabled=bool(
            data.get(CONF_AUTO_COMFORT_TEMPERATURE, DEFAULT_AUTO_COMFORT_TEMPERATURE)
        ),
        target_humidity_percent=float(data.get(CONF_TARGET_HUMIDITY_PERCENT, DEFAULT_TARGET_HUMIDITY_PERCENT)),
        soft_outdoor_threshold_c=float(
            data.get(CONF_SOFT_OUTDOOR_THRESHOLD_C, DEFAULT_SOFT_OUTDOOR_THRESHOLD_C)
        ),
        minimum_score=float(data.get(CONF_MINIMUM_SCORE, DEFAULT_MINIMUM_SCORE)),
        cooldown_minutes=int(data.get(CONF_COOLDOWN_MINUTES, DEFAULT_COOLDOWN_MINUTES)),
        stability_minutes=int(data.get(CONF_STABILITY_MINUTES, DEFAULT_STABILITY_MINUTES)),
        quiet_hours_enabled=bool(data.get(CONF_QUIET_HOURS_ENABLED, True)),
        quiet_hours_start=_time_or_default(
            data.get(CONF_QUIET_HOURS_START), DEFAULT_QUIET_HOURS_START
        ),
        quiet_hours_end=_time_or_default(data.get(CONF_QUIET_HOURS_END), DEFAULT_QUIET_HOURS_END),
        safety_bypass_quiet_hours=bool(
            data.get(CONF_SAFETY_BYPASS_QUIET_HOURS, DEFAULT_SAFETY_BYPASS_QUIET_HOURS)
        ),
        enabled=bool(data.get(CONF_ENABLED, True)),
        outdoor_temperature_source=_outdoor_source(
            data,
            CONF_OUTDOOR_TEMPERATURE_SOURCE,
            CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
        ),
        outdoor_temperature_entity_id=_string_or_none(data.get(CONF_OUTDOOR_TEMPERATURE_ENTITY_ID)),
        outdoor_temperature_unit=_string_or_none(data.get(CONF_OUTDOOR_TEMPERATURE_UNIT)),
        outdoor_humidity_source=_outdoor_source(
            data,
            CONF_OUTDOOR_HUMIDITY_SOURCE,
            CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
        ),
        outdoor_humidity_unit=_string_or_none(data.get(CONF_OUTDOOR_HUMIDITY_UNIT)),
        outdoor_humidity_entity_id=_string_or_none(data.get(CONF_OUTDOOR_HUMIDITY_ENTITY_ID)),
        wind_speed_source=_outdoor_source(data, CONF_WIND_SPEED_SOURCE, CONF_WIND_SPEED_ENTITY_ID),
        wind_speed_entity_id=_string_or_none(data.get(CONF_WIND_SPEED_ENTITY_ID)),
        outdoor_wind_speed_unit=_string_or_none(data.get(CONF_OUTDOOR_WIND_SPEED_UNIT)),
        notification_enabled=bool(data.get(CONF_NOTIFICATION_ENABLED, True)),
        home_assistant_notification_enabled=bool(
            data.get(CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED, False)
        ),
        diagnostic_notification_level=_diagnostic_notification_level(
            data.get(CONF_DIAGNOSTIC_NOTIFICATION_LEVEL)
        ),
        debug_mode_enabled=bool(data.get(CONF_DEBUG_MODE_ENABLED, DEFAULT_DEBUG_MODE_ENABLED)),
        co2_enabled=any(room.co2_enabled for room in rooms),
        co2_entity_id=legacy_co2_entity_id,
        co2_threshold_ppm=float(data.get(CONF_CO2_THRESHOLD_PPM, DEFAULT_CO2_THRESHOLD_PPM)),
        notification_device_ids=_string_list(data.get(CONF_NOTIFICATION_DEVICE_ID)),
        rooms=rooms,
    )


def state_to_float(state: Any | None) -> float | None:
    """Convert a Home Assistant state into a float when possible."""

    raw_state = getattr(state, "state", None)
    if raw_state is None or raw_state in {"unknown", "unavailable", ""}:
        return None
    try:
        return float(raw_state)
    except (TypeError, ValueError):
        return None


def state_to_bool(state: Any | None) -> bool | None:
    """Convert a Home Assistant state into a boolean when possible."""

    raw_state = getattr(state, "state", None)
    if raw_state is None or raw_state in {"unknown", "unavailable", ""}:
        return None
    lowered = str(raw_state).lower()
    if lowered in STATE_ON_VALUES:
        return True
    if lowered in STATE_OFF_VALUES:
        return False
    return None


def is_quiet_hours_active(now: datetime, start_time: str, end_time: str) -> bool:
    """Check whether the current local time falls inside quiet hours."""

    current = now.time()
    start = _parse_time(start_time)
    end = _parse_time(end_time)
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _time_or_default(value: Any, default: str) -> str:
    """Convert a saved quiet-hours value into a safe HH:MM[:SS] string."""

    if value is None:
        return default
    if isinstance(value, time):
        return value.strftime("%H:%M:%S")
    text = str(value).strip()
    if not text:
        return default
    try:
        parsed = _parse_time(text)
    except ValueError:
        return default
    return parsed.strftime("%H:%M:%S")


def _string_list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        text = value.strip()
        return (text,) if text else ()
    if isinstance(value, (list, tuple, set)):
        items = []
        for item in value:
            text = str(item).strip()
            if text:
                items.append(text)
        return tuple(items)
    text = str(value).strip()
    return (text,) if text else ()


def _diagnostic_notification_level(value: Any) -> str:
    """Return a supported diagnostic notification level."""

    return (
        DIAGNOSTIC_NOTIFICATION_LEVEL_DIAGNOSTIC
        if value == DIAGNOSTIC_NOTIFICATION_LEVEL_DIAGNOSTIC
        else DEFAULT_DIAGNOSTIC_NOTIFICATION_LEVEL
    )


def _outdoor_source(data: Mapping[str, Any], source_key: str, entity_key: str) -> str:
    source = data.get(source_key)
    if source in {OUTDOOR_SOURCE_FORECAST, OUTDOOR_SOURCE_OVERRIDE}:
        return str(source)
    entity = _string_or_none(data.get(entity_key))
    if entity is not None:
        return OUTDOOR_SOURCE_OVERRIDE
    return OUTDOOR_SOURCE_FORECAST


def _parse_time(value: str) -> time:
    text = value.strip()
    if len(text.split(":")) == 2:
        return datetime.strptime(text, "%H:%M").time()
    return datetime.strptime(text, "%H:%M:%S").time()



def room_key(room: RoomConfig) -> str:
    """Stable identifier of a room across config, engine state and entities."""

    return room.room_id or room.name
