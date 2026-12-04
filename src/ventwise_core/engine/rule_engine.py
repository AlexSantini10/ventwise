"""Standalone current-state decision engine; the legacy score path does not import it."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from math import isfinite

from ..calculations.physical_effects import (
    assess_goal, co2_contribution, moisture_contribution, pressure_basis,
    thermal_contribution,
)
from ..domain.physical_contracts import (
    Constraint, ConstraintEffect, ConstraintState, DataStatus, EffectDirection,
    EnvironmentSnapshot, EnvironmentalNeed, GoalAssessment, GoalEffect,
    NeedKind, NeedSeverity, Observation, RecommendationKind, RoomConfiguration,
    PressureReference, RoomState, VentilationStrategy, WindowPosition, PhysicalEffect,
)


class DecisionState(str, Enum):
    ACTIONABLE = "actionable"
    SATISFIED = "satisfied"
    BLOCKED = "blocked"
    UNCERTAIN = "uncertain"
    CONFLICT = "conflict"
    ALREADY_IN_STATE = "already_in_state"


class Urgency(str, Enum):
    ROUTINE = "routine"
    ELEVATED = "elevated"
    PROTECTIVE = "protective"


@dataclass(frozen=True, slots=True)
class RoomPolicy:
    room: RoomConfiguration
    temperature_band_c: float
    severe_temperature_delta_c: float
    humidity_band_percent: float
    severe_humidity_delta_percent: float
    co2_severe_ppm: float
    allow_bounded: bool = False
    outdoor_temperature_min_c: float | None = None
    outdoor_temperature_max_c: float | None = None

    def __post_init__(self) -> None:
        for value in (self.temperature_band_c, self.severe_temperature_delta_c,
                      self.humidity_band_percent, self.severe_humidity_delta_percent,
                      self.co2_severe_ppm):
            if not isfinite(value) or value < 0:
                raise ValueError("policy limits must be finite and nonnegative")
        if self.severe_temperature_delta_c <= self.temperature_band_c:
            raise ValueError("severe thermal deviation must exceed comfort band")
        if self.severe_humidity_delta_percent <= self.humidity_band_percent:
            raise ValueError("severe humidity deviation must exceed comfort band")
        if self.room.co2_limit_ppm is not None and self.co2_severe_ppm <= self.room.co2_limit_ppm:
            raise ValueError("severe CO2 limit must exceed ordinary limit")
        if self.outdoor_temperature_min_c is not None and not isfinite(self.outdoor_temperature_min_c):
            raise ValueError("operating temperature minimum must be finite")
        if self.outdoor_temperature_max_c is not None and not isfinite(self.outdoor_temperature_max_c):
            raise ValueError("operating temperature maximum must be finite")
        if (self.outdoor_temperature_min_c is not None and self.outdoor_temperature_max_c is not None and
                self.outdoor_temperature_min_c >= self.outdoor_temperature_max_c):
            raise ValueError("operating temperature bounds must be ordered")


@dataclass(frozen=True, slots=True)
class SafetyPolicy:
    wind_limit_m_s: float
    gust_limit_m_s: float
    precipitation_limit_percent: float
    required_sources: tuple[str, ...] = ()
    forecast_horizon: timedelta | None = None

    def __post_init__(self) -> None:
        if not (isfinite(self.wind_limit_m_s) and self.wind_limit_m_s > 0 and
                isfinite(self.gust_limit_m_s) and self.gust_limit_m_s > 0 and
                isfinite(self.precipitation_limit_percent) and 0 <= self.precipitation_limit_percent <= 100):
            raise ValueError("invalid safety limits")
        if len(set(self.required_sources)) != len(self.required_sources):
            raise ValueError("duplicate required safety source")
        if not set(self.required_sources) <= {"weather", "wind", "gust", "precipitation", "forecast"}:
            raise ValueError("unknown required safety source")
        if self.forecast_horizon is not None and self.forecast_horizon <= timedelta(0):
            raise ValueError("forecast horizon must be positive")


@dataclass(frozen=True, slots=True)
class DecisionPolicyConfig:
    rooms: tuple[RoomPolicy, ...]
    safety: SafetyPolicy

    def __post_init__(self) -> None:
        ids = [item.room.room_id for item in self.rooms]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate room policy")


@dataclass(frozen=True, slots=True)
class SafetyEvidence:
    weather_condition: Observation[str] | None = None
    wind_speed_m_s: Observation[float] | None = None
    wind_gust_m_s: Observation[float] | None = None
    precipitation_percent: Observation[float] | None = None
    forecast_condition: Observation[str] | None = None
    forecast_valid_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RoomDecision:
    room_id: str
    action: RecommendationKind
    strategy: VentilationStrategy
    state: DecisionState
    urgency: Urgency
    rule_id: str
    reason_code: str
    needs: tuple[EnvironmentalNeed, ...]
    impacts: tuple[GoalAssessment, ...]
    constraints: tuple[Constraint, ...]
    assumptions: tuple[str, ...] = ()
    missing_data: tuple[str, ...] = ()
    stop_conditions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AggregateDecision:
    rooms: tuple[RoomDecision, ...]
    headline_room_id: str | None


def _range(reading: Observation[float] | None, unit: str) -> tuple[float, float] | None:
    if reading is None or reading.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
        return None
    unit_matches = reading.unit in ("ppm", "ppmv") if unit == "ppmv" else reading.unit == unit
    if not unit_matches or reading.value is None:
        raise ValueError(f"expected {unit} observation")
    bounds = reading.uncertainty
    return (bounds.low, bounds.high) if bounds else (reading.value, reading.value)


def _classify_above(bounds: tuple[float, float] | None, ordinary: float, severe: float) -> NeedSeverity:
    if bounds is None or bounds[0] <= ordinary < bounds[1]:
        return NeedSeverity.UNKNOWN
    if bounds[0] > severe:
        return NeedSeverity.SEVERE
    return NeedSeverity.PRESENT if bounds[0] > ordinary else NeedSeverity.ABSENT


def _classify_below(bounds: tuple[float, float] | None, ordinary: float, severe: float) -> NeedSeverity:
    if bounds is None or bounds[0] < ordinary <= bounds[1]:
        return NeedSeverity.UNKNOWN
    if bounds[1] < severe:
        return NeedSeverity.SEVERE
    return NeedSeverity.PRESENT if bounds[1] < ordinary else NeedSeverity.ABSENT


def assess_needs(room: RoomState, policy: RoomPolicy) -> tuple[EnvironmentalNeed, ...]:
    """Classify indoor observations only; outdoor weather cannot change needs."""

    t = _range(room.environment.temperature_c, "degC")
    rh = _range(room.environment.humidity_percent, "%")
    co2 = _range(room.environment.co2_ppm, "ppmv")
    result: list[EnvironmentalNeed] = []
    target = policy.room.target_temperature_c
    if target is not None:
        result.extend((
            EnvironmentalNeed(NeedKind.COOLING, _classify_above(t, target + policy.temperature_band_c,
                             target + policy.severe_temperature_delta_c), "above_temperature_band"),
            EnvironmentalNeed(NeedKind.WARMING, _classify_below(t, target - policy.temperature_band_c,
                             target - policy.severe_temperature_delta_c), "below_temperature_band"),
        ))
    target_h = policy.room.target_humidity_percent
    if target_h is not None:
        result.extend((
            EnvironmentalNeed(NeedKind.DRYING, _classify_above(rh, target_h + policy.humidity_band_percent,
                             target_h + policy.severe_humidity_delta_percent), "above_humidity_band"),
            EnvironmentalNeed(NeedKind.HUMIDIFYING, _classify_below(rh, target_h - policy.humidity_band_percent,
                             target_h - policy.severe_humidity_delta_percent), "below_humidity_band"),
        ))
    if policy.room.co2_limit_ppm is not None:
        result.append(EnvironmentalNeed(NeedKind.CO2_DILUTION,
                      _classify_above(co2, policy.room.co2_limit_ppm, policy.co2_severe_ppm),
                      "above_co2_limit"))
    return tuple(result)


def _valid(reading: Observation | None) -> bool:
    return reading is not None and reading.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)


def _safety_state(name: str, reading: Observation | None, blocked: bool | None,
                  required: bool) -> Constraint:
    if not _valid(reading):
        state = ConstraintState.UNKNOWN if required else ConstraintState.NOT_APPLICABLE
    else:
        state = ConstraintState.BLOCKED if blocked else ConstraintState.CLEAR
    return Constraint(name, state, (reading.source_id,) if reading and reading.source_id else (),
                      ConstraintEffect.REQUIRE_CLOSE if state is ConstraintState.BLOCKED else
                      ConstraintEffect.BLOCK_OPENING if state is ConstraintState.UNKNOWN else
                      ConstraintEffect.INFORMATIONAL)


def assess_constraints(safety: SafetyEvidence, policy: SafetyPolicy, now: datetime) -> tuple[Constraint, ...]:
    """Evaluate each hazard independently, retaining unknown and inapplicable states."""

    if now.utcoffset() is None:
        raise ValueError("evaluation time must be timezone aware")
    severe = ("thunder", "lightning", "storm", "hail", "tornado", "hurricane", "blizzard")
    weather = safety.weather_condition
    forecast = safety.forecast_condition
    forecast_valid = bool(_valid(forecast) and policy.forecast_horizon is not None and
                          safety.forecast_valid_at is not None and
                          safety.forecast_valid_at.utcoffset() is not None and
                          now <= safety.forecast_valid_at <= now + policy.forecast_horizon)
    for name, reading, unit in (("wind", safety.wind_speed_m_s, "m/s"),
                                ("gust", safety.wind_gust_m_s, "m/s"),
                                ("precipitation", safety.precipitation_percent, "%")):
        if _valid(reading):
            if (reading.unit != unit or not isinstance(reading.value, (int, float)) or
                    not isfinite(reading.value) or reading.value < 0 or
                    (name == "precipitation" and reading.value > 100)):
                raise ValueError(f"invalid {name} reading")
    values = (
        ("weather", weather, any(token in str(weather.value).lower() for token in severe) if _valid(weather) else None),
        ("wind", safety.wind_speed_m_s, safety.wind_speed_m_s.value >= policy.wind_limit_m_s if _valid(safety.wind_speed_m_s) else None),
        ("gust", safety.wind_gust_m_s, safety.wind_gust_m_s.value >= policy.gust_limit_m_s if _valid(safety.wind_gust_m_s) else None),
        ("precipitation", safety.precipitation_percent,
         safety.precipitation_percent.value >= policy.precipitation_limit_percent if _valid(safety.precipitation_percent) else None),
        ("forecast", forecast if forecast_valid else None,
         any(token in str(forecast.value).lower() for token in severe) if forecast_valid else None),
    )
    result = []
    for name, reading, blocked in values:
        result.append(_safety_state(name, reading, blocked, name in policy.required_sources))
    return tuple(result)


def assess_operating_constraint(outdoor_temperature: Observation[float] | None,
                                policy: RoomPolicy) -> Constraint:
    """Apply an explicit product operating envelope, if configured."""

    low, high = policy.outdoor_temperature_min_c, policy.outdoor_temperature_max_c
    if low is None and high is None:
        return Constraint("outdoor_operating_temperature", ConstraintState.NOT_APPLICABLE)
    interval = _range(outdoor_temperature, "degC")
    if interval is None:
        return Constraint("outdoor_operating_temperature", ConstraintState.UNKNOWN,
                          effect=ConstraintEffect.BLOCK_OPENING)
    if (low is not None and interval[1] < low) or (high is not None and interval[0] > high):
        return Constraint("outdoor_operating_temperature", ConstraintState.BLOCKED,
                          effect=ConstraintEffect.BLOCK_OPENING)
    if (low is not None and interval[0] < low) or (high is not None and interval[1] > high):
        return Constraint("outdoor_operating_temperature", ConstraintState.UNKNOWN,
                          effect=ConstraintEffect.BLOCK_OPENING)
    return Constraint("outdoor_operating_temperature", ConstraintState.CLEAR)


def assess_impacts(room: RoomState, outdoors, needs: tuple[EnvironmentalNeed, ...]) -> tuple[GoalAssessment, ...]:
    """Assess independent physical directions without combining outcomes."""

    thermal = thermal_contribution(room.environment.temperature_c, outdoors.temperature_c)
    if outdoors.pressure_pa is not None and outdoors.pressure_pa.status in (DataStatus.STALE, DataStatus.INVALID, DataStatus.DISABLED):
        moisture = PhysicalEffect("humidity_ratio_kg_kg", EffectDirection.UNKNOWN,
                                  ("pressure_unavailable",), "moisture_pressure_unavailable")
    else:
        pressure = pressure_basis(outdoors.pressure_pa, outdoors.pressure_reference)
        moisture = moisture_contribution(room.environment.temperature_c, room.environment.humidity_percent,
                                        outdoors.temperature_c, outdoors.humidity_percent, pressure)
    co2 = co2_contribution(room.environment.co2_ppm, outdoors.co2_ppm)
    by_kind = {NeedKind.COOLING: thermal, NeedKind.WARMING: thermal,
               NeedKind.DRYING: moisture, NeedKind.HUMIDIFYING: moisture,
               NeedKind.CO2_DILUTION: co2}
    return tuple(assess_goal(need, by_kind[need.kind]) for need in needs)


class DecisionEngine:
    def __init__(self, config: DecisionPolicyConfig) -> None:
        self.config = config

    def evaluate(self, snapshot: EnvironmentSnapshot, safety: SafetyEvidence) -> AggregateDecision:
        policies = {item.room.room_id: item for item in self.config.rooms}
        unknown = {room.room_id for room in snapshot.rooms} - policies.keys()
        if unknown:
            raise ValueError(f"missing room policy: {sorted(unknown)}")
        decisions = tuple(self.evaluate_room(room, snapshot, policies[room.room_id], safety)
                          for room in sorted(snapshot.rooms, key=lambda r: r.room_id))
        actionable = [item for item in decisions if item.action is not RecommendationKind.NONE]
        headline = min(actionable, key=lambda item: (0 if item.urgency is Urgency.PROTECTIVE else
                                                   1 if item.urgency is Urgency.ELEVATED else 2,
                                                   0 if item.action is RecommendationKind.CLOSE else 1,
                                                   item.room_id), default=None)
        return AggregateDecision(decisions, headline.room_id if headline else None)

    def evaluate_room(self, room: RoomState, snapshot: EnvironmentSnapshot, policy: RoomPolicy,
                      safety: SafetyEvidence) -> RoomDecision:
        needs = assess_needs(room, policy)
        constraints = assess_constraints(safety, self.config.safety, snapshot.evaluated_at) + (
            assess_operating_constraint(snapshot.outdoors.temperature_c, policy),
        )
        missing: list[str] = []
        assumptions: list[str] = []
        contact = room.window_position
        position = contact.value if _valid(contact) else WindowPosition.UNKNOWN
        if position not in (WindowPosition.OPEN, WindowPosition.CLOSED, WindowPosition.UNKNOWN):
            raise ValueError("invalid window position")
        contact_state = (ConstraintState.NOT_APPLICABLE if contact is None else
                         ConstraintState.UNKNOWN if position is WindowPosition.UNKNOWN else
                         ConstraintState.CLEAR)
        constraints += (Constraint("window_contact", contact_state,
                                   effect=ConstraintEffect.BLOCK_OPENING if contact_state is ConstraintState.UNKNOWN
                                   else ConstraintEffect.INFORMATIONAL),)
        if contact is None:
            assumptions.append("window_state_unverified")
        elif position is WindowPosition.UNKNOWN:
            missing.append("window_position")
        if not _valid(room.environment.temperature_c):
            missing.append("indoor_temperature")
        if not _valid(snapshot.outdoors.temperature_c):
            missing.append("outdoor_temperature")
        if policy.room.target_humidity_percent is not None and not _valid(room.environment.humidity_percent):
            missing.append("indoor_humidity")
        if policy.room.target_humidity_percent is not None and not _valid(snapshot.outdoors.humidity_percent):
            missing.append("outdoor_humidity")
        if policy.room.co2_limit_ppm is not None and not _valid(room.environment.co2_ppm):
            missing.append("indoor_co2")
        if snapshot.outdoors.pressure_pa is not None and snapshot.outdoors.pressure_pa.status in (
            DataStatus.STALE, DataStatus.INVALID, DataStatus.DISABLED
        ):
            missing.append("outdoor_pressure")
        for item in constraints:
            if item.state is ConstraintState.UNKNOWN:
                missing.append(item.code)

        def result(action: RecommendationKind, strategy: VentilationStrategy,
                   state: DecisionState, urgency: Urgency, rule: str, reason: str,
                   impacts: tuple[GoalAssessment, ...] = (), stops: tuple[str, ...] = ()) -> RoomDecision:
            if urgency is Urgency.ROUTINE and action is not RecommendationKind.NONE and any(
                need.severity is NeedSeverity.SEVERE for need in needs
            ):
                urgency = Urgency.ELEVATED
            return RoomDecision(room.room_id, action, strategy, state, urgency, rule, reason,
                                needs, impacts, constraints, tuple(assumptions), tuple(missing), stops)

        if not policy.room.enabled:
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.BLOCKED, Urgency.ROUTINE, "P0", "disabled")
        if any(c.state is ConstraintState.BLOCKED and c.effect is ConstraintEffect.REQUIRE_CLOSE
               for c in constraints):
            if position is WindowPosition.OPEN:
                return result(RecommendationKind.CLOSE, VentilationStrategy.IDLE,
                              DecisionState.ACTIONABLE, Urgency.PROTECTIVE, "P1", "protective_weather")
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.ALREADY_IN_STATE if position is WindowPosition.CLOSED else DecisionState.UNCERTAIN,
                          Urgency.PROTECTIVE, "P1", "already_closed" if position is WindowPosition.CLOSED else "contact_unknown")
        if any(c.state is ConstraintState.BLOCKED and
               c.effect is ConstraintEffect.BLOCK_OPENING for c in constraints):
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.BLOCKED, Urgency.ROUTINE, "P1B", "operating_or_safety_limit")
        if any(name in missing for name in ("window_position", "indoor_temperature", "outdoor_temperature",
                                           "outdoor_operating_temperature", *self.config.safety.required_sources)):
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.UNCERTAIN, Urgency.ROUTINE, "P3", "insufficient_evidence")
        impacts = assess_impacts(room, snapshot.outdoors, needs)
        active = [item for item in impacts if item.need.severity in (NeedSeverity.PRESENT, NeedSeverity.SEVERE)]
        target = policy.room.target_temperature_c
        outside = _range(snapshot.outdoors.temperature_c, "degC")
        inside = _range(room.environment.temperature_c, "degC")
        lower = target - policy.temperature_band_c if target is not None else None
        upper = target + policy.temperature_band_c if target is not None else None
        adverse_thermal = bool(target is not None and outside is not None and inside is not None and
                               lower <= inside[0] <= inside[1] <= upper and
                               (outside[0] > upper or outside[1] < lower))
        if position is WindowPosition.OPEN and (adverse_thermal or any(
            item.outcome is GoalEffect.WORSENS for item in active
        )):
            return result(RecommendationKind.CLOSE, VentilationStrategy.IDLE,
                          DecisionState.ACTIONABLE, Urgency.ROUTINE, "P2", "worsening", impacts)
        if not active:
            if any(need.severity is NeedSeverity.UNKNOWN for need in needs):
                return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                              DecisionState.UNCERTAIN, Urgency.ROUTINE, "P5", "no_established_benefit", impacts)
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.SATISFIED, Urgency.ROUTINE, "P4", "no_need", impacts)
        improving = [item for item in active if item.outcome is GoalEffect.IMPROVES]
        if not improving:
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.SATISFIED, Urgency.ROUTINE, "P5", "no_established_benefit", impacts)
        if any(item.outcome is GoalEffect.WORSENS for item in active):
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.CONFLICT, Urgency.ROUTINE, "P6", "conflict", impacts)

        thermal_need = any(item.need.kind in (NeedKind.COOLING, NeedKind.WARMING) for item in improving)
        # A nonthermal benefit cannot silently justify a large thermal tradeoff.
        if adverse_thermal and not thermal_need:
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.CONFLICT, Urgency.ROUTINE, "P6", "conflict", impacts)
        overshoot = bool(target is not None and outside is not None and
                         ((any(i.need.kind is NeedKind.COOLING for i in improving) and outside[1] < lower) or
                          (any(i.need.kind is NeedKind.WARMING for i in improving) and outside[0] > upper)))
        if overshoot and not policy.allow_bounded:
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.BLOCKED, Urgency.ROUTINE, "P8", "policy_undefined", impacts)
        if position is WindowPosition.OPEN:
            return result(RecommendationKind.NONE, VentilationStrategy.SUSTAINED,
                          DecisionState.ALREADY_IN_STATE, Urgency.ROUTINE, "P7", "already_open", impacts,
                          ("weather_block", "need_resolved", "effect_reversal"))
        if overshoot:
            return result(RecommendationKind.VENTILATE, VentilationStrategy.BOUNDED,
                          DecisionState.ACTIONABLE, Urgency.ROUTINE, "P8", "bounded_thermal", impacts,
                          ("weather_block", "need_resolved", "effect_reversal", "session_recheck"))
        reason = "unverified_window_state" if contact is None else (
            "thermal_improvement" if thermal_need else
            "moisture_improvement" if any(i.need.kind in (NeedKind.DRYING, NeedKind.HUMIDIFYING) for i in improving)
            else "co2_improvement")
        return result(RecommendationKind.OPEN, VentilationStrategy.SUSTAINED,
                      DecisionState.ACTIONABLE, Urgency.ROUTINE, "P7", reason, impacts,
                      ("weather_block", "need_resolved", "effect_reversal"))
