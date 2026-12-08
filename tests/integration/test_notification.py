"""Tests for notification delivery helpers."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from ventwise_core import Action, Advice, OpeningStatus, RoomDecision, RoomMetrics, Urgency
from custom_components.ventwise.application.notifications.service import (
    async_send_notification,
    build_advice_explanation,
    build_room_notification_payload,
    build_on_demand_notification_payload,
    build_diagnostic_notification_payload,
    home_assistant_notification_id_for_room,
    build_recommendation_status,
    home_assistant_delivery_failure_id_for_target,
    notification_entity_ids_for_device_ids,
)


class _FakeEntry:
    def __init__(self, entity_id: str, platform: str | None = None) -> None:
        self.entity_id = entity_id
        self.platform = platform


class _FakeServices:
    def __init__(self, *, failing_target: str | None = None, failing_targets: set[str] | None = None) -> None:
        self.calls: list[tuple[str, str, dict[str, object], dict[str, object] | None]] = []
        self._failing_targets = set(failing_targets or ())
        if failing_target is not None:
            self._failing_targets.add(failing_target)

    async def async_call(self, domain, service, service_data, *, target=None, blocking=False):
        self.calls.append((domain, service, service_data, target))
        if (
            domain == "notify"
            and target is not None
            and target.get("entity_id") in self._failing_targets
        ):
            raise RuntimeError("delivery failed")


def test_notification_entity_resolution_filters_to_notify_entities(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeRegistry:
        pass

    def _fake_async_get(_hass):
        return _FakeRegistry()

    def _fake_entries_for_device(_registry, device_id):
        if device_id == "device-1":
            return [
                _FakeEntry("notify.mobile_app_alice"),
                _FakeEntry("sensor.alice_battery"),
                _FakeEntry("notify.mobile_app_alice"),
            ]
        if device_id == "device-2":
            return [
                _FakeEntry("switch.kitchen"),
                _FakeEntry("notify.mobile_app_bob"),
            ]
        return []

    from custom_components.ventwise.application.notifications import service as notification_module

    monkeypatch.setattr(notification_module.er, "async_get", _fake_async_get)
    monkeypatch.setattr(notification_module.er, "async_entries_for_device", _fake_entries_for_device)
    monkeypatch.setattr(
        notification_module.dr,
        "async_get",
        lambda _hass: SimpleNamespace(async_get=lambda _device_id: None),
    )

    result = notification_entity_ids_for_device_ids(object(), ["device-1", "device-2"])

    assert result == ("notify.mobile_app_alice", "notify.mobile_app_bob")


def test_notification_entity_resolution_accepts_a_saved_notify_entity_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.ventwise.application.notifications import service as notification_module

    entity = _FakeEntry("notify.iphone_di_alex", platform="mobile_app")
    entity_registry = SimpleNamespace(async_get=lambda entity_id: entity if entity_id == entity.entity_id else None)
    monkeypatch.setattr(notification_module.er, "async_get", lambda _hass: entity_registry)
    monkeypatch.setattr(
        notification_module.dr,
        "async_get",
        lambda _hass: SimpleNamespace(async_get=lambda _device_id: None),
    )
    monkeypatch.setattr(
        notification_module.er, "async_entries_for_device", lambda _registry, _device_id: []
    )

    assert notification_entity_ids_for_device_ids(object(), ["notify.iphone_di_alex"]) == (
        "notify.iphone_di_alex",
    )


def test_notification_entity_resolution_matches_companion_identifier_after_device_migration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.ventwise.application.notifications import service as notification_module

    entity_registry = SimpleNamespace(
        entities={
            "notify.iphone_di_alex": SimpleNamespace(
                entity_id="notify.iphone_di_alex",
                device_id="legacy-phone-device",
                platform="mobile_app",
                unique_id="phone-uuid",
            )
        }
    )
    device_registry = SimpleNamespace(
        async_get=lambda device_id: (
            SimpleNamespace(identifiers={("mobile_app", "phone-uuid")})
            if device_id == "current-phone-device"
            else None
        )
    )
    monkeypatch.setattr(notification_module.er, "async_get", lambda _hass: entity_registry)
    monkeypatch.setattr(notification_module.dr, "async_get", lambda _hass: device_registry)
    monkeypatch.setattr(
        notification_module.er, "async_entries_for_device", lambda _registry, _device_id: []
    )

    assert notification_entity_ids_for_device_ids(object(), ["current-phone-device"]) == (
        "notify.iphone_di_alex",
    )


def _decision(action, reason="comfort", *, indoor=27.2, outdoor=23.8, target=22.0, urgency=Urgency.COMFORT):
    advice = Advice(action, reason, urgency, 0.8)
    return RoomDecision(
        "room-1", OpeningStatus(), None, advice, advice,
        RoomMetrics(target_perceived_c=target, indoor_perceived_c=indoor, outdoor_perceived_c=outdoor),
    )


def test_room_payload_uses_requested_language() -> None:
    title, message = build_room_notification_payload(
        "Salotto", _decision(Action.OPEN), ventilate_minutes=10, language="it-IT"
    )

    assert title == "Apri le finestre"
    assert message == "VentWise · Salotto: Fuori è più confortevole adesso: 3.4°C più vicino al comfort."


def test_on_demand_notification_is_localized_and_informational() -> None:
    title, message = build_on_demand_notification_payload(
        ("Salotto", _decision(Action.OPEN)), ventilate_minutes=10, language="it-IT"
    )

    assert title == "VentWise · Consiglio richiesto ora"
    assert "VentWise · Salotto" in message
    title, message = build_on_demand_notification_payload(
        None, ventilate_minutes=10, blocked_by="disabled", language="en"
    )
    assert message == "VentWise is disabled."


def test_close_explanation_is_concise_and_localized() -> None:
    explanation = build_advice_explanation(
        _decision(Action.CLOSE, indoor=21.0, outdoor=25.0), ventilate_minutes=10, language="it-IT"
    )

    assert explanation == "Dentro è più confortevole adesso: 2.0°C più vicino al comfort."


def test_brief_ventilation_notification_is_localized_and_includes_duration() -> None:
    title, message = build_room_notification_payload(
        "Camera", _decision(Action.VENTILATE), ventilate_minutes=10, language="it"
    )

    assert title == "Arieggia brevemente"
    assert message == "VentWise · Camera: Arieggia per circa 10 minuti, poi richiudi e ricontrolla."


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("airing_complete", "The airing time is over: close the window."),
        ("severe_weather", "Close the windows now: unsafe weather outside."),
        ("unsafe_wind", "Close the windows now: unsafe weather outside."),
        ("forecast_weather", "Short-term forecast: outside conditions are expected to become less comfortable soon."),
    ],
)
def test_time_and_safety_reasons_have_their_own_texts(reason, expected) -> None:
    decision = _decision(Action.CLOSE, reason, urgency=Urgency.SAFETY)
    assert build_advice_explanation(decision, ventilate_minutes=10, language="en") == expected


def test_advice_without_a_comfort_gain_falls_back_to_the_action_text() -> None:
    decision = _decision(Action.CLOSE, indoor=22.0, outdoor=22.0)
    assert build_advice_explanation(decision, ventilate_minutes=10, language="en") == "Close windows."


def test_home_assistant_notification_id_is_stable_per_room() -> None:
    assert home_assistant_notification_id_for_room("camera-1") == "ventwise_recommendation_camera-1"
    assert home_assistant_notification_id_for_room("Living Room") == "ventwise_recommendation_living_room"
    assert home_assistant_notification_id_for_room("camera-1") == "ventwise_recommendation_camera-1"


def test_delivery_failure_notification_id_is_stable_per_target() -> None:
    assert home_assistant_delivery_failure_id_for_target("notify.mobile_app_alice") == (
        "ventwise_notification_delivery_failure_notify_mobile_app_alice"
    )
    assert home_assistant_delivery_failure_id_for_target("notify.mobile_app_bob") == (
        "ventwise_notification_delivery_failure_notify_mobile_app_bob"
    )
    assert home_assistant_delivery_failure_id_for_target(None) == (
        "ventwise_notification_delivery_failure_general"
    )


def test_diagnostic_payload_is_localized() -> None:
    assert build_diagnostic_notification_payload("no_enabled_rooms", language="it") == (
        "VentWise richiede una stanza attiva",
        "Non sono configurate stanze attive.",
    )


def test_recommendation_status_is_localized() -> None:
    assert build_recommendation_status(blocked_by="stability", language="it") == (
        "In attesa che la raccomandazione resti stabile."
    )


def test_async_send_notification_does_not_create_delivery_debug_on_success() -> None:
    hass = type("Hass", (), {"services": _FakeServices(), "config": type("Config", (), {"language": "it"})()})()

    result = asyncio.run(
        async_send_notification(
            hass,
            ["notify.mobile_app_alice"],
            title="VentWise",
            message="Camera: open windows.",
            device_ids=["device-1"],
        )
    )

    assert result is True
    assert hass.services.calls[0][:2] == ("notify", "send_message")
    assert hass.services.calls[0][2]["message"] == "Camera: open windows."
    assert len(hass.services.calls) == 1


def test_async_send_notification_delivers_to_home_assistant_when_selected() -> None:
    hass = type("Hass", (), {"services": _FakeServices(), "config": type("Config", (), {"language": "it"})()})()

    result = asyncio.run(
        async_send_notification(
            hass,
            [],
            title="VentWise",
            message="Camera: open windows.",
            send_to_home_assistant=True,
        )
    )

    assert result is True
    assert hass.services.calls == [
        (
            "persistent_notification",
            "create",
            {
                "title": "VentWise",
                "message": "Camera: open windows.",
                "notification_id": "ventwise_recommendation",
            },
            None,
        )
    ]


def test_async_send_notification_never_adds_automation_actions() -> None:
    hass = type("Hass", (), {"services": _FakeServices(), "config": SimpleNamespace(language="en")})()

    result = asyncio.run(
        async_send_notification(
            hass,
            ["notify.mobile_app_alice", "notify.telegram"],
            title="Open windows",
            message="Bedroom: fresh air helps.",
        )
    )

    assert result is True
    assert [call[:2] for call in hass.services.calls] == [
        ("notify", "send_message"),
        ("notify", "send_message"),
    ]
    assert all("data" not in call[2] for call in hass.services.calls)


def test_async_send_notification_reports_failure_to_home_assistant(caplog: pytest.LogCaptureFixture) -> None:
    hass = type("Hass", (), {"services": _FakeServices(failing_target="notify.mobile_app_alice"), "config": type("Config", (), {"language": "it"})()})()

    with caplog.at_level("ERROR"):
        result = asyncio.run(
            async_send_notification(
                hass,
                ["notify.mobile_app_alice"],
                title="VentWise",
                message="Camera: open windows.",
                device_ids=["device-1"],
            )
        )

    assert result is False
    assert hass.services.calls[-1][:2] == ("persistent_notification", "create")
    assert hass.services.calls[-1][2]["title"] == "Consegna notifica VentWise fallita"
    assert hass.services.calls[-1][2]["notification_id"] == (
        "ventwise_notification_delivery_failure_notify_mobile_app_alice"
    )
    assert any(record.exc_info for record in caplog.records)
    assert "notify.mobile_app_alice" not in caplog.text


def test_async_send_notification_keeps_failures_separate_per_target() -> None:
    hass = type(
        "Hass",
        (),
        {
            "services": _FakeServices(
                failing_targets={"notify.mobile_app_alice", "notify.mobile_app_bob"}
            ),
            "config": type("Config", (), {"language": "en"})(),
        },
    )()

    result = asyncio.run(
        async_send_notification(
            hass,
            ["notify.mobile_app_alice", "notify.mobile_app_bob"],
            title="VentWise",
            message="Camera: open windows.",
        )
    )

    assert result is False
    failure_ids = [
        call[2]["notification_id"]
        for call in hass.services.calls
        if call[0:2] == ("persistent_notification", "create")
    ]
    assert failure_ids == [
        "ventwise_notification_delivery_failure_notify_mobile_app_alice",
        "ventwise_notification_delivery_failure_notify_mobile_app_bob",
    ]


def test_async_send_notification_reports_missing_targets(caplog: pytest.LogCaptureFixture) -> None:
    hass = type("Hass", (), {"services": _FakeServices(), "config": type("Config", (), {"language": "it"})()})()

    with caplog.at_level("ERROR"):
        result = asyncio.run(
            async_send_notification(
                hass,
                [],
                title="VentWise",
                message="Camera: open windows.",
                device_ids=["device-1"],
            )
        )

    assert result is False
    assert hass.services.calls[-1][:2] == ("persistent_notification", "create")
    assert hass.services.calls[-1][2]["title"] == "Consegna notifica VentWise fallita"
    assert hass.services.calls[-1][2]["notification_id"] == (
        "ventwise_notification_delivery_failure_general"
    )
    assert any(record.exc_info for record in caplog.records)
    assert "device-1" not in caplog.text


# --- air-quality section ---------------------------------------------------------


def _with_air(reason, *, comfort=Action.NONE, air=Action.VENTILATE, score=0.8):
    decision = _decision(comfort, "comfort_open" if comfort is not Action.NONE else "insufficient_benefit")
    from dataclasses import replace

    return replace(decision, air=Advice(air, reason, Urgency.COMFORT, score))


@pytest.mark.parametrize(
    ("language", "reason", "fragment"),
    [
        ("en", "co2_ventilation", "Indoor CO₂ is high"),
        ("en", "humidity_high", "Indoor humidity is high"),
        ("en", "humidity_surge", "Humidity rose quickly"),
        ("it", "co2_ventilation", "La CO₂ in casa è alta"),
        ("it", "humidity_surge", "salita rapidamente"),
        ("es", "humidity_high", "humedad interior es alta"),
        ("fr", "co2_ventilation", "Le CO₂ intérieur est élevé"),
        ("de", "humidity_surge", "schnell gestiegen"),
        ("ru", "co2_ventilation", "Уровень CO₂"),
        ("zh-Hans", "humidity_high", "室内湿度偏高"),
    ],
)
def test_air_reasons_are_localized_and_include_the_duration(language, reason, fragment) -> None:
    decision = _with_air(reason)
    message = build_advice_explanation(
        decision, ventilate_minutes=10, language=language, advice=decision.air
    )
    assert fragment in message
    assert "10" in message
    assert "{" not in message


def test_air_payload_describes_the_air_advice_not_the_comfort_one() -> None:
    decision = _with_air("co2_ventilation", comfort=Action.OPEN)
    title, message = build_room_notification_payload(
        "Camera", decision, ventilate_minutes=10, language="en", advice=decision.air
    )
    assert title == "Ventilate briefly"
    assert message.startswith("VentWise · Camera: Indoor CO₂ is high")
    # The comfort advice of the same room is still its own, different message.
    _, comfort_message = build_room_notification_payload("Camera", decision, ventilate_minutes=10, language="en")
    assert "outside is more comfortable" in comfort_message.lower() or "closer to comfort" in comfort_message


def test_air_section_notifies_independently_of_comfort() -> None:
    from datetime import datetime, timezone

    from custom_components.ventwise.application.coordinator import VentWiseCoordinator
    from ventwise_core import HomeDecision

    room = SimpleNamespace(room_id="r1", name="Camera")
    coordinator = object.__new__(VentWiseCoordinator)
    coordinator._markers = {}
    coordinator._config = SimpleNamespace(
        enabled=True, rooms=[room], notification_enabled=True, notification_device_ids=("d1",),
        home_assistant_notification_enabled=False, cooldown_minutes=30, stability_minutes=0,
        minimum_score=0.35, safety_bypass_quiet_hours=False,
    )
    now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    decision = HomeDecision(
        now, {"r1": _with_air("co2_ventilation", comfort=Action.OPEN)}, "r1", "safe", None, None, (), "r1"
    )
    snapshot = SimpleNamespace(quiet_hours_active=False)

    jobs = coordinator._plan_deliveries(decision, now, snapshot)
    assert [job[3] for job in jobs] == ["comfort", "air"]
    assert set(coordinator._markers) == {"r1", "r1:air"}
    # Both are now reserved: the same decision does not notify twice.
    assert coordinator._plan_deliveries(decision, now, snapshot) == []


def test_snapshot_best_advice_picks_the_most_urgent_section() -> None:
    from dataclasses import replace
    from datetime import datetime, timezone

    from custom_components.ventwise.application.runtime.snapshot import RuntimeSnapshot
    from ventwise_core import HomeDecision

    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def best(room):
        decision = HomeDecision(now, {"r1": room}, "r1", "safe", None, None, (), "r1")
        return RuntimeSnapshot(decision=decision).best_advice()

    # The comfort advice scores 0.8: a stronger air need wins, a weaker one does not.
    assert best(_with_air("co2_ventilation", comfort=Action.OPEN, score=0.9))[1].reason == "co2_ventilation"
    assert best(_with_air("co2_ventilation", comfort=Action.OPEN, score=0.6))[1].reason == "comfort_open"
    # A safety advice always outranks a higher-scoring air need.
    safety = replace(_with_air("co2_ventilation", score=1.0), active=Advice(Action.CLOSE, "severe_weather", Urgency.SAFETY, 0.5))
    assert best(safety)[1].reason == "severe_weather"
    # Nothing to advise in either section.
    assert best(_with_air("air_ok", air=Action.NONE)) is None


def _coordinator_for_merge():
    from datetime import datetime, timezone

    from custom_components.ventwise.application.coordinator import VentWiseCoordinator
    from ventwise_core import HomeDecision

    room = SimpleNamespace(room_id="r1", name="Bagno")
    coordinator = object.__new__(VentWiseCoordinator)
    coordinator._markers = {}
    coordinator._config = SimpleNamespace(
        enabled=True, rooms=[room], notification_enabled=True, notification_device_ids=("d1",),
        home_assistant_notification_enabled=False, cooldown_minutes=30, stability_minutes=0,
        minimum_score=0.35, safety_bypass_quiet_hours=False,
    )
    now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    comfort = _decision(Action.VENTILATE, "comfort_ventilate")
    from dataclasses import replace

    decision = replace(comfort, air=Advice(Action.VENTILATE, "humidity_surge", Urgency.COMFORT, 0.8))
    home = HomeDecision(now, {"r1": decision}, "r1", "safe", None, None, (), "r1")
    return coordinator, home, now, SimpleNamespace(quiet_hours_active=False)


def test_same_action_in_both_sections_sends_one_air_notice() -> None:
    coordinator, home, now, snapshot = _coordinator_for_merge()

    jobs = coordinator._plan_deliveries(home, now, snapshot)

    assert [job[3] for job in jobs] == ["air"]
    assert set(coordinator._markers) == {"r1", "r1:air"}
    assert coordinator._plan_deliveries(home, now, snapshot) == []


def test_failed_merged_delivery_restores_both_markers() -> None:
    import asyncio

    coordinator, home, now, snapshot = _coordinator_for_merge()
    job = coordinator._plan_deliveries(home, now, snapshot)[0]

    async def failing_send(*args, **kwargs):
        return False

    coordinator._delivery_lock = asyncio.Lock()
    coordinator._async_send_room = failing_send
    asyncio.run(coordinator._async_deliver(job))

    assert coordinator._markers == {}


def _staggered_homes(first: str):
    """Decisions where one section advises ventilate first and the other joins a step later."""
    from dataclasses import replace
    from datetime import timedelta

    from ventwise_core import HomeDecision

    coordinator, _, now, snapshot = _coordinator_for_merge()
    base = _decision(Action.VENTILATE, "comfort_ventilate")
    idle = Advice(Action.NONE, "air_ok", Urgency.COMFORT, 0.0)
    surge = Advice(Action.VENTILATE, "humidity_surge", Urgency.COMFORT, 0.8)
    comfort_idle = replace(base, active=Advice(Action.NONE, "comfort_ok", Urgency.COMFORT, 0.0))
    if first == "comfort":
        early, late = replace(base, air=idle), replace(base, air=surge)
    else:
        early, late = replace(comfort_idle, air=surge), replace(base, air=surge)

    def home(room, at):
        return HomeDecision(at, {"r1": room}, "r1", "safe", None, None, (), "r1")

    return coordinator, snapshot, home(early, now), home(late, now + timedelta(minutes=1)), now, home(late, now + timedelta(minutes=45))


@pytest.mark.parametrize("first", ["comfort", "air"])
def test_second_section_with_the_same_action_does_not_notify_a_step_later(first) -> None:
    coordinator, snapshot, early, late, now, much_later = _staggered_homes(first)
    from datetime import timedelta

    assert len(coordinator._plan_deliveries(early, now, snapshot)) == 1
    # The other section becomes eligible a minute later: it must stay silent...
    assert coordinator._plan_deliveries(late, now + timedelta(minutes=1), snapshot) == []
    # ...and also once the cooldown has expired (its marker was recorded silently).
    assert coordinator._plan_deliveries(much_later, now + timedelta(minutes=45), snapshot) == []
    assert set(coordinator._markers) == {"r1", "r1:air"}
