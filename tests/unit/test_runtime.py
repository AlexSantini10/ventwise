"""Tests for integration runtime helpers."""

from __future__ import annotations

import json
from types import SimpleNamespace
from datetime import datetime, time, timezone

from custom_components.ventwise.const import (
    CONF_AUTO_COMFORT_TEMPERATURE,
    CONF_COOLDOWN_MINUTES,
    CONF_CO2_ENABLED,
    CONF_CO2_ENTITY_ID,
    CONF_ENABLED,
    CONF_NOTIFICATION_DEVICE_ID,
    CONF_OUTDOOR_HUMIDITY_ENTITY_ID,
    CONF_OUTDOOR_TEMPERATURE_ENTITY_ID,
    CONF_OUTDOOR_WEATHER_ENTITY_ID,
    CONF_QUIET_HOURS_ENABLED,
    CONF_QUIET_HOURS_END,
    CONF_QUIET_HOURS_START,
    CONF_ROOMS,
    CONF_ROOM_HUMIDITY_ENTITY_ID,
    CONF_ROOM_CO2_ENABLED,
    CONF_ROOM_CO2_ENTITY_ID,
    CONF_ROOM_NAME,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS,
    CONF_STABILITY_MINUTES,
    CONF_TARGET_TEMPERATURE_C,
    CONF_SAFETY_SEVERE_WEATHER_MODE,
    CONF_SAFETY_RAIN_SNOW_MODE,
    CONF_SAFETY_WIND_MODE,
    CONF_SAFETY_GUST_MODE,
    CONF_FORECAST_SAFETY_BUFFER_MINUTES,
    CONF_TEMPORAL_ACTIVATION_PERSISTENCE_MINUTES,
    CONF_TEMPORAL_RECOVERY_PERSISTENCE_MINUTES,
    CONF_TEMPORAL_RECOMMENDATION_STABILITY_MINUTES,
)
from custom_components.ventwise.application.runtime.integration_runtime import (
    build_decision_config,
    build_forecast_safety_config,
    build_decision_snapshot,
    build_integration_config,
    build_debug_attributes,
    build_room_profiles,
    decision_to_summary,
    dump_runtime_state,
    is_quiet_hours_active,
    load_runtime_state,
    room_target_temperature_c,
    room_co2_status,
    room_window_states,
    state_to_bool,
    state_to_float,
)
from custom_components.ventwise.const import (
    CONF_RUNTIME_STATE,
    CONF_RUNTIME_LAST_ACTION_SIGNATURE,
    CONF_RUNTIME_LAST_ACTION_STARTED_AT,
    CONF_RUNTIME_LAST_NOTIFICATION_SIGNATURE,
    CONF_RUNTIME_LAST_NOTIFICATION_AT,
    CONF_RUNTIME_NOTIFICATION_MARKERS,
    CONF_RUNTIME_DECISION_MEMORIES,
)
from custom_components.ventwise.application.runtime.integration_runtime import (
    RuntimeSnapshot,
)
from ventwise_core import (
    ComfortObservation,
    DecisionMemory,
    ForecastObservation,
    RecommendationAction,
    RoomObservation,
    RoomProfile,
    SourceReading,
    TemporalTriggerState,
    WindowState,
)
from custom_components.ventwise.application.runtime.integration_runtime import (
    RuntimeState,
)
from ventwise_core import snapshot_from_dict, snapshot_to_dict
from ventwise_core import DecisionEngine


def test_state_helpers_parse_values() -> None:
    assert state_to_float(SimpleNamespace(state="21.5")) == 21.5
    assert state_to_float(SimpleNamespace(state="unknown")) is None
    assert state_to_float(SimpleNamespace(state="not-a-number")) is None
    assert state_to_bool(SimpleNamespace(state="on")) is True


def test_safety_policy_modes_load_into_decision_configuration() -> None:
    config = build_integration_config(
        {
            CONF_SAFETY_SEVERE_WEATHER_MODE: "advisory",
            CONF_SAFETY_RAIN_SNOW_MODE: "blocking",
            CONF_SAFETY_WIND_MODE: "disabled",
            CONF_SAFETY_GUST_MODE: "advisory",
        }
    )

    decision_config = build_decision_config(config)

    assert decision_config.safety_policies.severe_weather.value == "advisory"
    assert decision_config.safety_policies.rain_snow.value == "blocking"
    assert decision_config.safety_policies.wind.value == "disabled"
    assert decision_config.safety_policies.gust.value == "advisory"


def test_forecast_safety_buffer_is_optional_and_preserved() -> None:
    unset = build_integration_config({})
    configured = build_integration_config({CONF_FORECAST_SAFETY_BUFFER_MINUTES: "7"})

    assert unset.forecast_safety_buffer_minutes is None
    assert configured.forecast_safety_buffer_minutes == 7
    assert build_forecast_safety_config(configured).safety_buffer_minutes == 7


def test_temporal_hysteresis_configuration_is_loaded_for_the_engine() -> None:
    config = build_integration_config(
        {
            CONF_TEMPORAL_ACTIVATION_PERSISTENCE_MINUTES: "1",
            CONF_TEMPORAL_RECOVERY_PERSISTENCE_MINUTES: "4",
            CONF_TEMPORAL_RECOMMENDATION_STABILITY_MINUTES: "3",
        }
    )

    temporal = build_decision_config(config).temporal_policy

    assert temporal.activation_persistence.total_seconds() == 60
    assert temporal.recovery_persistence.total_seconds() == 240
    assert temporal.recommendation_stability.total_seconds() == 180


def test_current_weather_condition_keeps_source_timestamp_and_provenance() -> None:
    observed_at = datetime(2026, 12, 5, 11, 55, tzinfo=timezone.utc)
    evaluated_at = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    config = build_integration_config(
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.home",
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_room_temperature",
                }
            ],
        }
    )
    states = {
        "weather.home": SimpleNamespace(
            state="rainy",
            attributes={
                "temperature": 18.0,
                "humidity": 60.0,
                "wind_speed": 2.0,
                "wind_gust_speed": 3.0,
            },
            last_updated=observed_at,
        ),
        "sensor.living_room_temperature": SimpleNamespace(
            state="23.0", last_updated=observed_at
        ),
    }

    rooms, outdoor = build_room_profiles(config, states.get)
    snapshot = build_decision_snapshot(rooms, outdoor, evaluated_at)
    condition = snapshot.outdoor.weather_condition

    assert condition is not None
    assert condition.value == "rainy"
    assert condition.observed_at == observed_at
    assert condition.source_id == "weather.home"


def test_unknown_weather_entity_state_is_not_treated_as_clear_weather() -> None:
    config = build_integration_config(
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.home",
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_room_temperature",
                }
            ],
        }
    )
    states = {
        "weather.home": SimpleNamespace(
            state="unknown",
            attributes={"temperature": 18.0, "humidity": 60.0},
        ),
        "sensor.living_room_temperature": SimpleNamespace(state="23.0"),
    }

    _, outdoor = build_room_profiles(config, states.get)

    assert outdoor is not None
    assert outdoor.weather_condition is None
    assert outdoor.safety_evidence_configured is True


def test_room_co2_status_distinguishes_disabled_and_unavailable() -> None:
    disabled = build_integration_config(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                    CONF_ROOM_CO2_ENTITY_ID: "sensor.room_co2",
                    CONF_ROOM_CO2_ENABLED: False,
                }
            ]
        }
    ).rooms[0]
    unavailable = build_integration_config(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                    CONF_ROOM_CO2_ENTITY_ID: "sensor.room_co2",
                    CONF_ROOM_CO2_ENABLED: True,
                }
            ]
        }
    ).rooms[0]

    states = {"sensor.room_co2": SimpleNamespace(state="unavailable")}

    assert room_co2_status(disabled, states.get) == "disabled"
    assert room_co2_status(unavailable, states.get) == "unavailable"
    assert state_to_bool(SimpleNamespace(state="off")) is False
    assert state_to_bool(SimpleNamespace(state="1")) is True
    assert state_to_bool(SimpleNamespace(state="0")) is False


def test_quiet_hours_support_wraparound_midnight() -> None:
    now = datetime(2026, 7, 20, 1, 30, 0)

    assert is_quiet_hours_active(now, "22:00:00", "07:00:00") is True
    assert is_quiet_hours_active(now, "08:00:00", "21:00:00") is False


def test_build_runtime_config_and_room_profiles() -> None:
    config = build_integration_config(
        {
            CONF_TARGET_TEMPERATURE_C: 22.0,
            CONF_AUTO_COMFORT_TEMPERATURE: True,
            CONF_COOLDOWN_MINUTES: 60,
            CONF_STABILITY_MINUTES: 10,
            CONF_QUIET_HOURS_ENABLED: True,
            CONF_QUIET_HOURS_START: "22:00:00",
            CONF_QUIET_HOURS_END: "07:00:00",
            CONF_ENABLED: True,
            CONF_OUTDOOR_TEMPERATURE_ENTITY_ID: "sensor.outdoor_temp",
            CONF_OUTDOOR_HUMIDITY_ENTITY_ID: "sensor.outdoor_humidity",
            CONF_NOTIFICATION_DEVICE_ID: ["device-123", "device-456"],
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                    CONF_ROOM_HUMIDITY_ENTITY_ID: "sensor.room_humidity",
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED: True,
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C: 23.0,
                    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED: True,
                    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE: 55.0,
                }
            ],
        }
    )

    assert config.enabled is True
    assert config.auto_comfort_temperature_enabled is True
    assert config.home_assistant_notification_enabled is False
    assert config.notification_device_ids == ("device-123", "device-456")
    assert config.rooms[0].name == "Camera"
    assert config.rooms[0].target_temperature_c_override_enabled is True
    assert config.rooms[0].target_temperature_c_override == 23.0
    assert config.rooms[0].target_humidity_percent_override_enabled is True
    assert config.rooms[0].target_humidity_percent_override == 55.0

    fake_states = {
        "sensor.outdoor_temp": SimpleNamespace(state="20.0"),
        "sensor.outdoor_humidity": SimpleNamespace(state="55"),
        "sensor.room_temp": SimpleNamespace(state="26.0"),
        "sensor.room_humidity": SimpleNamespace(state="60"),
    }

    rooms, outdoor = build_room_profiles(config, fake_states.get)

    assert outdoor is not None
    assert outdoor.temperature_c == 20.0
    assert len(rooms) == 1
    assert rooms[0].name == "Camera"


def test_build_room_profiles_uses_global_co2_for_rooms_without_local_sensor() -> None:
    config = build_integration_config(
        {
            CONF_CO2_ENABLED: True,
            CONF_CO2_ENTITY_ID: "sensor.home_co2",
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                },
                {
                    CONF_ROOM_NAME: "Studio",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.studio_temp",
                    CONF_ROOM_CO2_ENTITY_ID: "sensor.studio_co2",
                },
            ],
        }
    )
    states = {
        "sensor.home_co2": SimpleNamespace(
            state="900", attributes={"unit_of_measurement": "ppm"}
        ),
        "sensor.studio_co2": SimpleNamespace(
            state="1400", attributes={"unit_of_measurement": "ppm"}
        ),
        "sensor.room_temp": SimpleNamespace(state="22"),
        "sensor.studio_temp": SimpleNamespace(state="22"),
    }

    rooms, _ = build_room_profiles(config, states.get)

    assert rooms[0].co2_ppm == 900.0
    assert rooms[0].co2_source is not None
    assert rooms[0].co2_source.source_id == "sensor.home_co2"
    assert rooms[1].co2_ppm == 1400.0
    assert rooms[1].co2_source is not None
    assert rooms[1].co2_source.source_id == "sensor.studio_co2"


def test_build_room_profiles_only_reads_co2_for_enabled_rooms() -> None:
    config = build_integration_config(
        {
            CONF_CO2_ENABLED: True,
            CONF_CO2_ENTITY_ID: "sensor.home_co2",
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Enabled",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.enabled_temp",
                    CONF_ROOM_CO2_ENABLED: True,
                    CONF_ROOM_CO2_ENTITY_ID: "sensor.enabled_co2",
                },
                {
                    CONF_ROOM_NAME: "Disabled",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.disabled_temp",
                    CONF_ROOM_CO2_ENABLED: False,
                    CONF_ROOM_CO2_ENTITY_ID: "sensor.disabled_co2",
                },
            ],
        }
    )
    states = {
        "sensor.enabled_temp": SimpleNamespace(state="22"),
        "sensor.enabled_co2": SimpleNamespace(
            state="1400", attributes={"unit_of_measurement": "ppm"}
        ),
        "sensor.disabled_temp": SimpleNamespace(state="22"),
        "sensor.disabled_co2": SimpleNamespace(
            state="1800", attributes={"unit_of_measurement": "ppm"}
        ),
    }

    rooms, _ = build_room_profiles(config, states.get)

    assert rooms[0].co2_ppm == 1400.0
    assert rooms[1].co2_ppm is None


def test_find_room_recommendation_matches_legacy_room_without_room_id() -> None:
    from custom_components.ventwise.application.runtime.integration_runtime import (
        find_room_recommendation,
    )
    from ventwise_core import RecommendationAction, RoomRecommendation

    recommendation = RoomRecommendation(
        room_name="Bedroom",
        room_id="Bedroom",
        action=RecommendationAction.VENTILATE,
        reason="High CO₂",
        target_perceived_c=22.0,
        indoor_perceived_c=22.0,
        outdoor_perceived_c=20.0,
        suggested_comfort_temperature_c=22.0,
    )
    summary = SimpleNamespace(room_recommendations=(recommendation,))
    room = SimpleNamespace(room_id=None, name="Bedroom")

    assert find_room_recommendation(summary, room) is recommendation


def test_build_runtime_config_uses_safe_defaults_for_quiet_hours() -> None:
    config = build_integration_config(
        {
            CONF_QUIET_HOURS_START: None,
            CONF_QUIET_HOURS_END: "",
        }
    )

    assert config.quiet_hours_start == "22:00:00"
    assert config.quiet_hours_end == "07:00:00"
    assert config.diagnostic_notification_level == "essential"
    assert config.safety_bypass_quiet_hours is False

    config = build_integration_config(
        {
            CONF_QUIET_HOURS_START: time(23, 30),
            CONF_QUIET_HOURS_END: time(6, 15),
        }
    )

    assert config.quiet_hours_start == "23:30:00"
    assert config.quiet_hours_end == "06:15:00"


def test_build_room_profiles_skips_missing_sensor_values() -> None:
    config = build_integration_config(
        {
            CONF_TARGET_TEMPERATURE_C: 22.0,
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                    CONF_ROOM_HUMIDITY_ENTITY_ID: "sensor.room_humidity",
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED: True,
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C: 23.0,
                }
            ],
        }
    )

    rooms, outdoor = build_room_profiles(config, {}.get)

    assert outdoor is None
    assert rooms == []


def test_room_window_states_aggregate_contacts_and_keep_unconfigured_rooms_compatible() -> (
    None
):
    config = build_integration_config(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temperature",
                    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS: [
                        "binary_sensor.living_left",
                        "binary_sensor.living_right",
                    ],
                },
                {
                    CONF_ROOM_NAME: "Bedroom",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.bedroom_temperature",
                },
            ]
        }
    )

    states = {
        "binary_sensor.living_left": SimpleNamespace(state="off"),
        "binary_sensor.living_right": SimpleNamespace(state="on"),
    }

    assert room_window_states(config, states.get) == {
        "Living room": "open",
        "Bedroom": "not_configured",
    }


def test_room_window_states_report_unavailable_when_no_contact_is_open() -> None:
    config = build_integration_config(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temperature",
                    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS: [
                        "binary_sensor.living_left",
                        "binary_sensor.living_right",
                    ],
                }
            ]
        }
    )

    states = {
        "binary_sensor.living_left": SimpleNamespace(state="off"),
        "binary_sensor.living_right": SimpleNamespace(state="unavailable"),
    }

    assert room_window_states(config, states.get) == {"Living room": "unknown"}


def test_room_window_states_report_unknown_for_mixed_known_and_unknown_contacts() -> (
    None
):
    config = build_integration_config(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temperature",
                    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS: [
                        "binary_sensor.living_left",
                        "binary_sensor.living_right",
                    ],
                }
            ]
        }
    )

    states = {
        "binary_sensor.living_left": SimpleNamespace(state="off"),
        "binary_sensor.living_right": SimpleNamespace(state="unknown"),
    }

    assert room_window_states(config, states.get) == {"Living room": "unknown"}


def test_room_window_states_apply_per_contact_inversion() -> None:
    config = build_integration_config(
        {
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Living room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.living_temperature",
                    CONF_ROOM_WINDOW_SENSOR_ENTITY_IDS: ["binary_sensor.living_window"],
                    "window_sensor_inverted_entity_ids": [
                        "binary_sensor.living_window"
                    ],
                }
            ]
        }
    )

    assert room_window_states(
        config,
        {"binary_sensor.living_window": SimpleNamespace(state="on")}.get,
    ) == {"Living room": "closed"}


def test_build_room_profiles_preserves_missing_outdoor_humidity() -> None:
    config = build_integration_config(
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.home",
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                }
            ],
        }
    )

    fake_states = {
        "weather.home": SimpleNamespace(
            state="sunny",
            attributes={"temperature": 20.0},
        ),
        "sensor.room_temp": SimpleNamespace(state="25.0"),
    }

    rooms, outdoor = build_room_profiles(config, fake_states.get)

    assert outdoor is not None
    assert outdoor.temperature_c == 20.0
    assert outdoor.humidity_percent is None
    assert outdoor.wind_speed_m_s is None
    assert len(rooms) == 1


def test_build_room_profiles_reads_wind_gust_from_weather_attributes() -> None:
    config = build_integration_config(
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.home",
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                }
            ],
        }
    )

    fake_states = {
        "weather.home": SimpleNamespace(
            state="rainy",
            attributes={"temperature": 20.0, "humidity": 55.0, "wind_gust_speed": 14.5},
        ),
        "sensor.room_temp": SimpleNamespace(state="25.0"),
    }

    rooms, outdoor = build_room_profiles(config, fake_states.get)

    assert outdoor is not None
    assert outdoor.wind_gust_m_s == 14.5
    assert len(rooms) == 1


def test_decision_snapshot_carries_forecast_and_pressure() -> None:
    config = build_integration_config(
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.home",
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                }
            ],
        }
    )
    states = {
        "weather.home": SimpleNamespace(
            state="sunny",
            attributes={
                "temperature": 20.0,
                "humidity": 50.0,
                "pressure": 1012.0,
                "wind_gust_speed": 8.0,
            },
        ),
        "sensor.room_temp": SimpleNamespace(state="24.0"),
    }
    forecast_series = (
        ForecastObservation(
            valid_at=datetime(2026, 7, 21, 14, 0, tzinfo=timezone.utc),
            observed_at=datetime(2026, 7, 21, 13, 0, tzinfo=timezone.utc),
        ),
    )
    rooms, outdoor = build_room_profiles(
        config,
        states.get,
        forecast=ForecastObservation(temperature_c=18.0, weather_condition="rainy"),
        forecast_series=forecast_series,
    )

    snapshot = build_decision_snapshot(
        rooms,
        outdoor,
        datetime(2026, 7, 21, 13, 0, tzinfo=timezone.utc),
    )

    assert snapshot.outdoor.pressure_hpa is not None
    assert snapshot.outdoor.pressure_hpa.value == 1012.0
    assert snapshot.outdoor.forecast is not None
    assert snapshot.outdoor.forecast.temperature_c == 18.0
    assert snapshot.outdoor.forecast_series == forecast_series
    assert snapshot_from_dict(snapshot_to_dict(snapshot)) == snapshot


def test_build_room_profiles_falls_back_to_weather_state_without_attribute() -> None:
    config = build_integration_config(
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.home",
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                }
            ],
        }
    )

    fake_states = {
        "weather.home": SimpleNamespace(state="21.5", attributes={}),
        "sensor.room_temp": SimpleNamespace(state="25.0"),
    }

    rooms, outdoor = build_room_profiles(config, fake_states.get)

    assert outdoor is not None
    assert outdoor.temperature_c == 21.5
    assert outdoor.humidity_percent is None
    assert outdoor.wind_speed_m_s is None
    assert rooms[0].name == "Camera"


def test_build_room_profiles_skips_unknown_room_temperature() -> None:
    config = build_integration_config(
        {
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.home",
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                    CONF_ROOM_HUMIDITY_ENTITY_ID: "sensor.room_humidity",
                }
            ],
        }
    )

    fake_states = {
        "weather.home": SimpleNamespace(
            state="sunny",
            attributes={"temperature": 20.0, "humidity": 55.0},
        ),
        "sensor.room_temp": SimpleNamespace(state="unknown"),
        "sensor.room_humidity": SimpleNamespace(state="unavailable"),
    }

    rooms, outdoor = build_room_profiles(config, fake_states.get)

    assert outdoor is not None
    assert rooms == []


def test_build_debug_attributes_includes_summary_and_room_details() -> None:
    config = build_integration_config(
        {
            CONF_TARGET_TEMPERATURE_C: 22.0,
            CONF_COOLDOWN_MINUTES: 60,
            CONF_STABILITY_MINUTES: 10,
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                    CONF_ROOM_HUMIDITY_ENTITY_ID: "sensor.room_humidity",
                }
            ],
        }
    )
    room_profiles = [
        RoomProfile(
            name="Camera",
            indoor=RoomObservation(temperature_c=26.0, humidity_percent=60.0),
        )
    ]
    evaluated_at = datetime(2026, 7, 21, 13, 0, tzinfo=timezone.utc)
    outdoor = ComfortObservation(
        temperature_c=20.0,
        humidity_percent=45.0,
        wind_speed_m_s=1.0,
        wind_gust_m_s=1.0,
        weather_condition="sunny",
        weather_condition_source=SourceReading(
            "sunny", "", evaluated_at, "weather.home"
        ),
    )
    summary = decision_to_summary(
        DecisionEngine(build_decision_config(config)),
        build_decision_snapshot(room_profiles, outdoor, evaluated_at),
    )
    snapshot = RuntimeSnapshot(
        summary=summary,
        weather_condition="sunny",
        target_perceived_c=22.0,
        suggested_comfort_temperature_c=summary.suggested_comfort_temperature_c,
        outdoor_perceived_c=20.0,
        active_indoor_perceived_c=23.2,
        outdoor_temperature_c=20.0,
        forecast_temperature_c=24.0,
        outdoor_humidity_percent=45.0,
        wind_speed_m_s=None,
        wind_gust_m_s=None,
        notification_allowed=True,
        quiet_hours_active=False,
        cooldown_active=False,
        enabled=True,
        stable_for_seconds=900,
        last_updated=datetime(2026, 7, 21, 13, 0, tzinfo=timezone.utc),
    )

    attributes = build_debug_attributes(config, snapshot)

    assert "summary_action" not in attributes
    assert "summary_best_room" not in attributes
    assert attributes["weather_condition"] == "sunny"
    assert attributes["target_perceived_c"] == 22.0
    assert attributes["forecast_temperature_c"] == 24.0
    assert (
        attributes["suggested_comfort_temperature_c"]
        == summary.suggested_comfort_temperature_c
    )
    assert attributes["auto_comfort_temperature_enabled"] is False
    assert attributes["outdoor_perceived_c"] == 20.0
    assert attributes["active_indoor_perceived_c"] == 23.2
    assert attributes["notification_allowed"] is True
    assert attributes["room_recommendations"][0]["room_name"] == "Camera"
    assert attributes["room_recommendations"][0]["indoor_perceived_c"] > 0
    assert (
        attributes["room_recommendations"][0]["suggested_comfort_temperature_c"]
        == summary.room_recommendations[0].suggested_comfort_temperature_c
    )
    assert "best_room_recommendation" not in attributes
    encoded = json.dumps(attributes, separators=(",", ":"))
    assert len(encoded.encode("utf-8")) < 16_384
    assert "core_result" not in attributes
    assert "normalized_input_snapshot" not in attributes


def test_room_target_temperature_prefers_enabled_override() -> None:
    config = build_integration_config(
        {
            CONF_TARGET_TEMPERATURE_C: 22.0,
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED: True,
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C: 24.0,
                }
            ],
        }
    )

    assert room_target_temperature_c(config.rooms[0], config) == 24.0


def test_room_target_temperature_falls_back_when_override_disabled() -> None:
    config = build_integration_config(
        {
            CONF_TARGET_TEMPERATURE_C: 22.0,
            CONF_ROOMS: [
                {
                    CONF_ROOM_NAME: "Camera",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.room_temp",
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED: False,
                    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C: 24.0,
                }
            ],
        }
    )

    assert room_target_temperature_c(config.rooms[0], config) == 22.0


def test_runtime_state_round_trips_through_storage() -> None:
    started_at = datetime(2026, 7, 21, 13, 0, tzinfo=timezone.utc)
    notification_at = datetime(2026, 7, 21, 13, 5, tzinfo=timezone.utc)
    stored = dump_runtime_state(
        load_runtime_state(
            {
                CONF_RUNTIME_STATE: {
                    CONF_RUNTIME_LAST_ACTION_SIGNATURE: ["open", "Camera"],
                    CONF_RUNTIME_LAST_ACTION_STARTED_AT: started_at.isoformat(),
                    CONF_RUNTIME_LAST_NOTIFICATION_SIGNATURE: ["open", "Camera"],
                    CONF_RUNTIME_LAST_NOTIFICATION_AT: notification_at.isoformat(),
                }
            }
        )
    )

    runtime_state = stored[CONF_RUNTIME_STATE]
    assert runtime_state[CONF_RUNTIME_LAST_ACTION_SIGNATURE] == ["open", "Camera"]
    assert runtime_state[CONF_RUNTIME_LAST_ACTION_STARTED_AT] == started_at.isoformat()
    assert runtime_state[CONF_RUNTIME_NOTIFICATION_MARKERS] == {
        "Camera": {
            "signature": ["open", "Camera"],
            "notified_at": notification_at.isoformat(),
        }
    }


def test_load_runtime_state_ignores_corrupted_markers() -> None:
    loaded = load_runtime_state(
        {
            CONF_RUNTIME_STATE: {
                CONF_RUNTIME_LAST_ACTION_SIGNATURE: "invalid",
                CONF_RUNTIME_LAST_ACTION_STARTED_AT: "not-a-timestamp",
                CONF_RUNTIME_LAST_NOTIFICATION_SIGNATURE: ["open", "Camera"],
                CONF_RUNTIME_LAST_NOTIFICATION_AT: "2026-07-21T13:05:00+00:00",
            }
        }
    )

    assert loaded.last_action_signature is None
    assert loaded.last_action_started_at is None
    marker = loaded.notification_markers["Camera"]
    assert marker.signature == ("open", "Camera")
    assert marker.notified_at == datetime(2026, 7, 21, 13, 5, tzinfo=timezone.utc)


def test_runtime_state_round_trips_confirmed_ventilation_session_memory() -> None:
    started_at = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    memory = DecisionMemory(
        room_id="room-1",
        last_action=RecommendationAction.VENTILATE,
        last_action_started_at=started_at,
        trigger_states=(TemporalTriggerState("co2_ventilation_demand", started_at),),
        ventilation_started_at=started_at,
        ventilation_deadline=started_at.replace(minute=10),
        ventilation_max_deadline=started_at.replace(minute=30),
        ventilation_total_minutes=10,
        ventilation_confirmed=True,
        last_window_state=WindowState.OPEN,
    )
    dumped = dump_runtime_state(RuntimeState(decision_memories={"room-1": memory}))
    loaded = load_runtime_state(dumped)

    assert loaded.decision_memories == {"room-1": memory}
    assert (
        dump_runtime_state(loaded)[CONF_RUNTIME_STATE][CONF_RUNTIME_DECISION_MEMORIES][
            "room-1"
        ]["ventilation_confirmed"]
        is True
    )


def test_runtime_state_ignores_invalid_temporal_memory() -> None:
    loaded = load_runtime_state(
        {
            CONF_RUNTIME_STATE: {
                CONF_RUNTIME_DECISION_MEMORIES: {
                    "room-1": {
                        "last_action": "ventilate",
                        "ventilation_started_at": "not-a-date",
                        "ventilation_confirmed": True,
                    }
                }
            }
        }
    )

    assert loaded.decision_memories == {}
