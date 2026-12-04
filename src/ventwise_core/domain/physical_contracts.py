"""Immutable, policy-free contracts for the replacement decision system.

Canonical units are degC, percent RH, Pa, ppmv, m/s, seconds, and kg/kg dry
air. This vocabulary is isolated from Home Assistant and the active legacy
engine. No type implies a predicted or achieved environmental change.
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
    NOT_CONFIGURED = "not_configured"
    UNCONFIGURED = "not_configured"  # Phase 3 name retained as an enum alias.
    DISABLED = "disabled"


class NeedSeverity(str, Enum):
    ABSENT = "absent"
    MODERATE = "moderate"
    PRESENT = "moderate"  # Phase 3 name retained as an enum alias.
    HIGH = "high"
    SEVERE = "high"  # Phase 3 name retained as an enum alias.
    UNKNOWN = "unknown"
    DISABLED = "disabled"
    NOT_CONFIGURED = "not_configured"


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
    NOT_CONFIGURED = "not_configured"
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
    NOT_CONFIGURED = "not_configured"


class PressureReference(str, Enum):
    LOCAL_ABSOLUTE = "local_absolute"
    SEA_LEVEL_CORRECTED = "sea_level_corrected"


@dataclass(frozen=True, slots=True)
class NumericRange:
    """An inclusive uncertainty interval in the same unit as its observation."""

    low: float
    high: float

    def __post_init__(self) -> None:
        if (isinstance(self.low, bool) or isinstance(self.high, bool)
                or not (isfinite(self.low) and isfinite(self.high) and self.low <= self.high)):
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
        value_required = self.status in (DataStatus.MEASURED, DataStatus.ESTIMATED, DataStatus.STALE)
        if (self.value is not None) != value_required:
            raise ValueError("observation value and status disagree")
        if not self.unit.strip():
            raise ValueError("observation unit is required")
        if not isinstance(self.provenance, tuple):
            raise TypeError("observation provenance must be immutable")
        if self.observed_at is not None and self.observed_at.utcoffset() is None:
            raise ValueError("observation time must be timezone aware")
        if isinstance(self.value, bool):
            raise ValueError("boolean values are not numeric observations")
        if isinstance(self.value, (int, float)):
            if not isfinite(float(self.value)):
                raise ValueError("numeric observation must be finite")
            if self.uncertainty and not self.uncertainty.low <= self.value <= self.uncertainty.high:
                raise ValueError("value must lie within uncertainty interval")
            self._validate_numeric_domain(float(self.value), self.unit)
            if self.uncertainty is not None:
                self._validate_numeric_domain(self.uncertainty.low, self.unit)
                self._validate_numeric_domain(self.uncertainty.high, self.unit)
        elif self.uncertainty is not None:
            raise ValueError("numeric uncertainty requires a numeric observation")
        if self.status is DataStatus.ESTIMATED and not (self.source_id or self.provenance):
            raise ValueError("estimated observations require explicit provenance")

    @staticmethod
    def _validate_numeric_domain(value: float, unit: str) -> None:
        domains = {
            "degC": (-80.0, 70.0),
            "%": (0.0, 100.0),
            "Pa": (10_000.0, 120_000.0),
            "ppmv": (0.0, 1_000_000.0),
            "ppm": (0.0, 1_000_000.0),
            "m/s": (0.0, 200.0),
        }
        bounds = domains.get(unit)
        if bounds is not None and not bounds[0] <= value <= bounds[1]:
            raise ValueError(f"observation is outside the supported {unit} domain")

    def at(self, now: datetime, maximum_age: timedelta) -> Observation[T]:
        """Return a new observation with freshness evaluated at an explicit time."""

        if now.utcoffset() is None or maximum_age < timedelta(0):
            raise ValueError("aware evaluation time and nonnegative maximum age required")
        if self.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
            return self
        if self.observed_at is None:
            return Observation(None, self.unit, DataStatus.INVALID, None, self.source_id,
                               self.provenance, reason_code="missing_observation_time")
        if now < self.observed_at:
            return Observation(None, self.unit, DataStatus.INVALID, self.observed_at,
                               self.source_id, self.provenance,
                               reason_code="future_observation")
        if now - self.observed_at > maximum_age:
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
        if not isinstance(self.enabled, bool):
            raise TypeError("room enabled state must be boolean")
        for value in (self.target_temperature_c, self.target_humidity_percent, self.co2_limit_ppm):
            if value is not None and (isinstance(value, bool) or not isfinite(value)):
                raise ValueError("configuration values must be finite")
        if self.target_humidity_percent is not None and not 0 <= self.target_humidity_percent <= 100:
            raise ValueError("target humidity must be in [0, 100]")
        if self.target_temperature_c is not None and not -80 <= self.target_temperature_c <= 70:
            raise ValueError("target temperature is outside supported calculation domain")
        if self.co2_limit_ppm is not None and not 0 <= self.co2_limit_ppm <= 1_000_000:
            raise ValueError("CO2 limit must be within the physical ppmv range")


@dataclass(frozen=True, slots=True)
class RoomConfigurationOverride:
    """Optional per-room values; ``None`` means inherit, not numeric zero."""

    room_id: str
    enabled: bool | None = None
    target_temperature_c: float | None = None
    target_humidity_percent: float | None = None
    co2_limit_ppm: float | None = None
    co2_enabled: bool | None = None

    def __post_init__(self) -> None:
        if not self.room_id.strip():
            raise ValueError("room_id is required")
        RoomConfiguration(
            self.room_id,
            self.enabled if self.enabled is not None else True,
            self.target_temperature_c,
            self.target_humidity_percent,
            self.co2_limit_ppm,
        )
        if self.co2_enabled is False and self.co2_limit_ppm is not None:
            raise ValueError("a disabled room CO2 capability cannot define a threshold")


@dataclass(frozen=True, slots=True)
class GlobalConfiguration:
    rooms: tuple[RoomConfiguration, ...]
    outdoor_co2_assumption_ppm: float | None = 450.0
    room_overrides: tuple[RoomConfigurationOverride, ...] = ()
    default_room: RoomConfiguration | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.rooms, tuple) or not isinstance(self.room_overrides, tuple):
            raise TypeError("configuration collections must be immutable tuples")
        ids = [room.room_id for room in self.rooms]
        if len(ids) != len(set(ids)):
            raise ValueError("room IDs must be unique")
        override_ids = [room.room_id for room in self.room_overrides]
        if len(override_ids) != len(set(override_ids)):
            raise ValueError("room override IDs must be unique")
        if not set(override_ids) <= set(ids):
            raise ValueError("room overrides must refer to configured rooms")
        if self.outdoor_co2_assumption_ppm is not None and (
            isinstance(self.outdoor_co2_assumption_ppm, bool)
            or not isfinite(self.outdoor_co2_assumption_ppm)
            or not 0 <= self.outdoor_co2_assumption_ppm <= 1_000_000
        ):
            raise ValueError("outdoor CO2 assumption must be within the physical ppmv range")

    def effective_room(self, room_id: str) -> RoomConfiguration:
        """Resolve one optional room override against its configured defaults."""

        room = next((item for item in self.rooms if item.room_id == room_id), None)
        if room is None:
            raise KeyError(room_id)
        override = next((item for item in self.room_overrides if item.room_id == room_id), None)
        defaults = self.default_room
        if override is None and defaults is None:
            return room
        values = {
            "enabled": room.enabled if override is None or override.enabled is None else override.enabled,
            "target_temperature_c": room.target_temperature_c,
            "target_humidity_percent": room.target_humidity_percent,
            "co2_limit_ppm": room.co2_limit_ppm,
        }
        for field_name in ("target_temperature_c", "target_humidity_percent", "co2_limit_ppm"):
            if getattr(override, field_name, None) is not None:
                values[field_name] = getattr(override, field_name)
            elif values[field_name] is None and defaults is not None:
                values[field_name] = getattr(defaults, field_name)
        if override is not None and override.co2_enabled is False:
            values["co2_limit_ppm"] = None
        elif override is not None and override.co2_enabled is True and values["co2_limit_ppm"] is None:
            raise ValueError("enabled room CO2 capability requires an effective threshold")
        if defaults is not None and override is None:
            values["enabled"] = room.enabled
        return RoomConfiguration(room_id, **values)


@dataclass(frozen=True, slots=True)
class EnvironmentState:
    """Canonical evidence bundle; absent optionals mean no capability is included.

    A configured source that has failed must be represented by an Observation
    with MISSING/STALE/INVALID status so absence is not confused with omission.
    """

    temperature_c: Observation[float] | None = None
    humidity_percent: Observation[float] | None = None
    pressure_pa: Observation[float] | None = None
    co2_ppm: Observation[float] | None = None
    pressure_reference: PressureReference | None = None

    def __post_init__(self) -> None:
        for reading, unit, field_name in (
            (self.temperature_c, "degC", "temperature"),
            (self.humidity_percent, "%", "relative humidity"),
            (self.pressure_pa, "Pa", "absolute pressure"),
        ):
            if reading is not None and reading.unit != unit:
                raise ValueError(f"{field_name} must use canonical unit {unit}")
        if self.co2_ppm is not None and self.co2_ppm.unit not in ("ppmv", "ppm"):
            raise ValueError("CO2 must use canonical ppmv units")
        if (self.pressure_pa is not None
                and self.pressure_pa.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)
                and self.pressure_reference is None):
            raise ValueError("configured pressure requires an explicit pressure reference")


@dataclass(frozen=True, slots=True)
class RoomState:
    room_id: str
    environment: EnvironmentState
    window_position: Observation[WindowPosition] | None = None

    def __post_init__(self) -> None:
        if not self.room_id.strip():
            raise ValueError("room_id is required")
        if (self.window_position is not None and self.window_position.value is not None
                and not isinstance(self.window_position.value, WindowPosition)):
            raise ValueError("window position must use the WindowPosition contract")


@dataclass(frozen=True, slots=True)
class EnvironmentSnapshot:
    evaluated_at: datetime
    rooms: tuple[RoomState, ...]
    outdoors: EnvironmentState

    def __post_init__(self) -> None:
        if self.evaluated_at.utcoffset() is None:
            raise ValueError("evaluation time must be timezone aware")
        if not isinstance(self.rooms, tuple):
            raise TypeError("snapshot rooms must be an immutable tuple")
        ids = [room.room_id for room in self.rooms]
        if len(ids) != len(set(ids)):
            raise ValueError("room IDs must be unique")


@dataclass(frozen=True, slots=True)
class EnvironmentalNeed:
    kind: NeedKind
    severity: NeedSeverity
    reason_code: str
    evidence: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.reason_code.strip() or not isinstance(self.evidence, tuple):
            raise ValueError("needs require a reason code and immutable evidence")


@dataclass(frozen=True, slots=True)
class PhysicalEffect:
    quantity: str
    direction: EffectDirection
    evidence: tuple[str, ...] = ()
    reason_code: str = "directional_exchange"
    difference: NumericRange | None = None

    def __post_init__(self) -> None:
        if not self.quantity.strip() or not self.reason_code.strip() or not isinstance(self.evidence, tuple):
            raise ValueError("physical effects require named quantities and immutable evidence")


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

    def __post_init__(self) -> None:
        if not self.code.strip() or not isinstance(self.evidence, tuple):
            raise ValueError("constraints require a code and immutable evidence")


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

    def __post_init__(self) -> None:
        if not self.room_id.strip() or not self.reason_code.strip():
            raise ValueError("recommendations require room and reason codes")
        if any(not isinstance(value, tuple) for value in (
            self.diagnostics, self.needs, self.effects, self.constraints
        )):
            raise TypeError("recommendation collections must be immutable tuples")
