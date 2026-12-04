"""Phase 1 temporal scenarios and transition contracts, written before implementation."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core.domain.physical_contracts import (
    DataStatus, EnvironmentSnapshot, EnvironmentState, Observation,
    RoomConfiguration, RoomState, WindowPosition,
)
from ventwise_core.engine.rule_engine import (
    DecisionEngine, DecisionPolicyConfig, RoomPolicy, SafetyEvidence, SafetyPolicy,
)
from ventwise_core.engine.temporal_engine import TemporalEngine, TemporalPolicy

T0 = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
MIN = timedelta(minutes=1)


def obs(value, unit, now, status=DataStatus.MEASURED):
    return Observation(value, unit, status, now, "scenario")


def snapshot(now, indoor=26, outdoor=16, contact=WindowPosition.CLOSED, *,
             contact_status=DataStatus.MEASURED, indoor_status=DataStatus.MEASURED):
    window = None if contact is None else obs(contact, "window", now, contact_status)
    room = RoomState("r", EnvironmentState(obs(indoor, "degC", now, indoor_status)), window)
    return EnvironmentSnapshot(now, (room,), EnvironmentState(obs(outdoor, "degC", now)))


def engine(hold=timedelta(0), bounded=10 * MIN, grace=2 * MIN):
    room = RoomPolicy(RoomConfiguration("r", target_temperature_c=22),
                      temperature_band_c=2, severe_temperature_delta_c=4,
                      humidity_band_percent=10, severe_humidity_delta_percent=25,
                      co2_severe_ppm=1600, allow_bounded=True)
    static = DecisionEngine(DecisionPolicyConfig((room,), SafetyPolicy(12, 15, 60)))
    return TemporalEngine(static, TemporalPolicy(hold, bounded, grace, 5 * MIN,
                                                 temperature_hysteresis_c=0.2,
                                                 maximum_observation_age=30 * MIN,
                                                 maximum_gap=30 * MIN))


def step(core, when, previous=None, **values):
    return core.evaluate(snapshot(when, **values), SafetyEvidence(), previous)


def decision(result):
    return result.decisions[0]


def state(result):
    return result.state.rooms[0]


def test_de014_observed_bounded_session_expires_at_exact_deadline():
    core = engine()
    suggested = step(core, T0)
    assert decision(suggested).action.value == "ventilate"
    assert state(suggested).session is None
    opened = step(core, T0 + MIN, suggested.state, contact=WindowPosition.OPEN)
    assert state(opened).session is not None
    assert state(opened).session.opened_at == T0 + MIN
    assert state(opened).session.strategy.value == "bounded"
    assert opened.next_reevaluation_at <= T0 + 11 * MIN
    before = step(core, T0 + 10 * MIN, opened.state, contact=WindowPosition.OPEN)
    assert decision(before).action.value != "close"
    due = step(core, T0 + 11 * MIN, before.state, contact=WindowPosition.OPEN)
    assert (decision(due).action.value, decision(due).reason_code) == ("close", "session_end")
    assert state(due).session is not None  # A recommendation is not closure evidence.
    closed = step(core, T0 + 12 * MIN, due.state, contact=WindowPosition.CLOSED)
    assert state(closed).session is None
    assert state(closed).last_session.termination_reason == "observed_closed"


def test_ignored_recommendation_never_starts_an_observed_session():
    core = engine()
    first = step(core, T0)
    ignored = step(core, T0 + 20 * MIN, first.state)
    assert decision(ignored).action.value == "ventilate"
    assert state(ignored).session is None


def test_delayed_opening_starts_duration_at_detection_not_recommendation():
    core = engine()
    first = step(core, T0)
    opened = step(core, T0 + 20 * MIN, first.state, contact=WindowPosition.OPEN)
    assert state(opened).session.opened_at == T0 + 20 * MIN
    assert state(opened).session.maximum_until == T0 + 30 * MIN


def test_spontaneous_open_and_close_are_observed_without_fabricated_past_time():
    core = engine()
    first = step(core, T0, indoor=22, outdoor=22)
    opened = step(core, T0 + MIN, first.state, indoor=22, outdoor=22, contact=WindowPosition.OPEN)
    assert state(opened).session.opened_at == T0 + MIN
    assert state(opened).session.goals == ()
    closed = step(core, T0 + 2 * MIN, opened.state, indoor=22, outdoor=22)
    assert state(closed).last_session.termination_reason == "observed_closed"


def test_objective_reached_requires_stable_evidence_before_ordinary_close():
    core = engine(hold=3 * MIN)
    initial = step(core, T0, outdoor=22)
    accepted = step(core, T0 + 3 * MIN, initial.state, outdoor=22)
    assert decision(accepted).action.value == "open"
    opened = step(core, T0 + 4 * MIN, accepted.state, outdoor=22, contact=WindowPosition.OPEN)
    pending = step(core, T0 + 5 * MIN, opened.state, indoor=22, outdoor=22, contact=WindowPosition.OPEN)
    assert decision(pending).action.value != "close"
    assert state(pending).pending is not None
    due = step(core, T0 + 8 * MIN, pending.state, indoor=22, outdoor=22, contact=WindowPosition.OPEN)
    assert (decision(due).action.value, decision(due).reason_code) == ("close", "objective_met")


def test_new_weather_hazard_bypasses_hold_and_duration():
    core = engine(hold=10 * MIN)
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    hazard = core.evaluate(snapshot(T0 + 2 * MIN, contact=WindowPosition.OPEN),
                           SafetyEvidence(weather_condition=obs("thunderstorm", "condition", T0 + 2 * MIN)), opened.state)
    assert (decision(hazard).action.value, decision(hazard).reason_code) == ("close", "protective_weather")
    assert state(hazard).session is not None


def test_emerging_conflict_closes_known_open_session():
    core = engine()
    first = step(core, T0, outdoor=22)
    opened = step(core, T0 + MIN, first.state, outdoor=22, contact=WindowPosition.OPEN)
    conflict = step(core, T0 + 2 * MIN, opened.state, indoor=22, outdoor=30, contact=WindowPosition.OPEN)
    assert (decision(conflict).action.value, decision(conflict).reason_code) == (
        "close", "adverse_condition"
    )


def test_contact_loss_preserves_session_but_does_not_assert_window_position():
    core = engine()
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    missing = step(core, T0 + 2 * MIN, opened.state, contact=WindowPosition.OPEN,
                   contact_status=DataStatus.STALE)
    assert state(missing).session is not None
    assert state(missing).observed_window.value == "unknown"
    assert decision(missing).action.value == "none"


def test_contactless_mode_has_conditional_advice_and_no_observed_session():
    core = engine()
    first = step(core, T0, contact=None)
    second = step(core, T0 + 20 * MIN, first.state, contact=None)
    assert state(first).session is None and state(second).session is None
    assert "window_state_unverified" in decision(first).assumptions
    assert second.next_reevaluation_at is not None


def test_duplicate_is_idempotent_and_out_of_order_is_rejected():
    core = engine()
    first = step(core, T0)
    duplicate = core.evaluate(snapshot(T0), SafetyEvidence(), first.state)
    assert duplicate == first
    with pytest.raises(ValueError, match="out.of.order"):
        step(core, T0 - MIN, first.state)
    with pytest.raises(ValueError, match="same.timestamp"):
        step(core, T0, first.state, indoor=27)


def test_restart_reconciles_open_contact_without_inventing_open_time():
    result = step(engine(), T0, contact=WindowPosition.OPEN)
    assert state(result).session is not None
    assert state(result).session.opened_at is None
    assert state(result).session.detected_at == T0


def test_hysteresis_and_debounce_prevent_threshold_oscillation():
    core = engine(hold=3 * MIN)
    first = step(core, T0, indoor=24.3, outdoor=22)
    assert decision(first).action.value == "none"
    second = step(core, T0 + MIN, first.state, indoor=24.25, outdoor=22)
    third = step(core, T0 + 2 * MIN, second.state, indoor=24.3, outdoor=22)
    assert decision(second).action.value == "none"
    assert decision(third).action.value == "none"
    assert state(third).pending is not None


def test_sensor_loss_grace_then_conditional_stop_for_known_open_window():
    core = engine(grace=2 * MIN)
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    lost = step(core, T0 + 2 * MIN, opened.state, contact=WindowPosition.OPEN,
                indoor_status=DataStatus.STALE)
    assert decision(lost).action.value == "none"
    assert state(lost).session.latest_environment == state(opened).session.latest_environment
    assert lost.next_reevaluation_at == T0 + 4 * MIN
    due = step(core, T0 + 4 * MIN, lost.state, contact=WindowPosition.OPEN,
               indoor_status=DataStatus.STALE)
    assert (decision(due).action.value, decision(due).reason_code) == ("close", "lost_observations")
    assert state(due).session.stop_requested_reason == "sensor_loss"


def test_operating_limit_stops_open_session_without_claiming_weather_hazard():
    base = engine()
    configured = replace(base.static.config.rooms[0], outdoor_temperature_min_c=15)
    static = DecisionEngine(replace(base.static.config, rooms=(configured,)))
    core = TemporalEngine(static, base.policy)
    first = step(core, T0, outdoor=22)
    opened = step(core, T0 + MIN, first.state, outdoor=22, contact=WindowPosition.OPEN)
    beyond = step(core, T0 + 2 * MIN, opened.state, outdoor=10, contact=WindowPosition.OPEN)
    assert (decision(beyond).action.value, decision(beyond).reason_code) == ("close", "operating_limit")


def test_strategy_can_change_without_starting_a_new_session():
    core = engine()
    first = step(core, T0, outdoor=22)
    opened = step(core, T0 + MIN, first.state, outdoor=22, contact=WindowPosition.OPEN)
    assert state(opened).session.strategy.value == "sustained"
    changed = step(core, T0 + 2 * MIN, opened.state, outdoor=16, contact=WindowPosition.OPEN)
    assert state(changed).session.session_id == state(opened).session.session_id
    assert state(changed).session.strategy.value == "bounded"
    assert state(changed).session.maximum_until == T0 + 11 * MIN


def test_older_contact_observation_cannot_reverse_newer_window_state():
    core = engine()
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    older_contact = obs(WindowPosition.CLOSED, "window", T0)
    newer_snapshot = snapshot(T0 + 2 * MIN, contact=WindowPosition.OPEN)
    stale_event = replace(newer_snapshot, rooms=(replace(newer_snapshot.rooms[0],
                                                       window_position=older_contact),))
    result = core.evaluate(stale_event, SafetyEvidence(), opened.state)
    assert state(result).observed_window is WindowPosition.UNKNOWN
    assert state(result).session is not None


def test_large_clock_gap_resets_pending_but_keeps_verified_session():
    core = engine(hold=3 * MIN)
    first = step(core, T0, outdoor=22)
    after_gap = step(core, T0 + 40 * MIN, first.state, outdoor=22)
    assert state(after_gap).discontinuity
    assert state(after_gap).pending.since == T0 + 40 * MIN
    assert decision(after_gap).action.value == "none"


def test_invalid_restored_state_is_rejected_before_reconciliation():
    core = engine()
    first = step(core, T0)
    bad_room = replace(state(first), last_valid_contact_at=T0 + MIN)
    bad_state = replace(first.state, rooms=(bad_room,))
    with pytest.raises(ValueError, match="invalid previous state timestamp"):
        step(core, T0 + 2 * MIN, bad_state)


def test_future_dated_sensor_and_contact_are_not_accepted_as_current():
    core = engine()
    current = snapshot(T0)
    future = obs(26, "degC", T0 + MIN)
    future_contact = obs(WindowPosition.OPEN, "window", T0 + MIN)
    room = replace(current.rooms[0],
                   environment=replace(current.rooms[0].environment, temperature_c=future),
                   window_position=future_contact)
    result = core.evaluate(replace(current, rooms=(room,)), SafetyEvidence())
    assert state(result).session is None
    assert state(result).observed_window is WindowPosition.UNKNOWN
    assert decision(result).action.value == "none"


def test_approaching_operating_bound_requires_stable_close_evidence():
    from ventwise_core.domain.physical_contracts import NumericRange

    base = engine(hold=2 * MIN)
    configured = replace(base.static.config.rooms[0], outdoor_temperature_min_c=15)
    core = TemporalEngine(DecisionEngine(replace(base.static.config, rooms=(configured,))), base.policy)
    first = step(core, T0, outdoor=22)
    opened = step(core, T0 + MIN, first.state, outdoor=22, contact=WindowPosition.OPEN)
    current = snapshot(T0 + 2 * MIN, outdoor=16, contact=WindowPosition.OPEN)
    outdoor = replace(current.outdoors, temperature_c=replace(current.outdoors.temperature_c,
                                                               uncertainty=NumericRange(14, 18)))
    near = core.evaluate(replace(current, outdoors=outdoor), SafetyEvidence(), opened.state)
    assert decision(near).action.value == "none"
    assert state(near).pending.reason_code == "operating_limit_approaching"
    later = replace(current, evaluated_at=T0 + 4 * MIN,
                    outdoors=replace(outdoor, temperature_c=replace(outdoor.temperature_c,
                                                                     observed_at=T0 + 4 * MIN)),
                    rooms=(replace(current.rooms[0], window_position=replace(
                        current.rooms[0].window_position, observed_at=T0 + 4 * MIN)),))
    due = core.evaluate(later, SafetyEvidence(), near.state)
    assert (decision(due).action.value, decision(due).reason_code) == (
        "close", "operating_limit_approaching"
    )


@pytest.mark.parametrize("kind,near,clear,expected", [
    ("humidity", 61, 63, "moisture_improvement"),
    ("co2", 1020, 1060, "co2_improvement"),
])
def test_configured_humidity_and_co2_entry_hysteresis(kind, near, clear, expected):
    base = engine()
    config = RoomConfiguration("r", target_temperature_c=22,
                               target_humidity_percent=50 if kind == "humidity" else None,
                               co2_limit_ppm=1000 if kind == "co2" else None)
    room_policy = replace(base.static.config.rooms[0], room=config)
    policy = replace(base.policy, humidity_hysteresis_percent=2, co2_hysteresis_ppm=50)
    core = TemporalEngine(DecisionEngine(replace(base.static.config, rooms=(room_policy,))), policy)

    def input_at(value):
        inside = EnvironmentState(obs(22, "degC", T0),
                                  obs(value, "%", T0) if kind == "humidity" else None,
                                  co2_ppm=obs(value, "ppmv", T0) if kind == "co2" else None)
        outside = EnvironmentState(obs(22, "degC", T0),
                                   obs(40, "%", T0) if kind == "humidity" else None,
                                   co2_ppm=obs(400, "ppmv", T0) if kind == "co2" else None)
        return EnvironmentSnapshot(T0, (RoomState("r", inside, obs(WindowPosition.CLOSED, "window", T0)),), outside)

    assert decision(core.evaluate(input_at(near), SafetyEvidence())).reason_code == "hysteresis"
    result = core.evaluate(input_at(clear), SafetyEvidence())
    assert (decision(result).action.value, decision(result).reason_code) == ("open", expected)
