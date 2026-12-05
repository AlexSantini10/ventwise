"""Core data models for VentWise recommendations."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Generic, Tuple, TypeVar


T = TypeVar("T")


class RecommendationAction(str, Enum):
    """Action that the recommender can return."""

    OPEN = "open"
    VENTILATE = "ventilate"
    CLOSE = "close"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class SourceReading:
    """Un-normalized boundary reading retained until snapshot construction."""

    value: object
    unit: str | None
    observed_at: datetime | None
    source_id: str | None
    device_class: str | None = None


@dataclass(frozen=True, slots=True)
class RoomObservation:
    """Measured conditions for a room."""

    temperature_c: float
    humidity_percent: float | None
    temperature_source: SourceReading | None = None
    humidity_source: SourceReading | None = None
    co2_ppm: float | None = None
    co2_source: SourceReading | None = None


@dataclass(frozen=True, slots=True)
class RoomProfile:
    """Static room metadata used by the scoring engine."""

    name: str
    indoor: RoomObservation
    kind: str = "room"
    room_id: str | None = None
    enabled: bool = True
    target_temperature_c_override_enabled: bool = False
    target_temperature_c_override: float | None = None
    target_humidity_percent_override_enabled: bool = False
    target_humidity_percent_override: float | None = None
    co2_ppm: float | None = None
    co2_source: SourceReading | None = None


@dataclass(frozen=True, slots=True)
class ForecastObservation:
    """A near-term outdoor forecast used to avoid imminent deterioration."""

    temperature_c: float | None = None
    humidity_percent: float | None = None
    wind_speed_m_s: float | None = None
    wind_gust_m_s: float | None = None
    weather_condition: str | None = None
    precipitation_probability: float | None = None
    valid_at: datetime | None = None
    observed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ComfortObservation:
    """Outdoor or target comfort context."""

    temperature_c: float
    humidity_percent: float | None
    wind_speed_m_s: float | None = None
    wind_gust_m_s: float | None = None
    pressure_hpa: float | None = None
    weather_condition: str | None = None
    weather_condition_source: SourceReading | None = None
    forecast_temperature_c: float | None = None
    forecast: ForecastObservation | None = None
    temperature_source: SourceReading | None = None
    humidity_source: SourceReading | None = None
    wind_speed_source: SourceReading | None = None
    wind_gust_source: SourceReading | None = None
    pressure_source: SourceReading | None = None
    safety_evidence_configured: bool = False
    forecast_series: Tuple[ForecastObservation, ...] = ()


@dataclass(frozen=True, slots=True)
class RoomRecommendation:
    """Recommendation for a single room."""

    room_name: str
    action: RecommendationAction
    reason: str
    target_perceived_c: float
    indoor_perceived_c: float
    outdoor_perceived_c: float
    suggested_comfort_temperature_c: float
    room_id: str | None = None
    reason_code: str = "comfort"
    co2_ppm: float | None = None
    ventilation_duration_minutes: int | None = None


@dataclass(frozen=True, slots=True)
class RecommendationSummary:
    """Per-room recommendation view; it has no household-level action."""

    suggested_comfort_temperature_c: float | None = None
    room_recommendations: Tuple[RoomRecommendation, ...] = field(default_factory=tuple)


class Availability(str, Enum):
    """Availability state for a normalized observation."""

    AVAILABLE = "available"
    # Public quality vocabulary; AVAILABLE remains the backwards-compatible name.
    VALID = "available"
    MISSING = "missing"
    INVALID = "invalid"
    STALE = "stale"
    UNCONFIGURED = "unconfigured"
    ESTIMATED = "estimated"
    AWAITING_SOURCE = "awaiting_source"


class Validity(str, Enum):
    """Validation state for a normalized observation."""

    VALID = "valid"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class Observation(Generic[T]):
    """Immutable, timestamped value consumed by the decision engine."""

    value: T | None
    unit: str
    observed_at: datetime | None
    source_id: str | None
    validity: Validity = Validity.VALID
    availability: Availability = Availability.AVAILABLE
    freshness: timedelta | None = None
    quality_reason: str | None = None
    provenance: Tuple[str, ...] = ()
    original_value: object | None = None
    original_unit: str | None = None


@dataclass(frozen=True, slots=True)
class DecisionRoom:
    """Canonical inputs for one room evaluation."""

    room_id: str
    name: str
    temperature_c: Observation[float]
    humidity_percent: Observation[float] | None
    window_open: Observation[bool] | None = None
    target_temperature_c: float | None = None
    target_humidity_percent: float | None = None
    co2_ppm: Observation[float] | None = None
    window_contact_configured: bool = False


@dataclass(frozen=True, slots=True)
class ExternalConditions:
    """Canonical conditions measured outside the home."""

    temperature_c: Observation[float]
    humidity_percent: Observation[float] | None
    wind_speed_m_s: Observation[float] | None = None
    wind_gust_m_s: Observation[float] | None = None
    weather_condition: Observation[str] | None = None
    forecast: "ForecastObservation" | None = None
    safety_evidence_configured: bool = False
    pressure_hpa: Observation[float] | None = None
    forecast_series: Tuple["ForecastObservation", ...] = ()


@dataclass(frozen=True, slots=True)
class DecisionSnapshot:
    """Complete immutable input to a deterministic evaluation."""

    rooms: Tuple[DecisionRoom, ...]
    outdoor: DecisionOutdoor
    evaluated_at: datetime

    @property
    def external_conditions(self) -> ExternalConditions:
        """Preferred semantic name for the shared external readings."""

        return self.outdoor


# Backwards-compatible name for integrations and tests using the v0.18 API.
DecisionOutdoor = ExternalConditions
