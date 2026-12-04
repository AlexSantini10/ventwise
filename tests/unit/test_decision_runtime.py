"""Home Assistant state normalization at the decision boundary."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from custom_components.ventwise.application.runtime.decision_runtime import (
    build_environment_snapshot,
    build_integration_config,
    forecast_evidence,
)
from custom_components.ventwise.const import (
    CONF_ROOMS,
    CONF_ROOM_NAME,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
    CONF_ROOM_HUMIDITY_ENTITY_ID,
    CONF_ROOM_TEMPERATURE_UNIT,
    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS,
    CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS,
)
from ventwise_core.domain.physical_contracts import DataStatus, WindowPosition

NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)


def _state(entity_id: str, value: str, unit: str | None = None):
    return SimpleNamespace(
        entity_id=entity_id,
        state=value,
        attributes={"unit_of_measurement": unit} if unit else {},
        last_updated=NOW,
    )


def _config(**room_values):
    return build_integration_config({CONF_ROOMS: [{
        CONF_ROOM_NAME: "Office",
        CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.office_temperature",
        **room_values,
    }]}, "test-entry")


def test_adapter_converts_fahrenheit_and_preserves_measured_provenance():
    config = _config(**{CONF_ROOM_TEMPERATURE_UNIT: "°F"})
    snapshot, _safety, _windows = build_environment_snapshot(config, {
        "sensor.office_temperature": _state("sensor.office_temperature", "68", "°F"),
    }, NOW)
    observation = snapshot.rooms[0].environment.temperature_c
    assert observation.value == pytest.approx(20)
    assert observation.status is DataStatus.MEASURED
    assert observation.observed_at == NOW
    assert observation.source_id == "sensor.office_temperature"


def test_missing_optional_humidity_does_not_invalidate_temperature():
    config = _config(**{CONF_ROOM_HUMIDITY_ENTITY_ID: "sensor.office_humidity"})
    snapshot, _safety, _windows = build_environment_snapshot(config, {
        "sensor.office_temperature": _state("sensor.office_temperature", "21", "°C"),
    }, NOW)
    room = snapshot.rooms[0]
    assert room.environment.temperature_c.status is DataStatus.MEASURED
    assert room.environment.humidity_percent.status is DataStatus.MISSING


@pytest.mark.parametrize(("contact", "expected"), (("on", WindowPosition.OPEN), ("off", WindowPosition.CLOSED)))
def test_adapter_reports_observed_window_contact(contact, expected):
    config = _config(**{CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS: ["binary_sensor.office_window"]})
    snapshot, _safety, window_states = build_environment_snapshot(config, {
        "sensor.office_temperature": _state("sensor.office_temperature", "21", "°C"),
        "binary_sensor.office_window": _state("binary_sensor.office_window", contact),
    }, NOW)
    assert snapshot.rooms[0].window_position.value is expected
    assert window_states["Office"] == expected.value


def test_adapter_applies_contact_inversion_and_missing_is_not_closed():
    config = _config(**{
        CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS: ["binary_sensor.office_window"],
        CONF_ROOM_WINDOW_SENSOR_INVERTED_ENTITY_IDS: ["binary_sensor.office_window"],
    })
    snapshot, _safety, window_states = build_environment_snapshot(config, {
        "sensor.office_temperature": _state("sensor.office_temperature", "21", "°C"),
        "binary_sensor.office_window": _state("binary_sensor.office_window", "off"),
    }, NOW)
    assert snapshot.rooms[0].window_position.value is WindowPosition.OPEN
    missing, _safety, states = build_environment_snapshot(config, {
        "sensor.office_temperature": _state("sensor.office_temperature", "21", "°C"),
    }, NOW)
    assert missing.rooms[0].window_position.status is DataStatus.MISSING
    assert states["Office"] == WindowPosition.UNKNOWN.value
    assert window_states["Office"] == WindowPosition.OPEN.value


def test_forecast_adapter_accepts_aware_iso_times_and_rejects_naive_times():
    points = forecast_evidence([
        {"datetime": "2026-12-05T12:10:00+00:00", "condition": "rainy"},
        {"datetime": "2026-12-05T12:20:00", "condition": "sunny"},
    ], "weather.outside", NOW)
    assert len(points) == 1
    assert points[0].valid_at == NOW.replace(minute=10)
    assert points[0].condition.value == "rainy"
