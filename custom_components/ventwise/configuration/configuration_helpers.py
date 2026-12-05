"""Shared config flow helpers."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from dataclasses import dataclass
from uuid import uuid4
from typing import Sequence

try:
    import probatio as vol
except ModuleNotFoundError:  # Home Assistant versions before the probatio migration
    import voluptuous as vol
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from ..const import (
    CONF_COOLDOWN_MINUTES,
    CONF_AUTO_COMFORT_TEMPERATURE,
    CONF_CO2_ENABLED,
    CONF_CO2_ENTITY_ID,
    CONF_CO2_THRESHOLD_PPM,
    CONF_DIAGNOSTIC_NOTIFICATION_LEVEL,
    CONF_DEBUG_MODE_ENABLED,
    CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED,
    CONF_SAFETY_BYPASS_QUIET_HOURS,
    CONF_SAFETY_SEVERE_WEATHER_MODE,
    CONF_SAFETY_RAIN_SNOW_MODE,
    CONF_SAFETY_WIND_MODE,
    CONF_SAFETY_GUST_MODE,
    CONF_FORECAST_SAFETY_BUFFER_MINUTES,
    CONF_NOTIFICATION_DEVICE_ID,
    LAB_NOTIFICATION_ENTITY_ID,
    CONF_OUTDOOR_WEATHER_ENTITY_ID,
    CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
    CONF_OUTDOOR_HUMIDITY_UNIT,
    CONF_OUTDOOR_HUMIDITY_OVERRIDE,
    CONF_OUTDOOR_HUMIDITY_SOURCE,
    CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
    CONF_OUTDOOR_TEMPERATURE_UNIT,
    CONF_OUTDOOR_TEMPERATURE_OVERRIDE,
    CONF_OUTDOOR_TEMPERATURE_SOURCE,
    CONF_ROOM_ENABLED,
    CONF_ROOM_ID,
    CONF_ROOM_HUMIDITY_ENTITY_ID,
    CONF_ROOM_CO2_ENABLED,
    CONF_ROOM_CO2_ENTITY_ID,
    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS,
    CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS,
    CONF_ROOM_KIND,
    CONF_ROOM_NAME,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
    CONF_ROOM_ACTION_CHANGE_HOLD_MINUTES,
    CONF_ROOM_ACTION_LOCKOUT_MINUTES,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
    CONF_ROOM_TEMPERATURE_UNIT,
    CONF_ROOM_HUMIDITY_UNIT,
    CONF_ROOM_CO2_UNIT,
    CONF_ROOMS,
    CONF_SOFT_OUTDOOR_THRESHOLD_C,
    CONF_STABILITY_MINUTES,
    CONF_TARGET_HUMIDITY_PERCENT,
    CONF_TARGET_TEMPERATURE_C,
    CONF_TEMPERATURE_UNIT,
    CONF_WIND_SPEED_UNIT,
    CONF_WIND_SPEED_ENTITY_ID,
    CONF_OUTDOOR_WIND_SPEED_UNIT,
    CONF_WIND_SPEED_OVERRIDE,
    CONF_WIND_SPEED_SOURCE,
    DEFAULT_COOLDOWN_MINUTES,
    DEFAULT_CO2_THRESHOLD_PPM,
    DEFAULT_DIAGNOSTIC_NOTIFICATION_LEVEL,
    DEFAULT_DEBUG_MODE_ENABLED,
    DEFAULT_AUTO_COMFORT_TEMPERATURE,
    DEFAULT_ROOM_ACTION_CHANGE_HOLD_MINUTES,
    DEFAULT_ROOM_ACTION_LOCKOUT_MINUTES,
    DEFAULT_MINIMUM_SCORE,
    DEFAULT_SOFT_OUTDOOR_THRESHOLD_C,
    DEFAULT_STABILITY_MINUTES,
    DEFAULT_SAFETY_BYPASS_QUIET_HOURS,
    DEFAULT_SAFETY_SEVERE_WEATHER_MODE,
    DEFAULT_SAFETY_RAIN_SNOW_MODE,
    DEFAULT_SAFETY_WIND_MODE,
    DEFAULT_SAFETY_GUST_MODE,
    SAFETY_POLICY_MODES,
    DEFAULT_TARGET_TEMPERATURE_C,
    DEFAULT_TEMPERATURE_UNIT,
    DEFAULT_WIND_SPEED_UNIT,
    DIAGNOSTIC_NOTIFICATION_LEVEL_DIAGNOSTIC,
    DIAGNOSTIC_NOTIFICATION_LEVEL_ESSENTIAL,
    OUTDOOR_SOURCE_FORECAST,
    OUTDOOR_SOURCE_OVERRIDE,
)
from ..units import (
    CO2_UNITS,
    HUMIDITY_UNITS,
    TEMPERATURE_UNITS,
    WIND_SPEED_UNITS,
    temperature_from_celsius,
    temperature_to_celsius,
    temperature_unit,
    wind_speed_unit,
    canonical_unit,
    state_unit,
)
from ..application.notifications.service import notification_entity_ids_for_device_ids
from .limits import (
    MAX_CO2_THRESHOLD_PPM,
    MAX_DURATION_MINUTES,
    MAX_OUTDOOR_OVERRIDE_TEMPERATURE_C,
    MAX_TARGET_HUMIDITY_PERCENT,
    MAX_TARGET_TEMPERATURE_C,
    MIN_CO2_THRESHOLD_PPM,
    MIN_DURATION_MINUTES,
    MIN_OUTDOOR_OVERRIDE_TEMPERATURE_C,
    MIN_TARGET_HUMIDITY_PERCENT,
    MIN_TARGET_TEMPERATURE_C,
)

NUMERIC_ENTITY_DOMAINS = ["sensor", "input_number"]
SOURCE_OPTIONS = (OUTDOOR_SOURCE_FORECAST, OUTDOOR_SOURCE_OVERRIDE)
ROOM_KIND_LABELS: dict[str, dict[str, str]] = {
    "en": {"room": "Room"},
    "es": {"room": "Habitación"},
    "it": {"room": "Stanza"},
    "ru": {"room": "Комната"},
    "fr": {"room": "Pièce"},
    "de": {"room": "Zimmer"},
    "zh-hans": {"room": "房间"},
}
OUTDOOR_OVERRIDE_FIELDS: tuple[tuple[str, str, str], ...] = (
    (
        CONF_OUTDOOR_TEMPERATURE_OVERRIDE,
        CONF_OUTDOOR_TEMPERATURE_SOURCE,
        CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
    ),
    (
        CONF_OUTDOOR_HUMIDITY_OVERRIDE,
        CONF_OUTDOOR_HUMIDITY_SOURCE,
        CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
    ),
    (
        CONF_WIND_SPEED_OVERRIDE,
        CONF_WIND_SPEED_SOURCE,
        CONF_WIND_SPEED_ENTITY_ID,
    ),
)
OUTDOOR_UNIT_FIELDS = {
    CONF_OUTDOOR_TEMPERATURE_OVERRIDE: (CONF_OUTDOOR_TEMPERATURE_UNIT, TEMPERATURE_UNITS),
    CONF_OUTDOOR_HUMIDITY_OVERRIDE: (CONF_OUTDOOR_HUMIDITY_UNIT, HUMIDITY_UNITS),
    CONF_WIND_SPEED_OVERRIDE: (CONF_OUTDOOR_WIND_SPEED_UNIT, WIND_SPEED_UNITS),
}
OUTDOOR_MEASUREMENTS = {
    CONF_OUTDOOR_TEMPERATURE_OVERRIDE: "temperature",
    CONF_OUTDOOR_HUMIDITY_OVERRIDE: "humidity",
    CONF_WIND_SPEED_OVERRIDE: "wind_speed",
}


@dataclass(slots=True)
class ConfigValidationError(ValueError):
    """Validation error tied to a specific config field."""

    field: str
    message: str = "invalid_input"


def _notification_device_selector(hass) -> SelectSelector:
    """Return a selector containing only devices with notify entities.

    VentWise stores the selected ``notify.*`` entity ID. This stays valid if
    the Companion App recreates its device-registry entry.
    """

    return SelectSelector(
        SelectSelectorConfig(
            options=_notification_device_options(hass),
            multiple=True,
        )
    )


def _notification_device_defaults(
    defaults: Mapping[str, object], hass,
) -> list[str]:
    """Return saved notification devices which can still receive notifications."""

    configured_ids = _normalize_notification_device_ids(
        defaults.get(CONF_NOTIFICATION_DEVICE_ID)
    ) or []
    if hass is None:
        return configured_ids

    available_ids = {
        option["value"] for option in _notification_device_options(hass)
    }
    defaults: list[str] = []
    for target in configured_ids:
        if target in available_ids and target not in defaults:
            defaults.append(target)

    # Backward compatibility: older entries stored device IDs. Resolve them
    # to their current notify entity IDs and write the stable form on save.
    for entity_id in notification_entity_ids_for_device_ids(hass, configured_ids):
        if entity_id in available_ids and entity_id not in defaults:
            defaults.append(entity_id)
    return defaults


def _notification_device_options(hass) -> list[dict[str, str]]:
    """List notification entities, labelled with their registered device."""

    if hass is None:
        return []

    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    options: list[dict[str, str]] = []
    for entry in entity_registry.entities.values():
        if not entry.device_id or not entry.entity_id.startswith("notify."):
            continue
        device = device_registry.async_get(entry.device_id)
        if device is None:
            continue
        label = device.name_by_user or device.name or entry.device_id
        options.append({"value": entry.entity_id, "label": label})
    if getattr(hass, "data", {}).get("ventwise_lab_bootstrap") and not options:
        options.append(
            {
                "value": LAB_NOTIFICATION_ENTITY_ID,
                "label": "VentWise Lab notification device",
            }
        )
    return sorted(options, key=lambda option: option["label"].casefold())


def build_unit_schema(defaults: Mapping[str, object]) -> vol.Schema:
    """Create the independent unit preference step."""

    return vol.Schema(
        {
            vol.Required(CONF_TEMPERATURE_UNIT, default=temperature_unit(defaults.get(CONF_TEMPERATURE_UNIT))): SelectSelector(
                SelectSelectorConfig(options=list(TEMPERATURE_UNITS))
            ),
            vol.Required(CONF_WIND_SPEED_UNIT, default=wind_speed_unit(defaults.get(CONF_WIND_SPEED_UNIT))): SelectSelector(
                SelectSelectorConfig(options=list(WIND_SPEED_UNITS))
            ),
        }
    )


def build_config_schema(defaults: Mapping[str, object], hass=None, *, include_units: bool = True) -> vol.Schema:
    """Create the minimal setup schema."""

    selected_temperature_unit = temperature_unit(defaults.get(CONF_TEMPERATURE_UNIT))
    fields: dict[object, object] = {
            vol.Required(
                CONF_OUTDOOR_WEATHER_ENTITY_ID,
                default=defaults.get(CONF_OUTDOOR_WEATHER_ENTITY_ID),
            ): EntitySelector(EntitySelectorConfig(domain="weather")),
            vol.Required(
                CONF_TARGET_TEMPERATURE_C,
                default=temperature_from_celsius(
                    float(defaults.get(CONF_TARGET_TEMPERATURE_C, DEFAULT_TARGET_TEMPERATURE_C)),
                    selected_temperature_unit,
                ),
            ): vol.All(
                vol.Coerce(float),
                vol.Range(
                    min=temperature_from_celsius(MIN_TARGET_TEMPERATURE_C, selected_temperature_unit),
                    max=temperature_from_celsius(MAX_TARGET_TEMPERATURE_C, selected_temperature_unit),
                ),
            ),
            vol.Required(
                CONF_AUTO_COMFORT_TEMPERATURE,
                default=defaults.get(
                    CONF_AUTO_COMFORT_TEMPERATURE, DEFAULT_AUTO_COMFORT_TEMPERATURE
                ),
            ): cv.boolean,
            vol.Required(
                CONF_TARGET_HUMIDITY_PERCENT,
                default=defaults.get(CONF_TARGET_HUMIDITY_PERCENT, 50.0),
            ): vol.All(vol.Coerce(float), vol.Range(min=MIN_TARGET_HUMIDITY_PERCENT, max=MAX_TARGET_HUMIDITY_PERCENT)),
            vol.Required(
                CONF_STABILITY_MINUTES,
                default=defaults.get(CONF_STABILITY_MINUTES, DEFAULT_STABILITY_MINUTES),
            ): vol.All(vol.Coerce(int), vol.Range(min=MIN_DURATION_MINUTES, max=MAX_DURATION_MINUTES)),
            vol.Required(
                CONF_NOTIFICATION_DEVICE_ID,
                default=_notification_device_defaults(defaults, hass),
            ): _notification_device_selector(hass),
            vol.Required(
                CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED,
                default=defaults.get(CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED, False),
            ): cv.boolean,
            vol.Required(
                CONF_SAFETY_BYPASS_QUIET_HOURS,
                default=defaults.get(
                    CONF_SAFETY_BYPASS_QUIET_HOURS,
                    DEFAULT_SAFETY_BYPASS_QUIET_HOURS,
                ),
            ): cv.boolean,
            vol.Required(
                CONF_DIAGNOSTIC_NOTIFICATION_LEVEL,
                default=defaults.get(
                    CONF_DIAGNOSTIC_NOTIFICATION_LEVEL,
                    DEFAULT_DIAGNOSTIC_NOTIFICATION_LEVEL,
                ),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[
                        DIAGNOSTIC_NOTIFICATION_LEVEL_ESSENTIAL,
                        DIAGNOSTIC_NOTIFICATION_LEVEL_DIAGNOSTIC,
                    ]
                )
            ),
            vol.Required(
                CONF_DEBUG_MODE_ENABLED,
                default=defaults.get(CONF_DEBUG_MODE_ENABLED, DEFAULT_DEBUG_MODE_ENABLED),
            ): cv.boolean,
            vol.Required(
                CONF_CO2_THRESHOLD_PPM,
                default=defaults.get(CONF_CO2_THRESHOLD_PPM, DEFAULT_CO2_THRESHOLD_PPM),
            ): vol.All(vol.Coerce(float), vol.Range(min=MIN_CO2_THRESHOLD_PPM, max=MAX_CO2_THRESHOLD_PPM)),
    }
    if include_units:
        fields = {**build_unit_schema(defaults).schema, **fields}
    return vol.Schema(fields)


def build_outdoor_source_schema(defaults: Mapping[str, object]) -> vol.Schema:
    """Create the outdoor override checkbox schema."""

    return vol.Schema(
        {
            vol.Required(
                CONF_OUTDOOR_TEMPERATURE_OVERRIDE,
                default=_default_outdoor_override(
                    defaults,
                    CONF_OUTDOOR_TEMPERATURE_OVERRIDE,
                    CONF_OUTDOOR_TEMPERATURE_SOURCE,
                    CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
                ),
            ): cv.boolean,
            vol.Required(
                CONF_OUTDOOR_HUMIDITY_OVERRIDE,
                default=_default_outdoor_override(
                    defaults,
                    CONF_OUTDOOR_HUMIDITY_OVERRIDE,
                    CONF_OUTDOOR_HUMIDITY_SOURCE,
                    CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
                ),
            ): cv.boolean,
            vol.Required(
                CONF_WIND_SPEED_OVERRIDE,
                default=_default_outdoor_override(
                    defaults,
                    CONF_WIND_SPEED_OVERRIDE,
                    CONF_WIND_SPEED_SOURCE,
                    CONF_WIND_SPEED_ENTITY_ID,
                ),
            ): cv.boolean,
        }
    )


def _detected_source_unit(hass, entity_id: object, measurement: str) -> str | None:
    """Return a supported unit declared by a selected Home Assistant entity."""
    if hass is None or not entity_id:
        return None
    state = hass.states.get(str(entity_id))
    if state is None:
        return None
    declared = state_unit(state, "", measurement)
    try:
        return canonical_unit(measurement, declared)
    except ValueError:
        return None


def _display_source_unit(unit: str | None) -> str:
    """Return a user-facing source-unit label without hiding raw metadata."""
    if unit == "ratio":
        return "ratio (0–1)"
    return unit or "missing or unsupported"


def source_unit_summary(
    sources: tuple[tuple[str, object, str], ...], hass=None
) -> str:
    """Summarize detected source units for the unit-confirmation step."""
    return "; ".join(
        f"{label}: {_display_source_unit(_detected_source_unit(hass, entity_id, measurement))}"
        for label, entity_id, measurement in sources
        if entity_id
    ) or "no sensors selected"


def outdoor_source_unit_summary(defaults: Mapping[str, object], hass=None) -> str:
    """Summarize the units of enabled manual outdoor sources."""
    sources = (
        ("temperature", defaults.get(CONF_OUTDOOR_TEMPERATURE_ENTITY_ID), "temperature", CONF_OUTDOOR_TEMPERATURE_OVERRIDE),
        ("humidity", defaults.get(CONF_OUTDOOR_HUMIDITY_ENTITY_ID), "humidity", CONF_OUTDOOR_HUMIDITY_OVERRIDE),
        ("wind speed", defaults.get(CONF_WIND_SPEED_ENTITY_ID), "wind_speed", CONF_WIND_SPEED_OVERRIDE),
    )
    return source_unit_summary(
        tuple((label, entity_id, measurement) for label, entity_id, measurement, enabled in sources if defaults.get(enabled)),
        hass,
    )


def _unit_selector_field(
    field: str,
    units: tuple[str, ...],
    default: str | None,
) -> tuple[object, object]:
    """Build a required source-unit selector with an optional default."""
    key = vol.Required(field, default=default) if default else vol.Required(field)
    return key, SelectSelector(SelectSelectorConfig(options=list(units)))


def build_room_unit_schema(room: Mapping[str, object], hass=None) -> vol.Schema:
    """Create the explicit unit confirmation step for room source entities."""
    fields: dict[object, object] = {}
    temperature_default = room.get(CONF_ROOM_TEMPERATURE_UNIT) or _detected_source_unit(
        hass, room.get(CONF_ROOM_TEMPERATURE_ENTITY_ID), "temperature"
    )
    key, selector = _unit_selector_field(
        CONF_ROOM_TEMPERATURE_UNIT, TEMPERATURE_UNITS, temperature_default
    )
    fields[key] = selector
    if room.get(CONF_ROOM_HUMIDITY_ENTITY_ID):
        humidity_default = room.get(CONF_ROOM_HUMIDITY_UNIT) or _detected_source_unit(
            hass, room.get(CONF_ROOM_HUMIDITY_ENTITY_ID), "humidity"
        )
        key, selector = _unit_selector_field(CONF_ROOM_HUMIDITY_UNIT, HUMIDITY_UNITS, humidity_default)
        fields[key] = selector
    if room.get(CONF_ROOM_CO2_ENTITY_ID):
        co2_default = room.get(CONF_ROOM_CO2_UNIT) or _detected_source_unit(
            hass, room.get(CONF_ROOM_CO2_ENTITY_ID), "co2"
        )
        key, selector = _unit_selector_field(CONF_ROOM_CO2_UNIT, CO2_UNITS, co2_default)
        fields[key] = selector
    return vol.Schema(fields)


def build_outdoor_override_schema(defaults: Mapping[str, object], hass=None) -> vol.Schema:
    """Create the schema for the manual outdoor data step."""

    fields: dict[object, object] = {}
    for override_field, source_field, entity_field in OUTDOOR_OVERRIDE_FIELDS:
        if not _default_outdoor_override(defaults, override_field, source_field, entity_field):
            continue
        fields.update(
            _optional_selector_field(
                entity_field,
                EntitySelector(EntitySelectorConfig(domain=NUMERIC_ENTITY_DOMAINS)),
                defaults.get(entity_field),
            )
        )
        unit_field, units = OUTDOOR_UNIT_FIELDS[override_field]
        measurement = {
            CONF_OUTDOOR_TEMPERATURE_UNIT: "temperature",
            CONF_OUTDOOR_HUMIDITY_UNIT: "humidity",
            CONF_OUTDOOR_WIND_SPEED_UNIT: "wind_speed",
        }[unit_field]
        detected = defaults.get(unit_field) or _detected_source_unit(
            hass, defaults.get(entity_field), measurement
        )
        key, selector = _unit_selector_field(unit_field, units, detected)
        fields[key] = selector
    return vol.Schema(fields)


def build_basic_options_schema(defaults: Mapping[str, object], hass=None) -> vol.Schema:
    """Create the user-facing basic options schema."""

    return vol.Schema(
        {
            vol.Required(
                CONF_OUTDOOR_WEATHER_ENTITY_ID,
                default=defaults.get(CONF_OUTDOOR_WEATHER_ENTITY_ID),
            ): EntitySelector(EntitySelectorConfig(domain="weather")),
            vol.Required(
                CONF_NOTIFICATION_DEVICE_ID,
                default=_notification_device_defaults(defaults, hass),
            ): _notification_device_selector(hass),
        }
    )


def build_advanced_options_schema(defaults: Mapping[str, object]) -> vol.Schema:
    """Create the advanced settings schema."""

    selected_temperature_unit = temperature_unit(defaults.get(CONF_TEMPERATURE_UNIT))
    return vol.Schema(
        {
            vol.Required(
                CONF_AUTO_COMFORT_TEMPERATURE,
                default=defaults.get(
                    CONF_AUTO_COMFORT_TEMPERATURE, DEFAULT_AUTO_COMFORT_TEMPERATURE
                ),
            ): cv.boolean,
            vol.Required(
                CONF_SOFT_OUTDOOR_THRESHOLD_C,
                default=temperature_from_celsius(float(defaults.get(
                    CONF_SOFT_OUTDOOR_THRESHOLD_C, DEFAULT_SOFT_OUTDOOR_THRESHOLD_C
                )), selected_temperature_unit),
            ): vol.All(
                vol.Coerce(float),
                vol.Range(
                    min=temperature_from_celsius(MIN_OUTDOOR_OVERRIDE_TEMPERATURE_C, selected_temperature_unit),
                    max=temperature_from_celsius(MAX_OUTDOOR_OVERRIDE_TEMPERATURE_C, selected_temperature_unit),
                ),
            ),
            vol.Required(
                CONF_COOLDOWN_MINUTES,
                default=defaults.get(CONF_COOLDOWN_MINUTES, DEFAULT_COOLDOWN_MINUTES),
            ): vol.All(vol.Coerce(int), vol.Range(min=MIN_DURATION_MINUTES, max=MAX_DURATION_MINUTES)),
        }
    )


def build_settings_schema(defaults: Mapping[str, object], hass=None) -> vol.Schema:
    """Create the single-screen schema for everyday VentWise settings."""

    fields = dict(build_config_schema(defaults, hass, include_units=False).schema)
    fields.update(build_advanced_options_schema(defaults).schema)
    fields.update(build_outdoor_source_schema(defaults).schema)
    for _, _, entity_field in OUTDOOR_OVERRIDE_FIELDS:
        fields.update(
            _optional_selector_field(
                entity_field,
                EntitySelector(EntitySelectorConfig(domain=NUMERIC_ENTITY_DOMAINS)),
                defaults.get(entity_field),
            )
        )
    return vol.Schema(fields)


def _schema_field_name(key: object) -> str:
    return str(getattr(key, "schema", key))


def _select_schema_fields(schema: vol.Schema, names: set[str]) -> dict[object, object]:
    return {
        key: value
        for key, value in schema.schema.items()
        if _schema_field_name(key) in names
    }


COMFORT_FIELDS = {
    CONF_TARGET_TEMPERATURE_C,
    CONF_AUTO_COMFORT_TEMPERATURE,
    CONF_TARGET_HUMIDITY_PERCENT,
    CONF_STABILITY_MINUTES,
    CONF_SOFT_OUTDOOR_THRESHOLD_C,
    CONF_CO2_ENABLED,
    CONF_CO2_ENTITY_ID,
    CONF_CO2_THRESHOLD_PPM,
}
NOTIFICATION_FIELDS = {
    CONF_NOTIFICATION_DEVICE_ID,
    CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED,
    CONF_DIAGNOSTIC_NOTIFICATION_LEVEL,
    CONF_DEBUG_MODE_ENABLED,
    CONF_SAFETY_BYPASS_QUIET_HOURS,
    CONF_COOLDOWN_MINUTES,
}
OVERRIDE_FIELDS = {
    CONF_OUTDOOR_WEATHER_ENTITY_ID,
    CONF_OUTDOOR_TEMPERATURE_OVERRIDE,
    CONF_OUTDOOR_HUMIDITY_OVERRIDE,
    CONF_WIND_SPEED_OVERRIDE,
    CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
    CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
    CONF_WIND_SPEED_ENTITY_ID,
    CONF_OUTDOOR_TEMPERATURE_UNIT,
    CONF_OUTDOOR_HUMIDITY_UNIT,
    CONF_OUTDOOR_WIND_SPEED_UNIT,
}


def build_comfort_schema(defaults: Mapping[str, object], hass=None) -> vol.Schema:
    fields = {
        **build_config_schema(defaults, hass, include_units=False).schema,
        **build_advanced_options_schema(defaults).schema,
    }
    fields[vol.Required(CONF_CO2_ENABLED, default=defaults.get(CONF_CO2_ENABLED, False))] = cv.boolean
    fields.update(
        _optional_selector_field(
            CONF_CO2_ENTITY_ID,
            EntitySelector(EntitySelectorConfig(domain=NUMERIC_ENTITY_DOMAINS)),
            defaults.get(CONF_CO2_ENTITY_ID),
        )
    )
    return vol.Schema(_select_schema_fields(vol.Schema(fields), COMFORT_FIELDS))


def build_notification_schema(defaults: Mapping[str, object], hass=None) -> vol.Schema:
    fields = {
        **build_config_schema(defaults, hass, include_units=False).schema,
        **build_advanced_options_schema(defaults).schema,
    }
    return vol.Schema(_select_schema_fields(vol.Schema(fields), NOTIFICATION_FIELDS))


def build_safety_schema(defaults: Mapping[str, object]) -> vol.Schema:
    """Create the global outdoor-safety policy options."""

    fields = (
        (CONF_SAFETY_SEVERE_WEATHER_MODE, DEFAULT_SAFETY_SEVERE_WEATHER_MODE),
        (CONF_SAFETY_RAIN_SNOW_MODE, DEFAULT_SAFETY_RAIN_SNOW_MODE),
        (CONF_SAFETY_WIND_MODE, DEFAULT_SAFETY_WIND_MODE),
        (CONF_SAFETY_GUST_MODE, DEFAULT_SAFETY_GUST_MODE),
    )
    fields_schema = {
        vol.Required(field, default=defaults.get(field, default)): SelectSelector(
            SelectSelectorConfig(options=list(SAFETY_POLICY_MODES))
        )
        for field, default in fields
    }
    buffer_minutes = defaults.get(CONF_FORECAST_SAFETY_BUFFER_MINUTES)
    if buffer_minutes is None:
        fields_schema[vol.Optional(CONF_FORECAST_SAFETY_BUFFER_MINUTES)] = vol.All(
            vol.Coerce(int), vol.Range(min=0, max=MAX_DURATION_MINUTES)
        )
    else:
        fields_schema[
            vol.Required(CONF_FORECAST_SAFETY_BUFFER_MINUTES, default=buffer_minutes)
        ] = vol.All(
            vol.Coerce(int), vol.Range(min=0, max=MAX_DURATION_MINUTES)
        )
    return vol.Schema(fields_schema)


def build_override_schema(defaults: Mapping[str, object], hass=None) -> vol.Schema:
    fields = {
        **build_config_schema(defaults, hass, include_units=False).schema,
        **build_outdoor_source_schema(defaults).schema,
    }
    for _, _, entity_field in OUTDOOR_OVERRIDE_FIELDS:
        fields.update(
            _optional_selector_field(
                entity_field,
                EntitySelector(EntitySelectorConfig(domain=NUMERIC_ENTITY_DOMAINS)),
                defaults.get(entity_field),
            )
        )
    fields.update(build_outdoor_override_schema(defaults, hass).schema)
    return vol.Schema(_select_schema_fields(vol.Schema(fields), OVERRIDE_FIELDS))


def build_room_schema(
    defaults: Mapping[str, object],
    room_number: int,
    room_kind: str,
    language: str | None = None,
) -> vol.Schema:
    """Create the schema for a room definition."""

    friendly_default = _localized_room_default(room_kind, room_number, language)
    return vol.Schema(
        {
            vol.Required(
                CONF_ROOM_ENABLED,
                default=defaults.get(CONF_ROOM_ENABLED, True),
            ): cv.boolean,
            vol.Required(
                CONF_ROOM_NAME,
                default=defaults.get(CONF_ROOM_NAME, friendly_default),
            ): cv.string,
            vol.Required(
                CONF_ROOM_TEMPERATURE_ENTITY_ID,
                default=defaults.get(CONF_ROOM_TEMPERATURE_ENTITY_ID),
            ): EntitySelector(EntitySelectorConfig(domain=NUMERIC_ENTITY_DOMAINS)),
            **_optional_selector_field(
                CONF_ROOM_HUMIDITY_ENTITY_ID,
                EntitySelector(EntitySelectorConfig(domain=NUMERIC_ENTITY_DOMAINS)),
                defaults.get(CONF_ROOM_HUMIDITY_ENTITY_ID),
            ),
            **_optional_selector_field(
                CONF_ROOM_CO2_ENTITY_ID,
                EntitySelector(EntitySelectorConfig(domain=NUMERIC_ENTITY_DOMAINS)),
                defaults.get(CONF_ROOM_CO2_ENTITY_ID),
            ),
            vol.Required(
                CONF_ROOM_CO2_ENABLED,
                default=_default_room_co2_enabled(defaults),
            ): cv.boolean,
            vol.Required(
                CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
                default=_default_room_override_enabled(
                    defaults,
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
                ),
            ): cv.boolean,
            **_optional_numeric_field(
                CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
                defaults.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C),
            ),
            vol.Required(
                CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
                default=_default_room_override_enabled(
                    defaults,
                    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
                    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
                ),
            ): cv.boolean,
            **_optional_numeric_field(
                CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
                defaults.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE),
                minimum=MIN_TARGET_HUMIDITY_PERCENT,
                maximum=MAX_TARGET_HUMIDITY_PERCENT,
            ),
            vol.Optional(
                CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS,
                default=_default_entity_id_list(
                    defaults.get(CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS)
                ),
            ): EntitySelector(
                EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            vol.Optional(
                CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS,
                default=_default_entity_id_list(
                    defaults.get(CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS)
                ),
            ): EntitySelector(
                EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            vol.Required(
                CONF_ROOM_ACTION_CHANGE_HOLD_MINUTES,
                default=defaults.get(
                    CONF_ROOM_ACTION_CHANGE_HOLD_MINUTES,
                    DEFAULT_ROOM_ACTION_CHANGE_HOLD_MINUTES,
                ),
            ): vol.All(vol.Coerce(int), vol.Range(min=MIN_DURATION_MINUTES, max=MAX_DURATION_MINUTES)),
            vol.Required(
                CONF_ROOM_ACTION_LOCKOUT_MINUTES,
                default=defaults.get(
                    CONF_ROOM_ACTION_LOCKOUT_MINUTES,
                    DEFAULT_ROOM_ACTION_LOCKOUT_MINUTES,
                ),
            ): vol.All(vol.Coerce(int), vol.Range(min=MIN_DURATION_MINUTES, max=MAX_DURATION_MINUTES)),
        }
    )


def normalize_basic_config(user_input: Mapping[str, object]) -> dict[str, object]:
    """Normalize minimal setup data."""

    data = dict(user_input)
    data[CONF_TEMPERATURE_UNIT] = temperature_unit(data.get(CONF_TEMPERATURE_UNIT))
    data[CONF_WIND_SPEED_UNIT] = wind_speed_unit(data.get(CONF_WIND_SPEED_UNIT))
    data[CONF_OUTDOOR_WEATHER_ENTITY_ID] = _normalize_required_entity_id(
        data.get(CONF_OUTDOOR_WEATHER_ENTITY_ID), CONF_OUTDOOR_WEATHER_ENTITY_ID, "weather"
    )
    if CONF_TARGET_TEMPERATURE_C in data:
        value_c = temperature_to_celsius(float(data.get(CONF_TARGET_TEMPERATURE_C)), data[CONF_TEMPERATURE_UNIT])
        data[CONF_TARGET_TEMPERATURE_C] = _normalize_float(value_c, CONF_TARGET_TEMPERATURE_C, MIN_TARGET_TEMPERATURE_C, MAX_TARGET_TEMPERATURE_C)
    data[CONF_AUTO_COMFORT_TEMPERATURE] = _normalize_bool(
        data.get(CONF_AUTO_COMFORT_TEMPERATURE),
        CONF_AUTO_COMFORT_TEMPERATURE,
        default=DEFAULT_AUTO_COMFORT_TEMPERATURE,
    )
    if CONF_TARGET_HUMIDITY_PERCENT in data:
        data[CONF_TARGET_HUMIDITY_PERCENT] = _normalize_float(
            data.get(CONF_TARGET_HUMIDITY_PERCENT),
            CONF_TARGET_HUMIDITY_PERCENT,
            MIN_TARGET_HUMIDITY_PERCENT,
            MAX_TARGET_HUMIDITY_PERCENT,
        )
    if CONF_STABILITY_MINUTES in data:
        data[CONF_STABILITY_MINUTES] = _normalize_int(
            data.get(CONF_STABILITY_MINUTES),
            CONF_STABILITY_MINUTES,
            MIN_DURATION_MINUTES,
            MAX_DURATION_MINUTES,
        )
    notification_device_ids = _normalize_notification_device_ids(
        data.get(CONF_NOTIFICATION_DEVICE_ID)
    )
    data[CONF_NOTIFICATION_DEVICE_ID] = notification_device_ids
    data[CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED] = _normalize_bool(
        data.get(CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED),
        CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED,
        default=False,
    )
    data[CONF_SAFETY_BYPASS_QUIET_HOURS] = _normalize_bool(
        data.get(CONF_SAFETY_BYPASS_QUIET_HOURS),
        CONF_SAFETY_BYPASS_QUIET_HOURS,
        default=DEFAULT_SAFETY_BYPASS_QUIET_HOURS,
    )
    level = data.get(
        CONF_DIAGNOSTIC_NOTIFICATION_LEVEL,
        DEFAULT_DIAGNOSTIC_NOTIFICATION_LEVEL,
    )
    if level not in {
        DIAGNOSTIC_NOTIFICATION_LEVEL_ESSENTIAL,
        DIAGNOSTIC_NOTIFICATION_LEVEL_DIAGNOSTIC,
    }:
        raise ConfigValidationError(CONF_DIAGNOSTIC_NOTIFICATION_LEVEL)
    data[CONF_DIAGNOSTIC_NOTIFICATION_LEVEL] = level
    data[CONF_DEBUG_MODE_ENABLED] = _normalize_bool(
        data.get(CONF_DEBUG_MODE_ENABLED),
        CONF_DEBUG_MODE_ENABLED,
        default=DEFAULT_DEBUG_MODE_ENABLED,
    )
    data[CONF_CO2_ENABLED] = _normalize_bool(
        data.get(CONF_CO2_ENABLED), CONF_CO2_ENABLED, default=False
    )
    _normalize_optional_entities(data, CONF_CO2_ENTITY_ID)
    _normalize_optional_entity_ids(data, CONF_CO2_ENTITY_ID, domains=NUMERIC_ENTITY_DOMAINS)
    data[CONF_CO2_THRESHOLD_PPM] = _normalize_float(
        data.get(CONF_CO2_THRESHOLD_PPM, DEFAULT_CO2_THRESHOLD_PPM),
        CONF_CO2_THRESHOLD_PPM,
        MIN_CO2_THRESHOLD_PPM,
        MAX_CO2_THRESHOLD_PPM,
    )
    return data


def normalize_unit_config(user_input: Mapping[str, object]) -> dict[str, object]:
    """Validate preferences without reinterpreting numeric configuration."""

    return {
        CONF_TEMPERATURE_UNIT: temperature_unit(user_input.get(CONF_TEMPERATURE_UNIT)),
        CONF_WIND_SPEED_UNIT: wind_speed_unit(user_input.get(CONF_WIND_SPEED_UNIT)),
    }


def normalize_outdoor_source_config(user_input: Mapping[str, object]) -> dict[str, object]:
    """Normalize the outdoor override checkbox selection."""

    data = dict(user_input)
    for override_field, source_field, entity_field in OUTDOOR_OVERRIDE_FIELDS:
        override = _normalize_outdoor_override(data.get(override_field), override_field)
        data[override_field] = override
        if not override:
            data[entity_field] = None
            data[source_field] = OUTDOOR_SOURCE_FORECAST
            data[OUTDOOR_UNIT_FIELDS[override_field][0]] = None
            continue
        data[source_field] = OUTDOOR_SOURCE_OVERRIDE
        unit_field, _ = OUTDOOR_UNIT_FIELDS[override_field]
        data[unit_field] = _normalize_optional_unit(
            data.get(unit_field), unit_field, OUTDOOR_MEASUREMENTS[override_field]
        )
    return data


def normalize_outdoor_override_config(
    user_input: Mapping[str, object],
    defaults: Mapping[str, object],
) -> dict[str, object]:
    """Normalize the manual outdoor measurement step."""

    data = dict(defaults)
    data.update(user_input)
    for override_field, source_field, entity_field in OUTDOOR_OVERRIDE_FIELDS:
        override = _default_outdoor_override(data, override_field, source_field, entity_field)
        data[override_field] = override
        if not override:
            data[entity_field] = None
            data[source_field] = OUTDOOR_SOURCE_FORECAST
            data[OUTDOOR_UNIT_FIELDS[override_field][0]] = None
            continue
        if entity_field not in user_input:
            data[entity_field] = None
        data[entity_field] = _normalize_required_entity_id(
            data.get(entity_field),
            entity_field,
            domains=NUMERIC_ENTITY_DOMAINS,
        )
        data[source_field] = OUTDOOR_SOURCE_OVERRIDE
        unit_field, _ = OUTDOOR_UNIT_FIELDS[override_field]
        data[unit_field] = _normalize_optional_unit(
            data.get(unit_field), unit_field, OUTDOOR_MEASUREMENTS[override_field]
        )
        if data[unit_field] is None:
            raise ConfigValidationError(unit_field, "required_unit")
    return data


def normalize_advanced_config(user_input: Mapping[str, object]) -> dict[str, object]:
    """Normalize advanced flow data for storage."""

    data = dict(user_input)
    data[CONF_AUTO_COMFORT_TEMPERATURE] = _normalize_bool(
        data.get(CONF_AUTO_COMFORT_TEMPERATURE),
        CONF_AUTO_COMFORT_TEMPERATURE,
        default=DEFAULT_AUTO_COMFORT_TEMPERATURE,
    )
    selected_temperature_unit = temperature_unit(data.get(CONF_TEMPERATURE_UNIT))
    data[CONF_SOFT_OUTDOOR_THRESHOLD_C] = _normalize_float(
        temperature_to_celsius(float(data.get(CONF_SOFT_OUTDOOR_THRESHOLD_C)), selected_temperature_unit),
        CONF_SOFT_OUTDOOR_THRESHOLD_C, MIN_OUTDOOR_OVERRIDE_TEMPERATURE_C, MAX_OUTDOOR_OVERRIDE_TEMPERATURE_C,
    )
    data[CONF_COOLDOWN_MINUTES] = _normalize_int(
        data.get(CONF_COOLDOWN_MINUTES),
        CONF_COOLDOWN_MINUTES,
        MIN_DURATION_MINUTES,
        MAX_DURATION_MINUTES,
    )
    _normalize_optional_entities(
        data,
        CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
        CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
        CONF_WIND_SPEED_ENTITY_ID,
    )
    _normalize_optional_entity_ids(
        data,
        CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
        CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
        CONF_WIND_SPEED_ENTITY_ID,
        domains=NUMERIC_ENTITY_DOMAINS,
    )
    if CONF_STABILITY_MINUTES in data:
        data[CONF_STABILITY_MINUTES] = _normalize_int(
            data.get(CONF_STABILITY_MINUTES),
            CONF_STABILITY_MINUTES,
            MIN_DURATION_MINUTES,
            MAX_DURATION_MINUTES,
        )
    return data


def normalize_settings_config(
    user_input: Mapping[str, object],
    defaults: Mapping[str, object],
) -> dict[str, object]:
    """Normalize every field shown in the single-screen options form."""

    data = dict(defaults)
    data.update(normalize_basic_config({**defaults, **user_input}))
    data.update(normalize_advanced_config(user_input))
    data.update(normalize_outdoor_source_config(user_input))
    for _, _, entity_field in OUTDOOR_OVERRIDE_FIELDS:
        if entity_field not in user_input:
            data[entity_field] = None
    data = normalize_outdoor_override_config(data, data)
    return data


def normalize_comfort_config(
    user_input: Mapping[str, object], defaults: Mapping[str, object]
) -> dict[str, object]:
    data = dict(defaults)
    data.update(user_input)
    selected_unit = temperature_unit(defaults.get(CONF_TEMPERATURE_UNIT))
    return {
        CONF_TARGET_TEMPERATURE_C: _normalize_float(
            temperature_to_celsius(float(data.get(CONF_TARGET_TEMPERATURE_C)), selected_unit),
            CONF_TARGET_TEMPERATURE_C,
            MIN_TARGET_TEMPERATURE_C,
            MAX_TARGET_TEMPERATURE_C,
        ),
        CONF_AUTO_COMFORT_TEMPERATURE: _normalize_bool(
            data.get(CONF_AUTO_COMFORT_TEMPERATURE),
            CONF_AUTO_COMFORT_TEMPERATURE,
            default=DEFAULT_AUTO_COMFORT_TEMPERATURE,
        ),
        CONF_TARGET_HUMIDITY_PERCENT: _normalize_float(
            data.get(CONF_TARGET_HUMIDITY_PERCENT),
            CONF_TARGET_HUMIDITY_PERCENT,
            MIN_TARGET_HUMIDITY_PERCENT,
            MAX_TARGET_HUMIDITY_PERCENT,
        ),
        CONF_STABILITY_MINUTES: _normalize_int(
            data.get(CONF_STABILITY_MINUTES), CONF_STABILITY_MINUTES, MIN_DURATION_MINUTES, MAX_DURATION_MINUTES
        ),
        CONF_SOFT_OUTDOOR_THRESHOLD_C: _normalize_float(
            temperature_to_celsius(
                float(data.get(CONF_SOFT_OUTDOOR_THRESHOLD_C)), selected_unit
            ),
            CONF_SOFT_OUTDOOR_THRESHOLD_C,
            MIN_OUTDOOR_OVERRIDE_TEMPERATURE_C,
            MAX_OUTDOOR_OVERRIDE_TEMPERATURE_C,
        ),
        CONF_CO2_ENABLED: _normalize_bool(
            data.get(CONF_CO2_ENABLED), CONF_CO2_ENABLED, default=False
        ),
        CONF_CO2_THRESHOLD_PPM: _normalize_float(
            data.get(CONF_CO2_THRESHOLD_PPM, DEFAULT_CO2_THRESHOLD_PPM),
            CONF_CO2_THRESHOLD_PPM,
            MIN_CO2_THRESHOLD_PPM,
            MAX_CO2_THRESHOLD_PPM,
        ),
    } | _normalized_optional_co2(data)


def _normalized_optional_co2(data: Mapping[str, object]) -> dict[str, object]:
    result = dict(data)
    _normalize_optional_entities(result, CONF_CO2_ENTITY_ID)
    _normalize_optional_entity_ids(result, CONF_CO2_ENTITY_ID, domains=NUMERIC_ENTITY_DOMAINS)
    return {CONF_CO2_ENTITY_ID: result.get(CONF_CO2_ENTITY_ID)}


def normalize_notification_config(
    user_input: Mapping[str, object], defaults: Mapping[str, object]
) -> dict[str, object]:
    data = dict(defaults)
    data.update(user_input)
    level = data.get(
        CONF_DIAGNOSTIC_NOTIFICATION_LEVEL, DEFAULT_DIAGNOSTIC_NOTIFICATION_LEVEL
    )
    if level not in {
        DIAGNOSTIC_NOTIFICATION_LEVEL_ESSENTIAL,
        DIAGNOSTIC_NOTIFICATION_LEVEL_DIAGNOSTIC,
    }:
        raise ConfigValidationError(CONF_DIAGNOSTIC_NOTIFICATION_LEVEL)
    return {
        CONF_NOTIFICATION_DEVICE_ID: _normalize_notification_device_ids(
            data.get(CONF_NOTIFICATION_DEVICE_ID)
        ),
        CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED: _normalize_bool(
            data.get(CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED),
            CONF_HOME_ASSISTANT_NOTIFICATION_ENABLED,
            default=False,
        ),
        CONF_DIAGNOSTIC_NOTIFICATION_LEVEL: level,
        CONF_DEBUG_MODE_ENABLED: _normalize_bool(
            data.get(CONF_DEBUG_MODE_ENABLED),
            CONF_DEBUG_MODE_ENABLED,
            default=DEFAULT_DEBUG_MODE_ENABLED,
        ),
        CONF_SAFETY_BYPASS_QUIET_HOURS: _normalize_bool(
            data.get(CONF_SAFETY_BYPASS_QUIET_HOURS),
            CONF_SAFETY_BYPASS_QUIET_HOURS,
            default=DEFAULT_SAFETY_BYPASS_QUIET_HOURS,
        ),
        CONF_COOLDOWN_MINUTES: _normalize_int(
            data.get(CONF_COOLDOWN_MINUTES, DEFAULT_COOLDOWN_MINUTES),
            CONF_COOLDOWN_MINUTES,
            0,
            MAX_DURATION_MINUTES,
        ),
    }


def normalize_safety_config(
    user_input: Mapping[str, object], defaults: Mapping[str, object]
) -> dict[str, object]:
    """Validate safety modes and the optional forecast safety buffer."""

    fields = (
        (CONF_SAFETY_SEVERE_WEATHER_MODE, DEFAULT_SAFETY_SEVERE_WEATHER_MODE),
        (CONF_SAFETY_RAIN_SNOW_MODE, DEFAULT_SAFETY_RAIN_SNOW_MODE),
        (CONF_SAFETY_WIND_MODE, DEFAULT_SAFETY_WIND_MODE),
        (CONF_SAFETY_GUST_MODE, DEFAULT_SAFETY_GUST_MODE),
    )
    data = dict(defaults)
    data.update(user_input)
    normalized: dict[str, object] = {}
    for field, default in fields:
        value = data.get(field, default)
        if value not in SAFETY_POLICY_MODES:
            raise ConfigValidationError(field)
        normalized[field] = value
    buffer_minutes = data.get(CONF_FORECAST_SAFETY_BUFFER_MINUTES)
    if buffer_minutes is not None:
        normalized[CONF_FORECAST_SAFETY_BUFFER_MINUTES] = _normalize_int(
            buffer_minutes,
            CONF_FORECAST_SAFETY_BUFFER_MINUTES,
            0,
            MAX_DURATION_MINUTES,
        )
    return normalized


def normalize_override_config(
    user_input: Mapping[str, object], defaults: Mapping[str, object]
) -> dict[str, object]:
    data = dict(defaults)
    data.update(user_input)
    data[CONF_OUTDOOR_WEATHER_ENTITY_ID] = _normalize_required_entity_id(
        data.get(CONF_OUTDOOR_WEATHER_ENTITY_ID), CONF_OUTDOOR_WEATHER_ENTITY_ID, "weather"
    )
    normalized = normalize_outdoor_source_config(data)
    normalized = normalize_outdoor_override_config(normalized, normalized)
    return {
        key: normalized.get(key)
        for key in OVERRIDE_FIELDS
        if key in normalized
    }


def normalize_room_config(user_input: Mapping[str, object], room_kind: str) -> dict[str, object]:
    """Normalize room flow data for storage."""

    data = dict(user_input)
    data[CONF_ROOM_ID] = _normalize_room_id(data.get(CONF_ROOM_ID))
    data[CONF_ROOM_KIND] = _normalize_room_kind(room_kind)
    data[CONF_ROOM_ENABLED] = _normalize_bool(data.get(CONF_ROOM_ENABLED), CONF_ROOM_ENABLED, default=True)
    data[CONF_ROOM_NAME] = str(data[CONF_ROOM_NAME]).strip()
    if not data[CONF_ROOM_NAME]:
        raise ConfigValidationError(CONF_ROOM_NAME)
    _normalize_optional_entities(
        data,
        CONF_ROOM_HUMIDITY_ENTITY_ID,
        CONF_ROOM_CO2_ENTITY_ID,
    )
    data[CONF_ROOM_TEMPERATURE_ENTITY_ID] = _normalize_required_entity_id(
        data.get(CONF_ROOM_TEMPERATURE_ENTITY_ID),
        CONF_ROOM_TEMPERATURE_ENTITY_ID,
        domains=NUMERIC_ENTITY_DOMAINS,
    )
    data[CONF_ROOM_TEMPERATURE_UNIT] = _normalize_optional_unit(
        data.get(CONF_ROOM_TEMPERATURE_UNIT), CONF_ROOM_TEMPERATURE_UNIT, "temperature"
    )
    data[CONF_ROOM_HUMIDITY_UNIT] = _normalize_optional_unit(
        data.get(CONF_ROOM_HUMIDITY_UNIT), CONF_ROOM_HUMIDITY_UNIT, "humidity"
    )
    data[CONF_ROOM_CO2_UNIT] = _normalize_optional_unit(
        data.get(CONF_ROOM_CO2_UNIT), CONF_ROOM_CO2_UNIT, "co2"
    )
    data[CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED] = _normalize_bool(
        data.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED),
        CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
        default=_default_room_override_enabled(
            data,
            CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
            CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
        ),
    )
    data[CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED] = _normalize_bool(
        data.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED),
        CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
        default=_default_room_override_enabled(
            data,
            CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
            CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
        ),
    )
    data[CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C] = _normalize_optional_float(
        data.get(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C),
        CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
        MIN_TARGET_TEMPERATURE_C,
        MAX_TARGET_TEMPERATURE_C,
    )
    data[CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE] = _normalize_optional_float(
        data.get(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE),
        CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
        MIN_TARGET_HUMIDITY_PERCENT,
        MAX_TARGET_HUMIDITY_PERCENT,
    )
    if data[CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED] and data[CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C] is None:
        raise ConfigValidationError(CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C)
    if data[CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED] and data[CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE] is None:
        raise ConfigValidationError(CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE)
    data[CONF_ROOM_ACTION_CHANGE_HOLD_MINUTES] = _normalize_int(
        data.get(CONF_ROOM_ACTION_CHANGE_HOLD_MINUTES, DEFAULT_ROOM_ACTION_CHANGE_HOLD_MINUTES),
        CONF_ROOM_ACTION_CHANGE_HOLD_MINUTES,
        0,
        MAX_DURATION_MINUTES,
    )
    data[CONF_ROOM_ACTION_LOCKOUT_MINUTES] = _normalize_int(
        data.get(CONF_ROOM_ACTION_LOCKOUT_MINUTES, DEFAULT_ROOM_ACTION_LOCKOUT_MINUTES),
        CONF_ROOM_ACTION_LOCKOUT_MINUTES,
        0,
        MAX_DURATION_MINUTES,
    )
    _normalize_optional_entity_ids(
        data,
        CONF_ROOM_HUMIDITY_ENTITY_ID,
        CONF_ROOM_CO2_ENTITY_ID,
        domains=NUMERIC_ENTITY_DOMAINS,
    )
    data[CONF_ROOM_CO2_ENABLED] = _normalize_bool(
        data.get(CONF_ROOM_CO2_ENABLED),
        CONF_ROOM_CO2_ENABLED,
        default=_default_room_co2_enabled(data),
    )
    if not data.get(CONF_ROOM_CO2_ENTITY_ID):
        data[CONF_ROOM_CO2_ENABLED] = False
    data[CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS] = _normalize_entity_id_list(
        data.get(CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS),
        CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS,
        domain="binary_sensor",
    )
    data[CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS] = [
        entity_id
        for entity_id in _normalize_entity_id_list(
            data.get(CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS),
            CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS,
            domain="binary_sensor",
        )
        if entity_id in data[CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS]
    ]
    return data


def split_config_data(data: Mapping[str, object]) -> tuple[dict[str, object], list[dict[str, object]]]:
    """Split a saved config entry into global settings and rooms."""

    global_data = {
        key: value
        for key, value in data.items()
        if key != CONF_ROOMS
    }
    rooms = [dict(room) for room in data.get(CONF_ROOMS, [])]
    return global_data, rooms


def _normalize_optional_entities(data: dict[str, object], *keys: str) -> None:
    for key in keys:
        value = data.get(key)
        if value is None:
            data[key] = None
            continue
        text = str(value).strip()
        data[key] = text or None


def _normalize_room_id(value: object) -> str:
    text = str(value).strip() if value is not None else ""
    return text or uuid4().hex


def _normalize_bool(value: object, field: str, *, default: bool | None = None) -> bool:
    if value is None and default is not None:
        return default
    try:
        return cv.boolean(value)
    except (TypeError, ValueError) as exc:
        raise ConfigValidationError(field) from exc


def _optional_numeric_field(
    field: str,
    suggested_value: object | None,
    minimum: float = MIN_TARGET_TEMPERATURE_C,
    maximum: float = MAX_TARGET_TEMPERATURE_C,
) -> dict[object, object]:
    optional_numeric = vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=minimum, max=maximum)))
    if suggested_value is None:
        return {vol.Optional(field): optional_numeric}
    return {
        vol.Optional(field, description={"suggested_value": suggested_value}): optional_numeric
    }


def _normalize_optional_float(
    value: object,
    field: str,
    minimum: float,
    maximum: float,
) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except (TypeError, ValueError) as exc:
        raise ConfigValidationError(field) from exc
    if number < minimum or number > maximum:
        raise ConfigValidationError(field)
    return number


def _normalize_notification_device_ids(value: object) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else None
    if isinstance(value, (list, tuple, set)):
        items = []
        for item in value:
            text = str(item).strip()
            if text:
                items.append(text)
        return items
    text = str(value).strip()
    return [text] if text else None


def _default_entity_id_list(value: object) -> list[str]:
    """Return a stable list default for a multiple-entity selector."""

    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None:
        return []
    text = str(value).strip()
    return [text] if text else []


def _normalize_entity_id_list(
    value: object,
    field: str,
    *,
    domain: str,
) -> list[str]:
    """Normalize optional, unique entity IDs for a multiple selector."""

    normalized: list[str] = []
    for entity_id in _default_entity_id_list(value):
        valid_entity_id = _normalize_required_entity_id(entity_id, field, domain=domain)
        if valid_entity_id not in normalized:
            normalized.append(valid_entity_id)
    return normalized


def _default_outdoor_override(
    defaults: Mapping[str, object],
    override_field: str,
    source_field: str,
    entity_field: str,
) -> bool:
    override = defaults.get(override_field)
    if isinstance(override, bool):
        return override
    source = defaults.get(source_field)
    if source in SOURCE_OPTIONS:
        return source == OUTDOOR_SOURCE_OVERRIDE
    entity = defaults.get(entity_field)
    return entity is not None and str(entity).strip() != ""


def _default_room_override_enabled(
    defaults: Mapping[str, object],
    enabled_field: str,
    value_field: str,
) -> bool:
    enabled = defaults.get(enabled_field)
    if isinstance(enabled, bool):
        return enabled
    value = defaults.get(value_field)
    return value is not None and str(value).strip() != ""


def _default_room_co2_enabled(defaults: Mapping[str, object]) -> bool:
    """Return the room CO₂ toggle default, including legacy global settings."""

    if CONF_ROOM_CO2_ENABLED in defaults:
        return bool(defaults.get(CONF_ROOM_CO2_ENABLED))
    return bool(
        defaults.get(CONF_CO2_ENABLED, False)
        and (defaults.get(CONF_ROOM_CO2_ENTITY_ID) or defaults.get(CONF_CO2_ENTITY_ID))
    )


def _normalize_outdoor_override(value: object, field: str) -> bool:
    try:
        return cv.boolean(value)
    except (TypeError, ValueError) as exc:
        raise ConfigValidationError(field) from exc


def _optional_selector_field(
    field: str, selector: object, suggested_value: object | None
) -> dict[object, object]:
    optional_selector = vol.Any(None, selector)
    if suggested_value is None:
        return {vol.Optional(field): optional_selector}
    return {
        vol.Optional(field, description={"suggested_value": suggested_value}): optional_selector
    }


def _normalize_optional_entity_ids(
    data: dict[str, object],
    *keys: str,
    domain: str | None = None,
    domains: Sequence[str] | None = None,
) -> None:
    for key in keys:
        value = data.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            data[key] = None
            continue
        data[key] = _normalize_required_entity_id(text, key, domain, domains)


def _normalize_optional_unit(value: object, field: str, measurement: str) -> str | None:
    """Validate a source-unit override while preserving an omitted override."""
    if value is None or not str(value).strip():
        return None
    try:
        return canonical_unit(measurement, value)
    except ValueError as exc:
        raise ConfigValidationError(field) from exc


def _normalize_int(value: object, field: str, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigValidationError(field) from exc
    if number < minimum or number > maximum:
        raise ConfigValidationError(field)
    return number


def _normalize_float(value: object, field: str, minimum: float, maximum: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigValidationError(field) from exc
    if number < minimum or number > maximum:
        raise ConfigValidationError(field)
    return number


def _normalize_required_entity_id(
    value: object,
    field: str,
    domain: str | None = None,
    domains: Sequence[str] | None = None,
) -> str:
    if value is None:
        raise ConfigValidationError(field)
    text = str(value).strip()
    if not text:
        raise ConfigValidationError(field)
    if "." not in text or text.startswith(".") or text.endswith("."):
        raise ConfigValidationError(field)
    entity_domain = text.split(".", 1)[0]
    if domain is not None and entity_domain != domain:
        raise ConfigValidationError(field)
    if domains is not None and entity_domain not in domains:
        raise ConfigValidationError(field)
    return text


def _normalize_room_kind(value: object) -> str:
    text = str(value).strip()
    if text != "room":
        raise ConfigValidationError(CONF_ROOM_KIND)
    return text


def _localized_room_default(room_kind: str, room_number: int, language: str | None) -> str:
    label = _localized_room_kind_label(room_kind, language)
    return f"{label} {room_number + 1}"


def _localized_room_kind_label(room_kind: str, language: str | None) -> str:
    normalized_language = (language or "en").replace("_", "-").lower()
    labels = ROOM_KIND_LABELS.get(normalized_language) or ROOM_KIND_LABELS.get(
        normalized_language.split("-", 1)[0],
        ROOM_KIND_LABELS["en"],
    )
    return labels.get(room_kind, room_kind.replace("_", " ").title())


def _normalize_time_string(value: object, field: str) -> str:
    text = str(value).strip()
    if len(text.split(":")) == 2:
        try:
            return datetime.strptime(text, "%H:%M").strftime("%H:%M:%S")
        except ValueError as exc:
            raise ConfigValidationError(field) from exc
    try:
        return datetime.strptime(text, "%H:%M:%S").strftime("%H:%M:%S")
    except ValueError as exc:
        raise ConfigValidationError(field) from exc
