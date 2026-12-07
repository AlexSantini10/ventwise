"""The air-quality section: CO2 and moisture needs, separate from comfort."""

from __future__ import annotations

import pytest

from ventwise_core import Action, Opening, Signal, export_runtime
from tests.unit.engine_harness import Scenario, config

pytestmark = pytest.mark.unit


def _co2_scenario(**room) -> Scenario:
    return Scenario(config(room=dict(co2_enabled=True, **room)))


def _without(events, signal):
    return [e for e in events if getattr(e, "signal", None) is not signal]


# --- CO2 ------------------------------------------------------------------------


def test_co2_at_threshold_advises_ventilation_even_when_temperature_is_comfortable():
    scn = _co2_scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=22.0, co2=1000.0), scn.contact(False))
    assert scn.room.air.action is Action.VENTILATE
    assert scn.room.air.reason == "co2_ventilation"
    # The comfort section is not involved: it sees no thermal benefit.
    assert scn.room.active.action is Action.NONE

    below = _co2_scenario()
    below.step(*below.env(indoor=22.0, outdoor=22.0, co2=999.0), below.contact(False))
    assert below.room.air.action is Action.NONE
    assert below.room.air.reason == "air_ok"


def test_co2_wins_over_an_unfavourable_comfort_balance():
    # Cold outside: comfort alone would never advise airing.
    scn = _co2_scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=-5.0, co2=1600.0), scn.contact(False))
    assert scn.room.active.action is not Action.VENTILATE
    assert scn.room.air.action is Action.VENTILATE
    assert scn.room.air.reason == "co2_ventilation"
    assert scn.room.air.score > 0.5


def test_co2_does_not_need_the_outdoor_temperature():
    scn = _co2_scenario()
    scn.step(*_without(scn.env(co2=1500.0), Signal.OUTDOOR_TEMPERATURE), scn.contact(False))
    assert scn.room.active.reason == "insufficient_evidence"
    assert scn.room.air.action is Action.VENTILATE


def test_co2_need_has_hysteresis():
    scn = _co2_scenario()
    scn.step(*scn.env(co2=1000.0), scn.contact(False))
    assert scn.room.air.action is Action.VENTILATE
    scn.at(60)
    scn.step(*scn.env(co2=950.0))
    assert scn.room.air.action is Action.VENTILATE
    scn.at(120)
    scn.step(*scn.env(co2=899.0))
    assert scn.room.air.action is Action.NONE


def test_co2_is_ignored_unless_the_room_enabled_it():
    scn = Scenario()
    scn.step(*scn.env(co2=3000.0), scn.contact(False))
    assert scn.room.air.action is Action.NONE


def test_air_advice_never_opens_against_a_safety_hazard():
    scn = _co2_scenario()
    scn.step(*scn.env(co2=2500.0, weather="storm"), scn.contact(False))
    assert scn.room.air.action is Action.NONE
    assert scn.room.air.reason == "severe_weather"


# --- moisture -------------------------------------------------------------------


def test_high_humidity_with_drier_outdoor_air_advises_ventilation():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=5.0, ih=70.0, oh=80.0), scn.contact(False))
    assert scn.room.air.action is Action.VENTILATE
    assert scn.room.air.reason == "humidity_high"


def test_high_humidity_is_not_aired_out_into_moister_air():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=20.0, ih=70.0, oh=95.0), scn.contact(False))
    assert scn.room.air.action is Action.NONE


def test_humidity_below_the_limit_does_not_ask_for_air():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=5.0, ih=64.0, oh=80.0), scn.contact(False))
    assert scn.room.air.action is Action.NONE


def test_humidity_need_has_hysteresis():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=5.0, ih=66.0, oh=80.0), scn.contact(False))
    assert scn.room.air.reason == "humidity_high"
    scn.at(60)
    scn.step(*scn.env(indoor=22.0, outdoor=5.0, ih=61.0, oh=80.0))
    assert scn.room.air.action is Action.VENTILATE
    scn.at(120)
    scn.step(*scn.env(indoor=22.0, outdoor=5.0, ih=59.0, oh=80.0))
    assert scn.room.air.action is Action.NONE


def test_rapid_humidity_rise_like_a_shower_is_recognised_below_the_high_limit():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=8.0, ih=45.0, oh=70.0), scn.contact(False))
    assert scn.room.air.action is Action.NONE
    scn.at(300)
    scn.step(*scn.env(indoor=24.0, outdoor=8.0, ih=58.0, oh=70.0))
    assert scn.room.air.action is Action.VENTILATE
    assert scn.room.air.reason == "humidity_surge"


def test_surge_stays_until_the_humidity_returns_below_its_floor():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=8.0, ih=45.0, oh=70.0), scn.contact(False))
    scn.at(300)
    scn.step(*scn.env(indoor=24.0, outdoor=8.0, ih=58.0, oh=70.0))
    scn.at(900)
    scn.step(*scn.env(indoor=23.0, outdoor=8.0, ih=56.0, oh=70.0))
    assert scn.room.air.reason == "humidity_surge"
    scn.at(960)
    scn.step(*scn.env(indoor=23.0, outdoor=8.0, ih=54.0, oh=70.0))
    assert scn.room.air.action is Action.NONE


def test_slow_humidity_creep_is_not_a_surge():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=8.0, ih=45.0, oh=70.0), scn.contact(False))
    # Same rise, but spread over more than the 15 minute window.
    scn.at(1200)
    scn.step(*scn.env(indoor=24.0, outdoor=8.0, ih=58.0, oh=70.0))
    assert scn.room.air.action is Action.NONE


def test_surge_is_not_advised_into_moister_outdoor_air():
    scn = Scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=20.0, ih=45.0, oh=95.0), scn.contact(False))
    scn.at(300)
    scn.step(*scn.env(indoor=24.0, outdoor=20.0, ih=58.0, oh=95.0))
    assert scn.room.air.action is Action.NONE


# --- interplay with an open window ----------------------------------------------


def test_comfort_does_not_ask_to_close_while_a_need_persists():
    scn = _co2_scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=2.0, co2=1500.0), scn.contact(True))
    assert scn.room.opening.state is Opening.OPEN
    assert scn.room.air.action is Action.VENTILATE
    assert scn.room.active.action is Action.NONE
    assert scn.room.active.reason == "air_need_pending"
    scn.at(300)
    scn.step(*scn.env(indoor=22.0, outdoor=2.0, co2=700.0), scn.contact(True))
    assert scn.room.air.action is Action.NONE
    assert scn.room.active.action is Action.CLOSE


def test_the_extension_is_bounded():
    scn = _co2_scenario()
    scn.step(*scn.env(indoor=22.0, outdoor=2.0, co2=1500.0), scn.contact(True))
    scn.step(*scn.env(indoor=22.0, outdoor=2.0, co2=1500.0), seconds=29 * 60)
    assert scn.room.active.reason == "air_need_pending"
    scn.step(*scn.env(indoor=22.0, outdoor=2.0, co2=1500.0), seconds=31 * 60)
    assert scn.room.air.action is Action.NONE
    assert scn.room.air.reason == "air_extension_limit"
    assert scn.room.active.action is Action.CLOSE


def test_the_airing_complete_close_waits_for_a_persisting_need():
    def run(co2):
        scn = _co2_scenario()
        scn.step(*scn.env(indoor=28.0, outdoor=18.0, co2=co2), scn.contact(False))
        assert scn.room.active.action in (Action.OPEN, Action.VENTILATE)
        scn.step(scn.contact(True), seconds=10)
        scn.step(*scn.env(indoor=28.0, outdoor=18.0, co2=co2), seconds=10 + 11 * 60)
        return scn.room

    assert run(500.0).active.reason == "airing_complete"
    waiting = run(1500.0)
    assert waiting.active.reason == "air_need_pending"
    assert waiting.air.action is Action.VENTILATE


def test_room_without_contacts_still_gets_air_advice():
    from ventwise_core import EngineConfig, RoomSettings

    scn = Scenario(EngineConfig(rooms={"r1": RoomSettings("r1", "L", co2_enabled=True)}))
    scn.step(*scn.env(co2=1500.0))
    assert scn.room.opening.reason == "no_contacts"
    assert scn.room.air.action is Action.VENTILATE


def test_unknown_window_state_is_verified_before_any_air_advice():
    scn = _co2_scenario()
    scn.step(*scn.env(co2=1500.0), scn.contact(None))
    assert scn.room.air.action is Action.NONE
    assert scn.room.air.reason == "verify_window"


# --- aggregate and persistence --------------------------------------------------


def test_the_home_decision_names_the_room_with_the_strongest_air_need():
    scn = _co2_scenario()
    scn.step(*scn.env(co2=1800.0), scn.contact(False))
    assert scn.decision.best_air_room_id == "r1"
    quiet = _co2_scenario()
    quiet.step(*quiet.env(co2=500.0), quiet.contact(False))
    assert quiet.decision.best_air_room_id is None


def test_runtime_export_is_unaffected_by_the_air_memory():
    scn = _co2_scenario()
    scn.step(*scn.env(co2=1800.0), scn.contact(False))
    assert "air" not in str(export_runtime(scn.state)).lower()


def test_humid_winter_room_without_contacts_gets_air_advice_even_if_comfort_is_against_it():
    # The reported case: 22.1 °C / 68 % inside, 3.3 °C / 88 % outside (5.3 against 13.3 g/m3).
    from ventwise_core import EngineConfig, RoomSettings

    scn = Scenario(EngineConfig(rooms={"r1": RoomSettings("r1", "Bagno")}))
    scn.step(*scn.env(indoor=22.1, outdoor=3.3, ih=68.4, oh=88.0, wind=2.1, gust=2.1))
    assert scn.room.air.action is Action.VENTILATE
    assert scn.room.air.reason == "humidity_high"
