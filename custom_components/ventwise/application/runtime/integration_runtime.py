"""Runtime models and helpers for the integration layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from collections.abc import Callable, Mapping
from datetime import datetime, time, timedelta
from typing import Any

try:
    from ...ventwise_core import (
        Availability,
        ComfortObservation,
        DecisionConfig,
        DecisionEngine,
        ExternalConditions,
        DecisionRoom,
        DecisionSnapshot,
        DecisionMemory,
        ForecastObservation,
        ForecastSafetyConfiguration,
        Observation,
        RecommendationAction,
        RecommendationSummary,
        RuleDecisionResult,
        perceived_temperature_c,
        RoomObservation,
        RoomProfile,
        SourceReading,
        RoomRecommendation,
        SafetyPolicyConfiguration,
        SafetyPolicyMode,
        TemporalPolicyConfiguration,
        TemporalTriggerState,
        WindowState,
        Validity,
    )
except ImportError:  # Local source-tree development uses the standalone package.
    from ventwise_core import (
        Availability,
        ComfortObservation,
        DecisionConfig,
        DecisionEngine,
        ExternalConditions,
        DecisionRoom,
        DecisionSnapshot,
        DecisionMemory,
        ForecastObservation,
        ForecastSafetyConfiguration,
        Observation,
        RecommendationAction,
        RecommendationSummary,
        RuleDecisionResult,
        perceived_temperature_c,
        RoomObservation,
        RoomProfile,
        SourceReading,
        RoomRecommendation,
        SafetyPolicyConfiguration,
        SafetyPolicyMode,
        TemporalPolicyConfiguration,
        TemporalTriggerState,
        WindowState,
        Validity,
    )

from ...const import (
    CONF_AUTO_COMFORT_TEMPERATURE,
    CONF_CO2_ENABLED,
    CONF_CO2_ENTITY_ID,
    CONF_CO2_THRESHOLD_PPM,
    CONF_COOLDOWN_MINUTES,
    CONF_ENABLED,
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
    CONF_SAFETY_SEVERE_WEATHER_MODE,
    CONF_SAFETY_RAIN_SNOW_MODE,
    CONF_SAFETY_WIND_MODE,
    CONF_SAFETY_GUST_MODE,
    CONF_FORECAST_SAFETY_BUFFER_MINUTES,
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
    CONF_ROOMS,
    CONF_RUNTIME_STATE,
    CONF_RUNTIME_LAST_ACTION_SIGNATURE,
    CONF_RUNTIME_LAST_ACTION_STARTED_AT,
    CONF_RUNTIME_LAST_NOTIFICATION_SIGNATURE,
    CONF_RUNTIME_LAST_NOTIFICATION_AT,
    CONF_RUNTIME_NOTIFICATION_MARKERS,
    CONF_RUNTIME_DIAGNOSTIC_ISSUE,
    CONF_RUNTIME_DECISION_MEMORIES,
    CONF_STABILITY_MINUTES,
    CONF_TEMPORAL_ACTIVATION_PERSISTENCE_MINUTES,
    CONF_TEMPORAL_RECOVERY_PERSISTENCE_MINUTES,
    CONF_TEMPORAL_RECOMMENDATION_STABILITY_MINUTES,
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
    DEFAULT_QUIET_HOURS_END,
    DEFAULT_QUIET_HOURS_START,
    DEFAULT_SAFETY_BYPASS_QUIET_HOURS,
    DEFAULT_SAFETY_SEVERE_WEATHER_MODE,
    DEFAULT_SAFETY_RAIN_SNOW_MODE,
    DEFAULT_SAFETY_WIND_MODE,
    DEFAULT_SAFETY_GUST_MODE,
    DEFAULT_STABILITY_MINUTES,
    DEFAULT_TEMPORAL_ACTIVATION_PERSISTENCE_MINUTES,
    DEFAULT_TEMPORAL_RECOVERY_PERSISTENCE_MINUTES,
    DEFAULT_TEMPORAL_RECOMMENDATION_STABILITY_MINUTES,
    DEFAULT_TARGET_TEMPERATURE_C,
    DEFAULT_TEMPERATURE_UNIT,
    DEFAULT_WIND_SPEED_UNIT,
    OUTDOOR_SOURCE_FORECAST,
    OUTDOOR_SOURCE_OVERRIDE,
)
from ...units import (
    normalize_measurement,
    state_unit,
    temperature_unit,
    wind_speed_unit,
)
from ..constants import (
    DEFAULT_TARGET_HUMIDITY_PERCENT,
    MAX_STATE_CO2_PPM,
    MAX_STATE_HUMIDITY_PERCENT,
    MAX_STATE_TEMPERATURE_C,
    MAX_STATE_WIND_SPEED_M_S,
    MIN_STATE_CO2_PPM,
    MIN_STATE_HUMIDITY_PERCENT,
    MIN_STATE_TEMPERATURE_C,
    MIN_STATE_WIND_SPEED_M_S,
    STATE_OFF_VALUES,
    STATE_ON_VALUES,
)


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


@dataclass(frozen=True, slots=True)
class IntegrationConfig:
    """Normalised configuration for the integration runtime."""

    outdoor_weather_entity_id: str | None = None
    target_temperature_c: float = DEFAULT_TARGET_TEMPERATURE_C
    temperature_unit: str = DEFAULT_TEMPERATURE_UNIT
    wind_speed_unit: str = DEFAULT_WIND_SPEED_UNIT
    auto_comfort_temperature_enabled: bool = DEFAULT_AUTO_COMFORT_TEMPERATURE
    target_humidity_percent: float = DEFAULT_TARGET_HUMIDITY_PERCENT
    cooldown_minutes: int = DEFAULT_COOLDOWN_MINUTES
    stability_minutes: int = DEFAULT_STABILITY_MINUTES
    quiet_hours_enabled: bool = True
    quiet_hours_start: str = DEFAULT_QUIET_HOURS_START
    quiet_hours_end: str = DEFAULT_QUIET_HOURS_END
    safety_bypass_quiet_hours: bool = DEFAULT_SAFETY_BYPASS_QUIET_HOURS
    safety_policies: SafetyPolicyConfiguration = SafetyPolicyConfiguration()
    forecast_safety_buffer_minutes: int | None = None
    temporal_policy: TemporalPolicyConfiguration = TemporalPolicyConfiguration()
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


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    """Result of a coordinator refresh."""

    summary: RecommendationSummary
    weather_condition: str | None
    target_perceived_c: float | None
    suggested_comfort_temperature_c: float | None
    outdoor_perceived_c: float | None
    active_indoor_perceived_c: float | None
    outdoor_temperature_c: float | None
    forecast_temperature_c: float | None
    outdoor_humidity_percent: float | None
    wind_speed_m_s: float | None
    wind_gust_m_s: float | None
    notification_allowed: bool
    quiet_hours_active: bool
    cooldown_active: bool
    enabled: bool
    stable_for_seconds: int
    last_updated: datetime
    outdoor_pressure_hpa: float | None = None
    window_states: Mapping[str, str] = field(default_factory=dict)
    core_snapshot: DecisionSnapshot | None = None
    core_result: tuple[Any, ...] | None = None
    delivered_result: Mapping[str, str] | None = None
    next_temporal_refresh: datetime | None = None


@dataclass(frozen=True, slots=True)
class RuntimeState:
    """Persisted runtime markers that should survive restarts."""

    last_action_signature: tuple[str, str] | None = None
    last_action_started_at: datetime | None = None
    notification_markers: Mapping[str, "NotificationMarker"] = field(
        default_factory=dict
    )
    diagnostic_issue: str | None = None
    decision_memories: Mapping[str, DecisionMemory] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class NotificationMarker:
    """Last delivered recommendation for one room."""

    signature: tuple[str, str]
    notified_at: datetime
    reason: str | None = None
    severity: str | None = None
    title: str | None = None
    message: str | None = None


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
                    and str(room.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C)).strip()
                    != "",
                )
            ),
            target_temperature_c_override=_float_or_none(
                room.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C)
            ),
            target_humidity_percent_override_enabled=bool(
                room.get(
                    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
                    room.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE) is not None
                    and str(
                        room.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE)
                    ).strip()
                    != "",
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
        )
        for room in data.get(CONF_ROOMS, [])
    )
    return IntegrationConfig(
        outdoor_weather_entity_id=_string_or_none(
            data.get(CONF_OUTDOOR_WEATHER_ENTITY_ID)
        ),
        target_temperature_c=float(
            data.get(CONF_TARGET_TEMPERATURE_C, DEFAULT_TARGET_TEMPERATURE_C)
        ),
        temperature_unit=temperature_unit(data.get(CONF_TEMPERATURE_UNIT)),
        wind_speed_unit=wind_speed_unit(data.get(CONF_WIND_SPEED_UNIT)),
        auto_comfort_temperature_enabled=bool(
            data.get(CONF_AUTO_COMFORT_TEMPERATURE, DEFAULT_AUTO_COMFORT_TEMPERATURE)
        ),
        target_humidity_percent=float(
            data.get(CONF_TARGET_HUMIDITY_PERCENT, DEFAULT_TARGET_HUMIDITY_PERCENT)
        ),
        cooldown_minutes=int(data.get(CONF_COOLDOWN_MINUTES, DEFAULT_COOLDOWN_MINUTES)),
        stability_minutes=int(
            data.get(CONF_STABILITY_MINUTES, DEFAULT_STABILITY_MINUTES)
        ),
        temporal_policy=TemporalPolicyConfiguration(
            activation_persistence=timedelta(
                minutes=int(
                    data.get(
                        CONF_TEMPORAL_ACTIVATION_PERSISTENCE_MINUTES,
                        DEFAULT_TEMPORAL_ACTIVATION_PERSISTENCE_MINUTES,
                    )
                )
            ),
            recovery_persistence=timedelta(
                minutes=int(
                    data.get(
                        CONF_TEMPORAL_RECOVERY_PERSISTENCE_MINUTES,
                        DEFAULT_TEMPORAL_RECOVERY_PERSISTENCE_MINUTES,
                    )
                )
            ),
            recommendation_stability=timedelta(
                minutes=int(
                    data.get(
                        CONF_TEMPORAL_RECOMMENDATION_STABILITY_MINUTES,
                        DEFAULT_TEMPORAL_RECOMMENDATION_STABILITY_MINUTES,
                    )
                )
            ),
        ),
        quiet_hours_enabled=bool(data.get(CONF_QUIET_HOURS_ENABLED, True)),
        quiet_hours_start=_time_or_default(
            data.get(CONF_QUIET_HOURS_START), DEFAULT_QUIET_HOURS_START
        ),
        quiet_hours_end=_time_or_default(
            data.get(CONF_QUIET_HOURS_END), DEFAULT_QUIET_HOURS_END
        ),
        safety_bypass_quiet_hours=bool(
            data.get(CONF_SAFETY_BYPASS_QUIET_HOURS, DEFAULT_SAFETY_BYPASS_QUIET_HOURS)
        ),
        safety_policies=SafetyPolicyConfiguration(
            severe_weather=_safety_policy_mode(
                data.get(CONF_SAFETY_SEVERE_WEATHER_MODE),
                DEFAULT_SAFETY_SEVERE_WEATHER_MODE,
            ),
            rain_snow=_safety_policy_mode(
                data.get(CONF_SAFETY_RAIN_SNOW_MODE),
                DEFAULT_SAFETY_RAIN_SNOW_MODE,
            ),
            wind=_safety_policy_mode(
                data.get(CONF_SAFETY_WIND_MODE), DEFAULT_SAFETY_WIND_MODE
            ),
            gust=_safety_policy_mode(
                data.get(CONF_SAFETY_GUST_MODE), DEFAULT_SAFETY_GUST_MODE
            ),
        ),
        forecast_safety_buffer_minutes=(
            int(data[CONF_FORECAST_SAFETY_BUFFER_MINUTES])
            if data.get(CONF_FORECAST_SAFETY_BUFFER_MINUTES) is not None
            else None
        ),
        enabled=bool(data.get(CONF_ENABLED, True)),
        outdoor_temperature_source=_outdoor_source(
            data,
            CONF_OUTDOOR_TEMPERATURE_SOURCE,
            CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
        ),
        outdoor_temperature_entity_id=_string_or_none(
            data.get(CONF_OUTDOOR_TEMPERATURE_ENTITY_ID)
        ),
        outdoor_temperature_unit=_string_or_none(
            data.get(CONF_OUTDOOR_TEMPERATURE_UNIT)
        ),
        outdoor_humidity_source=_outdoor_source(
            data,
            CONF_OUTDOOR_HUMIDITY_SOURCE,
            CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
        ),
        outdoor_humidity_unit=_string_or_none(data.get(CONF_OUTDOOR_HUMIDITY_UNIT)),
        outdoor_humidity_entity_id=_string_or_none(
            data.get(CONF_OUTDOOR_HUMIDITY_ENTITY_ID)
        ),
        wind_speed_source=_outdoor_source(
            data, CONF_WIND_SPEED_SOURCE, CONF_WIND_SPEED_ENTITY_ID
        ),
        wind_speed_entity_id=_string_or_none(data.get(CONF_WIND_SPEED_ENTITY_ID)),
        outdoor_wind_speed_unit=_string_or_none(data.get(CONF_OUTDOOR_WIND_SPEED_UNIT)),
        notification_enabled=bool(data.get(CONF_NOTIFICATION_ENABLED, True)),
        home_assistant_notification_enabled=bool(
            data.get(CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED, False)
        ),
        diagnostic_notification_level=_diagnostic_notification_level(
            data.get(CONF_DIAGNOSTIC_NOTIFICATION_LEVEL)
        ),
        debug_mode_enabled=bool(
            data.get(CONF_DEBUG_MODE_ENABLED, DEFAULT_DEBUG_MODE_ENABLED)
        ),
        co2_enabled=any(room.co2_enabled for room in rooms),
        co2_entity_id=legacy_co2_entity_id,
        co2_threshold_ppm=float(
            data.get(CONF_CO2_THRESHOLD_PPM, DEFAULT_CO2_THRESHOLD_PPM)
        ),
        notification_device_ids=_string_list(data.get(CONF_NOTIFICATION_DEVICE_ID)),
        rooms=rooms,
    )


def build_forecast_safety_config(
    config: IntegrationConfig,
) -> ForecastSafetyConfiguration:
    """Map the configured global forecast buffer into the independent evaluator."""

    return ForecastSafetyConfiguration(
        safety_buffer_minutes=config.forecast_safety_buffer_minutes,
    )


def build_decision_config(config: IntegrationConfig) -> DecisionConfig:
    """Translate integration settings into deterministic rule configuration."""

    return DecisionConfig(
        target_temperature_c=config.target_temperature_c,
        target_humidity_percent=config.target_humidity_percent,
        co2_enabled=config.co2_enabled,
        co2_threshold_ppm=config.co2_threshold_ppm,
        safety_policies=config.safety_policies,
        forecast_safety_buffer_minutes=config.forecast_safety_buffer_minutes,
        temporal_policy=config.temporal_policy,
    )


def build_decision_snapshot(
    rooms: list[RoomProfile],
    outdoor: ComfortObservation,
    evaluated_at: datetime,
    *,
    window_states: Mapping[str, str] | None = None,
) -> DecisionSnapshot:
    """Build the immutable core input from already normalized HA values."""

    source_times = [
        reading.observed_at
        for reading in (
            *(room.indoor.temperature_source for room in rooms),
            *(room.indoor.humidity_source for room in rooms),
            *(room.co2_source for room in rooms),
            outdoor.temperature_source,
            outdoor.humidity_source,
            outdoor.wind_speed_source,
            outdoor.wind_gust_source,
            outdoor.pressure_source,
        )
        if reading is not None and reading.observed_at is not None
    ]
    snapshot_evaluated_at = max((evaluated_at, *source_times))

    def observation(
        value: Any,
        unit: str,
        source_id: str,
        measurement: str,
        source: SourceReading | None = None,
    ) -> Observation:
        reading = source or SourceReading(
            value, unit, snapshot_evaluated_at, f"manual:{source_id}"
        )
        normalized, canonical, reason = normalize_measurement(
            reading.value, reading.unit or unit, measurement
        )
        expected_classes = {
            "temperature": {"temperature"},
            "humidity": {"humidity"},
            "wind_speed": {"wind_speed"},
            "co2": {"carbon_dioxide", "co2"},
        }
        if reading.device_class and reading.device_class not in expected_classes.get(
            measurement, {reading.device_class}
        ):
            reason = "contradictory_device_class"
            normalized = None
        if reason is None and normalized is not None:
            limits = {
                "temperature": (MIN_STATE_TEMPERATURE_C, MAX_STATE_TEMPERATURE_C),
                "humidity": (MIN_STATE_HUMIDITY_PERCENT, MAX_STATE_HUMIDITY_PERCENT),
                "wind_speed": (MIN_STATE_WIND_SPEED_M_S, MAX_STATE_WIND_SPEED_M_S),
                "co2": (MIN_STATE_CO2_PPM, MAX_STATE_CO2_PPM),
            }
            lower, upper = limits.get(measurement, (-float("inf"), float("inf")))
            if not lower <= normalized <= upper:
                reason = "out_of_range"
                normalized = None
        # Home Assistant state objects expose last_updated. Older adapters and
        # deterministic test doubles do not; their refresh time is the only
        # available observation boundary, while canonical Observation callers
        # still retain strict missing-timestamp handling in the core.
        observed_at = reading.observed_at or snapshot_evaluated_at
        availability = (
            Availability.AVAILABLE
            if reason is None and normalized is not None
            else (Availability.MISSING if reason == "missing" else Availability.INVALID)
        )
        return Observation(
            normalized,
            canonical,
            observed_at,
            reading.source_id,
            availability=availability,
            quality_reason=reason,
            original_value=reading.value,
            original_unit=reading.unit,
        )

    def condition_observation(
        value: str | None, source: SourceReading | None
    ) -> Observation[str] | None:
        if value is None:
            return None
        reading = source or SourceReading(
            value, "", snapshot_evaluated_at, "outdoor.weather"
        )
        condition = str(reading.value).strip() if reading.value is not None else ""
        valid = bool(condition)
        return Observation(
            value=condition if valid else None,
            unit="",
            observed_at=reading.observed_at or snapshot_evaluated_at,
            source_id=reading.source_id or "outdoor.weather",
            validity=Validity.VALID if valid else Validity.INVALID,
            availability=Availability.AVAILABLE if valid else Availability.INVALID,
            quality_reason=None if valid else "invalid_condition",
            original_value=reading.value,
            original_unit=reading.unit,
        )

    window_states = window_states or {}
    decision_rooms = tuple(
        DecisionRoom(
            room_id=room.room_id or room.name,
            name=room.name,
            temperature_c=observation(
                room.indoor.temperature_c,
                "°C",
                room.room_id or room.name,
                "temperature",
                room.indoor.temperature_source,
            ),
            humidity_percent=observation(
                room.indoor.humidity_percent,
                "%",
                room.room_id or room.name,
                "humidity",
                room.indoor.humidity_source,
            ),
            window_open=(
                Observation(
                    window_states[room.room_id or room.name] == WINDOW_STATE_OPEN,
                    "",
                    snapshot_evaluated_at,
                    f"manual:{room.room_id or room.name}",
                )
                if (room.room_id or room.name) in window_states
                and window_states[room.room_id or room.name]
                in {WINDOW_STATE_OPEN, WINDOW_STATE_CLOSED}
                else None
            ),
            window_contact_configured=(room.room_id or room.name) in window_states
            and window_states[room.room_id or room.name] != WINDOW_STATE_NOT_CONFIGURED,
            target_temperature_c=(
                room.target_temperature_c_override
                if room.target_temperature_c_override_enabled
                else None
            ),
            target_humidity_percent=(
                room.target_humidity_percent_override
                if room.target_humidity_percent_override_enabled
                else None
            ),
            co2_ppm=observation(
                room.co2_ppm, "ppm", room.room_id or room.name, "co2", room.co2_source
            )
            if room.co2_ppm is not None or room.co2_source is not None
            else None,
        )
        for room in rooms
        if room.enabled
    )
    return DecisionSnapshot(
        rooms=decision_rooms,
        outdoor=ExternalConditions(
            temperature_c=observation(
                outdoor.temperature_c,
                "°C",
                "outdoor",
                "temperature",
                outdoor.temperature_source,
            ),
            humidity_percent=observation(
                outdoor.humidity_percent,
                "%",
                "outdoor",
                "humidity",
                outdoor.humidity_source,
            ),
            wind_speed_m_s=(
                observation(
                    outdoor.wind_speed_m_s,
                    "m/s",
                    "outdoor",
                    "wind_speed",
                    outdoor.wind_speed_source,
                )
                if outdoor.wind_speed_m_s is not None
                else None
            ),
            wind_gust_m_s=(
                observation(
                    outdoor.wind_gust_m_s,
                    "m/s",
                    "outdoor",
                    "wind_speed",
                    outdoor.wind_gust_source,
                )
                if outdoor.wind_gust_m_s is not None
                else None
            ),
            pressure_hpa=(
                observation(
                    outdoor.pressure_hpa,
                    "hPa",
                    "outdoor",
                    "pressure",
                    outdoor.pressure_source,
                )
                if outdoor.pressure_hpa is not None
                else None
            ),
            weather_condition=condition_observation(
                outdoor.weather_condition,
                outdoor.weather_condition_source,
            ),
            forecast=outdoor.forecast,
            safety_evidence_configured=outdoor.safety_evidence_configured,
            forecast_series=outdoor.forecast_series,
        ),
        evaluated_at=snapshot_evaluated_at,
    )


def decision_to_summary(
    engine: DecisionEngine,
    snapshot: DecisionSnapshot,
    result: tuple[RuleDecisionResult, ...] | None = None,
) -> RecommendationSummary:
    """Render independent room decisions without selecting an aggregate action."""

    room_results = {
        item.room_id: item for item in (result or engine.evaluate(snapshot))
    }
    recommendations: list[RoomRecommendation] = []
    for room in snapshot.rooms:
        decision = room_results.get(room.room_id)
        if decision is None:
            continue
        target = (
            room.target_temperature_c
            if room.target_temperature_c is not None
            else engine.config.target_temperature_c
        )
        target_humidity = (
            room.target_humidity_percent
            if room.target_humidity_percent is not None
            else engine.config.target_humidity_percent
        )
        indoor = perceived_temperature_c(
            room.temperature_c.value,
            room.humidity_percent.value if room.humidity_percent else None,
            target,
            target_humidity,
        )
        outdoor = perceived_temperature_c(
            snapshot.outdoor.temperature_c.value,
            snapshot.outdoor.humidity_percent.value
            if snapshot.outdoor.humidity_percent
            else None,
            target,
            target_humidity,
        )
        target_perceived = perceived_temperature_c(
            target, target_humidity, target, target_humidity
        )
        recommendations.append(
            RoomRecommendation(
                room_id=room.room_id,
                room_name=room.name,
                action=decision.action,
                reason=decision.primary_reason_code,
                target_perceived_c=target_perceived,
                indoor_perceived_c=indoor,
                outdoor_perceived_c=outdoor,
                suggested_comfort_temperature_c=target,
                reason_code=decision.primary_reason_code,
                ventilation_duration_minutes=decision.ventilation_duration_minutes,
                co2_ppm=room.co2_ppm.value if room.co2_ppm else None,
            )
        )
    return RecommendationSummary(
        suggested_comfort_temperature_c=engine.config.target_temperature_c,
        room_recommendations=tuple(recommendations),
    )


def load_runtime_state(data: Mapping[str, Any]) -> RuntimeState:
    """Load persisted runtime markers from stored config entry data."""

    raw_state = data.get(CONF_RUNTIME_STATE)
    if not isinstance(raw_state, Mapping):
        return RuntimeState()
    notification_markers = _load_notification_markers(
        raw_state.get(CONF_RUNTIME_NOTIFICATION_MARKERS)
    )
    if not notification_markers:
        legacy_signature = _load_signature(
            raw_state.get(CONF_RUNTIME_LAST_NOTIFICATION_SIGNATURE)
        )
        legacy_notified_at = _load_datetime(
            raw_state.get(CONF_RUNTIME_LAST_NOTIFICATION_AT)
        )
        if (
            legacy_signature is not None
            and legacy_notified_at is not None
            and legacy_signature[1]
        ):
            notification_markers = {
                legacy_signature[1]: NotificationMarker(
                    legacy_signature, legacy_notified_at
                )
            }

    return RuntimeState(
        last_action_signature=_load_signature(
            raw_state.get(CONF_RUNTIME_LAST_ACTION_SIGNATURE)
        ),
        last_action_started_at=_load_datetime(
            raw_state.get(CONF_RUNTIME_LAST_ACTION_STARTED_AT)
        ),
        notification_markers=notification_markers,
        diagnostic_issue=_string_or_none(raw_state.get(CONF_RUNTIME_DIAGNOSTIC_ISSUE)),
        decision_memories=_load_decision_memories(
            raw_state.get(CONF_RUNTIME_DECISION_MEMORIES)
        ),
    )


def dump_runtime_state(state: RuntimeState) -> dict[str, Any]:
    """Serialize persisted runtime markers for storage in the config entry."""

    return {
        CONF_RUNTIME_STATE: {
            CONF_RUNTIME_LAST_ACTION_SIGNATURE: list(state.last_action_signature)
            if state.last_action_signature is not None
            else None,
            CONF_RUNTIME_LAST_ACTION_STARTED_AT: _dump_datetime(
                state.last_action_started_at
            ),
            CONF_RUNTIME_NOTIFICATION_MARKERS: {
                room_name: {
                    "signature": list(marker.signature),
                    "notified_at": _dump_datetime(marker.notified_at),
                    **({"reason": marker.reason} if marker.reason is not None else {}),
                    **(
                        {"severity": marker.severity}
                        if marker.severity is not None
                        else {}
                    ),
                    **({"title": marker.title} if marker.title is not None else {}),
                    **(
                        {"message": marker.message}
                        if marker.message is not None
                        else {}
                    ),
                }
                for room_name, marker in state.notification_markers.items()
            },
            CONF_RUNTIME_DIAGNOSTIC_ISSUE: state.diagnostic_issue,
            CONF_RUNTIME_DECISION_MEMORIES: {
                room_id: _dump_decision_memory(memory)
                for room_id, memory in state.decision_memories.items()
            },
        }
    }


def _load_decision_memories(value: Any) -> dict[str, DecisionMemory]:
    """Load complete, valid per-room temporal memory; ignore malformed entries."""

    if not isinstance(value, Mapping):
        return {}
    memories: dict[str, DecisionMemory] = {}
    for room_id, raw in value.items():
        if (
            not isinstance(room_id, str)
            or not room_id.strip()
            or not isinstance(raw, Mapping)
        ):
            continue
        try:
            raw_triggers = raw.get("trigger_states", ())
            if not isinstance(raw_triggers, (tuple, list)):
                continue
            trigger_states = tuple(
                TemporalTriggerState(
                    code=str(item["code"]),
                    active_since=_load_datetime(item.get("active_since")),
                    recovery_since=_load_datetime(item.get("recovery_since")),
                )
                for item in raw_triggers
                if isinstance(item, Mapping)
            )
            if len(trigger_states) != len(raw_triggers):
                continue
            last_action = _decision_memory_action(raw.get("last_action"))
            candidate_action = _decision_memory_action(raw.get("candidate_action"))
            last_window_state = WindowState(
                str(raw.get("last_window_state", WindowState.UNKNOWN.value))
            )
            pending_codes = raw.get("pending_recommendation_trigger_codes", ())
            expired_codes = raw.get("expired_recommendation_trigger_codes", ())
            if not isinstance(pending_codes, (tuple, list)) or not isinstance(
                expired_codes, (tuple, list)
            ):
                continue
            memory = DecisionMemory(
                room_id=room_id,
                last_action=last_action,
                last_action_started_at=_load_datetime(
                    raw.get("last_action_started_at")
                ),
                trigger_states=trigger_states,
                candidate_action=candidate_action,
                candidate_since=_load_datetime(raw.get("candidate_since")),
                ventilation_started_at=_load_datetime(
                    raw.get("ventilation_started_at")
                ),
                ventilation_deadline=_load_datetime(raw.get("ventilation_deadline")),
                ventilation_max_deadline=_load_datetime(
                    raw.get("ventilation_max_deadline")
                ),
                ventilation_total_minutes=int(raw.get("ventilation_total_minutes", 0)),
                ventilation_confirmed=raw.get("ventilation_confirmed") is True,
                pending_recommendation_since=_load_datetime(
                    raw.get("pending_recommendation_since")
                ),
                pending_recommendation_trigger_codes=tuple(
                    str(code) for code in pending_codes
                ),
                expired_recommendation_trigger_codes=tuple(
                    str(code) for code in expired_codes
                ),
                reopen_after=_load_datetime(raw.get("reopen_after")),
                last_window_state=last_window_state,
                awaiting_reopen=raw.get("awaiting_reopen") is True,
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        memories[room_id] = memory
    return memories


def _decision_memory_action(value: Any) -> RecommendationAction | None:
    if value is None:
        return None
    try:
        return RecommendationAction(str(value))
    except ValueError:
        raise ValueError("unsupported action in decision memory")


def _dump_decision_memory(memory: DecisionMemory) -> dict[str, Any]:
    return {
        "last_action": memory.last_action.value if memory.last_action else None,
        "last_action_started_at": _dump_datetime(memory.last_action_started_at),
        "trigger_states": [
            {
                "code": item.code,
                "active_since": _dump_datetime(item.active_since),
                "recovery_since": _dump_datetime(item.recovery_since),
            }
            for item in memory.trigger_states
        ],
        "candidate_action": memory.candidate_action.value
        if memory.candidate_action
        else None,
        "candidate_since": _dump_datetime(memory.candidate_since),
        "ventilation_started_at": _dump_datetime(memory.ventilation_started_at),
        "ventilation_deadline": _dump_datetime(memory.ventilation_deadline),
        "ventilation_max_deadline": _dump_datetime(memory.ventilation_max_deadline),
        "ventilation_total_minutes": memory.ventilation_total_minutes,
        "ventilation_confirmed": memory.ventilation_confirmed,
        "pending_recommendation_since": _dump_datetime(
            memory.pending_recommendation_since
        ),
        "pending_recommendation_trigger_codes": list(
            memory.pending_recommendation_trigger_codes
        ),
        "expired_recommendation_trigger_codes": list(
            memory.expired_recommendation_trigger_codes
        ),
        "reopen_after": _dump_datetime(memory.reopen_after),
        "last_window_state": memory.last_window_state.value,
        "awaiting_reopen": memory.awaiting_reopen,
    }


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


def build_room_profiles(
    config: IntegrationConfig,
    state_getter: Callable[[str], Any],
    forecast_temperature_c: float | None = None,
    forecast: ForecastObservation | None = None,
    forecast_series: tuple[ForecastObservation, ...] = (),
) -> tuple[list[RoomProfile], ComfortObservation | None]:
    """Build room profiles and the outdoor observation from Home Assistant state."""

    outdoor_temp_state = _outdoor_state(
        config.outdoor_temperature_source,
        config.outdoor_weather_entity_id,
        config.outdoor_temperature_entity_id,
        state_getter,
        "temperature",
    )
    outdoor_temp = _canonical_measurement_value(
        state_to_float(outdoor_temp_state),
        outdoor_temp_state,
        "temperature",
        config.outdoor_temperature_unit,
    )
    outdoor_humidity_state = _outdoor_state(
        config.outdoor_humidity_source,
        config.outdoor_weather_entity_id,
        config.outdoor_humidity_entity_id,
        state_getter,
        "humidity",
    )
    outdoor_humidity = _canonical_measurement_value(
        state_to_float(outdoor_humidity_state),
        outdoor_humidity_state,
        "humidity",
        config.outdoor_humidity_unit,
    )
    if outdoor_temp is None:
        outdoor = None
    else:
        weather_state = (
            state_getter(config.outdoor_weather_entity_id)
            if config.outdoor_weather_entity_id
            else None
        )
        weather_condition = _weather_condition_from_state(weather_state)
        wind_speed_state = _outdoor_state(
            config.wind_speed_source,
            config.outdoor_weather_entity_id,
            config.wind_speed_entity_id,
            state_getter,
            "wind_speed",
        )
        wind_speed = _canonical_measurement_value(
            state_to_float(wind_speed_state),
            wind_speed_state,
            "wind_speed",
            config.outdoor_wind_speed_unit,
        )
        wind_gust = _weather_gust_value(
            config.outdoor_weather_entity_id,
            state_getter,
        )
        pressure_state = _weather_pressure_state(
            config.outdoor_weather_entity_id,
            state_getter,
        )
        pressure_hpa = _canonical_measurement_value(
            state_to_float(pressure_state), pressure_state, "pressure"
        )
        outdoor = ComfortObservation(
            temperature_c=outdoor_temp,
            humidity_percent=outdoor_humidity,
            wind_speed_m_s=wind_speed,
            wind_gust_m_s=wind_gust,
            pressure_hpa=pressure_hpa,
            weather_condition=weather_condition,
            weather_condition_source=_source_reading(
                weather_state,
                "condition",
                config.outdoor_weather_entity_id,
            ),
            forecast_temperature_c=forecast_temperature_c,
            forecast=forecast,
            forecast_series=forecast_series,
            temperature_source=_source_reading(
                outdoor_temp_state,
                "temperature",
                "outdoor.temperature",
                config.outdoor_temperature_unit,
            ),
            humidity_source=_source_reading(
                outdoor_humidity_state,
                "humidity",
                "outdoor.humidity",
                config.outdoor_humidity_unit,
            ),
            wind_speed_source=_source_reading(
                wind_speed_state,
                "wind_speed",
                "outdoor.wind",
                config.outdoor_wind_speed_unit,
            )
            if wind_speed_state is not None
            else None,
            wind_gust_source=_source_reading(
                _outdoor_state(
                    config.wind_speed_source,
                    config.outdoor_weather_entity_id,
                    config.wind_speed_entity_id,
                    state_getter,
                    "wind_gust",
                ),
                "wind_speed",
                "outdoor.gust",
                config.outdoor_wind_speed_unit,
            ),
            pressure_source=_source_reading(
                pressure_state,
                "pressure",
                "outdoor.pressure",
            )
            if pressure_state is not None
            else None,
            safety_evidence_configured=bool(
                config.outdoor_weather_entity_id or config.wind_speed_entity_id
            ),
        )

    rooms: list[RoomProfile] = []
    for room in config.rooms:
        temperature_state = state_getter(room.temperature_entity_id)
        humidity_state = (
            state_getter(room.humidity_entity_id) if room.humidity_entity_id else None
        )
        temperature = _canonical_measurement_value(
            state_to_float(temperature_state),
            temperature_state,
            "temperature",
            room.temperature_unit,
        )
        humidity = (
            _canonical_measurement_value(
                state_to_float(humidity_state),
                humidity_state,
                "humidity",
                room.humidity_unit,
            )
            if humidity_state is not None
            else None
        )
        co2, co2_source = room_co2_reading(room, state_getter)
        if temperature is None:
            continue
        rooms.append(
            RoomProfile(
                room_id=room.room_id,
                name=room.name,
                indoor=RoomObservation(
                    temperature_c=temperature,
                    humidity_percent=humidity,
                    temperature_source=_source_reading(
                        temperature_state,
                        "temperature",
                        room.temperature_entity_id,
                        room.temperature_unit,
                    ),
                    humidity_source=_source_reading(
                        humidity_state,
                        "humidity",
                        room.humidity_entity_id,
                        room.humidity_unit,
                    )
                    if humidity_state is not None
                    else None,
                ),
                kind=room.kind,
                enabled=room.enabled,
                target_temperature_c_override_enabled=room.target_temperature_c_override_enabled,
                target_temperature_c_override=room.target_temperature_c_override,
                target_humidity_percent_override_enabled=room.target_humidity_percent_override_enabled,
                target_humidity_percent_override=room.target_humidity_percent_override,
                co2_ppm=co2,
                co2_source=co2_source,
            )
        )

    return rooms, outdoor


def room_co2_reading(
    room: RoomConfig,
    state_getter: Callable[[str], Any],
) -> tuple[float | None, SourceReading | None]:
    """Return the effective, per-room CO₂ value and its source metadata."""

    if not room.co2_enabled or not room.co2_entity_id:
        return None, None
    state = state_getter(room.co2_entity_id)
    value = state_to_float(state)
    source = _source_reading(state, "co2", room.co2_entity_id, room.co2_unit)
    value = _canonical_measurement_value(value, state, "co2", room.co2_unit)
    if source is None:
        source = SourceReading(None, "ppm", None, room.co2_entity_id)
    return value, source


def room_co2_status(
    room: RoomConfig,
    state_getter: Callable[[str], Any],
) -> str:
    """Return a user-facing status for the room CO₂ configuration."""

    if not room.co2_enabled:
        return "disabled"
    if not room.co2_entity_id:
        return "not_configured"
    value, _ = room_co2_reading(room, state_getter)
    return "available" if value is not None else "unavailable"


WINDOW_STATE_NOT_CONFIGURED = "not_configured"
WINDOW_STATE_OPEN = "open"
WINDOW_STATE_CLOSED = "closed"
WINDOW_STATE_UNKNOWN = "unknown"
WINDOW_STATE_UNAVAILABLE = "unavailable"


def room_window_states(
    config: IntegrationConfig,
    state_getter: Callable[[str], Any],
) -> dict[str, str]:
    """Aggregate each room's optional contact sensors without scoring them."""

    return {
        room.room_id or room.name: room_window_state(room, state_getter)
        for room in config.rooms
    }


def room_window_state(room: RoomConfig, state_getter: Callable[[str], Any]) -> str:
    """Return open when any contact is open, closed only when all are closed."""

    if not room.window_sensor_entity_ids:
        return WINDOW_STATE_NOT_CONFIGURED
    inverted = set(room.window_sensor_inverted_entity_ids)
    states = []
    for entity_id in room.window_sensor_entity_ids:
        state = state_to_bool(state_getter(entity_id))
        states.append(
            not state if state is not None and entity_id in inverted else state
        )
    if any(state is True for state in states):
        return WINDOW_STATE_OPEN
    if all(state is False for state in states):
        return WINDOW_STATE_CLOSED
    if all(state is None for state in states):
        return WINDOW_STATE_UNAVAILABLE
    return WINDOW_STATE_UNKNOWN


def build_debug_attributes(
    config: IntegrationConfig,
    snapshot: RuntimeSnapshot,
) -> dict[str, Any]:
    """Build compact, Recorder-safe debug attributes for VentWise entities."""

    summary = snapshot.summary
    core_by_room = {item.room_id: item for item in (snapshot.core_result or ())}
    room_details = [
        _room_debug_attributes(
            room,
            recommendation,
            snapshot.window_states,
            core_by_room.get(room.room_id),
        )
        for room, recommendation in zip(config.rooms, summary.room_recommendations)
    ]
    return {
        "summary_suggested_comfort_temperature_c": summary.suggested_comfort_temperature_c,
        "weather_condition": snapshot.weather_condition,
        "target_perceived_c": snapshot.target_perceived_c,
        "suggested_comfort_temperature_c": snapshot.suggested_comfort_temperature_c,
        "outdoor_perceived_c": snapshot.outdoor_perceived_c,
        "active_indoor_perceived_c": snapshot.active_indoor_perceived_c,
        "notification_enabled": config.notification_enabled,
        "notification_allowed": snapshot.notification_allowed,
        "quiet_hours_active": snapshot.quiet_hours_active,
        "cooldown_active": snapshot.cooldown_active,
        "stable_for_seconds": snapshot.stable_for_seconds,
        "outdoor_temperature_c": snapshot.outdoor_temperature_c,
        "forecast_temperature_c": snapshot.forecast_temperature_c,
        "co2_enabled": config.co2_enabled,
        "co2_threshold_ppm": config.co2_threshold_ppm,
        "outdoor_humidity_percent": snapshot.outdoor_humidity_percent,
        "outdoor_pressure_hpa": snapshot.outdoor_pressure_hpa,
        "wind_speed_m_s": snapshot.wind_speed_m_s,
        "wind_gust_m_s": snapshot.wind_gust_m_s,
        "target_temperature_c": config.target_temperature_c,
        "temperature_unit": config.temperature_unit,
        "wind_speed_unit": config.wind_speed_unit,
        "auto_comfort_temperature_enabled": config.auto_comfort_temperature_enabled,
        "target_humidity_percent": config.target_humidity_percent,
        "stability_minutes": config.stability_minutes,
        "cooldown_minutes": config.cooldown_minutes,
        "quiet_hours_enabled": config.quiet_hours_enabled,
        "safety_bypass_quiet_hours": config.safety_bypass_quiet_hours,
        "room_recommendations": room_details,
        "rooms_evaluated": len(config.rooms),
        "decision_trace_codes": _trace_codes(snapshot.core_result),
        "delivery_trace_codes": _trace_codes(snapshot.delivered_result),
    }


def build_delivered_result(
    core_result: tuple[RuleDecisionResult, ...],
    _summary: RecommendationSummary,
    suppressed_by: Mapping[str, str] | None = None,
) -> Mapping[str, str]:
    """Project delivery eligibility per room without selecting a household action."""

    suppressed_by = suppressed_by or {}
    return {
        result.room_id: (
            RecommendationAction.NONE.value
            if result.room_id in suppressed_by
            else result.action.value
        )
        for result in core_result
    }


def build_room_diagnostic_attributes(
    snapshot: RuntimeSnapshot,
    room_id: str,
) -> dict[str, Any]:
    """Return a compact structured core/delivery view for one room."""

    core = next(
        (item for item in (snapshot.core_result or ()) if item.room_id == room_id), None
    )
    delivered = (snapshot.delivered_result or {}).get(room_id)
    room_input = _compact_room_input(snapshot.core_snapshot, room_id)
    return {
        "normalized_input": {
            "room": room_input,
            "evaluated_at": (
                snapshot.core_snapshot.evaluated_at.isoformat()
                if snapshot.core_snapshot
                else None
            ),
        },
        "decision": _compact_decision_result(core),
        "action": core.action.value if core else RecommendationAction.NONE.value,
        "delivered_action": delivered or RecommendationAction.NONE.value,
        "delivery_suppressed_by": bool(
            core is not None
            and delivered == RecommendationAction.NONE.value
            and core.action is not RecommendationAction.NONE
        ),
    }


def _trace_codes(
    results: tuple[RuleDecisionResult, ...] | Mapping[str, str] | None,
) -> list[str]:
    """Return bounded reason identifiers suitable for entity attributes."""

    if not results:
        return []
    codes = (
        code
        for result in results
        if isinstance(result, RuleDecisionResult)
        for code in result.reason_codes
    )
    return list(dict.fromkeys(codes))[:32]


def _compact_decision_result(
    result: RuleDecisionResult | None,
) -> dict[str, Any] | None:
    """Project a result to the stable fields useful in a Home Assistant state."""

    if result is None:
        return None
    return {
        "room_id": result.room_id,
        "action": result.action.value,
        "disposition": result.disposition.value,
        "primary_reason_code": result.primary_reason_code,
        "reason_codes": list(result.reason_codes),
        "blocking_conditions": [item.code for item in result.blocking_conditions],
        "unresolved_triggers": [item.code for item in result.unresolved_triggers],
        "ventilation_duration_minutes": result.ventilation_duration_minutes,
        "ventilation_session_active": result.ventilation_session_active,
        "ventilation_session_confirmed": result.ventilation_session_confirmed,
        "ventilation_session_started_at": _dump_datetime(
            result.ventilation_session_started_at
        ),
        "ventilation_session_expires_at": _dump_datetime(
            result.ventilation_session_expires_at
        ),
        "ventilation_session_total_minutes": result.ventilation_session_total_minutes,
        "temporal_reason_codes": list(result.temporal_reason_codes),
        "urgent": result.urgent,
        "tradeoffs": [item.code for item in result.tradeoffs],
        "input_quality": [
            {"field": item.field.value, "availability": item.availability.value}
            for item in result.input_quality
        ],
    }


def _compact_room_input(
    snapshot: DecisionSnapshot | None, room_id: str
) -> dict[str, Any] | None:
    """Project normalized room input without serializing source metadata."""

    if snapshot is None:
        return None
    room = next((item for item in snapshot.rooms if item.room_id == room_id), None)
    if room is None:
        return None
    return {
        "room_id": room.room_id,
        "name": room.name,
        "temperature_c": room.temperature_c.value,
        "humidity_percent": room.humidity_percent.value
        if room.humidity_percent
        else None,
        "co2_ppm": room.co2_ppm.value if room.co2_ppm else None,
        "window_open": room.window_open.value if room.window_open else None,
        "target_temperature_c": room.target_temperature_c,
        "target_humidity_percent": room.target_humidity_percent,
    }


def _delivery_transformations(
    core_result: tuple[RuleDecisionResult, ...] | None,
    delivered_result: Mapping[str, str] | None,
) -> list[dict[str, Any]]:
    if core_result is None or delivered_result is None:
        return []
    delivered_by_room = delivered_result
    return [
        {
            "room_id": item.room_id,
            "action": item.action.value,
            "delivered_action": delivered_by_room.get(item.room_id, item.action.value),
        }
        for item in core_result
    ]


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


def _safety_policy_mode(value: Any, default: str) -> SafetyPolicyMode:
    raw_value = default if value is None else str(value)
    try:
        return SafetyPolicyMode(raw_value)
    except ValueError as exc:
        raise ValueError(f"unsupported safety policy mode: {raw_value}") from exc


def _outdoor_value(
    source: str,
    weather_entity_id: str | None,
    override_entity_id: str | None,
    state_getter: Callable[[str], Any],
    attribute_name: str,
    *,
    allow_state_fallback: bool = True,
    measurement: str | None = None,
) -> float | None:
    if source == OUTDOOR_SOURCE_OVERRIDE and override_entity_id:
        state = state_getter(override_entity_id)
        return _canonical_measurement_value(state_to_float(state), state, measurement)
    if not weather_entity_id:
        return None
    state = state_getter(weather_entity_id)
    if state is None:
        return None
    attributes = getattr(state, "attributes", {}) or {}
    value = attributes.get(attribute_name)
    if value is None:
        if not allow_state_fallback:
            return None
        return _canonical_measurement_value(state_to_float(state), state, measurement)
    try:
        return _canonical_measurement_value(float(value), state, measurement)
    except (TypeError, ValueError):
        return None


def state_to_temperature_c(state: Any | None) -> float | None:
    """Read a state temperature using its declared Home Assistant unit."""
    return _canonical_measurement_value(state_to_float(state), state, "temperature")


def _canonical_measurement_value(
    value: float | None,
    state: Any | None,
    measurement: str | None,
    unit_override: str | None = None,
) -> float | None:
    if value is None:
        return None
    fallback_units = {
        "temperature": DEFAULT_TEMPERATURE_UNIT,
        "humidity": "%",
        "wind_speed": DEFAULT_WIND_SPEED_UNIT,
        "pressure": "hPa",
        "co2": "ppm",
    }
    unit = unit_override or state_unit(
        state, fallback_units.get(measurement or "", ""), measurement
    )
    normalized, _, reason = normalize_measurement(value, unit, measurement or "")
    return normalized if reason is None else None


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


def _load_signature(value: Any) -> tuple[str, str] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    first, second = value
    return str(first), str(second)


def _load_notification_markers(value: Any) -> dict[str, NotificationMarker]:
    """Load valid per-room notification markers from persisted data."""

    if not isinstance(value, Mapping):
        return {}
    markers: dict[str, NotificationMarker] = {}
    for room_name, raw_marker in value.items():
        if (
            not isinstance(room_name, str)
            or not room_name.strip()
            or not isinstance(raw_marker, Mapping)
        ):
            continue
        signature = _load_signature(raw_marker.get("signature"))
        notified_at = _load_datetime(raw_marker.get("notified_at"))
        if signature is not None and notified_at is not None:
            markers[room_name] = NotificationMarker(
                signature,
                notified_at,
                _string_or_none(raw_marker.get("reason")),
                _string_or_none(raw_marker.get("severity")),
                _string_or_none(raw_marker.get("title")),
                _string_or_none(raw_marker.get("message")),
            )
    return markers


def _load_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _dump_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def _room_debug_attributes(
    room: RoomProfile,
    recommendation: RoomRecommendation,
    window_states: Mapping[str, str] | None = None,
    decision: RuleDecisionResult | None = None,
) -> dict[str, Any]:
    return {
        "room_name": room.name,
        "kind": room.kind,
        "action": recommendation.action.value,
        "reason": recommendation.reason,
        "indoor_perceived_c": recommendation.indoor_perceived_c,
        "outdoor_perceived_c": recommendation.outdoor_perceived_c,
        "suggested_comfort_temperature_c": recommendation.suggested_comfort_temperature_c,
        "ventilation_duration_minutes": recommendation.ventilation_duration_minutes,
        "ventilation_session_active": bool(
            decision and decision.ventilation_session_active
        ),
        "ventilation_session_confirmed": bool(
            decision and decision.ventilation_session_confirmed
        ),
        "ventilation_session_started_at": _dump_datetime(
            decision.ventilation_session_started_at if decision else None
        ),
        "ventilation_session_expires_at": _dump_datetime(
            decision.ventilation_session_expires_at if decision else None
        ),
        "ventilation_session_total_minutes": (
            decision.ventilation_session_total_minutes if decision else 0
        ),
        "temporal_reason_codes": list(decision.temporal_reason_codes)
        if decision
        else [],
        "co2_ppm": recommendation.co2_ppm,
        "window_state": (window_states or {}).get(
            room.room_id or room.name, WINDOW_STATE_NOT_CONFIGURED
        ),
    }


def _weather_condition_from_state(state: Any | None) -> str | None:
    if state is None:
        return None
    raw_state = getattr(state, "state", None)
    if raw_state is None:
        return None
    text = str(raw_state).strip()
    if not text or text.casefold() in {"unknown", "unavailable", "none"}:
        return None
    return text


def _weather_gust_value(
    weather_entity_id: str | None,
    state_getter: Callable[[str], Any],
) -> float | None:
    """Extract a wind gust value from a weather entity when available."""

    if not weather_entity_id:
        return None
    state = state_getter(weather_entity_id)
    if state is None:
        return None
    attributes = getattr(state, "attributes", {}) or {}
    for key in ("wind_gust_speed", "wind_gust_m_s", "wind_gust"):
        value = attributes.get(key)
        if value is None:
            continue
        try:
            return _canonical_measurement_value(float(value), state, "wind_speed")
        except (TypeError, ValueError):
            continue
    return None


def _weather_pressure_state(
    weather_entity_id: str | None,
    state_getter: Callable[[str], Any],
) -> Any | None:
    """Return atmospheric pressure from the configured weather entity."""

    if not weather_entity_id:
        return None
    state = state_getter(weather_entity_id)
    if state is None:
        return None
    attributes = getattr(state, "attributes", {}) or {}
    for key in ("pressure", "pressure_hpa", "atmospheric_pressure"):
        value = attributes.get(key)
        if value is not None:
            return type(
                "AttributeState",
                (),
                {
                    "state": value,
                    "attributes": attributes,
                    "last_updated": getattr(state, "last_updated", None),
                },
            )()
    return None


def _outdoor_state(
    source: str,
    weather_entity_id: str | None,
    override_entity_id: str | None,
    state_getter: Callable[[str], Any],
    attribute_name: str,
) -> Any | None:
    """Select one configured source deterministically and retain its HA state."""
    if source == OUTDOOR_SOURCE_OVERRIDE and override_entity_id:
        return state_getter(override_entity_id)
    if not weather_entity_id:
        return None
    state = state_getter(weather_entity_id)
    if state is None:
        return None
    attributes = getattr(state, "attributes", {}) or {}
    if attribute_name in attributes:
        return type(
            "AttributeState",
            (),
            {
                "state": attributes[attribute_name],
                "attributes": attributes,
                "last_updated": getattr(state, "last_updated", None),
            },
        )()
    return state if attribute_name == "temperature" else None


def _source_reading(
    state: Any | None,
    measurement: str,
    source_id: str | None,
    unit_override: str | None = None,
) -> SourceReading | None:
    if state is None:
        return None
    attributes = getattr(state, "attributes", {}) or {}
    fallback_units = {
        "temperature": "°C",
        "humidity": "%",
        "wind_speed": "m/s",
        "pressure": "hPa",
        "co2": "ppm",
    }
    unit = unit_override or state_unit(
        state, fallback_units.get(measurement, ""), measurement
    )
    observed_at = getattr(state, "last_updated", None) or getattr(
        state, "last_changed", None
    )
    return SourceReading(
        getattr(state, "state", None),
        unit,
        observed_at,
        source_id,
        attributes.get("device_class"),
    )


def find_room_recommendation(
    summary: RecommendationSummary,
    room: RoomConfig,
) -> Any | None:
    """Find the recommendation matching a room config."""

    room_key = room.room_id or room.name
    for recommendation in summary.room_recommendations:
        if recommendation.room_id == room_key:
            return recommendation
        if recommendation.room_id is None and recommendation.room_name == room.name:
            return recommendation
    return None


def room_target_temperature_c(
    room: RoomConfig,
    config: IntegrationConfig,
) -> float:
    """Return the effective comfort temperature for a room."""

    if (
        room.target_temperature_c_override_enabled
        and room.target_temperature_c_override is not None
    ):
        return room.target_temperature_c_override
    return config.target_temperature_c
