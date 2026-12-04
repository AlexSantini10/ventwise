"""VentWise integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .const import (
    CONF_CO2_ENABLED,
    CONF_CO2_ENTITY_ID,
    CONF_ROOM_CO2_ENABLED,
    CONF_ROOM_CO2_ENTITY_ID,
    CONF_ROOM_KIND,
    CONF_ROOMS,
    CONF_TEMPERATURE_UNIT,
    CONF_WIND_SPEED_UNIT,
    DEFAULT_TEMPERATURE_UNIT,
    DEFAULT_WIND_SPEED_UNIT,
    DOMAIN,
    NAME,
)

_LOGGER = logging.getLogger(__name__)
_CONFIG_ENTRY_VERSION = 8
_LEGACY_ROOM_AUTOMATION_KEYS = ("start_entity_id", "stop_entity_id")
_LEGACY_RUNTIME_KEYS = (
    "last_action_signature",
    "last_action_started_at",
    "last_notification_signature",
    "last_notification_at",
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .application.coordinator import VentWiseCoordinator
    VentWiseCoordinator = Any  # type: ignore[assignment]
else:
    ConfigEntry = Any  # type: ignore[assignment]
    HomeAssistant = Any  # type: ignore[assignment]
    VentWiseCoordinator = Any  # type: ignore[assignment]


@dataclass(slots=True)
class IntegrationRuntimeData:
    """Runtime storage for the integration."""

    coordinator: VentWiseCoordinator


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate persisted VentWise configuration without losing user settings."""

    if entry.version > _CONFIG_ENTRY_VERSION:
        _LOGGER.error(
            "VentWise config entry %s uses unsupported future version %s (supported: %s)",
            entry.entry_id,
            entry.version,
            _CONFIG_ENTRY_VERSION,
        )
        return False
    if entry.version == _CONFIG_ENTRY_VERSION:
        return True

    previous_version = entry.version
    migrated_data = dict(entry.data)
    migrated_options = dict(entry.options)
    migrated_options.setdefault(CONF_TEMPERATURE_UNIT, DEFAULT_TEMPERATURE_UNIT)
    migrated_options.setdefault(CONF_WIND_SPEED_UNIT, DEFAULT_WIND_SPEED_UNIT)
    if entry.version < 5:
        legacy_enabled = bool(
            migrated_options.get(CONF_CO2_ENABLED, migrated_data.get(CONF_CO2_ENABLED, False))
        )
        legacy_entity = migrated_options.get(
            CONF_CO2_ENTITY_ID, migrated_data.get(CONF_CO2_ENTITY_ID)
        )
        rooms = migrated_options.get(CONF_ROOMS, migrated_data.get(CONF_ROOMS, []))
        if isinstance(rooms, list) and (rooms or legacy_entity or legacy_enabled):
            migrated_rooms = []
            for raw_room in rooms:
                room = dict(raw_room) if isinstance(raw_room, Mapping) else {}
                room_entity = room.get(CONF_ROOM_CO2_ENTITY_ID) or legacy_entity
                room.setdefault(CONF_ROOM_CO2_ENTITY_ID, room_entity)
                room.setdefault(CONF_ROOM_CO2_ENABLED, bool(legacy_enabled and room_entity))
                migrated_rooms.append(room)
            target = migrated_options if CONF_ROOMS in migrated_options else migrated_data
            target[CONF_ROOMS] = migrated_rooms
        migrated_data.pop(CONF_CO2_ENABLED, None)
        migrated_data.pop(CONF_CO2_ENTITY_ID, None)
        migrated_options.pop(CONF_CO2_ENABLED, None)
        migrated_options.pop(CONF_CO2_ENTITY_ID, None)
    removed_room_automation_count = 0
    if entry.version < 6:
        for container in (migrated_data, migrated_options):
            rooms = container.get(CONF_ROOMS)
            if not isinstance(rooms, list):
                continue
            migrated_rooms = []
            for raw_room in rooms:
                room = dict(raw_room) if isinstance(raw_room, Mapping) else {}
                for key in _LEGACY_ROOM_AUTOMATION_KEYS:
                    if room.pop(key, None) is not None:
                        removed_room_automation_count += 1
                migrated_rooms.append(room)
            container[CONF_ROOMS] = migrated_rooms
    converted_macro_room_count = 0
    if entry.version < 7:
        for container in (migrated_data, migrated_options):
            rooms = container.get(CONF_ROOMS)
            if not isinstance(rooms, list):
                continue
            migrated_rooms = []
            for raw_room in rooms:
                room = dict(raw_room) if isinstance(raw_room, Mapping) else {}
                if room.get(CONF_ROOM_KIND) == "macro_room":
                    room[CONF_ROOM_KIND] = "room"
                    converted_macro_room_count += 1
                migrated_rooms.append(room)
            container[CONF_ROOMS] = migrated_rooms
    if entry.version < 8:
        obsolete_keys = (
            "minimum_score",
            "soft_outdoor_threshold_c",
            "stability_minutes",
            "auto_comfort_temperature",
            "safety_bypass_quiet_hours",
            "debug_mode_enabled",
            "diagnostic_notification_level",
        )
        for container in (migrated_data, migrated_options):
            for key in obsolete_keys:
                container.pop(key, None)
            for key in _LEGACY_RUNTIME_KEYS + ("_runtime_state",):
                container.pop(key, None)
            rooms = container.get(CONF_ROOMS)
            if isinstance(rooms, list):
                migrated_rooms = []
                for raw_room in rooms:
                    room = dict(raw_room) if isinstance(raw_room, Mapping) else {}
                    room.pop("action_change_hold_minutes", None)
                    room.pop("action_lockout_minutes", None)
                    migrated_rooms.append(room)
                container[CONF_ROOMS] = migrated_rooms
        migrated_options.setdefault("cooldown_minutes", 30)
        migrated_options.setdefault("notification_enabled", True)
    _LOGGER.info(
        "Migrating VentWise config entry %s from version %s to %s",
        entry.entry_id,
        entry.version,
        _CONFIG_ENTRY_VERSION,
    )
    _LOGGER.debug(
        "VentWise config entry %s migration preserves %d option keys",
        entry.entry_id,
        len(migrated_data) + len(migrated_options),
    )
    if removed_room_automation_count:
        _LOGGER.warning(
            "Removed %d legacy room automation reference(s) from VentWise config "
            "entry %s. VentWise now exposes recommendations only; create any "
            "required Home Assistant automations from VentWise entities.",
            removed_room_automation_count,
            entry.entry_id,
        )
    if converted_macro_room_count:
        _LOGGER.info(
            "Converted %d legacy macro-room configuration(s) to regular rooms "
            "for VentWise config entry %s",
            converted_macro_room_count,
            entry.entry_id,
        )
    hass.config_entries.async_update_entry(
        entry,
        data=migrated_data,
        options=migrated_options,
        version=_CONFIG_ENTRY_VERSION,
    )
    if previous_version < 8:
        _remove_legacy_entity_registry_entries(hass, entry.entry_id)
    return True


def _remove_legacy_entity_registry_entries(hass: HomeAssistant, entry_id: str) -> None:
    """Remove entity IDs whose former domains no longer exist."""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    obsolete_suffixes = (
        "_recommendation_score",
        "_score",
        "_ventilation_score",
        "_core_recommendation",
        "_calculated_recommendation",
        "_debug_open_notification",
        "_debug_close_notification",
        "_recommendation_reason",
        "_recommendation_stability_window",
        "_automatic_comfort_temperature",
        "_forecast_temperature",
        "_outdoor_pressure",
        "_wind_gust",
        "_average_perceived_indoor_temperature",
        "_effective_comfort_temperature",
        "_suggested_comfort_temperature",
        "_outdoor_absolute_humidity",
        "_outdoor_humidity_ratio",
        "_outdoor_vapor_pressure",
        "_indoor_absolute_humidity",
        "_indoor_humidity_ratio",
        "_indoor_vapor_pressure",
        "_indoor_outdoor_humidity_difference",
        "_moisture_exchange_direction",
        "_perceived_indoor_temperature",
        "_notifications_currently_allowed",
        "_quiet_hours_active",
        "_notification_cooldown_active",
    )
    for item in tuple(registry.entities.values()):
        if item.config_entry_id == entry_id and item.unique_id.startswith(f"{entry_id}_") \
                and item.unique_id.endswith(obsolete_suffixes):
            registry.async_remove(item.entity_id)
    _LOGGER.warning(
        "VentWise upgraded to the current recommendation domain. Legacy score, "
        "diagnostic and perceived-temperature entities were removed; review automations "
        "that used those entity IDs."
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a config entry."""

    from homeassistant.const import Platform

    from .application.coordinator import VentWiseCoordinator

    try:
        coordinator = VentWiseCoordinator(
            hass,
            entry,
            {**entry.data, **entry.options},
        )
        hass.data.setdefault(DOMAIN, {})[entry.entry_id] = IntegrationRuntimeData(
            coordinator=coordinator
        )
        await coordinator.async_config_entry_first_refresh()
        await hass.config_entries.async_forward_entry_setups(
            entry,
            [
                Platform.BUTTON,
                Platform.SENSOR,
                Platform.NUMBER,
                Platform.SWITCH,
                Platform.TIME,
            ],
        )
    except Exception:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        _LOGGER.exception("Unable to set up VentWise")
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""

    from homeassistant.const import Platform

    unload_ok = await hass.config_entries.async_unload_platforms(
        entry,
        [
            Platform.BUTTON,
            Platform.SENSOR,
            Platform.NUMBER,
            Platform.SWITCH,
            Platform.TIME,
        ],
    )
    if unload_ok:
        domain_data = hass.data.get(DOMAIN, {})
        runtime_data = domain_data.pop(entry.entry_id, None)
        if runtime_data is not None:
            runtime_data.coordinator._remove_listeners()
            await runtime_data.coordinator.async_shutdown()
    else:
        _LOGGER.error("VentWise could not unload all platforms")
    return unload_ok
