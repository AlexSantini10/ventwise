"""A real Home Assistant journey from onboarding through a restart."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest

if os.name == "nt":
    pytest.skip("Home Assistant's pytest framework requires a Unix runner", allow_module_level=True)

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.core import SupportsResponse

from custom_components.ventwise.const import (
    CONF_NOTIFICATION_DEVICE_ID,
    CONF_OUTDOOR_HUMIDITY_OVERRIDE,
    CONF_OUTDOOR_TEMPERATURE_OVERRIDE,
    CONF_OUTDOOR_WEATHER_ENTITY_ID,
    CONF_ROOM_ENABLED,
    CONF_ROOM_HUMIDITY_ENTITY_ID,
    CONF_ROOM_HUMIDITY_UNIT,
    CONF_ROOM_NAME,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
    CONF_ROOM_TEMPERATURE_UNIT,
    CONF_TARGET_HUMIDITY_PERCENT,
    CONF_TARGET_TEMPERATURE_C,
    CONF_TEMPERATURE_UNIT,
    CONF_WIND_SPEED_UNIT,
    CONF_WIND_SPEED_OVERRIDE,
    DOMAIN,
)
from ventwise_core import RecommendationKind


pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


def _seed_states(hass: HomeAssistant) -> None:
    forecast_at = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
    hass.states.async_set(
        "weather.ventwise_test_weather",
        "sunny",
        {
            "temperature": 20.0,
            "humidity": 45.0,
            "wind_speed": 1.0,
            "forecast": [{
                "datetime": forecast_at,
                "condition": "sunny",
                "temperature": 20.0,
                "humidity": 45.0,
                "wind_speed": 1.0,
                "wind_gust_speed": 2.0,
                "precipitation_probability": 0.0,
            }],
        },
    )

    async def _get_forecasts(_call) -> dict[str, object]:
        now = datetime.now(timezone.utc)
        return {"weather.ventwise_test_weather": {"forecast": [{
            "datetime": (now + timedelta(minutes=30)).isoformat(),
            "condition": "sunny",
            "temperature": 20.0,
            "humidity": 45.0,
            "wind_speed": 1.0,
            "wind_gust_speed": 2.0,
            "precipitation_probability": 0.0,
        }]}}

    hass.services.async_register(
        "weather", "get_forecasts", _get_forecasts,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.states.async_set("sensor.ventwise_test_temperature", "27")
    hass.states.async_set("sensor.ventwise_test_humidity", "50")


@pytest.mark.asyncio
async def test_onboarding_sensor_update_and_reload_journey(hass: HomeAssistant) -> None:
    """Exercise the user flow, real entry setup, decision entity and reload."""

    _seed_states(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_TEMPERATURE_UNIT: "°C", CONF_WIND_SPEED_UNIT: "m/s"},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.ventwise_test_weather",
            CONF_TARGET_TEMPERATURE_C: 22.0,
            CONF_TARGET_HUMIDITY_PERCENT: 50.0,
            CONF_NOTIFICATION_DEVICE_ID: [],
        },
    )
    assert result["step_id"] == "outdoor"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_OUTDOOR_TEMPERATURE_OVERRIDE: False,
            CONF_OUTDOOR_HUMIDITY_OVERRIDE: False,
            CONF_WIND_SPEED_OVERRIDE: False,
        },
    )
    assert result["type"] == "menu"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "add_room"}
    )
    assert result["step_id"] == "add_room"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_ROOM_ENABLED: True,
            CONF_ROOM_NAME: "Camera test",
            CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.ventwise_test_temperature",
            CONF_ROOM_HUMIDITY_ENTITY_ID: "sensor.ventwise_test_humidity",
            CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED: False,
            CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C: None,
            CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED: False,
            CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE: None,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_ROOM_TEMPERATURE_UNIT: "°C", CONF_ROOM_HUMIDITY_UNIT: "%"},
    )
    assert result["type"] == "menu"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "finish"}
    )
    assert result["type"] == "create_entry"
    entry = result["result"]
    await hass.async_block_till_done()

    recommendation = hass.states.get("sensor.camera_test_recommendation")
    assert recommendation is not None
    assert recommendation.state == RecommendationKind.NONE.value
    assert recommendation.attributes["reason_code"] == "stabilizing"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    recommendation = hass.states.get("sensor.camera_test_recommendation")
    assert recommendation is not None
    assert recommendation.state == RecommendationKind.NONE.value
    assert recommendation.attributes["reason_code"] == "stabilizing"
