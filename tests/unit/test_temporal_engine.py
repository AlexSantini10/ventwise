"""Phase 1 temporal scenarios and transition contracts, written before implementation."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core.domain.physical_contracts import (
    DataStatus, EnvironmentSnapshot, EnvironmentState, Observation,
    RoomConfiguration, RoomState, WindowPosition,
)
from ventwise_core.engine.rule_engine import (
    DecisionEngine, DecisionPolicyConfig, ForecastPoint, RoomPolicy,
    SafetyEvidence, SafetyPolicy,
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


def engine(hold=timedelta(0), bounded=5 * MIN, grace=2 * MIN):
    room = RoomPolicy(RoomConfiguration("r", target_temperature_c=22),
                      temperature_band_c=2, severe_temperature_delta_c=4,
                      humidity_band_percent=10, severe_humidity_delta_percent=25,
                      co2_severe_ppm=1600, allow_bounded=True)
    static = DecisionEngine(DecisionPolicyConfig((room,), SafetyPolicy(12, 15, 60)))
    return TemporalEngine(static, TemporalPolicy(hold, bounded, grace, 5 * MIN,
                                                 temperature_hysteresis_c=0.2,
                                                 window_contact_maximum_age=30 * MIN,
                                                 maximum_gap=30 * MIN))


def step(core, when, previous=None, *, safety=None, **values):
    return core.evaluate(snapshot(when, **values), safety or SafetyEvidence(), previous)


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
    assert opened.next_reevaluation_at <= T0 + 2 * MIN
    before = step(core, T0 + 5 * MIN, opened.state, contact=WindowPosition.OPEN)
    assert decision(before).action.value != "close"
    due = step(core, T0 + 6 * MIN, before.state, contact=WindowPosition.OPEN)
    assert (decision(due).action.value, decision(due).reason_code) == (
        "close", "session_time_limit"
    )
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
    observed_open = T0 + 19 * MIN
    current = snapshot(T0 + 20 * MIN, contact=WindowPosition.OPEN)
    contact = replace(current.rooms[0].window_position, observed_at=observed_open)
    current = replace(current, rooms=(replace(current.rooms[0], window_position=contact),))
    opened = core.evaluate(current, SafetyEvidence(), first.state)
    assert state(opened).session.opened_at == observed_open
    assert state(opened).session.maximum_until == observed_open + 5 * MIN


def test_spontaneous_open_and_close_are_observed_without_fabricated_past_time():
    core = engine()
    first = step(core, T0, indoor=22, outdoor=22)
    opened = step(core, T0 + MIN, first.state, indoor=22, outdoor=22, contact=WindowPosition.OPEN)
    assert state(opened).session.opened_at == T0 + MIN
    assert state(opened).session.goals == ()
    closed = step(core, T0 + 2 * MIN, opened.state, indoor=22, outdoor=22)
    assert state(closed).last_session.termination_reason == "observed_closed"


def test_spontaneous_open_without_initiating_need_is_not_closed_by_policy():
    core = engine()
    first = step(core, T0, indoor=22, outdoor=22)
    opened = step(core, T0 + MIN, first.state, indoor=22, outdoor=22,
                  contact=WindowPosition.OPEN)
    assert state(opened).session is not None
    assert state(opened).session.goals == ()
    assert decision(opened).action.value != "close"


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


def test_unknown_contact_does_not_suppress_expired_bounded_close_advice():
    core = engine()
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    unknown = step(core, T0 + 2 * MIN, opened.state, contact=WindowPosition.OPEN,
                   contact_status=DataStatus.STALE)
    assert state(unknown).session is not None
    cap = state(unknown).session.maximum_until
    due = step(core, cap, unknown.state, contact=WindowPosition.OPEN,
               contact_status=DataStatus.STALE)
    assert (decision(due).action.value, decision(due).reason_code) == (
        "close", "session_time_limit"
    )
    assert state(due).session is not None
    assert state(due).observed_window is WindowPosition.UNKNOWN
    assert "conditional_close_advice_only" in decision(due).diagnostics


def test_bounded_cap_timer_closes_without_new_sensor_observations():
    core = engine()
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    cap = state(opened).session.maximum_until
    timer_snapshot = snapshot(cap)
    prior_snapshot = opened.state.last_snapshot
    timer_room = replace(
        timer_snapshot.rooms[0],
        environment=prior_snapshot.rooms[0].environment,
        window_position=prior_snapshot.rooms[0].window_position,
    )
    timer_input = replace(timer_snapshot, rooms=(timer_room,), outdoors=prior_snapshot.outdoors)
    result = core.evaluate(timer_input, opened.state.last_safety, opened.state)
    assert (decision(result).action.value, decision(result).reason_code) == (
        "close", "session_time_limit"
    )
    assert state(result).session.opened_at == T0 + MIN


def test_next_reevaluation_includes_exact_sensor_freshness_expiry():
    core = engine()
    now = T0 + 14 * MIN
    current = snapshot(now, indoor=26)
    room_state = replace(current.rooms[0], environment=replace(
        current.rooms[0].environment, temperature_c=obs(26, "degC", T0)
    ))
    result = core.evaluate(replace(current, rooms=(room_state,)), SafetyEvidence())
    assert result.next_reevaluation_at == T0 + 15 * MIN + timedelta(microseconds=1)


def test_unknown_contact_keeps_verified_hazard_close_urgent_and_unverified():
    core = engine()
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    now = T0 + 2 * MIN
    hazard = step(core, now, opened.state, contact=WindowPosition.OPEN,
                  contact_status=DataStatus.STALE,
                  safety=SafetyEvidence(weather_condition=obs("thunderstorm", "condition", now)))
    assert (decision(hazard).action.value, decision(hazard).reason_code,
            decision(hazard).urgency.value) == (
        "close", "protective_weather", "protective"
    )
    assert state(hazard).observed_window is WindowPosition.UNKNOWN
    assert state(hazard).session is not None


def test_contactless_mode_has_conditional_advice_and_no_observed_session():
    core = engine()
    first = step(core, T0, contact=None)
    second = step(core, T0 + 20 * MIN, first.state, contact=None)
    assert state(first).session is None and state(second).session is None
    assert "window_state_unverified" in decision(first).assumptions
    assert second.next_reevaluation_at is not None
    assert state(first).observed_window is WindowPosition.NOT_CONFIGURED
    assert state(first).pending.stage.value == "issued"
    assert state(first).pending.expires_at == T0 + 5 * MIN


def test_contactless_bounded_reminder_expires_into_conditional_close_without_restarting_cap():
    core = engine()
    first = step(core, T0, contact=None)
    due = step(core, T0 + 5 * MIN, first.state, contact=None)
    assert (decision(due).action.value, decision(due).reason_code) == (
        "close", "session_time_limit"
    )
    assert state(due).session is None
    assert "conditional_close_advice_only" in decision(due).diagnostics
    later = step(core, T0 + 15 * MIN, due.state, contact=None)
    assert (decision(later).action.value, decision(later).reason_code) == (
        "none", "advisory_window_expired"
    )
    assert state(later).session is None


def test_duplicate_is_idempotent_and_out_of_order_is_rejected():
    core = engine()
    first = step(core, T0)
    duplicate = core.evaluate(snapshot(T0), SafetyEvidence(), first.state)
    assert duplicate == first
    with pytest.raises(ValueError, match="out.of.order"):
        step(core, T0 - MIN, first.state)
    with pytest.raises(ValueError, match="same.timestamp"):
        step(core, T0, first.state, indoor=27)


def test_older_environmental_observation_is_rejected_instead_of_regressing_state():
    core = engine()
    first = step(core, T0)
    current = snapshot(T0 + MIN)
    old_reading = obs(27, "degC", T0 - MIN)
    current = replace(current, rooms=(replace(
        current.rooms[0], environment=replace(current.rooms[0].environment,
                                              temperature_c=old_reading)
    ),))
    with pytest.raises(ValueError, match="out.of.order room:r.temperature_c"):
        core.evaluate(current, SafetyEvidence(), first.state)


def test_same_timestamp_changed_contact_position_is_rejected():
    core = engine()
    first = step(core, T0)
    current = snapshot(T0 + MIN, contact=WindowPosition.CLOSED)
    same_time = replace(current.rooms[0].window_position,
                        value=WindowPosition.OPEN, observed_at=T0)
    previous_contact = replace(first.state.last_snapshot.rooms[0].window_position,
                               observed_at=T0)
    current = replace(current, rooms=(replace(current.rooms[0],
                                              window_position=same_time),))
    previous_snapshot = replace(first.state.last_snapshot,
                                rooms=(replace(first.state.last_snapshot.rooms[0],
                                               window_position=previous_contact),))
    previous = replace(first.state, last_snapshot=previous_snapshot)
    with pytest.raises(ValueError, match="same-timestamp window contact"):
        core.evaluate(current, SafetyEvidence(), previous)


def test_restart_reconciles_open_contact_without_inventing_open_time():
    result = step(engine(), T0, contact=WindowPosition.OPEN)
    assert state(result).session is not None
    assert state(result).session.opened_at is None
    assert state(result).session.detected_at == T0
    assert (decision(result).action.value, decision(result).reason_code) == (
        "close", "session_reconciliation_required"
    )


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
    assert lost.next_reevaluation_at == T0 + 3 * MIN
    due = step(core, T0 + 4 * MIN, lost.state, contact=WindowPosition.OPEN,
               indoor_status=DataStatus.STALE)
    assert (decision(due).action.value, decision(due).reason_code) == ("close", "lost_observations")
    assert state(due).session.stop_requested_reason == "lost_observations"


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
    assert state(changed).session.maximum_until == T0 + 6 * MIN


def test_older_contact_observation_preserves_newer_window_state():
    core = engine()
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    older_contact = obs(WindowPosition.CLOSED, "window", T0)
    newer_snapshot = snapshot(T0 + 2 * MIN, contact=WindowPosition.OPEN)
    stale_event = replace(newer_snapshot, rooms=(replace(newer_snapshot.rooms[0],
                                                       window_position=older_contact),))
    result = core.evaluate(stale_event, SafetyEvidence(), opened.state)
    assert state(result).observed_window is WindowPosition.OPEN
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
    bad_contact = replace(state(first).last_valid_contact, observed_at=T0 + MIN)
    bad_room = replace(state(first), last_valid_contact_at=T0 + MIN,
                       last_valid_contact=bad_contact)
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


def test_de015_observed_close_then_stable_need_can_receive_a_new_open_recommendation():
    core = engine(hold=MIN)
    recommendation = step(core, T0, outdoor=22)
    opened = step(core, T0 + MIN, recommendation.state, outdoor=22,
                  contact=WindowPosition.OPEN)
    closed = step(core, T0 + 2 * MIN, opened.state, outdoor=22,
                  contact=WindowPosition.CLOSED)
    assert state(closed).session is None
    assert state(closed).last_session.termination_reason == "observed_closed"
    assert decision(closed).action.value == "none"
    assert state(closed).pending is not None
    stable = step(core, T0 + 3 * MIN, closed.state, outdoor=22,
                  contact=WindowPosition.CLOSED)
    assert (decision(stable).action.value, decision(stable).reason_code) == (
        "open", "thermal_improvement"
    )
    assert state(stable).session is None
    reopened = step(core, T0 + 4 * MIN, stable.state, outdoor=22,
                    contact=WindowPosition.OPEN)
    assert state(reopened).session.opened_at == T0 + 4 * MIN


def test_de026_required_safety_loss_grace_is_inclusive_and_hazard_bypasses_it():
    base = engine(grace=MIN)
    safety_policy = replace(base.static.config.safety, required_sources=("wind",))
    core = TemporalEngine(DecisionEngine(replace(base.static.config, safety=safety_policy)), base.policy)
    safe = SafetyEvidence(wind_speed_m_s=obs(1.0, "m/s", T0))
    first = step(core, T0, safety=safe)
    opened = step(core, T0 + MIN, first.state, safety=safe, contact=WindowPosition.OPEN)
    lost_at = T0 + 2 * MIN
    lost = step(core, lost_at, opened.state, contact=WindowPosition.OPEN)
    before = step(core, lost_at + MIN - timedelta(microseconds=1), lost.state,
                  contact=WindowPosition.OPEN)
    assert decision(before).action.value != "close"
    due = step(core, lost_at + MIN, before.state, contact=WindowPosition.OPEN)
    assert (decision(due).action.value, decision(due).reason_code) == (
        "close", "safety_data_unavailable"
    )
    assert state(due).session.stop_requested_reason == "safety_data_unavailable"
    hazard = step(core, lost_at + MIN + timedelta(seconds=1), due.state,
                  safety=SafetyEvidence(wind_speed_m_s=obs(12.0, "m/s", lost_at + MIN + timedelta(seconds=1))),
                  contact=WindowPosition.OPEN)
    assert (decision(hazard).action.value, decision(hazard).reason_code) == (
        "close", "protective_weather"
    )


def test_de028_open_recommendation_expires_without_creating_a_session():
    core = engine()
    first = step(core, T0)
    assert decision(first).action.value == "ventilate"
    assert state(first).session is None
    assert first.next_reevaluation_at == T0 + 5 * MIN
    renewed = step(core, T0 + 10 * MIN, first.state)
    assert decision(renewed).action.value == "ventilate"
    assert state(renewed).session is None
    assert state(renewed).pending.since == T0 + 10 * MIN


def test_de031_bounded_session_without_recoverable_cap_requests_reconciliation_close():
    core = engine()
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    session = replace(state(opened).session, opened_at=None, maximum_until=None)
    room_state = replace(state(opened), session=session)
    restored = replace(opened.state, rooms=(room_state,))
    result = step(core, T0 + 2 * MIN, restored, contact=WindowPosition.OPEN)
    assert (decision(result).action.value, decision(result).reason_code) == (
        "close", "session_reconciliation_required"
    )
    assert state(result).session.opened_at is None
    assert state(result).session.maximum_until is None


def test_de032_older_contact_event_preserves_latest_open_state_and_session():
    core = engine()
    first = step(core, T0)
    opened = step(core, T0 + MIN, first.state, contact=WindowPosition.OPEN)
    stale = snapshot(T0 + 2 * MIN)
    stale_contact = obs(WindowPosition.CLOSED, "window", T0)
    stale = replace(stale, rooms=(replace(stale.rooms[0], window_position=stale_contact),))
    result = core.evaluate(stale, SafetyEvidence(), opened.state)
    assert state(result).observed_window is WindowPosition.OPEN
    assert state(result).session.session_id == state(opened).session.session_id
    assert state(result).session.opened_at == T0 + MIN
    repeated_stale = snapshot(T0 + 3 * MIN)
    repeated_stale = replace(repeated_stale, rooms=(replace(
        repeated_stale.rooms[0], window_position=stale_contact
    ),))
    repeated = core.evaluate(repeated_stale, SafetyEvidence(), result.state)
    assert state(repeated).observed_window is WindowPosition.OPEN
    assert state(repeated).last_valid_contact == opened.state.rooms[0].last_valid_contact


def test_forecast_points_survive_temporal_freshness_normalization():
    core = engine()
    now = T0
    safety = SafetyEvidence(forecast_points=(
        ForecastPoint(now + 10 * MIN, obs("clear", "condition", now)),
        ForecastPoint(now + 30 * MIN, obs("rainy", "condition", now)),
    ))
    result = core.evaluate(snapshot(now), safety)
    assert (decision(result).action.value, decision(result).reason_code) == (
        "ventilate", "forecast_limited"
    )
    assert next(item for item in decision(result).constraints
                if item.code == "forecast_long").state.value == "blocked"


def test_per_capability_freshness_is_used_before_temporal_policy_maximum_age():
    core = engine()
    current = snapshot(T0 + 20 * MIN)
    old_temperature = obs(26, "degC", T0)
    current = replace(current, rooms=(replace(
        current.rooms[0], environment=replace(current.rooms[0].environment,
                                              temperature_c=old_temperature)
    ),))
    result = core.evaluate(current, SafetyEvidence())
    assert state(result).session is None
    assert "indoor_temperature" in decision(result).missing_data
