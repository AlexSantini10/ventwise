"""Notification channel and rendering contract tests."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from custom_components.ventwise.application.notifications.service import (
    async_send_notification,
    build_core_recommendation_payload,
    home_assistant_notification_id_for_decision,
    notification_entity_ids_for_device_ids,
)
from ventwise_core.domain.physical_contracts import (
    DataStatus, EnvironmentSnapshot, EnvironmentState, Observation, RecommendationKind,
    RoomConfiguration, RoomState, WindowPosition,
)
from ventwise_core.engine.rule_engine import DecisionEngine, DecisionPolicyConfig, RoomPolicy, SafetyEvidence, SafetyPolicy


NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)


class _FakeEntry:
    def __init__(self, entity_id: str, platform: str | None = None):
        self.entity_id, self.platform = entity_id, platform


class _FakeServices:
    def __init__(self, failing: set[str] = frozenset()):
        self.calls = []
        self.failing = failing

    async def async_call(self, domain, service, service_data, *, target=None, blocking=False):
        self.calls.append((domain, service, service_data, target))
        if target and target.get("entity_id") in self.failing:
            raise RuntimeError("delivery failed")


def _decision():
    def observation(value, unit):
        return Observation(value, unit, DataStatus.MEASURED, NOW, "test")
    room = RoomState("bedroom", EnvironmentState(
        temperature_c=observation(27, "degC"), humidity_percent=observation(50, "%"),
    ), observation(WindowPosition.CLOSED, "window"))
    snapshot = EnvironmentSnapshot(NOW, (room,), EnvironmentState(
        temperature_c=observation(22, "degC"), humidity_percent=observation(50, "%"),
    ))
    config = DecisionPolicyConfig((RoomPolicy(RoomConfiguration("bedroom", target_temperature_c=22)),), SafetyPolicy())
    return DecisionEngine(config).evaluate(snapshot, SafetyEvidence()).rooms[0]


def test_notification_entity_resolution_filters_and_deduplicates_channels(monkeypatch):
    from custom_components.ventwise.application.notifications import service
    registry = SimpleNamespace(entities={})
    monkeypatch.setattr(service.er, "async_get", lambda _hass: registry)
    monkeypatch.setattr(service.er, "async_entries_for_device", lambda _registry, _id: [
        _FakeEntry("notify.mobile_app_alice"), _FakeEntry("sensor.alice_battery"),
        _FakeEntry("notify.mobile_app_alice"),
    ])
    monkeypatch.setattr(service.dr, "async_get", lambda _hass: SimpleNamespace(async_get=lambda _id: None))
    assert notification_entity_ids_for_device_ids(object(), ["device-1"]) == ("notify.mobile_app_alice",)


@pytest.mark.parametrize("language", ("en", "it-IT", "fr"))
def test_recommendation_payload_uses_reason_fallback_and_stable_room_identity(language):
    decision = _decision()
    title, message = build_core_recommendation_payload(decision, "Bedroom", language=language)
    assert title
    assert "Bedroom" in message
    assert home_assistant_notification_id_for_decision(decision) == "ventwise_recommendation_bedroom"


def test_notification_delivers_to_each_selected_channel_without_actions():
    hass = SimpleNamespace(services=_FakeServices(), config=SimpleNamespace(language="en"))
    delivered = asyncio.run(async_send_notification(
        hass, ["notify.mobile_app_alice", "notify.telegram"], title="VentWise", message="Bedroom: open windows.",
    ))
    assert delivered
    assert [call[0:2] for call in hass.services.calls] == [("notify", "send_message"), ("notify", "send_message")]
    assert all("actions" not in call[2] for call in hass.services.calls)


def test_home_assistant_persistent_notification_uses_replaceable_id():
    hass = SimpleNamespace(services=_FakeServices(), config=SimpleNamespace(language="en"))
    assert asyncio.run(async_send_notification(
        hass, (), title="VentWise", message="Bedroom: close.", send_to_home_assistant=True,
        home_assistant_notification_id="ventwise_recommendation_bedroom",
    ))
    assert hass.services.calls[0][2]["notification_id"] == "ventwise_recommendation_bedroom"


def test_channel_failure_is_reported_without_claiming_delivery(caplog):
    hass = SimpleNamespace(services=_FakeServices({"notify.broken"}), config=SimpleNamespace(language="en"))
    assert not asyncio.run(async_send_notification(
        hass, ["notify.broken"], title="VentWise", message="Bedroom: open windows.",
    ))
    assert hass.services.calls[-1][0:2] == ("persistent_notification", "create")
    assert hass.services.calls[-1][2]["notification_id"] == "ventwise_delivery_failure_notify_broken"
    assert "notify.broken" not in caplog.text
