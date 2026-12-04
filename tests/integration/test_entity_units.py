"""Regression tests for current entity units and stable IDs."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from custom_components.ventwise.application.runtime.decision_runtime import build_integration_config
from custom_components.ventwise.button import RequestRecommendationButton
from custom_components.ventwise.const import UNIT_CELSIUS, UNIT_FAHRENHEIT, CONF_ROOMS, CONF_ROOM_NAME, CONF_ROOM_TEMPERATURE_ENTITY_ID
from custom_components.ventwise.number import ComfortTemperatureNumber, RoomTemperatureOverrideNumber
from custom_components.ventwise.sensor import OutdoorTemperatureSensor, RoomTemperatureSensor
from ventwise_core.domain.physical_contracts import DataStatus, Observation


def _coordinator(unit=UNIT_CELSIUS):
    room_config = build_integration_config({CONF_ROOMS: [{
        CONF_ROOM_NAME: "Bedroom",
        CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.bedroom_temperature",
    }]}, "entry-1")
    room_config = replace(room_config, temperature_unit=unit)
    now = datetime.now(timezone.utc)
    temperature = Observation(20.0, "degC", DataStatus.MEASURED, observed_at=now)
    room_state = SimpleNamespace(room_id="Bedroom", environment=SimpleNamespace(temperature_c=temperature))
    observations = SimpleNamespace(rooms=(room_state,), outdoors=SimpleNamespace(temperature_c=temperature))
    return SimpleNamespace(
        config_entry=SimpleNamespace(entry_id="entry-1", title="VentWise"),
        config=room_config,
        hass=SimpleNamespace(config=SimpleNamespace(language="en")),
        data=SimpleNamespace(
            observations=observations,
            evaluated_at=now,
        ),
    ), room_config.rooms[0]


def test_temperature_sensor_values_follow_selected_display_units():
    coordinator, room = _coordinator(UNIT_FAHRENHEIT)
    assert OutdoorTemperatureSensor(coordinator).native_unit_of_measurement == UNIT_FAHRENHEIT
    assert OutdoorTemperatureSensor(coordinator).native_value == pytest.approx(68.0)
    assert RoomTemperatureSensor(coordinator, room).native_value == pytest.approx(68.0)


def test_temperature_numbers_and_room_overrides_follow_selected_units():
    coordinator, room = _coordinator(UNIT_FAHRENHEIT)
    coordinator.config = replace(coordinator.config, target_temperature_c=22.0)
    room = replace(room, target_temperature_override_c=23.0)
    assert ComfortTemperatureNumber(coordinator).native_value == pytest.approx(71.6)
    assert RoomTemperatureOverrideNumber(coordinator, room).native_value == pytest.approx(73.4)


def test_language_does_not_change_entity_identity():
    coordinator, _room = _coordinator()
    coordinator.hass.config.language = "it"
    button = RequestRecommendationButton(coordinator)
    assert button.unique_id == "entry-1_request_recommendation"
    assert button.translation_key == "request_recommendation"
    assert button.suggested_object_id == "request_recommendation"
