"""Mapping of Home Assistant states to engine events."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from custom_components.ventwise.application.runtime.integration_runtime import (
    IntegrationConfig,
    RoomConfig,
)
from custom_components.ventwise.application.runtime.sources import build_bindings, event_for
from custom_components.ventwise.const import OUTDOOR_SOURCE_OVERRIDE
from ventwise_core import ContactUpdated, ReadingUpdated, Signal

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def state(value, *, attributes=None, changed=NOW, updated=NOW, reported=None):
    return SimpleNamespace(
        state=value,
        attributes=attributes or {},
        last_changed=changed,
        last_updated=updated,
        last_reported=reported or updated,
    )


def config(**overrides):
    room = RoomConfig(
        room_id="r1",
        name="Living",
        temperature_entity_id="sensor.t",
        humidity_entity_id="sensor.h",
        co2_enabled=True,
        co2_entity_id="sensor.co2",
        window_sensor_entity_ids=("binary_sensor.w1", "binary_sensor.w2"),
        window_sensor_inverted_entity_ids=("binary_sensor.w2",),
    )
    return IntegrationConfig(outdoor_weather_entity_id="weather.home", rooms=(room,), **overrides)


def only(entity_id, cfg, signal=None):
    items = [b for b in build_bindings(cfg)[entity_id] if signal is None or b.signal is signal]
    assert len(items) == 1
    return items[0]


def test_weather_entity_feeds_every_outdoor_signal():
    signals = {b.signal for b in build_bindings(config())["weather.home"]}
    assert signals == {
        Signal.OUTDOOR_TEMPERATURE, Signal.OUTDOOR_HUMIDITY, Signal.WIND,
        Signal.GUST, Signal.OUTDOOR_PRESSURE, Signal.WEATHER,
    }


def test_room_sensors_and_contacts_are_bound_to_their_room():
    bindings = build_bindings(config())
    assert bindings["sensor.t"][0].signal is Signal.INDOOR_TEMPERATURE
    assert bindings["sensor.co2"][0].signal is Signal.CO2
    assert bindings["binary_sensor.w1"][0].room_id == "r1"
    assert bindings["binary_sensor.w2"][0].inverted is True


def test_disabled_room_is_not_watched():
    cfg = config()
    room = RoomConfig(**{**{f: getattr(cfg.rooms[0], f) for f in cfg.rooms[0].__slots__}, "enabled": False})
    bindings = build_bindings(IntegrationConfig(outdoor_weather_entity_id="weather.home", rooms=(room,)))
    assert "sensor.t" not in bindings


def test_numeric_state_is_normalised_with_its_declared_unit():
    binding = only("sensor.t", config())
    event = event_for(binding, state("68", attributes={"unit_of_measurement": "°F"}), NOW)
    assert isinstance(event, ReadingUpdated)
    assert event.available and event.value == pytest.approx(20.0)


def test_kelvin_and_unknown_unit():
    binding = only("sensor.t", config())
    kelvin = event_for(binding, state("293.15", attributes={"unit_of_measurement": "K"}), NOW)
    assert kelvin.value == pytest.approx(20.0)
    rankine = event_for(binding, state("20", attributes={"unit_of_measurement": "rankine"}), NOW)
    assert rankine.available is False and rankine.value is None


@pytest.mark.parametrize("raw", ["unavailable", "unknown", "", "abc"])
def test_unusable_states_become_unavailable_not_missing(raw):
    event = event_for(only("sensor.h", config()), state(raw), NOW)
    assert event.available is False


def test_missing_entity_is_unavailable():
    event = event_for(only("sensor.h", config()), None, NOW)
    assert event.available is False


def test_reported_time_comes_from_last_reported_when_newer():
    later = NOW + timedelta(minutes=5)
    event = event_for(only("sensor.t", config()), state("21", updated=NOW, reported=later), later)
    assert event.observed_at == NOW and event.reported_at == later


def test_weather_attributes_with_their_units():
    weather = state(
        "sunny",
        attributes={"temperature": 50, "temperature_unit": "°F", "wind_speed": 36, "wind_speed_unit": "km/h",
                    "wind_gust_speed": 72, "pressure": 101325, "pressure_unit": "Pa", "humidity": 40},
    )
    cfg = config()
    values = {b.signal: event_for(b, weather, NOW) for b in build_bindings(cfg)["weather.home"]}
    assert values[Signal.OUTDOOR_TEMPERATURE].value == pytest.approx(10.0)
    assert values[Signal.WIND].value == pytest.approx(10.0)
    assert values[Signal.GUST].value == pytest.approx(20.0)
    assert values[Signal.OUTDOOR_PRESSURE].value == pytest.approx(1013.25)
    assert values[Signal.OUTDOOR_HUMIDITY].value == pytest.approx(40.0)
    assert values[Signal.WEATHER].value == "sunny"


def test_absent_optional_weather_attribute_is_missing_not_unavailable():
    weather = state("sunny", attributes={"temperature": 10, "temperature_unit": "°C"})
    events = {b.signal: event_for(b, weather, NOW) for b in build_bindings(config())["weather.home"]}
    for signal in (Signal.GUST, Signal.WIND):
        assert events[signal].value is None and events[signal].available is True  # clears, not "unavailable"
    assert events[Signal.OUTDOOR_TEMPERATURE].available


def test_unavailable_weather_entity_makes_all_its_signals_unavailable():
    events = [event_for(b, state("unavailable"), NOW) for b in build_bindings(config())["weather.home"]]
    assert all(e.available is False for e in events)


def test_gust_never_comes_from_the_wind_override_sensor():
    cfg = config(wind_speed_source=OUTDOOR_SOURCE_OVERRIDE, wind_speed_entity_id="sensor.wind")
    bindings = build_bindings(cfg)
    assert {b.signal for b in bindings["sensor.wind"]} == {Signal.WIND}
    assert Signal.GUST in {b.signal for b in bindings["weather.home"]}


def test_contact_events_apply_inversion_and_keep_unknown():
    cfg = config()
    plain = event_for(only("binary_sensor.w1", cfg), state("on"), NOW)
    inverted = event_for(only("binary_sensor.w2", cfg), state("on"), NOW)
    down = event_for(only("binary_sensor.w2", cfg), state("unavailable"), NOW)
    assert isinstance(plain, ContactUpdated)
    assert plain.is_open is True and inverted.is_open is False and down.is_open is None


def test_contact_uses_the_real_last_changed_time():
    changed = NOW - timedelta(hours=1)
    event = event_for(only("binary_sensor.w1", config()), state("on", changed=changed), NOW)
    assert event.changed_at == changed
