"""Translate the integration configuration into the core engine configuration."""

from __future__ import annotations

try:
    from ...ventwise_core import EngineConfig, RoomSettings
except ImportError:  # Local source-tree development uses the standalone package.
    from ventwise_core import EngineConfig, RoomSettings

from .integration_runtime import IntegrationConfig, RoomConfig, room_key


def build_room_settings(room: RoomConfig) -> RoomSettings:
    return RoomSettings(
        room_id=room_key(room),
        name=room.name,
        contact_ids=tuple(dict.fromkeys(room.window_sensor_entity_ids)),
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
        co2_enabled=bool(room.co2_enabled and room.co2_entity_id),
        hold_seconds=max(0, room.action_change_hold_minutes) * 60,
        lockout_seconds=max(0, room.action_lockout_minutes) * 60,
    )


def build_engine_config(config: IntegrationConfig) -> EngineConfig:
    rooms = {room_key(room): build_room_settings(room) for room in config.rooms if room.enabled}
    return EngineConfig(
        target_temperature_c=config.target_temperature_c,
        target_humidity_percent=config.target_humidity_percent,
        auto_comfort=config.auto_comfort_temperature_enabled,
        meaningful_benefit=max(0.0, config.minimum_score),
        co2_threshold_ppm=config.co2_threshold_ppm,
        safety_configured=bool(config.outdoor_weather_entity_id or config.wind_speed_entity_id),
        rooms=rooms,
    )
