"""Translation of the integration configuration to the engine configuration."""

from __future__ import annotations

import pytest

from custom_components.ventwise.application.runtime.engine_config import build_engine_config
from custom_components.ventwise.application.runtime.integration_runtime import (
    IntegrationConfig,
    RoomConfig,
    build_integration_config,
)
from custom_components.ventwise.const import CONF_ROOMS, CONF_ROOM_NAME, CONF_ROOM_TEMPERATURE_ENTITY_ID

pytestmark = pytest.mark.unit


def room(**overrides):
    values = dict(room_id="r1", name="Living", temperature_entity_id="sensor.t")
    values.update(overrides)
    return RoomConfig(**values)


def test_room_settings_follow_overrides_and_guardrails():
    config = IntegrationConfig(
        outdoor_weather_entity_id="weather.home",
        minimum_score=0.5,
        rooms=(
            room(
                target_temperature_c_override_enabled=True, target_temperature_c_override=21.0,
                target_humidity_percent_override_enabled=False, target_humidity_percent_override=40.0,
                co2_enabled=True, co2_entity_id="sensor.co2",
                action_change_hold_minutes=7, action_lockout_minutes=20,
                window_sensor_entity_ids=("binary_sensor.a", "binary_sensor.a", "binary_sensor.b"),
            ),
        ),
    )
    engine = build_engine_config(config)
    settings = engine.rooms["r1"]
    assert engine.meaningful_benefit == 0.5
    assert settings.target_temperature_c == 21.0
    assert settings.target_humidity_percent is None
    assert settings.co2_enabled and settings.hold_seconds == 420 and settings.lockout_seconds == 1200
    assert settings.contact_ids == ("binary_sensor.a", "binary_sensor.b")


def test_disabled_rooms_are_not_given_to_the_engine():
    config = IntegrationConfig(rooms=(room(), room(room_id="r2", name="Off", enabled=False)))
    assert set(build_engine_config(config).rooms) == {"r1"}


def test_co2_requires_an_entity_and_safety_follows_the_sources():
    assert not build_engine_config(IntegrationConfig(rooms=(room(co2_enabled=True),))).rooms["r1"].co2_enabled
    assert build_engine_config(IntegrationConfig(outdoor_weather_entity_id="weather.x")).safety_configured
    assert not build_engine_config(IntegrationConfig()).safety_configured


def test_room_key_falls_back_to_the_name():
    config = build_integration_config(
        {CONF_ROOMS: [{CONF_ROOM_NAME: "Kitchen", CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.k"}]}
    )
    assert set(build_engine_config(config).rooms) == {"Kitchen"}
