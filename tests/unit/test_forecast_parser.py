"""Parsing of Home Assistant hourly forecasts."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from custom_components.ventwise.application.runtime.forecast import first_temperature_c, parse_forecast

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def test_entries_are_sorted_and_units_are_separate():
    forecast = parse_forecast(
        [
            {"datetime": "2026-12-06T14:00:00+00:00", "condition": "rainy", "precipitation_probability": 70, "wind_speed": 36},
            {"datetime": "2026-12-06T13:00:00+00:00", "condition": "sunny", "wind_speed": 3.6, "wind_gust_speed": 7.2},
        ],
        NOW,
        wind_speed_unit="km/h",
    )
    assert [e.condition for e in forecast.entries] == ["sunny", "rainy"]
    assert forecast.entries[0].wind_speed_m_s == pytest.approx(1.0)
    assert forecast.entries[0].wind_gust_m_s == pytest.approx(2.0)
    assert forecast.entries[1].precipitation_probability == 70.0
    assert forecast.entries[1].wind_speed_m_s == pytest.approx(10.0)
    assert forecast.fetched_at == NOW


def test_naive_datetime_is_read_as_utc_of_the_fetch_time():
    forecast = parse_forecast([{"datetime": "2026-12-06T13:00:00"}], NOW)
    assert forecast.entries[0].at == datetime(2026, 12, 6, 13, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("payload", [None, [], "x", [{"condition": "rainy"}], [{"datetime": "garbage"}], [1, 2]])
def test_unusable_payload_is_none(payload):
    assert parse_forecast(payload, NOW) is None


def test_first_temperature_skips_past_entries():
    items = [
        {"datetime": "2026-12-06T11:00:00+00:00", "temperature": 5},
        {"datetime": "2026-12-06T13:00:00+00:00", "temperature": 8},
        {"datetime": "2026-12-06T12:30:00+00:00", "temperature": 7},
    ]
    assert first_temperature_c(items, NOW, "°C") == 7.0
    assert first_temperature_c(None, NOW, "°C") is None
