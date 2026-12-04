"""Home Assistant boundary for the standalone decision engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import Any, Mapping

from ventwise_core.domain.physical_contracts import (
    DataStatus,
    EnvironmentSnapshot,
    EnvironmentState,
    Observation,
    RoomConfiguration,
    RoomState,
    WindowPosition,
)
from ventwise_core.engine.rule_engine import (
    DecisionPolicyConfig,
    DecisionState,
    DecisionEngine,
    ForecastPoint,
    RoomDecision,
    RoomPolicy,
    SafetyEvidence,
    SafetyPolicy,
    Urgency,
)
from ventwise_core.engine.temporal_engine import (
    TemporalEngine,
    TemporalMemory,
    TemporalPolicy,
    TemporalRoomState,
)

from ...const import (
    CONF_CO2_THRESHOLD_PPM,
    CONF_CO2_ENABLED,
    CONF_CO2_ENTITY_ID,
    CONF_COOLDOWN_MINUTES,
    CONF_ENABLED,
    CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED,
    CONF_NOTIFICATION_DEVICE_ID,
    CONF_NOTIFICATION_ENABLED,
    CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
    CONF_OUTDOOR_HUMIDITY_UNIT,
    CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
    CONF_OUTDOOR_TEMPERATURE_UNIT,
    CONF_OUTDOOR_WEATHER_ENTITY_ID,
    CONF_QUIET_HOURS_ENABLED,
    CONF_QUIET_HOURS_END,
    CONF_QUIET_HOURS_START,
    CONF_ROOM_CO2_ENABLED,
    CONF_ROOM_CO2_ENTITY_ID,
    CONF_ROOM_ENABLED,
    CONF_ROOM_HUMIDITY_ENTITY_ID,
    CONF_ROOM_ID,
    CONF_ROOM_NAME,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS,
    CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS,
    CONF_ROOMS,
    CONF_TARGET_TEMPERATURE_C,
    CONF_TARGET_HUMIDITY_PERCENT,
    CONF_TEMPERATURE_UNIT,
    CONF_WIND_SPEED_ENTITY_ID,
    CONF_WIND_SPEED_UNIT,
    CONF_OUTDOOR_WIND_SPEED_UNIT,
    CONF_ROOM_TEMPERATURE_UNIT,
    CONF_ROOM_HUMIDITY_UNIT,
    CONF_ROOM_CO2_UNIT,
    DEFAULT_CO2_THRESHOLD_PPM,
    DEFAULT_TARGET_TEMPERATURE_C,
    DEFAULT_TEMPERATURE_UNIT,
    DEFAULT_WIND_SPEED_UNIT,
)
from ...units import normalize_measurement, state_unit, temperature_unit, wind_speed_unit
from ...configuration.limits import (
    MAX_CO2_THRESHOLD_PPM,
    MAX_TARGET_HUMIDITY_PERCENT,
    MAX_TARGET_TEMPERATURE_C,
    MIN_CO2_THRESHOLD_PPM,
    MIN_TARGET_HUMIDITY_PERCENT,
    MIN_TARGET_TEMPERATURE_C,
)


DEFAULT_HUMIDITY_BAND = (35.0, 60.0)
DEFAULT_ROOM_COUNT = 8
MAX_OBSERVATION_AGE = timedelta(minutes=15)
MAX_CO2_AGE = timedelta(minutes=10)
MAX_EVALUATION_GAP = timedelta(minutes=15)


@dataclass(frozen=True, slots=True)
class RoomConfig:
    room_id: str
    name: str
    enabled: bool
    temperature_entity_id: str
    temperature_unit: str | None
    humidity_entity_id: str | None
    humidity_unit: str | None
    co2_entity_id: str | None
    co2_unit: str | None
    co2_enabled: bool
    window_entity_ids: tuple[str, ...]
    inverted_window_entity_ids: tuple[str, ...]
    temperature_target_c: float
    humidity_low_percent: float
    humidity_high_percent: float
    target_temperature_override_enabled: bool
    target_temperature_override_c: float | None
    target_humidity_override_enabled: bool
    target_humidity_override_percent: float | None


@dataclass(frozen=True, slots=True)
class IntegrationConfig:
    entry_id: str
    outdoor_weather_entity_id: str | None
    outdoor_temperature_entity_id: str | None
    outdoor_humidity_entity_id: str | None
    wind_speed_entity_id: str | None
    outdoor_temperature_unit: str | None
    outdoor_humidity_unit: str | None
    outdoor_wind_speed_unit: str | None
    temperature_unit: str
    wind_speed_unit: str
    target_temperature_c: float
    target_humidity_percent: float
    global_co2_entity_id: str | None
    global_co2_enabled: bool
    co2_limit_ppm: float
    rooms: tuple[RoomConfig, ...]
    notification_enabled: bool
    ha_notifications_enabled: bool
    notification_device_ids: tuple[str, ...]
    quiet_hours_enabled: bool
    quiet_hours_start: str
    quiet_hours_end: str
    cooldown_minutes: int
    enabled: bool


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    evaluated_at: datetime
    decisions: tuple[RoomDecision, ...]
    temporal_memory: TemporalMemory
    next_reevaluation_at: datetime | None
    window_states: Mapping[str, str]
    observations: EnvironmentSnapshot
    weather_condition: str | None
    notification_allowed: bool = False
    notification_suppressed_by: Mapping[str, str] | None = None

    @property
    def headline(self) -> RoomDecision | None:
        actionable = [item for item in self.decisions if item.action.value != "none"]
        rank = {
            ("close", Urgency.PROTECTIVE): 0,
            ("close", Urgency.ELEVATED): 1,
            ("close", Urgency.ROUTINE): 2,
            ("ventilate", Urgency.ELEVATED): 3,
            ("open", Urgency.ELEVATED): 4,
            ("ventilate", Urgency.ROUTINE): 5,
            ("open", Urgency.ROUTINE): 6,
        }
        return min(actionable, key=lambda item: (rank.get((item.action.value, item.urgency), 9), item.room_id), default=None)

    def decision_for(self, room_id: str) -> RoomDecision | None:
        return next((item for item in self.decisions if item.room_id == room_id), None)


def build_integration_config(data: Mapping[str, Any], entry_id: str) -> IntegrationConfig:
    """Resolve effective config from stored HA fields and phase 7 defaults."""
    if CONF_TARGET_TEMPERATURE_C in data and _finite_or_none(data[CONF_TARGET_TEMPERATURE_C]) is None:
        raise ValueError("global temperature target must be numeric")
    target = _finite(data.get(CONF_TARGET_TEMPERATURE_C), DEFAULT_TARGET_TEMPERATURE_C)
    rooms: list[RoomConfig] = []
    global_humidity = _finite(data.get(CONF_TARGET_HUMIDITY_PERCENT), 50.0)
    if CONF_TARGET_HUMIDITY_PERCENT in data and _finite_or_none(data[CONF_TARGET_HUMIDITY_PERCENT]) is None:
        raise ValueError("global humidity target must be numeric")
    if not MIN_TARGET_HUMIDITY_PERCENT <= global_humidity <= MAX_TARGET_HUMIDITY_PERCENT:
        raise ValueError("global humidity target is outside the configured product range")
    global_humidity_band = (
        DEFAULT_HUMIDITY_BAND
        if CONF_TARGET_HUMIDITY_PERCENT not in data or global_humidity == 50.0
        else (global_humidity - 10.0, global_humidity + 10.0)
    )
    global_co2_entity_id = _optional(data.get(CONF_CO2_ENTITY_ID))
    global_co2_enabled = bool(data.get(CONF_CO2_ENABLED, False)) and bool(global_co2_entity_id)
    if not MIN_TARGET_TEMPERATURE_C <= target <= MAX_TARGET_TEMPERATURE_C:
        raise ValueError("global temperature target is outside the configured product range")
    for raw in data.get(CONF_ROOMS, ()):
        if not isinstance(raw, Mapping):
            raise ValueError("room configuration must be a mapping")
        name = str(raw.get(CONF_ROOM_NAME, "")).strip()
        temperature_entity = str(raw.get(CONF_ROOM_TEMPERATURE_ENTITY_ID, "")).strip()
        if not name or not temperature_entity:
            raise ValueError("each room requires a name and indoor temperature entity")
        room_id = str(raw.get(CONF_ROOM_ID) or name).strip()
        target_override = raw.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C)
        if target_override is not None and _finite_or_none(target_override) is None:
            raise ValueError(f"room {name!r} temperature target must be numeric")
        room_target = _finite(target_override, target) if raw.get(
            CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED, target_override is not None
        ) else target
        if not MIN_TARGET_TEMPERATURE_C <= room_target <= MAX_TARGET_TEMPERATURE_C:
            raise ValueError(f"room {name!r} temperature target is outside the configured product range")
        humidity_override = raw.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE)
        if raw.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED, False) and humidity_override is not None:
            if _finite_or_none(humidity_override) is None:
                raise ValueError(f"room {name!r} humidity target must be numeric")
            humidity_midpoint = _finite(humidity_override, 50.0)
            if not MIN_TARGET_HUMIDITY_PERCENT <= humidity_midpoint <= MAX_TARGET_HUMIDITY_PERCENT:
                raise ValueError(f"room {name!r} humidity target is outside the configured product range")
            humidity_low, humidity_high = humidity_midpoint - 10.0, humidity_midpoint + 10.0
        else:
            humidity_low, humidity_high = global_humidity_band
        room_co2_entity = _optional(raw.get(CONF_ROOM_CO2_ENTITY_ID))
        room_co2_enabled = bool(raw.get(CONF_ROOM_CO2_ENABLED, False)) and bool(room_co2_entity)
        co2_entity = room_co2_entity if room_co2_enabled else (
            global_co2_entity_id if global_co2_enabled else None
        )
        co2_enabled = bool(co2_entity)
        rooms.append(RoomConfig(
            room_id=room_id,
            name=name,
            enabled=bool(raw.get(CONF_ROOM_ENABLED, True)),
            temperature_entity_id=temperature_entity,
            temperature_unit=_optional(raw.get(CONF_ROOM_TEMPERATURE_UNIT)),
            humidity_entity_id=_optional(raw.get(CONF_ROOM_HUMIDITY_ENTITY_ID)),
            humidity_unit=_optional(raw.get(CONF_ROOM_HUMIDITY_UNIT)),
            co2_entity_id=_optional(co2_entity) if co2_enabled else None,
            co2_unit=_optional(raw.get(CONF_ROOM_CO2_UNIT)),
            co2_enabled=co2_enabled,
            window_entity_ids=_string_tuple(raw.get(CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS)),
            inverted_window_entity_ids=_string_tuple(raw.get(CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS)),
            temperature_target_c=room_target,
            humidity_low_percent=humidity_low,
            humidity_high_percent=humidity_high,
            target_temperature_override_enabled=bool(raw.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED, target_override is not None)),
            target_temperature_override_c=_finite_or_none(target_override),
            target_humidity_override_enabled=bool(raw.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED, humidity_override is not None)),
            target_humidity_override_percent=_finite_or_none(humidity_override),
        ))
    if len(rooms) > DEFAULT_ROOM_COUNT or len({room.room_id for room in rooms}) != len(rooms):
        raise ValueError("room IDs must be unique and at most eight rooms may be configured")
    co2_limit = _finite(data.get(CONF_CO2_THRESHOLD_PPM), DEFAULT_CO2_THRESHOLD_PPM)
    if not MIN_CO2_THRESHOLD_PPM <= co2_limit <= MAX_CO2_THRESHOLD_PPM:
        raise ValueError("CO2 target is outside the configured product range")
    return IntegrationConfig(
        entry_id=entry_id,
        outdoor_weather_entity_id=_optional(data.get(CONF_OUTDOOR_WEATHER_ENTITY_ID)),
        outdoor_temperature_entity_id=_optional(data.get(CONF_OUTDOOR_TEMPERATURE_ENTITY_ID)),
        outdoor_humidity_entity_id=_optional(data.get(CONF_OUTDOOR_HUMIDITY_ENTITY_ID)),
        wind_speed_entity_id=_optional(data.get(CONF_WIND_SPEED_ENTITY_ID)),
        outdoor_temperature_unit=_optional(data.get(CONF_OUTDOOR_TEMPERATURE_UNIT)),
        outdoor_humidity_unit=_optional(data.get(CONF_OUTDOOR_HUMIDITY_UNIT)),
        outdoor_wind_speed_unit=_optional(data.get(CONF_OUTDOOR_WIND_SPEED_UNIT)),
        temperature_unit=temperature_unit(data.get(CONF_TEMPERATURE_UNIT, DEFAULT_TEMPERATURE_UNIT)),
        wind_speed_unit=wind_speed_unit(data.get(CONF_WIND_SPEED_UNIT, DEFAULT_WIND_SPEED_UNIT)),
        target_temperature_c=target,
        target_humidity_percent=global_humidity,
        global_co2_entity_id=global_co2_entity_id,
        global_co2_enabled=global_co2_enabled,
        co2_limit_ppm=co2_limit,
        rooms=tuple(rooms),
        notification_enabled=bool(data.get(CONF_NOTIFICATION_ENABLED, False)),
        ha_notifications_enabled=bool(data.get(CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED, False)),
        notification_device_ids=_string_tuple(data.get(CONF_NOTIFICATION_DEVICE_ID)),
        quiet_hours_enabled=bool(data.get(CONF_QUIET_HOURS_ENABLED, False)),
        quiet_hours_start=str(data.get(CONF_QUIET_HOURS_START, "22:00:00")),
        quiet_hours_end=str(data.get(CONF_QUIET_HOURS_END, "07:00:00")),
        cooldown_minutes=max(0, int(data.get(CONF_COOLDOWN_MINUTES, 30))),
        enabled=bool(data.get(CONF_ENABLED, True)),
    )


def build_engine(config: IntegrationConfig) -> TemporalEngine:
    """Build the only current/temporal core path for this config entry."""
    from ventwise_core.engine.rule_engine import DecisionEngine

    room_policies = tuple(RoomPolicy(
        room=RoomConfiguration(
            room_id=room.room_id,
            enabled=room.enabled and config.enabled,
            target_temperature_c=room.temperature_target_c,
            target_humidity_percent=(room.humidity_low_percent + room.humidity_high_percent) / 2,
            co2_limit_ppm=config.co2_limit_ppm if room.co2_enabled else None,
        ),
        temperature_band_c=2.0,
        severe_temperature_delta_c=4.0,
        humidity_band_percent=10.0,
        severe_humidity_delta_percent=25.0,
        co2_severe_ppm=max(1500.0, config.co2_limit_ppm + 1.0),
        operational_temperature_min_c=18.0,
        operational_temperature_max_c=28.0,
        comfort_margin_c=0.5,
        operational_margin_c=1.0,
        humidity_lower_comfort_percent=room.humidity_low_percent,
        humidity_upper_comfort_percent=room.humidity_high_percent,
        humidity_low_high_entry_percent=min(25.0, room.humidity_low_percent - 1.0),
        humidity_high_high_entry_percent=max(70.0, room.humidity_high_percent + 1.0),
    ) for room in config.rooms)
    safety = SafetyPolicy(
        required_sources=("weather", "forecast") if config.outdoor_weather_entity_id else (),
        forecast_horizon=timedelta(minutes=30) if config.outdoor_weather_entity_id else None,
    )
    policy = DecisionPolicyConfig(rooms=room_policies, safety=safety)
    temporal = TemporalPolicy(
        ordinary_hold=timedelta(seconds=60),
        maximum_bounded_duration=timedelta(minutes=5),
        sensor_loss_grace=timedelta(seconds=60),
        recheck_interval=timedelta(minutes=5),
        active_recheck_interval=timedelta(minutes=1),
        temperature_hysteresis_c=0.5,
        humidity_hysteresis_percent=3.0,
        co2_hysteresis_ppm=200.0,
        window_contact_maximum_age=None,
        maximum_gap=MAX_EVALUATION_GAP,
    )
    return TemporalEngine(DecisionEngine(policy), temporal)


def build_environment_snapshot(config: IntegrationConfig, states: Any, now: datetime) -> tuple[EnvironmentSnapshot, SafetyEvidence, dict[str, str]]:
    """Read HA state once and convert values into canonical core observations."""
    def get(entity_id: str | None):
        return states.get(entity_id) if entity_id else None

    weather_state = get(config.outdoor_weather_entity_id)
    outdoor_temp_state = get(config.outdoor_temperature_entity_id) or _attribute_state(weather_state, "temperature")
    outdoor_humidity_state = get(config.outdoor_humidity_entity_id) or _attribute_state(weather_state, "humidity")
    wind_state = get(config.wind_speed_entity_id) or _attribute_state(weather_state, "wind_speed")
    gust_state = _attribute_state(weather_state, "wind_gust_speed") or _attribute_state(weather_state, "wind_gust")

    outdoor = EnvironmentState(
        temperature_c=_numeric_observation(outdoor_temp_state, "temperature", "degC", configured=bool(config.outdoor_temperature_entity_id or config.outdoor_weather_entity_id), unit_override=config.outdoor_temperature_unit),
        humidity_percent=_numeric_observation(outdoor_humidity_state, "humidity", "%", configured=bool(config.outdoor_humidity_entity_id or config.outdoor_weather_entity_id), unit_override=config.outdoor_humidity_unit),
        pressure_pa=Observation(None, "Pa", DataStatus.NOT_CONFIGURED),
        co2_ppm=Observation(None, "ppmv", DataStatus.NOT_CONFIGURED),
        pressure_reference=None,
    )
    room_states: list[RoomState] = []
    window_states: dict[str, str] = {}
    safety = SafetyEvidence(
        weather_condition=_string_observation(weather_state, "condition", configured=bool(config.outdoor_weather_entity_id)),
        wind_speed_m_s=_numeric_observation(wind_state, "wind_speed", "m/s", configured=wind_state is not None, unit_override=config.outdoor_wind_speed_unit),
        wind_gust_m_s=_numeric_observation(gust_state, "wind_speed", "m/s", configured=gust_state is not None),
        precipitation_percent=Observation(None, "%", DataStatus.NOT_CONFIGURED),
        forecast_points=(),
    )
    for room in config.rooms:
        temperature = _numeric_observation(get(room.temperature_entity_id), "temperature", "degC", configured=True, unit_override=room.temperature_unit)
        humidity = _numeric_observation(get(room.humidity_entity_id), "humidity", "%", configured=bool(room.humidity_entity_id), unit_override=room.humidity_unit)
        co2 = _numeric_observation(
            get(room.co2_entity_id), "co2", "ppmv",
            configured=room.co2_enabled,
            disabled=not room.co2_enabled,
            unit_override=room.co2_unit,
        )
        contact = _window_observation(room.window_entity_ids, room.inverted_window_entity_ids, get, now)
        if not room.window_entity_ids:
            window_states[room.room_id] = WindowPosition.NOT_CONFIGURED.value
        elif contact.status in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            window_states[room.room_id] = contact.value.value
        else:
            window_states[room.room_id] = WindowPosition.UNKNOWN.value
        room_states.append(RoomState(
            room_id=room.room_id,
            environment=EnvironmentState(temperature, humidity, None, co2),
            window_position=contact,
        ))
    snapshot = EnvironmentSnapshot(evaluated_at=now, rooms=tuple(room_states), outdoors=outdoor)
    return snapshot, safety, window_states


def forecast_evidence(points: list[Mapping[str, Any]], source_id: str, fetched_at: datetime) -> tuple[ForecastPoint, ...]:
    """Convert weather.get_forecasts samples without inventing timestamps."""
    result: list[ForecastPoint] = []
    for item in points:
        valid_at = item.get("datetime")
        if isinstance(valid_at, str):
            try:
                valid_at = datetime.fromisoformat(valid_at.replace("Z", "+00:00"))
            except ValueError:
                continue
        if not isinstance(valid_at, datetime) or valid_at.utcoffset() is None:
            continue
        condition = item.get("condition")
        precip = item.get("precipitation_probability")
        result.append(ForecastPoint(
            valid_at,
            Observation(str(condition), "condition", DataStatus.MEASURED, fetched_at, source_id) if condition else None,
            Observation(float(precip), "%", DataStatus.MEASURED, fetched_at, source_id) if _finite_or_none(precip) is not None else None,
        ))
    return tuple(result)


def _numeric_observation(state: Any, measurement: str, canonical_unit: str, *, configured: bool, disabled: bool = False, unit_override: str | None = None) -> Observation[float]:
    if disabled:
        return Observation(None, canonical_unit, DataStatus.DISABLED)
    if not configured:
        return Observation(None, canonical_unit, DataStatus.NOT_CONFIGURED)
    if state is None or str(getattr(state, "state", "")).lower() in {"unknown", "unavailable", "none", ""}:
        return Observation(None, canonical_unit, DataStatus.MISSING, source_id=getattr(state, "entity_id", None), reason_code="entity_unavailable")
    raw = _finite_or_none(getattr(state, "state", None))
    observed_at = _state_time(state)
    source_id = getattr(state, "entity_id", None)
    if raw is None or observed_at is None:
        return Observation(None, canonical_unit, DataStatus.INVALID, observed_at, source_id, reason_code="invalid_value_or_timestamp")
    unit = unit_override or state_unit(state, canonical_unit, measurement)
    normalized, _, error = normalize_measurement(raw, unit, measurement)
    if normalized is None or error is not None:
        return Observation(None, canonical_unit, DataStatus.INVALID, observed_at, source_id, reason_code=error or "invalid_measurement")
    try:
        return Observation(normalized, canonical_unit, DataStatus.MEASURED, observed_at, source_id)
    except ValueError:
        return Observation(None, canonical_unit, DataStatus.INVALID, observed_at, source_id, reason_code="out_of_range")


def _string_observation(state: Any, unit: str, *, configured: bool) -> Observation[str]:
    if not configured:
        return Observation(None, unit, DataStatus.NOT_CONFIGURED)
    value = str(getattr(state, "state", "")).strip() if state is not None else ""
    observed_at = _state_time(state)
    if not value or value.lower() in {"unknown", "unavailable"}:
        return Observation(None, unit, DataStatus.MISSING, source_id=getattr(state, "entity_id", None), reason_code="entity_unavailable")
    if observed_at is None:
        return Observation(None, unit, DataStatus.INVALID, source_id=getattr(state, "entity_id", None), reason_code="missing_timestamp")
    return Observation(value.lower(), unit, DataStatus.MEASURED, observed_at, getattr(state, "entity_id", None))


def _window_observation(entity_ids: tuple[str, ...], inverted_ids: tuple[str, ...], get, now: datetime) -> Observation[WindowPosition]:
    if not entity_ids:
        return Observation(None, "window", DataStatus.NOT_CONFIGURED)
    positions: list[WindowPosition] = []
    timestamps: list[datetime] = []
    for entity_id in entity_ids:
        state = get(entity_id)
        raw = str(getattr(state, "state", "")).lower() if state is not None else ""
        if raw not in {"on", "off", "open", "closed", "true", "false", "1", "0"}:
            return Observation(None, "window", DataStatus.MISSING, source_id=entity_id, reason_code="contact_unavailable")
        opened = raw in {"on", "open", "true", "1"}
        if entity_id in inverted_ids:
            opened = not opened
        positions.append(WindowPosition.OPEN if opened else WindowPosition.CLOSED)
        observed_at = _state_time(state)
        if observed_at is not None:
            timestamps.append(observed_at)
    position = WindowPosition.OPEN if WindowPosition.OPEN in positions else WindowPosition.CLOSED
    if len(timestamps) != len(entity_ids):
        return Observation(None, "window", DataStatus.INVALID, source_id=",".join(entity_ids), reason_code="missing_contact_timestamp")
    at = max(timestamps)
    return Observation(position, "window", DataStatus.MEASURED, at, ",".join(entity_ids))


def _attribute_state(state: Any, key: str) -> Any | None:
    if state is None:
        return None
    attributes = getattr(state, "attributes", {}) or {}
    value = attributes.get(key)
    if value is None:
        return None
    from types import SimpleNamespace
    return SimpleNamespace(state=value, attributes=attributes, last_updated=_state_time(state), entity_id=getattr(state, "entity_id", None))


def _state_time(state: Any) -> datetime | None:
    if state is None:
        return None
    value = getattr(state, "last_updated", None) or getattr(state, "last_changed", None)
    return value if isinstance(value, datetime) and value.utcoffset() is not None else None


def _finite(value: Any, default: float) -> float:
    parsed = _finite_or_none(value)
    return default if parsed is None else parsed


def _finite_or_none(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if isfinite(result) else None


def _optional(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _string_tuple(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,) if value else ()
    if isinstance(value, (tuple, list, set)):
        return tuple(str(item) for item in value if str(item).strip())
    return ()
