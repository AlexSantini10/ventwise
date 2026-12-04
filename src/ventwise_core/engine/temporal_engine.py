"""Pure temporal reconciliation around the standalone current-state rule engine.

This module never infers a physical window transition from a recommendation.
All evaluation and observation instants are supplied by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from math import isfinite

from ..domain.physical_contracts import (
    ConstraintState, DataStatus, EnvironmentSnapshot, EnvironmentState, NeedKind, NeedSeverity,
    Observation, RecommendationKind, RoomState, VentilationStrategy, WindowPosition,
)
from .rule_engine import (
    DecisionEngine, DecisionState, RoomDecision, RoomPolicy, SafetyEvidence, Urgency,
)


@dataclass(frozen=True, slots=True)
class TemporalPolicy:
    ordinary_hold: timedelta
    maximum_bounded_duration: timedelta
    sensor_loss_grace: timedelta
    recheck_interval: timedelta
    temperature_hysteresis_c: float
    maximum_observation_age: timedelta
    maximum_gap: timedelta
    humidity_hysteresis_percent: float = 0.0
    co2_hysteresis_ppm: float = 0.0

    def __post_init__(self) -> None:
        if self.ordinary_hold < timedelta(0) or self.sensor_loss_grace < timedelta(0):
            raise ValueError("hold and grace periods must be nonnegative")
        if any(value <= timedelta(0) for value in (
            self.maximum_bounded_duration, self.recheck_interval,
            self.maximum_observation_age, self.maximum_gap,
        )):
            raise ValueError("durations and freshness windows must be positive")
        if any(not isfinite(value) or value < 0 for value in (
            self.temperature_hysteresis_c, self.humidity_hysteresis_percent,
            self.co2_hysteresis_ppm,
        )):
            raise ValueError("hysteresis values must be finite and nonnegative")


@dataclass(frozen=True, slots=True)
class PendingRecommendation:
    action: RecommendationKind
    reason_code: str
    since: datetime


@dataclass(frozen=True, slots=True)
class ObservedSession:
    session_id: str
    detected_at: datetime
    opened_at: datetime | None
    initial_environment: EnvironmentState
    latest_environment: EnvironmentState
    strategy: VentilationStrategy
    goals: tuple[NeedKind, ...]
    stop_conditions: tuple[str, ...]
    maximum_until: datetime | None = None
    stop_requested_reason: str | None = None
    termination_reason: str | None = None
    ended_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class TemporalRoomState:
    room_id: str
    observed_window: WindowPosition
    last_valid_contact_at: datetime | None = None
    session: ObservedSession | None = None
    last_session: ObservedSession | None = None
    pending: PendingRecommendation | None = None
    accepted: RoomDecision | None = None
    observations_lost_since: datetime | None = None
    discontinuity: bool = False


@dataclass(frozen=True, slots=True)
class TemporalMemory:
    evaluated_at: datetime
    rooms: tuple[TemporalRoomState, ...]
    last_snapshot: EnvironmentSnapshot
    last_safety: SafetyEvidence
    last_decisions: tuple[RoomDecision, ...]
    next_reevaluation_at: datetime | None


@dataclass(frozen=True, slots=True)
class TemporalEvaluation:
    decisions: tuple[RoomDecision, ...]
    state: TemporalMemory
    next_reevaluation_at: datetime | None


def _fresh(reading: Observation | None, now: datetime, maximum_age: timedelta) -> Observation | None:
    return reading.at(now, maximum_age) if reading is not None else None


def _fresh_snapshot(snapshot: EnvironmentSnapshot, maximum_age: timedelta) -> EnvironmentSnapshot:
    now = snapshot.evaluated_at

    def environment(value: EnvironmentState) -> EnvironmentState:
        return EnvironmentState(
            _fresh(value.temperature_c, now, maximum_age),
            _fresh(value.humidity_percent, now, maximum_age),
            _fresh(value.pressure_pa, now, maximum_age),
            _fresh(value.co2_ppm, now, maximum_age),
            value.pressure_reference,
        )

    return EnvironmentSnapshot(now, tuple(
        RoomState(room.room_id, environment(room.environment),
                  _fresh(room.window_position, now, maximum_age)) for room in snapshot.rooms
    ), environment(snapshot.outdoors))


def _fresh_safety(safety: SafetyEvidence, now: datetime, maximum_age: timedelta) -> SafetyEvidence:
    return SafetyEvidence(
        _fresh(safety.weather_condition, now, maximum_age),
        _fresh(safety.wind_speed_m_s, now, maximum_age),
        _fresh(safety.wind_gust_m_s, now, maximum_age),
        _fresh(safety.precipitation_percent, now, maximum_age),
        _fresh(safety.forecast_condition, now, maximum_age),
        safety.forecast_valid_at,
    )


def _window(room: RoomState) -> WindowPosition:
    contact = room.window_position
    if contact is None or contact.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
        return WindowPosition.UNKNOWN
    return contact.value


def _environment_current(environment: EnvironmentState) -> bool:
    readings = (environment.temperature_c, environment.humidity_percent,
                environment.pressure_pa, environment.co2_ppm)
    return all(reading is None or reading.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)
               for reading in readings)


def _proposal(raw: RoomDecision, action: RecommendationKind, reason: str,
              rule: str = "T2") -> RoomDecision:
    return replace(raw, action=action, strategy=VentilationStrategy.IDLE if action is RecommendationKind.CLOSE
                   else raw.strategy, state=DecisionState.ACTIONABLE,
                   reason_code=reason, rule_id=rule)


class TemporalEngine:
    def __init__(self, static: DecisionEngine, policy: TemporalPolicy) -> None:
        self.static = static
        self.policy = policy

    def evaluate(self, snapshot: EnvironmentSnapshot, safety: SafetyEvidence,
                 previous: TemporalMemory | None = None) -> TemporalEvaluation:
        now = snapshot.evaluated_at
        if previous is not None:
            self._validate_previous(previous)
            if previous.evaluated_at > now:
                raise ValueError("out-of-order evaluation timestamp")
            if previous.evaluated_at == now:
                if previous.last_snapshot != snapshot or previous.last_safety != safety:
                    raise ValueError("same-timestamp update has different input")
                return TemporalEvaluation(previous.last_decisions, previous,
                                          previous.next_reevaluation_at)
        current = _fresh_snapshot(snapshot, self.policy.maximum_observation_age)
        current_safety = _fresh_safety(safety, now, self.policy.maximum_observation_age)
        static_result = self.static.evaluate(current, current_safety)
        raw_by_id = {item.room_id: item for item in static_result.rooms}
        room_by_id = {item.room_id: item for item in current.rooms}
        policy_by_id = {item.room.room_id: item for item in self.static.config.rooms}
        old_by_id = {item.room_id: item for item in previous.rooms} if previous else {}
        if set(old_by_id) - set(room_by_id):
            raise ValueError("previous state contains a room missing from snapshot")
        discontinuity = bool(previous and now - previous.evaluated_at > self.policy.maximum_gap)
        decisions: list[RoomDecision] = []
        states: list[TemporalRoomState] = []
        deadlines: list[datetime] = []
        for room_id in sorted(room_by_id):
            decision, state, due = self._evaluate_room(
                room_by_id[room_id], current, current_safety, raw_by_id[room_id],
                policy_by_id[room_id], old_by_id.get(room_id), discontinuity,
            )
            decisions.append(decision)
            states.append(state)
            if due is not None and due > now:
                deadlines.append(due)
        deadlines.append(now + self.policy.recheck_interval)
        next_due = min(deadlines)
        memory = TemporalMemory(now, tuple(states), snapshot, safety, tuple(decisions), next_due)
        return TemporalEvaluation(tuple(decisions), memory, next_due)

    @staticmethod
    def _validate_previous(previous: TemporalMemory) -> None:
        if previous.evaluated_at.utcoffset() is None or previous.last_snapshot.evaluated_at != previous.evaluated_at:
            raise ValueError("invalid previous evaluation timestamp")
        ids = [room.room_id for room in previous.rooms]
        if (len(ids) != len(set(ids)) or
                {item.room_id for item in previous.last_decisions} != set(ids) or
                {item.room_id for item in previous.last_snapshot.rooms} != set(ids)):
            raise ValueError("invalid previous room state")
        for room in previous.rooms:
            times = [room.last_valid_contact_at]
            if room.pending is not None:
                times.append(room.pending.since)
            if room.session is not None:
                times.extend((room.session.detected_at, room.session.opened_at))
                if room.session.opened_at is not None and room.session.opened_at > room.session.detected_at:
                    raise ValueError("invalid observed opening time")
            if any(value is not None and (value.utcoffset() is None or value > previous.evaluated_at)
                   for value in times):
                raise ValueError("invalid previous state timestamp")

    def _evaluate_room(self, room: RoomState, snapshot: EnvironmentSnapshot,
                       safety: SafetyEvidence, raw: RoomDecision, policy: RoomPolicy,
                       old: TemporalRoomState | None, discontinuity: bool,
                       ) -> tuple[RoomDecision, TemporalRoomState, datetime | None]:
        now = snapshot.evaluated_at
        observed = _window(room)
        if (old is not None and old.last_valid_contact_at is not None and
                room.window_position is not None and room.window_position.observed_at is not None and
                room.window_position.observed_at < old.last_valid_contact_at):
            observed = WindowPosition.UNKNOWN
        last_contact = (room.window_position.observed_at if observed is not WindowPosition.UNKNOWN
                        and room.window_position is not None else
                        old.last_valid_contact_at if old else None)
        session = old.session if old else None
        last_session = old.last_session if old else None
        pending = None if discontinuity else old.pending if old else None
        accepted = old.accepted if old else None
        lost_since = old.observations_lost_since if old else None
        deadline: datetime | None = None

        if observed is WindowPosition.CLOSED and session is not None:
            last_session = replace(session, termination_reason="observed_closed", ended_at=now)
            session = None
            accepted = None
            pending = None
            lost_since = None
        elif observed is WindowPosition.OPEN and session is None:
            # Only a verified CLOSED -> OPEN transition has an observed opening time.
            opened_at = (room.window_position.observed_at if old is not None and
                         old.observed_window is WindowPosition.CLOSED else None)
            hypothetical = self._closed_counterfactual(room, snapshot, safety, policy)
            if pending is not None and pending.action is RecommendationKind.VENTILATE:
                strategy = VentilationStrategy.BOUNDED
            elif accepted is not None and accepted.action is RecommendationKind.VENTILATE:
                strategy = VentilationStrategy.BOUNDED
            elif hypothetical.action in (RecommendationKind.OPEN, RecommendationKind.VENTILATE):
                strategy = hypothetical.strategy
            else:
                strategy = VentilationStrategy.IDLE
            goals = tuple(need.kind for need in raw.needs
                          if need.severity in (NeedSeverity.PRESENT, NeedSeverity.SEVERE))
            max_until = (opened_at + self.policy.maximum_bounded_duration
                         if opened_at is not None and strategy is VentilationStrategy.BOUNDED else None)
            session = ObservedSession(f"{room.room_id}:{now.isoformat()}", now, opened_at,
                                      room.environment, room.environment, strategy, goals,
                                      ("goal_reached", "benefit_lost", "external_deterioration",
                                       "protective_hazard", "operating_limit", "sensor_loss",
                                       "observed_closed", "maximum_duration"), max_until)
            accepted = None
            pending = None
        elif session is not None and observed is WindowPosition.OPEN:
            if _environment_current(room.environment):
                session = replace(session, latest_environment=room.environment)

        if observed is WindowPosition.UNKNOWN:
            # Preserve the last verified session but never assert it is still open.
            state = TemporalRoomState(room.room_id, observed, last_contact, session, last_session,
                                      None, accepted, lost_since, discontinuity)
            return raw, state, now + self.policy.recheck_interval

        if observed is WindowPosition.OPEN and session is not None:
            if raw.urgency is Urgency.PROTECTIVE and raw.action is RecommendationKind.CLOSE:
                session = replace(session, stop_requested_reason=raw.reason_code)
                state = TemporalRoomState(room.room_id, observed, last_contact, session,
                                          last_session, None, raw, None, discontinuity)
                return raw, state, now + self.policy.recheck_interval
            if session.maximum_until is not None and now >= session.maximum_until:
                due = _proposal(raw, RecommendationKind.CLOSE, "session_end", "T1")
                session = replace(session, stop_requested_reason="maximum_duration")
                state = TemporalRoomState(room.room_id, observed, last_contact, session,
                                          last_session, None, due, None, discontinuity)
                return due, state, now + self.policy.recheck_interval
            if raw.action is RecommendationKind.CLOSE:
                session = replace(session, stop_requested_reason=raw.reason_code)
                state = TemporalRoomState(room.room_id, observed, last_contact, session,
                                          last_session, None, raw, None, discontinuity)
                return raw, state, now + self.policy.recheck_interval

            operating = next((item for item in raw.constraints
                              if item.code == "outdoor_operating_temperature"), None)
            if operating is not None and operating.state is ConstraintState.BLOCKED:
                due = _proposal(raw, RecommendationKind.CLOSE, "operating_limit", "T1")
                session = replace(session, stop_requested_reason="operating_limit")
                state = TemporalRoomState(room.room_id, observed, last_contact, session,
                                          last_session, None, due, None, discontinuity)
                return due, state, now + self.policy.recheck_interval
            if (operating is not None and operating.state is ConstraintState.UNKNOWN and
                    snapshot.outdoors.temperature_c.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)):
                proposed = _proposal(raw, RecommendationKind.CLOSE, "operating_limit_approaching", "T2")
                decided, pending, due = self._stabilize(proposed, pending, accepted, now)
                if decided.action is RecommendationKind.CLOSE:
                    session = replace(session, stop_requested_reason="operating_limit_approaching")
                state = TemporalRoomState(room.room_id, observed, last_contact, session,
                                          last_session, pending, decided, None, discontinuity)
                return decided, state, due

            if raw.reason_code == "insufficient_evidence":
                lost_since = lost_since or now
                if now - lost_since >= self.policy.sensor_loss_grace:
                    due = _proposal(raw, RecommendationKind.CLOSE, "lost_observations", "T3")
                    session = replace(session, stop_requested_reason="sensor_loss")
                    state = TemporalRoomState(room.room_id, observed, last_contact, session,
                                              last_session, None, due, lost_since, discontinuity)
                    return due, state, now + self.policy.recheck_interval
                deadline = lost_since + self.policy.sensor_loss_grace
            else:
                lost_since = None

            hypothetical = self._closed_counterfactual(room, snapshot, safety, policy)
            if hypothetical.action in (RecommendationKind.OPEN, RecommendationKind.VENTILATE):
                new_strategy = hypothetical.strategy
                if new_strategy is not session.strategy:
                    max_until = (session.opened_at + self.policy.maximum_bounded_duration
                                 if new_strategy is VentilationStrategy.BOUNDED and session.opened_at else None)
                    session = replace(session, strategy=new_strategy, maximum_until=max_until)
                if session.maximum_until is not None and now >= session.maximum_until:
                    due = _proposal(raw, RecommendationKind.CLOSE, "session_end", "T1")
                    session = replace(session, stop_requested_reason="maximum_duration")
                    state = TemporalRoomState(room.room_id, observed, last_contact, session,
                                              last_session, None, due, None, discontinuity)
                    return due, state, now + self.policy.recheck_interval
                if session.maximum_until is not None:
                    deadline = min(deadline, session.maximum_until) if deadline else session.maximum_until

            stop_reason = None
            if raw.reason_code == "no_need" and self._goals_reached(room, policy, session):
                stop_reason = "objective_met"
            elif raw.reason_code == "conflict":
                stop_reason = "conflict"
            elif raw.reason_code == "no_established_benefit" and session.goals:
                stop_reason = "benefit_lost"
            if stop_reason:
                proposed = _proposal(raw, RecommendationKind.CLOSE, stop_reason)
                decided, pending, due = self._stabilize(proposed, pending, accepted, now)
                if decided.action is RecommendationKind.CLOSE:
                    session = replace(session, stop_requested_reason=stop_reason)
                if due is not None:
                    deadline = min(deadline, due) if deadline else due
                state = TemporalRoomState(room.room_id, observed, last_contact, session,
                                          last_session, pending, decided, lost_since, discontinuity)
                return decided, state, deadline

        if observed is WindowPosition.CLOSED and raw.action in (RecommendationKind.OPEN, RecommendationKind.VENTILATE):
            if not self._opening_clears_hysteresis(room, policy, raw):
                raw = replace(raw, action=RecommendationKind.NONE, strategy=VentilationStrategy.IDLE,
                              state=DecisionState.UNCERTAIN, rule_id="T4", reason_code="hysteresis")
            else:
                raw, pending, deadline = self._stabilize(raw, pending, accepted, now)
        elif observed is WindowPosition.UNKNOWN:
            pending = None
        else:
            pending = None
        state = TemporalRoomState(room.room_id, observed, last_contact, session, last_session,
                                  pending, raw, lost_since, discontinuity)
        if session is not None and session.maximum_until is not None:
            deadline = min(deadline, session.maximum_until) if deadline else session.maximum_until
        return raw, state, deadline

    def _closed_counterfactual(self, room: RoomState, snapshot: EnvironmentSnapshot,
                               safety: SafetyEvidence, policy: RoomPolicy) -> RoomDecision:
        contact = room.window_position
        closed = Observation(WindowPosition.CLOSED, "window", DataStatus.MEASURED,
                             snapshot.evaluated_at, contact.source_id if contact else "counterfactual")
        return self.static.evaluate_room(replace(room, window_position=closed), snapshot, policy, safety)

    def _opening_clears_hysteresis(self, room: RoomState, policy: RoomPolicy,
                                   raw: RoomDecision) -> bool:
        temp = room.environment.temperature_c
        target = policy.room.target_temperature_c
        thermal = {need.kind for need in raw.needs if need.severity in (NeedSeverity.PRESENT, NeedSeverity.SEVERE)}
        if target is not None and temp.status in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            low, high = self._bounds(temp)
            edge = policy.temperature_band_c + self.policy.temperature_hysteresis_c
            if NeedKind.COOLING in thermal and low <= target + edge:
                return False
            if NeedKind.WARMING in thermal and high >= target - edge:
                return False
        humidity = room.environment.humidity_percent
        target_h = policy.room.target_humidity_percent
        if target_h is not None and humidity is not None and humidity.status in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            low, high = self._bounds(humidity)
            edge = policy.humidity_band_percent + self.policy.humidity_hysteresis_percent
            if NeedKind.DRYING in thermal and low <= target_h + edge:
                return False
            if NeedKind.HUMIDIFYING in thermal and high >= target_h - edge:
                return False
        co2 = room.environment.co2_ppm
        limit = policy.room.co2_limit_ppm
        if (NeedKind.CO2_DILUTION in thermal and limit is not None and co2 is not None and
                co2.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)):
            low, _ = self._bounds(co2)
            if low <= limit + self.policy.co2_hysteresis_ppm:
                return False
        return True

    def _goals_reached(self, room: RoomState, policy: RoomPolicy, session: ObservedSession) -> bool:
        temp = room.environment.temperature_c
        target = policy.room.target_temperature_c
        if target is not None and temp.status in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            low, high = self._bounds(temp)
            inner = max(0.0, policy.temperature_band_c - self.policy.temperature_hysteresis_c)
            if NeedKind.COOLING in session.goals and high > target + inner:
                return False
            if NeedKind.WARMING in session.goals and low < target - inner:
                return False
        humidity = room.environment.humidity_percent
        target_h = policy.room.target_humidity_percent
        if target_h is not None and humidity is not None and humidity.status in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            low, high = self._bounds(humidity)
            inner = max(0.0, policy.humidity_band_percent - self.policy.humidity_hysteresis_percent)
            if NeedKind.DRYING in session.goals and high > target_h + inner:
                return False
            if NeedKind.HUMIDIFYING in session.goals and low < target_h - inner:
                return False
        co2 = room.environment.co2_ppm
        limit = policy.room.co2_limit_ppm
        if limit is not None and co2 is not None and co2.status in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            _, high = self._bounds(co2)
            if NeedKind.CO2_DILUTION in session.goals and high > limit - self.policy.co2_hysteresis_ppm:
                return False
        return True

    @staticmethod
    def _bounds(reading: Observation[float]) -> tuple[float, float]:
        return ((reading.uncertainty.low, reading.uncertainty.high) if reading.uncertainty else
                (reading.value, reading.value))

    def _stabilize(self, proposed: RoomDecision, pending: PendingRecommendation | None,
                   accepted: RoomDecision | None, now: datetime,
                   ) -> tuple[RoomDecision, PendingRecommendation | None, datetime | None]:
        if (self.policy.ordinary_hold == timedelta(0) or
                (accepted is not None and accepted.action is proposed.action and
                 accepted.reason_code == proposed.reason_code)):
            return proposed, None, None
        if pending is None or pending.action is not proposed.action or pending.reason_code != proposed.reason_code:
            pending = PendingRecommendation(proposed.action, proposed.reason_code, now)
        deadline = pending.since + self.policy.ordinary_hold
        if now >= deadline:
            return proposed, None, None
        holding = replace(proposed, action=RecommendationKind.NONE,
                          strategy=VentilationStrategy.IDLE, state=DecisionState.UNCERTAIN,
                          rule_id="T0", reason_code="stabilizing")
        return holding, pending, deadline
