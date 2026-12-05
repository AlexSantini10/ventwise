"""Tests for the VentWise options flow room management."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from custom_components.ventwise.const import (
    CONF_ROOM_CO2_ENTITY_ID,
    CONF_ROOM_HUMIDITY_ENTITY_ID,
    CONF_AUTO_COMFORT_TEMPERATURE,
    CONF_COOLDOWN_MINUTES,
    CONF_NOTIFICATION_DEVICE_ID,
    CONF_OUTDOOR_HUMIDITY_OVERRIDE,
    CONF_OUTDOOR_TEMPERATURE_OVERRIDE,
    CONF_OUTDOOR_WEATHER_ENTITY_ID,
    CONF_ROOM_KIND,
    CONF_ROOM_NAME,
    CONF_ROOM_SELECTION,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS,
    CONF_ROOMS,
    CONF_SOFT_OUTDOOR_THRESHOLD_C,
    CONF_SAFETY_SEVERE_WEATHER_MODE,
    CONF_SAFETY_RAIN_SNOW_MODE,
    CONF_SAFETY_WIND_MODE,
    CONF_SAFETY_GUST_MODE,
    CONF_STABILITY_MINUTES,
    CONF_TARGET_HUMIDITY_PERCENT,
    CONF_TARGET_TEMPERATURE_C,
    CONF_WIND_SPEED_OVERRIDE,
)
from custom_components.ventwise.configuration.options_flow import VentWiseOptionsFlowHandler


def _make_flow(options: dict[str, object] | None = None) -> VentWiseOptionsFlowHandler:
    entry = SimpleNamespace(
        data={},
        options=options or {},
    )
    return VentWiseOptionsFlowHandler(entry)


def test_room_selection_helpers_expose_stable_labels() -> None:
    flow = _make_flow(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_KIND: "room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temp",
                },
                {
                    CONF_ROOM_NAME: "Upstairs",
                    CONF_ROOM_KIND: "room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.upstairs_temp",
                },
            ]
        }
    )

    assert flow._room_selection_options() == [
        "1. Living room (Room)",
        "2. Upstairs (Room)",
        "Add room",
    ]
    assert flow._room_selection_index("2. Upstairs (Room)") == 1


def test_remove_room_updates_the_saved_list() -> None:
    flow = _make_flow(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_KIND: "room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temp",
                },
                {
                    CONF_ROOM_NAME: "Upstairs",
                    CONF_ROOM_KIND: "room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.upstairs_temp",
                },
            ]
        }
    )

    asyncio.run(flow.async_step_remove_room({CONF_ROOM_SELECTION: "1. Living room (Room)"}))
    asyncio.run(flow.async_step_confirm_remove_room({"remove_room_confirmation": True}))

    assert len(flow._rooms) == 1
    assert flow._rooms[0][CONF_ROOM_NAME] == "Upstairs"
    assert flow._current_config[CONF_ROOMS][0][CONF_ROOM_NAME] == "Upstairs"


def test_comfort_screen_saves_only_comfort_values() -> None:
    """Comfort changes are saved without replacing other global settings."""

    flow = _make_flow(
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.home",
            CONF_TARGET_TEMPERATURE_C: 21.0,
            CONF_TARGET_HUMIDITY_PERCENT: 50.0,
            CONF_STABILITY_MINUTES: 10,
            CONF_SOFT_OUTDOOR_THRESHOLD_C: 23.0,
        }
    )

    saved = asyncio.run(
        flow.async_step_comfort(
            {
                CONF_TARGET_TEMPERATURE_C: 22.0,
                CONF_AUTO_COMFORT_TEMPERATURE: True,
                CONF_TARGET_HUMIDITY_PERCENT: 50.0,
                CONF_STABILITY_MINUTES: 10,
                CONF_SOFT_OUTDOOR_THRESHOLD_C: 23.0,
            }
        )
    )

    assert saved["type"] == "create_entry"
    assert saved["data"][CONF_AUTO_COMFORT_TEMPERATURE] is True
    assert saved["data"][CONF_OUTDOOR_WEATHER_ENTITY_ID] == "weather.home"


def test_options_menu_groups_settings_by_purpose() -> None:
    """The top-level menu separates comfort, notifications, and overrides."""

    flow = _make_flow()

    overview = asyncio.run(flow.async_step_init())

    assert overview["type"] == "menu"
    assert overview["step_id"] == "init"
    assert overview["menu_options"] == [
        "units",
        "comfort",
        "safety",
        "notifications",
        "overrides",
        "rooms",
    ]


def test_safety_screen_saves_global_policy_modes() -> None:
    flow = _make_flow()

    saved = asyncio.run(
        flow.async_step_safety(
            {
                CONF_SAFETY_SEVERE_WEATHER_MODE: "blocking",
                CONF_SAFETY_RAIN_SNOW_MODE: "advisory",
                CONF_SAFETY_WIND_MODE: "disabled",
                CONF_SAFETY_GUST_MODE: "blocking",
            }
        )
    )

    assert saved["type"] == "create_entry"
    assert saved["data"][CONF_SAFETY_SEVERE_WEATHER_MODE] == "blocking"
    assert saved["data"][CONF_SAFETY_RAIN_SNOW_MODE] == "advisory"
    assert saved["data"][CONF_SAFETY_WIND_MODE] == "disabled"
    assert saved["data"][CONF_SAFETY_GUST_MODE] == "blocking"


def test_safety_screen_rejects_unknown_mode() -> None:
    flow = _make_flow()

    form = asyncio.run(
        flow.async_step_safety(
            {
                CONF_SAFETY_SEVERE_WEATHER_MODE: "sometimes",
                CONF_SAFETY_RAIN_SNOW_MODE: "advisory",
                CONF_SAFETY_WIND_MODE: "blocking",
                CONF_SAFETY_GUST_MODE: "blocking",
            }
        )
    )

    assert form["type"] == "form"
    assert form["errors"][CONF_SAFETY_SEVERE_WEATHER_MODE] == "invalid_input"


def test_edit_room_replaces_the_selected_room() -> None:
    flow = _make_flow(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_KIND: "room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temp",
                },
                {
                    CONF_ROOM_NAME: "Upstairs",
                    CONF_ROOM_KIND: "room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.upstairs_temp",
                },
            ]
        }
    )

    asyncio.run(flow.async_step_rooms({CONF_ROOM_SELECTION: "1. Living room (Room)"}))
    asyncio.run(
        flow.async_step_edit_room_details(
            {
                CONF_ROOM_NAME: "Studio",
                CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.studio_temp",
                "humidity_entity_id": None,
                "weight": 1.5,
            }
        )
    )

    assert flow._rooms[0][CONF_ROOM_NAME] == "Studio"
    assert flow._rooms[0][CONF_ROOM_TEMPERATURE_ENTITY_ID] == "sensor.studio_temp"
    assert flow._rooms[0][CONF_ROOM_KIND] == "room"
    assert flow._current_config[CONF_ROOMS][0][CONF_ROOM_NAME] == "Studio"


def test_edit_room_clears_omitted_optional_bindings() -> None:
    flow = _make_flow(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_KIND: "room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temp",
                    CONF_ROOM_HUMIDITY_ENTITY_ID: "sensor.living_humidity",
                    CONF_ROOM_CO2_ENTITY_ID: "sensor.living_co2",
                    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS: ["binary_sensor.window"],
                }
            ]
        }
    )

    asyncio.run(flow.async_step_rooms({CONF_ROOM_SELECTION: "1. Living room (Room)"}))
    asyncio.run(
        flow.async_step_edit_room_details(
            {
                CONF_ROOM_NAME: "Living room",
                CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temp",
            }
        )
    )

    room = flow._rooms[0]
    assert room[CONF_ROOM_HUMIDITY_ENTITY_ID] is None
    assert room[CONF_ROOM_CO2_ENTITY_ID] is None
    assert room[CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS] == []


def test_options_flow_supports_units_and_immediate_room_changes() -> None:
    """Room changes persist independently and the add option is last."""

    flow = _make_flow(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_KIND: "room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temp",
                }
            ]
        }
    )

    assert asyncio.run(flow.async_step_units()) ["type"] == "form"
    assert asyncio.run(flow.async_step_units({"temperature_unit": "C", "wind_speed_unit": "km/h"}))["type"] == "create_entry"

    rooms = asyncio.run(flow.async_step_rooms())
    assert rooms["type"] == "form"
    assert flow._room_selection_options()[-1] == "Add room"
    assert asyncio.run(flow.async_step_add_room())["step_id"] == "add_room"
    assert asyncio.run(
        flow.async_step_add_room(
            {
                CONF_ROOM_NAME: "Upstairs",
                CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.upstairs_temp",
            }
        )
    )["type"] == "form"

    selection = flow._room_selection_options()[0]
    assert asyncio.run(flow.async_step_rooms({CONF_ROOM_SELECTION: selection}))["step_id"] == "rooms"
    assert asyncio.run(flow.async_step_edit_room())["step_id"] == "edit_room_form"
    assert asyncio.run(flow.async_step_edit_room_form())["step_id"] == "edit_room_form"
    assert asyncio.run(flow.async_step_remove_room())["step_id"] == "remove_room_select"
    saved = asyncio.run(
        flow.async_step_confirm_remove_room({"remove_room_confirmation": True})
    )
    assert saved["type"] == "create_entry"
    assert saved["data"][CONF_ROOMS][0][CONF_ROOM_NAME] == "Upstairs"
