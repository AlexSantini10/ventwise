"""Immutable, policy-free contracts for the replacement decision system.

Canonical units are Celsius, percent RH, hPa, ppm, and g/kg dry air.
No type in this module implies an achieved environmental change.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from math import isfinite
from typing import Generic, TypeVar

T = TypeVar("T")


class DataStatus(str, Enum):
    MEASURED = "measured"
    ESTIMATED = "estimated"
    MISSING = "missing"
    STALE = "stale"
    INVALID = "invalid"
    UNCONFIGURED = "unconfigured"
    DISABLED = "disabled"


class NeedSeverity(str, Enum):
    ABSENT = "absent"
    PRESENT = "present"
    SEVERE = "severe"
    UNKNOWN = "unknown"


class NeedKind(str, Enum):
    COOLING = "cooling"
    WARMING = "warming"
    DRYING = "drying"
    HUMIDIFYING = "humidifying"
    CO2_DILUTION = "co2_dilution"


class EffectDirection(str, Enum):
    INCREASE = "increase"
    DECREASE = "decrease"
    NEUTRAL = "neutral"
    UNKNOWN = "unknown"


class GoalEffect(str, Enum):
    IMPROVES = "improves"
    WORSENS = "worsens"
    NEUTRAL = "neutral"
    UNKNOWN = "unknown"


class ConstraintState(str, Enum):
    CLEAR = "clear"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class ConstraintEffect(str, Enum):
    BLOCK_OPENING = "block_opening"
    REQUIRE_CLOSE = "require_close"
    LIMIT_STRATEGY = "limit_strategy"
    INFORMATIONAL = "informational"


class RecommendationKind(str, Enum):
    OPEN = "open"
    VENTILATE = "ventilate"
    CLOSE = "close"
    NONE = "none"


class VentilationStrategy(str, Enum):
    IDLE = "idle"
    SUSTAINED = "sustained"
    BOUNDED = "bounded"


class WindowPosition(str, Enum):
    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class NumericRange:
    """An inclusive uncertainty interval in the same unit as its observation."""

    low: float
    high: float

    def __post_init__(self) -> None:
        if not (isfinite(self.low) and isfinite(self.high) and self.low <= self.high):
            raise ValueError("range endpoints must be finite and ordered")


@dataclass(frozen=True, slots=True)
class Observation(Generic[T]):
    value: T | None
    unit: str
    status: DataStatus
    observed_at: datetime | None = None
    source_id: str | None = None
    provenance: tuple[str, ...] = ()
    uncertainty: NumericRange | None = None
    reason_code: str | None = None

    def __post_init__(self) -> None:
        available = self.status in (DataStatus.MEASURED, DataStatus.ESTIMATED, DataStatus.STALE)
        if (self.value is None) == available:
            raise ValueError("observation value and status disagree")
        if self.observed_at is not None and self.observed_at.utcoffset() is None:
            raise ValueError("observation time must be timezone aware")
        if isinstance(self.value, (int, float)) and not isinstance(self.value, bool):
            if not isfinite(self.value):
                raise ValueError("numeric observation must be finite")
            if self.uncertainty and not self.uncertainty.low <= self.value <= self.uncertainty.high:
                raise ValueError("value must lie within uncertainty interval")

    def at(self, now: datetime, maximum_age: timedelta) -> Observation[T]:
        """Return a new observation with freshness evaluated at an explicit time."""

        if now.utcoffset() is None or maximum_age < timedelta(0):
            raise ValueError("aware evaluation time and nonnegative maximum age required")
        if self.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            return self
        if self.observed_at is None or not timedelta(0) <= now - self.observed_at <= maximum_age:
            return Observation(self.value, self.unit, DataStatus.STALE, self.observed_at,
                               self.source_id, self.provenance, self.uncertainty, "stale")
        return self


@dataclass(frozen=True, slots=True)
class RoomConfiguration:
    room_id: str
    enabled: bool = True
    target_temperature_c: float | None = None
    target_humidity_percent: float | None = None
    co2_limit_ppm: float | None = None

    def __post_init__(self) -> None:
        if not self.room_id.strip():
            raise ValueError("room_id is required")
        for value in (self.target_temperature_c, self.target_humidity_percent, self.co2_limit_ppm):
            if value is not None and not isfinite(value):
                raise ValueError("configuration values must be finite")
        if self.target_humidity_percent is not None and not 0 <= self.target_humidity_percent <= 100:
            raise ValueError("target humidity must be in [0, 100]")
        if self.target_temperature_c is not None and not -80 <= self.target_temperature_c <= 70:
            raise ValueError("target temperature is outside supported calculation domain")
        if self.co2_limit_ppm is not None and self.co2_limit_ppm < 0:
            raise ValueError("CO2 limit must be nonnegative")


@dataclass(frozen=True, slots=True)
class GlobalConfiguration:
    rooms: tuple[RoomConfiguration, ...]
    outdoor_co2_assumption_ppm: float | None = None

    def __post_init__(self) -> None:
        ids = [room.room_id for room in self.rooms]
        if len(ids) != len(set(ids)):
            raise ValueError("room IDs must be unique")
        if self.outdoor_co2_assumption_ppm is not None and (
            not isfinite(self.outdoor_co2_assumption_ppm) or self.outdoor_co2_assumption_ppm < 0
        ):
            raise ValueError("outdoor CO2 assumption must be finite and nonnegative")


@dataclass(frozen=True, slots=True)
class EnvironmentState:
    temperature_c: Observation[float]
    humidity_percent: Observation[float] | None = None
    pressure_hpa: Observation[float] | None = None
    co2_ppm: Observation[float] | None = None


@dataclass(frozen=True, slots=True)
class RoomState:
    room_id: str
    environment: EnvironmentState
    window_position: Observation[WindowPosition] | None = None


@dataclass(frozen=True, slots=True)
class EnvironmentSnapshot:
    evaluated_at: datetime
    rooms: tuple[RoomState, ...]
    outdoors: EnvironmentState

    def __post_init__(self) -> None:
        if self.evaluated_at.utcoffset() is None:
            raise ValueError("evaluation time must be timezone aware")
        ids = [room.room_id for room in self.rooms]
        if len(ids) != len(set(ids)):
            raise ValueError("room IDs must be unique")


@dataclass(frozen=True, slots=True)
class EnvironmentalNeed:
    kind: NeedKind
    severity: NeedSeverity
    reason_code: str


@dataclass(frozen=True, slots=True)
class PhysicalEffect:
    quantity: str
    direction: EffectDirection
    evidence: tuple[str, ...] = ()
    reason_code: str = "directional_exchange"


@dataclass(frozen=True, slots=True)
class GoalAssessment:
    need: EnvironmentalNeed
    effect: PhysicalEffect
    outcome: GoalEffect


@dataclass(frozen=True, slots=True)
class Constraint:
    code: str
    state: ConstraintState
    evidence: tuple[str, ...] = ()
    effect: ConstraintEffect = ConstraintEffect.INFORMATIONAL


@dataclass(frozen=True, slots=True)
class TemporalState:
    strategy: VentilationStrategy
    started_at: datetime | None = None
    reevaluate_at: datetime | None = None
    window_verified: bool = False

    def __post_init__(self) -> None:
        for instant in (self.started_at, self.reevaluate_at):
            if instant is not None and instant.utcoffset() is None:
                raise ValueError("temporal instants must be timezone aware")
        if self.started_at and self.reevaluate_at and self.reevaluate_at < self.started_at:
            raise ValueError("reevaluation cannot precede session start")


@dataclass(frozen=True, slots=True)
class Recommendation:
    room_id: str
    action: RecommendationKind
    strategy: VentilationStrategy
    reason_code: str
    diagnostics: tuple[str, ...] = ()
    needs: tuple[EnvironmentalNeed, ...] = ()
    effects: tuple[GoalAssessment, ...] = ()
    constraints: tuple[Constraint, ...] = ()
