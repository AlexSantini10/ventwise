"""End-to-end user journey tests from setup data to user-facing advice."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from custom_components.ventwise.const import (
    CONF_AUTO_COMFORT_TEMPERATURE,
    CONF_NOTIFICATION_DEVICE_ID,
    CONF_OUTDOOR_HUMIDITY_OVERRIDE,
    CONF_OUTDOOR_TEMPERATURE_UNIT,
    CONF_OUTDOOR_TEMPERATURE_OVERRIDE,
    CONF_OUTDOOR_WEATHER_ENTITY_ID,
    CONF_ROOM_ENABLED,
    CONF_ROOM_HUMIDITY_ENTITY_ID,
    CONF_ROOM_NAME,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
    CONF_ROOMS,
    CONF_STABILITY_MINUTES,
    CONF_TARGET_HUMIDITY_PERCENT,
    CONF_TARGET_TEMPERATURE_C,
    CONF_TEMPERATURE_UNIT,
    CONF_WIND_SPEED_UNIT,
    CONF_ROOM_TEMPERATURE_UNIT,
    CONF_WIND_SPEED_OVERRIDE,
    DOMAIN,
)
from custom_components.ventwise.config_flow import VentWiseConfigFlow
from custom_components.ventwise.configuration.configuration_helpers import (
    normalize_basic_config,
    normalize_outdoor_source_config,
    normalize_room_config,
)
from custom_components.ventwise.application.notifications.service import build_advice_explanation
from custom_components.ventwise.application.runtime.engine_config import build_engine_config
from custom_components.ventwise.application.runtime.integration_runtime import build_integration_config
from custom_components.ventwise.application.runtime.sources import build_bindings, event_for
from ventwise_core import Action, Engine, Forecast, ForecastEntry, ForecastUpdated


class _StandaloneVentWiseConfigFlow(VentWiseConfigFlow):
    """Config flow harness without Home Assistant's flow manager."""

    async def async_set_unique_id(self, unique_id: str | None = None) -> None:
        self._test_unique_id = unique_id

    def _abort_if_unique_id_configured(self) -> None:
        return None

    def _async_current_entries(self):
        return ()


class _ExistingEntryVentWiseConfigFlow(_StandaloneVentWiseConfigFlow):
    """Config flow harness that simulates a previously configured instance."""

    def _async_current_entries(self):
        return (object(),)


def _setup_options() -> dict[str, object]:
    """Build the data submitted by the initial setup and room forms."""

    basic = normalize_basic_config(
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.ventwise_test_weather",
            CONF_TARGET_TEMPERATURE_C: 22.0,
            CONF_AUTO_COMFORT_TEMPERATURE: False,
            CONF_TARGET_HUMIDITY_PERCENT: 50.0,
            CONF_STABILITY_MINUTES: 0,
            CONF_NOTIFICATION_DEVICE_ID: [],
        }
    )
    outdoor = normalize_outdoor_source_config(
        {
            CONF_OUTDOOR_TEMPERATURE_OVERRIDE: False,
            CONF_OUTDOOR_HUMIDITY_OVERRIDE: False,
            CONF_WIND_SPEED_OVERRIDE: False,
        }
    )
    room = normalize_room_config(
        {
            CONF_ROOM_ENABLED: True,
            CONF_ROOM_NAME: "Camera test",
            CONF_ROOM_TEMPERATURE_ENTITY_ID: "input_number.ventwise_test_bedroom_temperature",
            CONF_ROOM_HUMIDITY_ENTITY_ID: "input_number.ventwise_test_bedroom_humidity",
            CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED: False,
            CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C: None,
            CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED: False,
            CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE: None,
        },
        "room",
    )
    return {**basic, **outdoor, CONF_ROOMS: [room]}


def _evaluate(options: dict[str, object], states: dict[str, object]):
    """Evaluate the same data path used after the user saves setup."""

    config = build_integration_config(options)
    now = datetime.now(timezone.utc)
    events = [
        event
        for entity_id, bindings in build_bindings(config).items()
        for binding in bindings
        if (event := event_for(binding, states.get(entity_id), now)) is not None
    ]
    forecast = Forecast(now, (ForecastEntry(now + timedelta(minutes=30), "sunny", 0.0, None, 2.0),))
    events.append(ForecastUpdated(now, forecast))
    engine = Engine(build_engine_config(config))
    _, decision = engine.step(engine.initial_state(), events, now)
    assert decision.rooms
    return next(iter(decision.rooms.values()))


def test_config_flow_creates_a_room_from_the_user_journey() -> None:
    """Exercise the actual setup wizard through its saved room data."""

    basic_input = {
        CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.ventwise_test_weather",
        CONF_TARGET_TEMPERATURE_C: 22.0,
        CONF_AUTO_COMFORT_TEMPERATURE: False,
        CONF_TARGET_HUMIDITY_PERCENT: 50.0,
        CONF_STABILITY_MINUTES: 0,
        CONF_NOTIFICATION_DEVICE_ID: [],
    }
    outdoor_input = {
        CONF_OUTDOOR_TEMPERATURE_OVERRIDE: False,
        CONF_OUTDOOR_HUMIDITY_OVERRIDE: False,
        CONF_WIND_SPEED_OVERRIDE: False,
    }
    room_input = {
        CONF_ROOM_ENABLED: True,
        CONF_ROOM_NAME: "Camera test",
        CONF_ROOM_TEMPERATURE_ENTITY_ID: "input_number.ventwise_test_bedroom_temperature",
        CONF_ROOM_HUMIDITY_ENTITY_ID: "input_number.ventwise_test_bedroom_humidity",
        CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED: False,
        CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C: None,
        CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED: False,
        CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE: None,
    }

    async def run_flow() -> tuple[dict[str, object], dict[str, object], str | None]:
        flow = _StandaloneVentWiseConfigFlow()
        assert (await flow.async_step_user({}))["step_id"] == "units"
        assert (
            await flow.async_step_units(
                {CONF_TEMPERATURE_UNIT: "°C", CONF_WIND_SPEED_UNIT: "m/s"}
            )
        )["step_id"] == "user"
        outdoor_result = await flow.async_step_user(basic_input)
        assert outdoor_result["step_id"] == "outdoor"
        rooms_result = await flow.async_step_outdoor(outdoor_input)
        assert rooms_result["step_id"] == "rooms"
        updated_rooms_result = await flow.async_step_add_room(room_input)
        updated_rooms_result = await flow.async_step_room_units(
            {CONF_ROOM_TEMPERATURE_UNIT: "°C"}
        )
        assert updated_rooms_result["step_id"] == "rooms"
        result = await flow.async_step_finish()
        repeated_result = await flow.async_step_finish()
        return result, repeated_result, flow._test_unique_id

    result, repeated_result, unique_id = asyncio.run(run_flow())

    assert result["type"] == "create_entry"
    assert result["options"][CONF_ROOMS][0][CONF_ROOM_NAME] == "Camera test"
    assert unique_id == DOMAIN
    assert repeated_result["type"] == "abort"
    assert repeated_result["reason"] == "single_instance_allowed"


def test_config_flow_prevents_a_second_ventwise_entry() -> None:
    """A second setup attempt must not create a duplicate integration entry."""

    async def run_flow() -> dict[str, object]:
        flow = _ExistingEntryVentWiseConfigFlow()
        await flow.async_step_units(
            {CONF_TEMPERATURE_UNIT: "°C", CONF_WIND_SPEED_UNIT: "m/s"}
        )
        return await flow.async_step_user(
            {
                CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.ventwise_test_weather",
                CONF_TARGET_TEMPERATURE_C: 22.0,
                CONF_NOTIFICATION_DEVICE_ID: [],
            }
        )

    result = asyncio.run(run_flow())

    assert result["type"] == "abort"
    assert result["reason"] == "single_instance_allowed"


def test_config_flow_room_management_paths_preserve_staged_configuration() -> None:
    """Exercise room add, edit, remove and finish branches deterministically."""

    async def run_flow() -> dict[str, object]:
        flow = _StandaloneVentWiseConfigFlow()
        await flow.async_step_units(
            {CONF_TEMPERATURE_UNIT: "°C", CONF_WIND_SPEED_UNIT: "m/s"}
        )
        await flow.async_step_user(
            {
                CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.ventwise_test_weather",
                CONF_TARGET_TEMPERATURE_C: 22.0,
                CONF_NOTIFICATION_DEVICE_ID: [],
            }
        )
        await flow.async_step_outdoor(
            {
                CONF_OUTDOOR_TEMPERATURE_OVERRIDE: False,
                CONF_OUTDOOR_HUMIDITY_OVERRIDE: False,
                CONF_WIND_SPEED_OVERRIDE: False,
            }
        )
        flow.hass = SimpleNamespace(
            config=SimpleNamespace(language="it"),
            states=SimpleNamespace(get=lambda _entity_id: None),
            data={},
        )
        added = await flow.async_step_add_room(
            {
                CONF_ROOM_ENABLED: True,
                CONF_ROOM_NAME: "Piano superiore",
                CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.upstairs_temperature",
            }
        )
        added = await flow.async_step_room_units({CONF_ROOM_TEMPERATURE_UNIT: "°C"})
        assert added["type"] == "menu"
        selection = flow._room_selection_options()[0]
        assert (await flow.async_step_edit_room({"room_selection": selection}))["step_id"] == "edit_room_form"
        edited = await flow.async_step_edit_room_form(
            {
                CONF_ROOM_NAME: "Studio",
                CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.study_temperature",
            }
        )
        edited = await flow.async_step_room_units({CONF_ROOM_TEMPERATURE_UNIT: "°C"})
        assert edited["type"] == "menu"
        assert (await flow.async_step_remove_room({"room_selection": flow._room_selection_options()[0]}))["step_id"] == "remove_room_select"
        await flow.async_step_confirm_remove_room({"remove_room_confirmation": True})
        return await flow.async_step_finish()

    result = asyncio.run(run_flow())

    assert result["type"] == "create_entry"
    assert result["options"][CONF_ROOMS] == []


def test_config_flow_manual_source_and_validation_branches() -> None:
    """Exercise validation feedback and the optional outdoor-source form."""

    async def run_flow() -> None:
        flow = _StandaloneVentWiseConfigFlow()
        await flow.async_step_units(
            {CONF_TEMPERATURE_UNIT: "°C", CONF_WIND_SPEED_UNIT: "m/s"}
        )
        outdoor = await flow.async_step_user(
            {CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.ventwise_test_weather", CONF_NOTIFICATION_DEVICE_ID: []}
        )
        assert outdoor["step_id"] == "outdoor"
        overrides = await flow.async_step_outdoor(
            {
                CONF_OUTDOOR_TEMPERATURE_OVERRIDE: True,
                CONF_OUTDOOR_HUMIDITY_OVERRIDE: False,
                CONF_WIND_SPEED_OVERRIDE: False,
            }
        )
        assert overrides["step_id"] == "outdoor_overrides"
        rooms = await flow.async_step_outdoor_overrides(
            {
                "outdoor_temperature_entity_id": "sensor.outdoor_temperature",
                CONF_OUTDOOR_TEMPERATURE_UNIT: "°C",
                "outdoor_humidity_entity_id": None,
                "wind_speed_entity_id": None,
            }
        )
        assert rooms["type"] == "menu"

    asyncio.run(run_flow())


def test_setup_to_user_facing_open_and_close_recommendations() -> None:
    """Cover setup, sensor input, scoring, and the user-visible explanation."""

    options = _setup_options()
    states = {
        "weather.ventwise_test_weather": SimpleNamespace(
            state="sunny",
            attributes={"temperature": 23.0, "humidity": 45.0, "wind_speed": 2.0},
        ),
        "input_number.ventwise_test_bedroom_temperature": SimpleNamespace(state="26"),
        "input_number.ventwise_test_bedroom_humidity": SimpleNamespace(state="50"),
    }

    open_room = _evaluate(options, states)

    assert open_room.active.action is Action.OPEN
    assert build_advice_explanation(open_room, ventilate_minutes=10, language="it") == (
        "Fuori è più confortevole adesso: 3.3°C più vicino al comfort."
    )

    states["weather.ventwise_test_weather"] = SimpleNamespace(
        state="sunny",
        attributes={"temperature": 28.0, "humidity": 45.0, "wind_speed": 2.0},
    )
    states["input_number.ventwise_test_bedroom_temperature"] = SimpleNamespace(state="19")

    # Without a window contact the engine cannot know that a window is open,
    # so it never advises closing for comfort.
    assert _evaluate(options, states).active.action is not Action.CLOSE

    # With an open window contact, the same weather asks to close it.
    options_with_window = {
        **options,
        CONF_ROOMS: [
            {**options[CONF_ROOMS][0], CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS: ["binary_sensor.ventwise_test_window"]}
        ],
    }
    states["binary_sensor.ventwise_test_window"] = SimpleNamespace(state="on")
    close_room = _evaluate(options_with_window, states)

    assert close_room.active.action is Action.CLOSE
    assert build_advice_explanation(close_room, ventilate_minutes=10, language="it") == (
            "Dentro è più confortevole adesso: 3.1°C più vicino al comfort."
    )
