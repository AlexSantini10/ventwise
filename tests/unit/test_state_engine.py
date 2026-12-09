"""Behavioural tests of the event-driven state engine."""

from __future__ import annotations

import pytest
from datetime import timedelta

from ventwise_core import (
    Action, ContactUpdated, Forecast, ForecastUpdated, Opening, Origin, Signal, Tick, Urgency,
    export_runtime, restore_runtime,
)
from tests.unit.engine_harness import ROOM, T0, Scenario, config, safe_forecast

pytestmark = pytest.mark.unit


def _settled_closed(scn: Scenario, **env):
    scn.step(*scn.env(**env), scn.contact(False))
    return scn.step(seconds=0)


# --- opening state ----------------------------------------------------------


def test_first_contact_data_is_committed_immediately():
    scn = Scenario()
    scn.step(*scn.env(), scn.contact(False))
    assert scn.room.opening.state is Opening.CLOSED


def test_bounce_inside_settle_window_is_not_a_transition():
    scn = Scenario()
    scn.step(*scn.env(), scn.contact(False))
    scn.step(scn.contact(True), seconds=10)
    assert scn.room.opening.state is Opening.CLOSED
    scn.step(scn.contact(False), seconds=12)
    scn.step(Tick(scn.t), seconds=30)
    assert scn.room.opening.state is Opening.CLOSED
    assert scn.room.session is None


def test_transition_commits_after_settle_with_original_time():
    scn = Scenario()
    scn.step(*scn.env(), scn.contact(False))
    scn.step(scn.contact(True), seconds=10)
    deadline = scn.decision.next_deadline
    assert deadline == T0 + timedelta(seconds=15)
    scn.step(Tick(deadline), seconds=15)
    assert scn.room.opening.state is Opening.OPEN
    assert scn.room.opening.since == T0 + timedelta(seconds=10)


def test_any_open_contact_proves_open_even_if_another_is_unavailable():
    from ventwise_core import EngineConfig, RoomSettings
    cfg = EngineConfig(settle_seconds=0, rooms={ROOM: RoomSettings(ROOM, "L", contact_ids=("c1", "c2"))})
    scn = Scenario(cfg)
    scn.step(*scn.env(), scn.contact(True), scn.contact(None, cid="c2"))
    assert scn.room.opening.state is Opening.OPEN


def test_closed_requires_every_contact_closed():
    from ventwise_core import EngineConfig, RoomSettings
    cfg = EngineConfig(settle_seconds=0, rooms={ROOM: RoomSettings(ROOM, "L", contact_ids=("c1", "c2"))})
    scn = Scenario(cfg)
    scn.step(*scn.env(), scn.contact(False), scn.contact(None, cid="c2"))
    assert scn.room.opening.state is Opening.UNKNOWN
    assert scn.room.opening.reason == "contact_partial"


def test_all_contacts_unavailable_is_unknown():
    scn = Scenario()
    scn.step(*scn.env(), scn.contact(None))
    assert scn.room.opening.state is Opening.UNKNOWN
    assert scn.room.opening.reason == "contact_unavailable"


# --- airing sessions ----------------------------------------------------------


def test_advised_ventilation_session_runs_to_closing_prompt():
    # indoor 24.5 / outdoor 18 with target 22: only a short exchange fits.
    scn = Scenario()
    _settled_closed(scn, indoor=24.5, outdoor=18.0)
    assert scn.room.active.action is Action.VENTILATE

    scn.step(scn.contact(True), seconds=60)
    scn.step(Tick(scn.t), seconds=66)
    session = scn.room.session
    assert scn.room.opening.state is Opening.OPEN
    assert session.origin is Origin.ADVISED and session.kind is Action.VENTILATE
    assert session.planned_end == T0 + timedelta(seconds=60 + 600)
    assert scn.room.active.action is Action.NONE  # advice satisfied, not re-issued

    scn.step(*scn.env(indoor=24.0, outdoor=18.0), seconds=60 + 600)
    assert scn.room.active.action is Action.CLOSE
    assert scn.room.active.reason == "airing_complete"
    assert scn.room.active.immediate

    scn.step(scn.contact(False), seconds=60 + 700)
    scn.step(Tick(scn.t), seconds=60 + 706)
    assert scn.room.session is None
    assert scn.room.opening.state is Opening.CLOSED


def test_spontaneous_opening_has_no_planned_end():
    scn = Scenario()
    _settled_closed(scn, indoor=22.0, outdoor=22.0)
    scn.step(scn.contact(True), seconds=60)
    scn.step(Tick(scn.t), seconds=66)
    assert scn.room.session.origin is Origin.SPONTANEOUS
    assert scn.room.session.planned_end is None


def test_open_window_with_cold_outdoor_gets_comfort_close():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=2.0), scn.contact(True))
    assert scn.room.opening.state is Opening.OPEN
    assert scn.room.active.action is Action.CLOSE
    assert scn.room.active.urgency is Urgency.COMFORT


def test_advice_that_is_already_satisfied_is_never_produced():
    scn = Scenario()
    scn.step(*scn.env(indoor=26.0, outdoor=18.0), scn.contact(True))
    assert scn.room.desired.action is not Action.OPEN
    assert scn.room.desired.action is not Action.VENTILATE
    scn.step(*scn.env(indoor=30.0, outdoor=18.0), scn.contact(False), seconds=0)
    assert scn.room.desired.action is not Action.CLOSE


# --- freshness ------------------------------------------------------------------


def test_steady_sensor_that_keeps_reporting_stays_fresh():
    scn = Scenario()
    scn.step(*scn.env(indoor=26.0, outdoor=18.0), scn.contact(False))
    # value unchanged for 90 minutes but re-confirmed 1 minute ago
    scn.step(scn.reading(Signal.INDOOR_TEMPERATURE, 26.0, age=90 * 60, confirmed_age=60),
             scn.reading(Signal.OUTDOOR_TEMPERATURE, 18.0, age=90 * 60, confirmed_age=60),
             seconds=90 * 60)
    assert scn.room.desired.reason != "insufficient_evidence"


def test_unreported_sensor_expires_at_max_age_and_wakes_the_engine():
    scn = Scenario()
    scn.step(*scn.env(indoor=26.0, outdoor=18.0), scn.contact(False))
    assert scn.room.desired.action is not Action.NONE
    deadline = scn.decision.next_deadline
    assert deadline is not None
    scn.step(Tick(deadline), seconds=(deadline - T0).total_seconds())
    assert scn.room.desired.reason in ("insufficient_evidence", "safety_unverified", "forecast_uncertain")

def test_a_source_that_stops_providing_an_optional_signal_is_missing_not_unavailable():
    scn = Scenario()
    scn.step(*scn.env(), scn.contact(False))
    scn.step(scn.reading(Signal.OUTDOOR_PRESSURE, None, room=None, available=False), seconds=1)
    assert "outdoor.pressure:unavailable" in scn.decision.issues
    # The source is back but no longer carries the attribute: the stale
    # "unavailable" reading must not linger as a permanent issue.
    scn.step(scn.reading(Signal.OUTDOOR_PRESSURE, None, room=None, available=True), seconds=1)
    assert not any(issue.startswith("outdoor.pressure") for issue in scn.decision.issues)


def test_future_timestamp_is_rejected():
    scn = Scenario()
    scn.step(*scn.env(), scn.contact(False))
    scn.step(scn.reading(Signal.INDOOR_TEMPERATURE, 26.0, age=-600), seconds=1)
    assert "indoor.temperature:future" in scn.room.issues


def test_implausible_value_is_rejected():
    scn = Scenario()
    scn.step(*scn.env(), scn.contact(False))
    scn.step(scn.reading(Signal.INDOOR_TEMPERATURE, 400.0), seconds=1)
    assert "indoor.temperature:invalid" in scn.room.issues
    assert scn.room.desired.reason == "insufficient_evidence"


# --- safety -----------------------------------------------------------------


@pytest.mark.parametrize(
    "contact,expected",
    [(True, Action.CLOSE), (None, Action.CLOSE), (False, Action.NONE)],
)
def test_storm_with_each_contact_state(contact, expected):
    scn = Scenario()
    scn.step(*scn.env(weather="lightning-rainy"), scn.contact(contact))
    assert scn.room.active.action is expected
    if expected is Action.CLOSE:
        assert scn.room.active.urgency is Urgency.SAFETY
        assert scn.room.active.immediate


def test_storm_without_contacts_still_closes():
    from ventwise_core import EngineConfig, RoomSettings
    cfg = EngineConfig(rooms={ROOM: RoomSettings(ROOM, "L")})
    scn = Scenario(cfg)
    scn.step(*scn.env(weather="hail"))
    assert scn.room.active.action is Action.CLOSE
    assert scn.room.active.urgency is Urgency.SAFETY


def test_wind_and_gust_thresholds_are_independent():
    scn = Scenario()
    scn.step(*scn.env(wind=11.9, gust=14.9), scn.contact(True))
    assert scn.decision.safety == "safe"
    scn.step(*scn.env(wind=12.0, gust=3.0), seconds=1)
    assert scn.room.active.reason == "unsafe_wind"
    scn.step(*scn.env(wind=3.0, gust=15.0), seconds=2)
    assert scn.room.active.reason == "unsafe_wind"


def test_forecast_veto_closes_open_window_and_blocks_opening():
    scn = Scenario()
    scn.step(*scn.env(), scn.contact(True))
    scn.step(ForecastUpdated(scn.t, safe_forecast(scn.t, condition="pouring")), seconds=1)
    assert scn.room.active.action is Action.CLOSE
    assert scn.room.active.reason == "forecast_weather"

    scn2 = Scenario()
    scn2.step(*scn2.env(indoor=26.0, outdoor=18.0), scn2.contact(False))
    scn2.step(ForecastUpdated(scn2.t, safe_forecast(scn2.t, precipitation_probability=80.0)), seconds=1)
    assert scn2.room.active.action is Action.NONE


def test_missing_or_stale_forecast_blocks_new_openings_but_does_not_close():
    scn = Scenario()
    scn.step(*scn.env(indoor=26.0, outdoor=18.0), scn.contact(False))
    assert scn.room.active.action is not Action.NONE
    scn.step(ForecastUpdated(scn.t, None), seconds=1)
    assert scn.room.active.action is Action.NONE
    assert scn.room.desired.reason == "forecast_uncertain"

    scn2 = Scenario()
    scn2.step(*scn2.env(indoor=22.0, outdoor=22.0), scn2.contact(True))
    scn2.step(ForecastUpdated(scn2.t, None), seconds=1)
    assert scn2.room.active.action is Action.NONE


def test_stale_weather_evidence_fails_closed_for_new_openings():
    scn = Scenario()
    scn.step(*scn.env(indoor=26.0, outdoor=18.0), scn.contact(False))
    scn.step(scn.reading(Signal.WIND, 2.0, age=2 * 3600), scn.reading(Signal.GUST, 3.0, age=2 * 3600),
             seconds=1)
    assert scn.decision.safety == "unverified"
    assert scn.room.active.action is Action.NONE


# --- stabilizer -------------------------------------------------------------



def _stabilizer_after(first, then, *, at, hold=300, lockout=1800):
    from ventwise_core import RoomSettings
    from ventwise_core.model import Stabilizer
    from ventwise_core.stabilizer import apply

    settings = RoomSettings(ROOM, "L", hold_seconds=hold, lockout_seconds=lockout)
    stab, _, _ = apply(Stabilizer(), first, "r", Urgency.COMFORT, 1.0, False, settings, T0)
    return apply(stab, then, "r", Urgency.COMFORT, 1.0, False, settings, T0 + timedelta(seconds=at))


def test_opposite_advice_inside_lockout_is_suppressed():
    _, advice, _ = _stabilizer_after(Action.VENTILATE, Action.CLOSE, at=60)
    assert advice.action is Action.NONE
    assert advice.reason == "action_lockout"


def test_opposite_advice_needs_the_hold_after_the_lockout():
    from ventwise_core import RoomSettings
    from ventwise_core.model import Stabilizer
    from ventwise_core.stabilizer import apply

    settings = RoomSettings(ROOM, "L", hold_seconds=300, lockout_seconds=1800)
    stab, _, _ = apply(Stabilizer(), Action.VENTILATE, "r", Urgency.COMFORT, 1.0, False, settings, T0)

    def at(seconds):
        nonlocal stab
        stab, advice, _ = apply(
            stab, Action.CLOSE, "r", Urgency.COMFORT, 1.0, False, settings, T0 + timedelta(seconds=seconds)
        )
        return advice

    assert at(1801).reason == "action_hold"
    assert at(1801 + 299).reason == "action_hold"
    assert at(1801 + 300).action is Action.CLOSE


def test_none_clears_a_pending_reversal():
    from ventwise_core import RoomSettings
    from ventwise_core.model import Stabilizer
    from ventwise_core.stabilizer import apply

    settings = RoomSettings(ROOM, "L", hold_seconds=300, lockout_seconds=0)
    stab, _, _ = apply(Stabilizer(), Action.VENTILATE, "r", Urgency.COMFORT, 1.0, False, settings, T0)

    def at(action, seconds):
        nonlocal stab
        stab, advice, _ = apply(
            stab, action, "r", Urgency.COMFORT, 1.0, False, settings, T0 + timedelta(seconds=seconds)
        )
        return advice

    assert at(Action.CLOSE, 10).reason == "action_hold"
    at(Action.NONE, 100)
    at(Action.CLOSE, 290)  # the pending reversal restarted at 290 ...
    assert at(Action.CLOSE, 310).action is Action.NONE  # ... so it cannot be accepted at 310


def test_unknown_baseline_without_contacts_never_advises_closing_for_comfort():
    from ventwise_core import EngineConfig, RoomSettings

    scn = Scenario(EngineConfig(rooms={ROOM: RoomSettings(ROOM, "L")}))
    scn.step(*scn.env(indoor=22.0, outdoor=2.0))
    assert scn.room.opening.reason == "no_contacts"
    assert scn.room.desired.action is Action.NONE
    assert scn.room.desired.reason == "insufficient_benefit"


def test_storm_without_contacts_still_closes_for_safety():
    from ventwise_core import EngineConfig, RoomSettings

    scn = Scenario(EngineConfig(rooms={ROOM: RoomSettings(ROOM, "L")}))
    scn.step(*scn.env(weather="storm"))
    assert scn.room.desired.action is Action.CLOSE
    assert scn.room.desired.urgency is Urgency.SAFETY


def test_safety_close_bypasses_lockout():
    scn = Scenario(config(room=dict(hold_seconds=300, lockout_seconds=1800)))
    scn.step(*scn.env(indoor=26.0, outdoor=18.0), scn.contact(False))
    scn.step(scn.contact(True), seconds=1)
    scn.step(*scn.env(weather="tornado"), seconds=10)
    assert scn.room.active.action is Action.CLOSE
    assert scn.room.active.urgency is Urgency.SAFETY


# --- comfort objectives -----------------------------------------------------


def test_co2_does_not_override_safety():
    cfg = config(room=dict(co2_enabled=True))
    scn = Scenario(cfg)
    scn.step(*scn.env(co2=2500.0, weather="storm"), scn.contact(False))
    assert scn.room.active.action is Action.NONE


def test_humidity_can_trigger_ventilation_inside_temperature_band():
    scn = Scenario()
    # same temperature, much drier outdoors: dehumidifying is the only benefit
    scn.step(*scn.env(indoor=22.0, outdoor=21.5, ih=85.0, oh=40.0), scn.contact(False))
    assert scn.room.active.action in (Action.OPEN, Action.VENTILATE)


def test_humidity_that_worsens_the_target_does_not_trigger_ventilation():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=21.5, ih=50.0, oh=95.0), scn.contact(False))
    assert scn.room.active.action is Action.NONE


def test_cold_dry_outdoor_air_can_dry_a_humid_room_even_though_it_cools_it():
    # Regression: judged at the cooled temperature the exchanged air looked
    # more humid (68 % -> ~77 %) and ventilating was refused, although the
    # outdoor air holds a third of the moisture (5.3 against 13.3 g/m3).
    from ventwise_core import EngineConfig, RoomSettings

    cfg = EngineConfig(
        settle_seconds=5,
        rooms={ROOM: RoomSettings(
            ROOM, "L", contact_ids=("c1",), target_temperature_c=20.0, target_humidity_percent=50.0
        )},
    )
    scn = Scenario(cfg)
    scn.step(*scn.env(indoor=22.1, outdoor=3.3, ih=68.4, oh=88.0, wind=2.1, gust=2.1), scn.contact(False))
    assert scn.room.metrics.scores["ventilate"] > 0.35
    assert scn.room.desired.action is Action.VENTILATE
    assert scn.room.desired.reason == "comfort_ventilate"


def _room_scenario(target_c: float) -> Scenario:
    from ventwise_core import EngineConfig, RoomSettings

    return Scenario(EngineConfig(
        settle_seconds=5,
        rooms={ROOM: RoomSettings(
            ROOM, "L", contact_ids=("c1",), target_temperature_c=target_c, target_humidity_percent=50.0
        )},
    ))


def test_freezing_air_is_not_advised_to_cool_a_slightly_warm_room_with_comfortable_humidity():
    # Regression: 22.8 C against a 20 C target with 3.1 C outside used to score
    # 0.95, because the brief exchange left the room 1 degree below the band,
    # which is still closer than the 2 degrees above it it started from.
    scn = _room_scenario(20.0)
    scn.step(*scn.env(indoor=22.8, outdoor=3.1, ih=51.8, oh=86.0), scn.contact(False))
    assert scn.room.metrics.scores["ventilate"] <= 0.0
    assert scn.room.desired.action is Action.NONE
    assert scn.room.desired.reason == "insufficient_benefit"


def test_a_merely_dry_room_gets_only_a_weak_ventilation_advice():
    # Regression: 22.7 C / 38 % against a 20 C / 50 % target with 5.9 C / 84 %
    # outside scored 0.99. Dryness is a comfort matter: its small humidity gain
    # used to cancel most of the overshoot penalty. Now the advice is weak.
    scn = _room_scenario(20.0)
    scn.step(*scn.env(indoor=22.7, outdoor=5.9, ih=38.1, oh=84.0, wind=1.5), scn.contact(False))
    assert scn.room.metrics.scores["ventilate"] < 0.5


def test_a_drier_room_is_not_advised_to_ventilate_for_its_dryness():
    scn = _room_scenario(20.0)
    scn.step(*scn.env(indoor=22.7, outdoor=5.9, ih=30.0, oh=84.0, wind=1.5), scn.contact(False))
    assert scn.room.desired.action is Action.NONE


def test_mould_risk_humidity_counts_more_than_comfort_humidity():
    # The same 5-point humidity excess is worth far more above the mould
    # threshold (65 %) than below it.
    from ventwise_core.comfort import ComfortInput, assess

    def ventilate_benefit(indoor_rh: float) -> float:
        data = ComfortInput(
            indoor_c=21.0, outdoor_c=5.0, target_c=20.0, target_humidity=50.0,
            indoor_humidity=indoor_rh, outdoor_humidity=70.0,
        )
        return assess(data).benefits[Action.VENTILATE]

    assert ventilate_benefit(75.0) > ventilate_benefit(62.0) + 0.5


def test_cool_air_still_cools_a_hot_room_when_the_exchange_stays_in_comfort():
    scn = _room_scenario(22.0)
    scn.step(*scn.env(indoor=28.0, outdoor=12.0, ih=50.0, oh=60.0), scn.contact(False))
    assert scn.room.metrics.scores["ventilate"] > 0.35
    assert scn.room.desired.action is Action.VENTILATE


def test_hot_air_is_not_advised_to_warm_a_slightly_cool_room_with_comfortable_humidity():
    # Mirror of the winter case: the logic is bidirectional.
    scn = _room_scenario(22.0)
    scn.step(*scn.env(indoor=19.5, outdoor=38.0, ih=50.0, oh=40.0), scn.contact(False))
    assert scn.room.metrics.scores["ventilate"] <= 0.0
    assert scn.room.desired.action is Action.NONE


def test_same_situation_in_a_room_without_contacts_advises_ventilation_not_closing():
    from ventwise_core import EngineConfig, RoomSettings

    cfg = EngineConfig(rooms={ROOM: RoomSettings(ROOM, "L", target_temperature_c=20.0, target_humidity_percent=50.0)})
    scn = Scenario(cfg)
    scn.step(*scn.env(indoor=22.1, outdoor=3.3, ih=68.4, oh=88.0, wind=2.1, gust=2.1))
    assert scn.room.opening.reason == "no_contacts"
    assert scn.room.desired.action is Action.VENTILATE


def test_cold_outdoor_air_does_not_ventilate_an_already_dry_heated_room():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=0.0, ih=35.0, oh=85.0), scn.contact(False))
    assert scn.room.metrics.scores["ventilate"] < 0.0
    assert scn.room.active.action is Action.NONE


def test_humid_air_outdoors_does_not_ventilate_a_hot_room_in_summer():
    scn = Scenario()
    scn.step(*scn.env(indoor=24.0, outdoor=30.0, ih=50.0, oh=75.0), scn.contact(False))
    assert scn.room.metrics.scores["ventilate"] < 0.0


def test_missing_humidity_is_never_assumed():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=22.0), scn.contact(False))
    assert scn.room.metrics.moisture_delta_g_m3 is None
    assert scn.room.active.action is Action.NONE


def test_strong_wind_reduces_the_opening_benefit():
    calm = Scenario()
    calm.step(*calm.env(indoor=26.0, outdoor=22.0, wind=1.0, gust=1.0), calm.contact(False))
    windy = Scenario()
    windy.step(*windy.env(indoor=26.0, outdoor=22.0, wind=10.0, gust=11.0), windy.contact(False))
    assert calm.room.metrics.scores["open"] > windy.room.metrics.scores["open"]


def test_decisions_are_reproducible():
    a, b = Scenario(), Scenario()
    for scn in (a, b):
        scn.step(*scn.env(indoor=26.0, outdoor=18.0, ih=60.0, oh=50.0), scn.contact(False))
    assert a.state == b.state


def test_unknown_room_or_contact_is_rejected_explicitly():
    scn = Scenario()
    with pytest.raises(ValueError):
        scn.step(scn.contact(True, room="ghost"))
    with pytest.raises(ValueError):
        scn.step(scn.contact(True, cid="ghost"))


# --- persistence --------------------------------------------------------------


def test_restart_keeps_a_running_session_when_the_window_is_still_open():
    scn = Scenario()
    _settled_closed(scn, indoor=24.5, outdoor=18.0)
    scn.step(scn.contact(True), seconds=60)
    scn.step(Tick(scn.t), seconds=66)
    saved = export_runtime(scn.state)

    fresh = Scenario()
    fresh.state = restore_runtime(fresh.state, saved)
    fresh.at(300)
    fresh.step(*fresh.env(indoor=24.5, outdoor=18.0), ContactUpdated(fresh.t, ROOM, 'c1', True, T0 + timedelta(seconds=60)))
    assert fresh.room.opening.state is Opening.OPEN
    assert fresh.room.session is not None
    assert fresh.room.session.origin is Origin.ADVISED
    assert fresh.room.session.planned_end == T0 + timedelta(seconds=660)


def test_restart_drops_a_session_when_the_window_is_now_closed():
    scn = Scenario()
    _settled_closed(scn, indoor=24.5, outdoor=18.0)
    scn.step(scn.contact(True), seconds=60)
    scn.step(Tick(scn.t), seconds=66)
    saved = export_runtime(scn.state)

    fresh = Scenario()
    fresh.state = restore_runtime(fresh.state, saved)
    fresh.at(900)
    fresh.step(*fresh.env(indoor=24.5, outdoor=18.0), fresh.contact(False))
    assert fresh.room.session is None


def test_restore_rejects_malformed_data():
    scn = Scenario()
    with pytest.raises(ValueError):
        restore_runtime(scn.state, {"version": 99})
    with pytest.raises(ValueError):
        restore_runtime(scn.state, {"version": 1, "rooms": {ROOM: {"stabilizer": {"last_action": "bogus"}}}})


def test_same_direction_change_is_immediate():
    scn = Scenario()
    scn.step(*scn.env(indoor=24.5, outdoor=18.0), scn.contact(False))
    assert scn.room.active.action is Action.VENTILATE
    scn.step(*scn.env(indoor=26.0, outdoor=22.0), seconds=30)
    assert scn.room.active.action is Action.OPEN


def test_physical_transition_clears_the_reversal_lockout():
    scn = Scenario(config(room=dict(hold_seconds=0, lockout_seconds=1800)))
    scn.step(*scn.env(indoor=22.0, outdoor=2.0), scn.contact(False))
    assert scn.room.active.action is Action.NONE
    scn.step(*scn.env(indoor=26.0, outdoor=22.0), seconds=10)
    assert scn.room.active.action is Action.OPEN
    scn.step(scn.contact(True), *scn.env(indoor=22.0, outdoor=2.0), seconds=20)
    scn.step(Tick(scn.t), seconds=30)
    # the user followed the advice; closing is not held by the 30 min lockout
    assert scn.room.active.action is Action.CLOSE
