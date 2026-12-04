"""End-to-end current-state journey across HA normalization and the core."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from dataclasses import replace
from types import SimpleNamespace

from custom_components.ventwise.application.notifications.service import build_core_recommendation_payload
from custom_components.ventwise.application.runtime.decision_runtime import (
    build_engine, build_environment_snapshot, build_integration_config,
)
from custom_components.ventwise.const import (
    CONF_OUTDOOR_TEMPERATURE_ENTITY_ID, CONF_ROOMS, CONF_ROOM_NAME,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
)
from ventwise_core.domain.physical_contracts import RecommendationKind


NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)


def _state(entity_id: str, value: str, unit: str):
    return SimpleNamespace(
        entity_id=entity_id, state=value, attributes={"unit_of_measurement": unit}, last_updated=NOW,
    )


def _evaluate(indoor: str, outdoor: str, *, window: str | None = None):
    config = build_integration_config({
        CONF_OUTDOOR_TEMPERATURE_ENTITY_ID: "sensor.outdoor_temperature",
        CONF_ROOMS: [{
            CONF_ROOM_NAME: "Bedroom",
            CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.bedroom_temperature",
            "window_sensor_entity_ids": ["binary_sensor.bedroom_window"] if window is not None else [],
        }],
    }, "journey")
    states = {
        "sensor.bedroom_temperature": _state("sensor.bedroom_temperature", indoor, "°C"),
        "sensor.outdoor_temperature": _state("sensor.outdoor_temperature", outdoor, "°C"),
    }
    if window is not None:
        states["binary_sensor.bedroom_window"] = _state("binary_sensor.bedroom_window", window, "")
    snapshot, safety, _window = build_environment_snapshot(config, states, NOW)
    engine = build_engine(config)
    engine.policy = replace(engine.policy, ordinary_hold=timedelta(0))
    return engine.evaluate(snapshot, safety).decisions[0]


def test_setup_sensor_states_engine_and_localized_advice_form_one_journey():
    decision = _evaluate("27", "22")
    assert decision.action is RecommendationKind.OPEN
    title, message = build_core_recommendation_payload(decision, "Bedroom", language="it")
    assert title
    assert "Bedroom" in message


def test_missing_optional_humidity_does_not_remove_thermal_advice():
    decision = _evaluate("27", "22")
    assert decision.action is RecommendationKind.OPEN
    assert any(item.kind.value == "cooling" and item.severity.value == "high" for item in decision.needs)


def test_observed_open_contact_is_not_mistaken_for_a_new_opening():
    decision = _evaluate("27", "22", window="on")
    assert decision.observed_window_state.value == "open"
