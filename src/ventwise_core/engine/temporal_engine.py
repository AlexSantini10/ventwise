"""Pure temporal reconciliation around the standalone current-state rule engine.

This module never infers a physical window transition from a recommendation.
All evaluation and observation instants are supplied by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
from math import isfinite

from ..domain.physical_contracts import (
    ConstraintState, DataStatus, EnvironmentSnapshot, EnvironmentState, NeedKind, NeedSeverity,
    Observation, RecommendationKind, RoomState, VentilationStrategy, WindowPosition,
)
from .rule_engine import (
    DecisionEngine, DecisionPolicyConfig, DecisionState, ForecastPoint,
    RoomDecision, RoomPolicy, SafetyEvidence, SafetyPolicy, Urgency,
)


@dataclass(frozen=True, slots=True)
class TemporalPolicy:
    ordinary_hold: timedelta
    maximum_bounded_duration: timedelta
    sensor_loss_grace: timedelta
    recheck_interval: timedelta
    temperature_hysteresis_c: float
    maximum_gap: timedelta
    window_contact_maximum_age: timedelta | None = None
    humidity_hysteresis_percent: float = 0.0
    co2_hysteresis_ppm: float = 0.0
    recommendation_expiry: timedelta = timedelta(minutes=10)
    active_recheck_interval: timedelta = timedelta(minutes=1)

    def __post_init__(self) -> None:
        if self.ordinary_hold < timedelta(0) or self.sensor_loss_grace < timedelta(0):
            raise ValueError("hold and grace periods must be nonnegative")
        if any(value <= timedelta(0) for value in (
            self.maximum_bounded_duration, self.recheck_interval,
            self.maximum_gap, self.recommendation_expiry,
            self.active_recheck_interval,
        )):
            raise ValueError("durations and freshness windows must be positive")
        if any(not isfinite(value) or value < 0 for value in (
            self.temperature_hysteresis_c, self.humidity_hysteresis_percent,
            self.co2_hysteresis_ppm,
        )):
            raise ValueError("hysteresis values must be finite and nonnegative")
        if (self.recheck_interval > timedelta(minutes=5)
                or self.active_recheck_interval > timedelta(minutes=1)):
            raise ValueError("idle and active rechecks cannot exceed their product maxima")
        if (self.window_contact_maximum_age is not None
                and self.window_contact_maximum_age <= timedelta(0)):
            raise ValueError("configured window contact freshness must be positive")


class PendingStage(str, Enum):
    STABILIZING = "stabilizing"
    ISSUED = "issued"


@dataclass(frozen=True, slots=True)
class PendingRecommendation:
    action: RecommendationKind
    reason_code: str
    since: datetime
    strategy: VentilationStrategy = VentilationStrategy.IDLE
    stage: PendingStage = PendingStage.STABILIZING
    issued_at: datetime | None = None
    expires_at: datetime | None = None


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
    stabilized_decision: RoomDecision | None = None
    observations_lost_since: datetime | None = None
    discontinuity: bool = False
    last_valid_contact: Observation[WindowPosition] | None = None
    safety_lost_since: datetime | None = None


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


def _fresh_snapshot(snapshot: EnvironmentSnapshot, config: DecisionPolicyConfig,
                    contact_maximum_age: timedelta | None) -> EnvironmentSnapshot:
    now = snapshot.evaluated_at

    def environment(value: EnvironmentState) -> EnvironmentState:
        return EnvironmentState(
            _fresh(value.temperature_c, now, config.temperature_max_age),
            _fresh(value.humidity_percent, now, config.humidity_max_age),
            _fresh(value.pressure_pa, now, config.pressure_max_age),
            _fresh(value.co2_ppm, now, config.co2_max_age),
            value.pressure_reference,
        )

    return EnvironmentSnapshot(now, tuple(
        RoomState(room.room_id, environment(room.environment),
                  (_fresh(room.window_position, now, contact_maximum_age)
                   if contact_maximum_age is not None else room.window_position))
        for room in snapshot.rooms
    ), environment(snapshot.outdoors))


def _fresh_safety(safety: SafetyEvidence, now: datetime,
                  policy: SafetyPolicy) -> SafetyEvidence:
    return SafetyEvidence(
        _fresh(safety.weather_condition, now, policy.observation_max_age),
        _fresh(safety.wind_speed_m_s, now, policy.observation_max_age),
        _fresh(safety.wind_gust_m_s, now, policy.observation_max_age),
        _fresh(safety.precipitation_percent, now, policy.observation_max_age),
        _fresh(safety.forecast_condition, now, policy.forecast_max_age),
        safety.forecast_valid_at,
        _fresh(safety.forecast_precipitation_percent, now, policy.forecast_max_age),
        tuple(ForecastPoint(
            point.valid_at,
            _fresh(point.condition, now, policy.forecast_max_age),
            _fresh(point.precipitation_percent, now, policy.forecast_max_age),
        ) for point in safety.forecast_points),
    )


def _window(room: RoomState) -> WindowPosition:
    contact = room.window_position
    if contact is None or contact.status is DataStatus.NOT_CONFIGURED:
        return WindowPosition.NOT_CONFIGURED
    if contact.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
        return WindowPosition.UNKNOWN
    return contact.value


def _freshness_deadlines(snapshot: EnvironmentSnapshot, safety: SafetyEvidence,
                         config: DecisionPolicyConfig, contact_maximum_age: timedelta | None,
                         now: datetime) -> tuple[datetime, ...]:
    deadlines: list[datetime] = []

    def add(reading: Observation | None, age: timedelta) -> None:
        if reading is None or reading.observed_at is None:
            return
        due = reading.observed_at + age + timedelta(microseconds=1)
        if due > now:
            deadlines.append(due)

    environments = [snapshot.outdoors, *(room.environment for room in snapshot.rooms)]
    for environment in environments:
        add(environment.temperature_c, config.temperature_max_age)
        add(environment.humidity_percent, config.humidity_max_age)
        add(environment.pressure_pa, config.pressure_max_age)
        add(environment.co2_ppm, config.co2_max_age)
    if contact_maximum_age is not None:
        for room in snapshot.rooms:
            add(room.window_position, contact_maximum_age)
    for reading in (safety.weather_condition, safety.wind_speed_m_s,
                    safety.wind_gust_m_s, safety.precipitation_percent):
        add(reading, config.safety.observation_max_age)
    for reading in (safety.forecast_condition, safety.forecast_precipitation_percent):
        add(reading, config.safety.forecast_max_age)
    for point in safety.forecast_points:
        if point.valid_at > now:
            deadlines.append(point.valid_at)
        add(point.condition, config.safety.forecast_max_age)
        add(point.precipitation_percent, config.safety.forecast_max_age)
    if safety.forecast_valid_at is not None and safety.forecast_valid_at > now:
        deadlines.append(safety.forecast_valid_at)
    return tuple(deadlines)


def _validate_observation_order(current: Observation | None, previous: Observation | None,
                               name: str) -> None:
    valid = (DataStatus.MEASURED, DataStatus.ESTIMATED)
    if (current is None or previous is None or current.status not in valid
            or previous.status not in valid or current.observed_at is None
            or previous.observed_at is None or current.source_id != previous.source_id):
        return
    if current.observed_at < previous.observed_at:
        raise ValueError(f"out-of-order {name} observation")
    if (current.observed_at == previous.observed_at
            and (current.value, current.unit, current.uncertainty) !=
                (previous.value, previous.unit, previous.uncertainty)):
        raise ValueError(f"same-timestamp {name} observation has different value")


def _validate_snapshot_order(current: EnvironmentSnapshot,
                             previous: EnvironmentSnapshot,
                             safety: SafetyEvidence,
                             previous_safety: SafetyEvidence) -> None:
    old_rooms = {room.room_id: room for room in previous.rooms}

    def environment(now: EnvironmentState, old: EnvironmentState, prefix: str) -> None:
        for field in ("temperature_c", "humidity_percent", "pressure_pa", "co2_ppm"):
            _validate_observation_order(getattr(now, field), getattr(old, field),
                                        f"{prefix}.{field}")

    environment(current.outdoors, previous.outdoors, "outdoors")
    for room in current.rooms:
        old = old_rooms.get(room.room_id)
        if old is not None:
            environment(room.environment, old.environment, f"room:{room.room_id}")
            current_contact = room.window_position
            previous_contact = old.window_position
            if (current_contact is not None and previous_contact is not None
                    and current_contact.observed_at == previous_contact.observed_at
                    and current_contact.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)
                    and previous_contact.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)
                    and current_contact.value != previous_contact.value):
                raise ValueError("same-timestamp window contact has different position")
    for field in ("weather_condition", "wind_speed_m_s", "wind_gust_m_s",
                  "precipitation_percent", "forecast_condition",
                  "forecast_precipitation_percent"):
        _validate_observation_order(getattr(safety, field), getattr(previous_safety, field),
                                    f"safety.{field}")
    old_points = {point.valid_at: point for point in previous_safety.forecast_points}
    for point in safety.forecast_points:
        old_point = old_points.get(point.valid_at)
        if old_point is not None:
            _validate_observation_order(point.condition, old_point.condition,
                                        "forecast.condition")
            _validate_observation_order(point.precipitation_percent,
                                        old_point.precipitation_percent,
                                        "forecast.precipitation")


def _latest_valid_environment(previous: EnvironmentState,
                              current: EnvironmentState) -> EnvironmentState:
    def retain(old: Observation | None, new: Observation | None) -> Observation | None:
        if (new is not None and new.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)
                and new.observed_at is not None):
            return new
        return old

    return EnvironmentState(
        retain(previous.temperature_c, current.temperature_c),
        retain(previous.humidity_percent, current.humidity_percent),
        retain(previous.pressure_pa, current.pressure_pa),
        retain(previous.co2_ppm, current.co2_ppm),
        current.pressure_reference,
    )


def _proposal(raw: RoomDecision, action: RecommendationKind, reason: str,
              rule: str = "T2") -> RoomDecision:
    return replace(raw, action=action, strategy=VentilationStrategy.IDLE if action is RecommendationKind.CLOSE
                   else raw.strategy, state=DecisionState.ACTIONABLE,
                   reason_code=reason, rule_id=rule)


class TemporalEngine:
    def __init__(self, static: DecisionEngine, policy: TemporalPolicy) -> None:
        self.static = static
        self.policy = policy

    def _recheck_deadline(self, now: datetime,
                          session: ObservedSession | None) -> datetime:
        interval = (self.policy.active_recheck_interval if session is not None
                    else self.policy.recheck_interval)
        return now + interval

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
            _validate_snapshot_order(snapshot, previous.last_snapshot,
                                     safety, previous.last_safety)
        old_by_id = {item.room_id: item for item in previous.rooms} if previous else {}
        if set(old_by_id) - {item.room_id for item in snapshot.rooms}:
            raise ValueError("previous state contains a room missing from snapshot")
        current = _fresh_snapshot(snapshot, self.static.config,
                                  self.policy.window_contact_maximum_age)
        if previous is not None:
            current_rooms = []
            for room in current.rooms:
                old = old_by_id.get(room.room_id)
                contact = room.window_position
                if (old is not None and old.last_valid_contact is not None and
                        contact is not None and contact.observed_at is not None and
                        contact.observed_at < old.last_valid_contact_at):
                    contact = (
                        old.last_valid_contact
                        if self.policy.window_contact_maximum_age is None
                        else _fresh(old.last_valid_contact, now,
                                    self.policy.window_contact_maximum_age)
                    )
                    room = replace(room, window_position=contact)
                current_rooms.append(room)
            current = replace(current, rooms=tuple(current_rooms))
        current_safety = _fresh_safety(safety, now, self.static.config.safety)
        static_result = self.static.evaluate(current, current_safety)
        raw_by_id = {item.room_id: item for item in static_result.rooms}
        room_by_id = {item.room_id: item for item in current.rooms}
        policy_by_id = {item.room.room_id: item for item in self.static.config.rooms}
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
        deadlines.extend(_freshness_deadlines(snapshot, safety, self.static.config,
                                              self.policy.window_contact_maximum_age, now))
        next_due = min(deadlines)
        memory = TemporalMemory(now, tuple(states), snapshot, safety, tuple(decisions), next_due)
        return TemporalEvaluation(tuple(decisions), memory, next_due)

    @staticmethod
    def _validate_previous(previous: TemporalMemory) -> None:
        if (previous.evaluated_at.utcoffset() is None
                or previous.last_snapshot.evaluated_at != previous.evaluated_at):
            raise ValueError("invalid previous evaluation timestamp")
        ids = [room.room_id for room in previous.rooms]
        if (len(ids) != len(set(ids)) or
                {item.room_id for item in previous.last_decisions} != set(ids) or
                {item.room_id for item in previous.last_snapshot.rooms} != set(ids)):
            raise ValueError("invalid previous room state")
        for room in previous.rooms:
            past_times = [room.last_valid_contact_at, room.observations_lost_since,
                          room.safety_lost_since]
            future_times: list[datetime | None] = []
            aware_times: list[datetime | None] = []
            if room.pending is not None:
                past_times.extend((room.pending.since, room.pending.issued_at))
                future_times.append(room.pending.expires_at)
                if room.pending.issued_at is None and room.pending.expires_at is not None:
                    raise ValueError("stabilizing recommendation cannot have an expiry")
                if room.pending.stage is PendingStage.ISSUED and (
                        room.pending.issued_at is None or room.pending.expires_at is None):
                    raise ValueError("issued recommendation requires issue and expiry times")
                if room.pending.stage is PendingStage.STABILIZING and room.pending.issued_at is not None:
                    raise ValueError("stabilizing recommendation cannot have an issue time")
                if (room.pending.issued_at is not None and room.pending.expires_at is not None
                        and room.pending.expires_at < room.pending.issued_at):
                    raise ValueError("invalid recommendation expiry")
            for session in (room.session, room.last_session):
                if session is None:
                    continue
                past_times.extend((session.detected_at, session.opened_at, session.ended_at,
                                   ))
                aware_times.append(session.maximum_until)
                if session.opened_at is not None and session.opened_at > session.detected_at:
                    raise ValueError("invalid observed opening time")
                if session.maximum_until is not None and session.opened_at is None:
                    raise ValueError("bounded deadline requires an observed opening time")
                if session.ended_at is not None and session.ended_at < session.detected_at:
                    raise ValueError("invalid session termination time")
            if room.last_session is not None and room.last_session.ended_at is None:
                raise ValueError("terminated session must have an end timestamp")
            if room.last_valid_contact is not None:
                if (room.last_valid_contact.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED)
                        or room.last_valid_contact.value not in (WindowPosition.OPEN, WindowPosition.CLOSED)
                        or room.last_valid_contact.observed_at != room.last_valid_contact_at):
                    raise ValueError("invalid retained window contact observation")
            elif room.last_valid_contact_at is not None:
                raise ValueError("window contact timestamp lacks its observation")
            if any(value is not None and (value.utcoffset() is None or value > previous.evaluated_at)
                   for value in past_times):
                raise ValueError("invalid previous state timestamp")
            if any(value is not None and (value.utcoffset() is None or value <= previous.evaluated_at)
                   for value in future_times):
                raise ValueError("expired deadline retained in previous state")
            if any(value is not None and value.utcoffset() is None for value in aware_times):
                raise ValueError("invalid bounded session deadline")
        if (previous.next_reevaluation_at is not None and
                (previous.next_reevaluation_at.utcoffset() is None
                 or previous.next_reevaluation_at <= previous.evaluated_at)):
            raise ValueError("invalid previous reevaluation deadline")

    def _evaluate_room(self, room: RoomState, snapshot: EnvironmentSnapshot,
                       safety: SafetyEvidence, raw: RoomDecision, policy: RoomPolicy,
                       old: TemporalRoomState | None, discontinuity: bool,
                       ) -> tuple[RoomDecision, TemporalRoomState, datetime | None]:
        now = snapshot.evaluated_at
        observed = _window(room)
        last_contact = (room.window_position.observed_at
                        if observed in (WindowPosition.OPEN, WindowPosition.CLOSED)
                        and room.window_position is not None else
                        old.last_valid_contact_at if old else None)
        last_valid_contact = old.last_valid_contact if old else None
        if (observed in (WindowPosition.OPEN, WindowPosition.CLOSED)
                and room.window_position is not None):
            last_valid_contact = room.window_position

        def state_for(*args) -> TemporalRoomState:
            return replace(TemporalRoomState(*args), last_valid_contact=last_valid_contact,
                           safety_lost_since=safety_lost_since)

        session = old.session if old else None
        last_session = old.last_session if old else None
        pending = None if discontinuity else old.pending if old else None
        stabilized_decision = old.stabilized_decision if old else None
        lost_since = old.observations_lost_since if old else None
        safety_lost_since = old.safety_lost_since if old else None
        deadline: datetime | None = None

        if (pending is not None and pending.stage is PendingStage.ISSUED
                and pending.expires_at is not None and now >= pending.expires_at):
            if (observed is WindowPosition.NOT_CONFIGURED
                    and pending.strategy is VentilationStrategy.BOUNDED):
                expired = _proposal(raw, RecommendationKind.CLOSE, "session_time_limit", "T1")
                expired = replace(expired, diagnostics=tuple(dict.fromkeys(
                    (*expired.diagnostics, "window_position_unverified",
                     "conditional_close_advice_only"))))
                state = state_for(room.room_id, observed, last_contact, session,
                                          last_session, None, expired, lost_since, discontinuity)
                return expired, state, self._recheck_deadline(now, session)
            pending = None
            stabilized_decision = None

        if observed is WindowPosition.CLOSED and session is not None:
            closed_at = (room.window_position.observed_at if room.window_position is not None
                         and room.window_position.observed_at is not None else now)
            last_session = replace(session, termination_reason="observed_closed", ended_at=closed_at)
            session = None
            stabilized_decision = None
            pending = None
            lost_since = None
            safety_lost_since = None
        elif observed is WindowPosition.OPEN and session is None:
            # Only a verified CLOSED -> OPEN transition has an observed opening time.
            opened_at = (room.window_position.observed_at if old is not None and
                         old.observed_window is WindowPosition.CLOSED and
                         (old.last_valid_contact_at is None or
                          room.window_position.observed_at > old.last_valid_contact_at) else None)
            hypothetical = self._closed_counterfactual(room, snapshot, safety, policy)
            compatible = (pending is not None and pending.stage is PendingStage.ISSUED
                          and pending.expires_at is not None and now < pending.expires_at)
            if compatible:
                strategy = pending.strategy
            elif hypothetical.action in (RecommendationKind.OPEN, RecommendationKind.VENTILATE):
                strategy = hypothetical.strategy
            else:
                strategy = VentilationStrategy.IDLE
            goals = tuple(need.kind for need in raw.needs
                          if need.severity in (NeedSeverity.PRESENT, NeedSeverity.SEVERE))
            max_until = (opened_at + self.policy.maximum_bounded_duration
                         if opened_at is not None and strategy is VentilationStrategy.BOUNDED else None)
            identity_time = opened_at or now
            session = ObservedSession(f"{room.room_id}:{identity_time.isoformat()}", now, opened_at,
                                      room.environment, room.environment, strategy, goals,
                                      raw.stop_conditions or
                                      ("goal_reached", "benefit_lost", "external_deterioration",
                                       "protective_hazard", "operating_limit", "sensor_loss",
                                       "observed_closed", "session_time_limit"), max_until)
            stabilized_decision = None
            pending = None
        elif session is not None and observed is WindowPosition.OPEN:
            session = replace(session, latest_environment=_latest_valid_environment(
                session.latest_environment, room.environment
            ))

        if observed in (WindowPosition.UNKNOWN, WindowPosition.NOT_CONFIGURED):
            # Preserve historical state without asserting a current physical position.
            pending = None if observed is WindowPosition.UNKNOWN else pending
            if session is not None:
                if raw.action is RecommendationKind.CLOSE:
                    session = replace(session, stop_requested_reason=raw.reason_code)
                    state = state_for(room.room_id, observed, last_contact, session,
                                              last_session, None, raw, lost_since, discontinuity)
                    return raw, state, self._recheck_deadline(now, session)
                if (session.strategy is VentilationStrategy.BOUNDED
                        and (session.opened_at is None or session.maximum_until is None)):
                    due = _proposal(raw, RecommendationKind.CLOSE,
                                    "session_reconciliation_required", "T1")
                    due = replace(due, diagnostics=tuple(dict.fromkeys(
                        (*due.diagnostics, "window_position_unverified",
                         "conditional_close_advice_only"))))
                    session = replace(session,
                                      stop_requested_reason="session_reconciliation_required")
                    state = state_for(room.room_id, observed, last_contact, session,
                                              last_session, None, due, lost_since, discontinuity)
                    return due, state, self._recheck_deadline(now, session)
                if session.maximum_until is not None and now >= session.maximum_until:
                    due = _proposal(raw, RecommendationKind.CLOSE, "session_time_limit", "T1")
                    due = replace(due, diagnostics=tuple(dict.fromkeys(
                        (*due.diagnostics, "window_position_unverified",
                         "conditional_close_advice_only"))))
                    session = replace(session, stop_requested_reason="session_time_limit")
                    state = state_for(room.room_id, observed, last_contact, session,
                                              last_session, None, due, lost_since, discontinuity)
                    return due, state, self._recheck_deadline(now, session)
                safety_loss = raw.reason_code in ("insufficient_safety_evidence",
                                                  "forecast_uncertain")
                evidence_loss = raw.reason_code == "insufficient_evidence"
                if safety_loss:
                    safety_lost_since = safety_lost_since or now
                    if now - safety_lost_since >= self.policy.sensor_loss_grace:
                        due = _proposal(raw, RecommendationKind.CLOSE,
                                        "safety_data_unavailable", "T3")
                        due = replace(due, diagnostics=tuple(dict.fromkeys(
                            (*due.diagnostics, "window_position_unverified",
                             "conditional_close_advice_only"))))
                        session = replace(session, stop_requested_reason="safety_data_unavailable")
                        state = state_for(room.room_id, observed, last_contact, session,
                                          last_session, None, due, lost_since, discontinuity)
                        return due, state, self._recheck_deadline(now, session)
                    deadline = safety_lost_since + self.policy.sensor_loss_grace
                elif evidence_loss:
                    lost_since = lost_since or now
                    if now - lost_since >= self.policy.sensor_loss_grace:
                        due = _proposal(raw, RecommendationKind.CLOSE,
                                        "lost_observations", "T3")
                        due = replace(due, diagnostics=tuple(dict.fromkeys(
                            (*due.diagnostics, "window_position_unverified",
                             "conditional_close_advice_only"))))
                        session = replace(session, stop_requested_reason="lost_observations")
                        state = state_for(room.room_id, observed, last_contact, session,
                                                  last_session, None, due, lost_since, discontinuity)
                        return due, state, self._recheck_deadline(now, session)
                    deadline = lost_since + self.policy.sensor_loss_grace
                else:
                    lost_since = None
                    safety_lost_since = None
                if session.maximum_until is not None:
                    deadline = min(deadline, session.maximum_until) if deadline else session.maximum_until
            if observed is WindowPosition.NOT_CONFIGURED and session is None:
                prior = old.stabilized_decision if old is not None else None
                same_expired_advisory = (
                    prior is not None
                    and prior.action is RecommendationKind.CLOSE
                    and prior.reason_code == "session_time_limit"
                    and raw.action is RecommendationKind.VENTILATE
                    and raw.needs == prior.needs
                    and raw.impacts == prior.impacts
                    and raw.constraints == prior.constraints
                )
                if same_expired_advisory:
                    raw = replace(raw, action=RecommendationKind.NONE,
                                  strategy=VentilationStrategy.IDLE,
                                  state=DecisionState.SATISFIED,
                                  rule_id="T1", reason_code="advisory_window_expired",
                                  diagnostics=tuple(dict.fromkeys(
                                      (*raw.diagnostics, "window_position_unverified"))))
                    state = state_for(room.room_id, observed, last_contact, session,
                                              last_session, None, raw, lost_since, discontinuity)
                    return raw, state, self._recheck_deadline(now, session)
                if raw.action in (RecommendationKind.OPEN, RecommendationKind.VENTILATE):
                    if not self._opening_clears_hysteresis(room, policy, raw):
                        raw = replace(raw, action=RecommendationKind.NONE,
                                      strategy=VentilationStrategy.IDLE,
                                      state=DecisionState.UNCERTAIN, rule_id="T4",
                                      reason_code="hysteresis")
                    else:
                        raw, pending, deadline = self._stabilize(raw, pending, stabilized_decision, now)
                        pending = self._track_recommendation(
                            raw, pending, now, contactless=True
                        )
                elif raw.action is not RecommendationKind.CLOSE:
                    pending = None
            state = state_for(room.room_id, observed, last_contact, session,
                                      last_session, pending, raw, lost_since, discontinuity)
            return raw, state, min((value for value in (
                deadline,
                pending.expires_at if pending is not None else None,
                session.maximum_until if session is not None else None,
                self._recheck_deadline(now, session),
            ) if value is not None), default=self._recheck_deadline(now, session))

        if observed is WindowPosition.OPEN and session is not None:
            if raw.urgency is Urgency.PROTECTIVE and raw.action is RecommendationKind.CLOSE:
                session = replace(session, stop_requested_reason=raw.reason_code)
                state = state_for(room.room_id, observed, last_contact, session,
                                          last_session, None, raw, None, discontinuity)
                return raw, state, self._recheck_deadline(now, session)
            if (session.strategy is VentilationStrategy.BOUNDED
                    and (session.opened_at is None or session.maximum_until is None)):
                due = _proposal(raw, RecommendationKind.CLOSE,
                                "session_reconciliation_required", "T1")
                session = replace(session, stop_requested_reason="session_reconciliation_required")
                state = state_for(room.room_id, observed, last_contact, session,
                                          last_session, None, due, None, discontinuity)
                return due, state, self._recheck_deadline(now, session)
            if session.maximum_until is not None and now >= session.maximum_until:
                due = _proposal(raw, RecommendationKind.CLOSE, "session_time_limit", "T1")
                session = replace(session, stop_requested_reason="session_time_limit")
                state = state_for(room.room_id, observed, last_contact, session,
                                          last_session, None, due, None, discontinuity)
                return due, state, self._recheck_deadline(now, session)
            if raw.action is RecommendationKind.CLOSE:
                session = replace(session, stop_requested_reason=raw.reason_code)
                state = state_for(room.room_id, observed, last_contact, session,
                                          last_session, None, raw, None, discontinuity)
                return raw, state, self._recheck_deadline(now, session)

            operating = next((item for item in raw.constraints
                              if item.code == "outdoor_operating_temperature"), None)
            if operating is not None and operating.state is ConstraintState.BLOCKED:
                due = _proposal(raw, RecommendationKind.CLOSE, "operating_limit", "T1")
                session = replace(session, stop_requested_reason="operating_limit")
                state = state_for(room.room_id, observed, last_contact, session,
                                          last_session, None, due, None, discontinuity)
                return due, state, self._recheck_deadline(now, session)
            outdoor_temperature = snapshot.outdoors.temperature_c
            if (operating is not None and operating.state is ConstraintState.UNKNOWN and
                    outdoor_temperature is not None and
                    outdoor_temperature.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)):
                proposed = _proposal(raw, RecommendationKind.CLOSE, "operating_limit_approaching", "T2")
                decided, pending, due = self._stabilize(proposed, pending, stabilized_decision, now)
                if decided.action is RecommendationKind.CLOSE:
                    session = replace(session, stop_requested_reason="operating_limit_approaching")
                state = state_for(room.room_id, observed, last_contact, session,
                                          last_session, pending, decided, None, discontinuity)
                return decided, state, due

            safety_loss = raw.reason_code in ("insufficient_safety_evidence", "forecast_uncertain")
            evidence_loss = raw.reason_code == "insufficient_evidence"
            if safety_loss:
                safety_lost_since = safety_lost_since or now
                if now - safety_lost_since >= self.policy.sensor_loss_grace:
                    due = _proposal(raw, RecommendationKind.CLOSE,
                                    "safety_data_unavailable", "T3")
                    session = replace(session, stop_requested_reason="safety_data_unavailable")
                    state = state_for(room.room_id, observed, last_contact, session,
                                      last_session, None, due, lost_since, discontinuity)
                    return due, state, self._recheck_deadline(now, session)
                deadline = safety_lost_since + self.policy.sensor_loss_grace
            elif evidence_loss:
                lost_since = lost_since or now
                if now - lost_since >= self.policy.sensor_loss_grace:
                    due = _proposal(raw, RecommendationKind.CLOSE,
                                    "lost_observations", "T3")
                    session = replace(session, stop_requested_reason="lost_observations")
                    state = state_for(room.room_id, observed, last_contact, session,
                                      last_session, None, due, lost_since, discontinuity)
                    return due, state, self._recheck_deadline(now, session)
                deadline = lost_since + self.policy.sensor_loss_grace
            else:
                lost_since = None
                safety_lost_since = None

            hypothetical = self._closed_counterfactual(room, snapshot, safety, policy)
            if hypothetical.action in (RecommendationKind.OPEN, RecommendationKind.VENTILATE):
                new_strategy = hypothetical.strategy
                if new_strategy is not session.strategy:
                    if (new_strategy is VentilationStrategy.BOUNDED
                            and session.strategy is not VentilationStrategy.BOUNDED):
                        if session.opened_at is None:
                            due = _proposal(raw, RecommendationKind.CLOSE,
                                            "session_reconciliation_required", "T1")
                            session = replace(session, stop_requested_reason=
                                              "session_reconciliation_required")
                            state = state_for(room.room_id, observed, last_contact, session,
                                                      last_session, None, due, None, discontinuity)
                            return due, state, self._recheck_deadline(now, session)
                        session = replace(session, strategy=VentilationStrategy.BOUNDED,
                                          maximum_until=session.opened_at +
                                          self.policy.maximum_bounded_duration)
                    elif (new_strategy is VentilationStrategy.SUSTAINED
                          and session.strategy is VentilationStrategy.BOUNDED):
                        # A bounded session cannot shed its cap by changing strategy.
                        pass
                    else:
                        session = replace(session, strategy=new_strategy)
                if session.strategy is VentilationStrategy.BOUNDED:
                    session = replace(session, stop_conditions=tuple(dict.fromkeys(
                        (*session.stop_conditions, "session_time_limit"))))
                if session.maximum_until is not None and now >= session.maximum_until:
                    due = _proposal(raw, RecommendationKind.CLOSE, "session_time_limit", "T1")
                    session = replace(session, stop_requested_reason="session_time_limit")
                    state = state_for(room.room_id, observed, last_contact, session,
                                              last_session, None, due, None, discontinuity)
                    return due, state, self._recheck_deadline(now, session)
                if session.maximum_until is not None:
                    deadline = min(deadline, session.maximum_until) if deadline else session.maximum_until

            if raw.action is not RecommendationKind.CLOSE:
                raw = replace(raw, strategy=session.strategy,
                              stop_conditions=session.stop_conditions)

            stop_reason = None
            if (raw.reason_code == "no_need" and session.goals
                    and self._goals_reached(room, policy, session)):
                stop_reason = "objective_met"
            elif raw.reason_code == "conflict":
                stop_reason = "conflict"
            elif raw.reason_code == "no_established_benefit" and session.goals:
                stop_reason = "benefit_lost"
            if stop_reason:
                proposed = _proposal(raw, RecommendationKind.CLOSE, stop_reason)
                decided, pending, due = self._stabilize(proposed, pending, stabilized_decision, now)
                if decided.action is RecommendationKind.CLOSE:
                    session = replace(session, stop_requested_reason=stop_reason)
                if due is not None:
                    deadline = min(deadline, due) if deadline else due
                state = state_for(room.room_id, observed, last_contact, session,
                                          last_session, pending, decided, lost_since, discontinuity)
                return decided, state, deadline

            if raw.action is not RecommendationKind.CLOSE:
                raw = replace(raw, strategy=session.strategy,
                              stop_conditions=session.stop_conditions)

        if observed is WindowPosition.CLOSED and raw.action in (RecommendationKind.OPEN, RecommendationKind.VENTILATE):
            if not self._opening_clears_hysteresis(room, policy, raw):
                raw = replace(raw, action=RecommendationKind.NONE, strategy=VentilationStrategy.IDLE,
                              state=DecisionState.UNCERTAIN, rule_id="T4", reason_code="hysteresis")
            else:
                raw, pending, deadline = self._stabilize(raw, pending, stabilized_decision, now)
                pending = self._track_recommendation(raw, pending, now)
        else:
            if raw.action not in (RecommendationKind.OPEN, RecommendationKind.VENTILATE):
                pending = None
        state = state_for(room.room_id, observed, last_contact, session, last_session,
                                  pending, raw, lost_since, discontinuity)
        if session is not None and session.maximum_until is not None:
            deadline = min(deadline, session.maximum_until) if deadline else session.maximum_until
        if pending is not None and pending.expires_at is not None:
            deadline = min(deadline, pending.expires_at) if deadline else pending.expires_at
        recheck = self._recheck_deadline(now, session)
        deadline = min(deadline, recheck) if deadline else recheck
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
        if (target is not None and temp is not None
                and temp.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)):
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
        if (NeedKind.COOLING in session.goals or NeedKind.WARMING in session.goals) and (
                temp is None or temp.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED)):
            return False
        if (target is not None and temp is not None
                and temp.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)):
            low, high = self._bounds(temp)
            inner = max(0.0, policy.temperature_band_c - self.policy.temperature_hysteresis_c)
            if NeedKind.COOLING in session.goals and high > target + inner:
                return False
            if NeedKind.WARMING in session.goals and low < target - inner:
                return False
        humidity = room.environment.humidity_percent
        target_h = policy.room.target_humidity_percent
        if (NeedKind.DRYING in session.goals or NeedKind.HUMIDIFYING in session.goals) and (
                humidity is None or humidity.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED)):
            return False
        if target_h is not None and humidity is not None and humidity.status in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            low, high = self._bounds(humidity)
            inner = max(0.0, policy.humidity_band_percent - self.policy.humidity_hysteresis_percent)
            if NeedKind.DRYING in session.goals and high > target_h + inner:
                return False
            if NeedKind.HUMIDIFYING in session.goals and low < target_h - inner:
                return False
        co2 = room.environment.co2_ppm
        limit = policy.room.co2_limit_ppm
        if NeedKind.CO2_DILUTION in session.goals and (
                co2 is None or co2.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED)):
            return False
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
                   stabilized_decision: RoomDecision | None, now: datetime,
                   ) -> tuple[RoomDecision, PendingRecommendation | None, datetime | None]:
        if (self.policy.ordinary_hold == timedelta(0) or
                (stabilized_decision is not None and stabilized_decision.action is proposed.action and
                 stabilized_decision.reason_code == proposed.reason_code)):
            if (pending is not None and pending.stage is PendingStage.ISSUED
                    and pending.action is proposed.action
                    and pending.reason_code == proposed.reason_code):
                return proposed, pending, pending.expires_at
            return proposed, None, None
        if pending is None or pending.action is not proposed.action or pending.reason_code != proposed.reason_code:
            pending = PendingRecommendation(proposed.action, proposed.reason_code, now,
                                            proposed.strategy)
        deadline = pending.since + self.policy.ordinary_hold
        if now >= deadline:
            return proposed, None, None
        holding = replace(proposed, action=RecommendationKind.NONE,
                          strategy=VentilationStrategy.IDLE, state=DecisionState.UNCERTAIN,
                          rule_id="T0", reason_code="stabilizing")
        return holding, pending, deadline

    def _track_recommendation(self, decision: RoomDecision,
                              pending: PendingRecommendation | None,
                              now: datetime, *, contactless: bool = False,
                              ) -> PendingRecommendation | None:
        if decision.action not in (RecommendationKind.OPEN, RecommendationKind.VENTILATE):
            return pending if decision.reason_code == "stabilizing" else None
        if (pending is not None and pending.stage is PendingStage.ISSUED
                and pending.action is decision.action
                and pending.reason_code == decision.reason_code
                and pending.expires_at is not None and now < pending.expires_at):
            return pending
        validity = self.policy.recommendation_expiry
        if contactless and decision.strategy is VentilationStrategy.BOUNDED:
            validity = min(validity, self.policy.maximum_bounded_duration)
        return PendingRecommendation(
            decision.action, decision.reason_code, now, decision.strategy,
            PendingStage.ISSUED, now, now + validity,
        )
