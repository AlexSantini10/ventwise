"""Immutable domain model of the VentWise state engine.

Everything in this module is plain data. Behaviour lives in ``reducer``,
``policy`` and ``stabilizer``; none of them performs I/O or reads the clock.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Mapping


def aware(value: datetime) -> datetime:
    """Return ``value`` as a timezone-aware UTC datetime."""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class Action(str, Enum):
    OPEN = "open"
    VENTILATE = "ventilate"
    CLOSE = "close"
    NONE = "none"


class Opening(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    UNKNOWN = "unknown"


class Urgency(str, Enum):
    COMFORT = "comfort"
    SAFETY = "safety"


class Origin(str, Enum):
    ADVISED = "advised"
    SPONTANEOUS = "spontaneous"


class Signal(str, Enum):
    """Kinds of measurements the engine understands."""

    INDOOR_TEMPERATURE = "indoor.temperature"
    INDOOR_HUMIDITY = "indoor.humidity"
    CO2 = "indoor.co2"
    OUTDOOR_TEMPERATURE = "outdoor.temperature"
    OUTDOOR_HUMIDITY = "outdoor.humidity"
    OUTDOOR_PRESSURE = "outdoor.pressure"
    WIND = "outdoor.wind"
    GUST = "outdoor.gust"
    WEATHER = "outdoor.weather"


ROOM_SIGNALS = frozenset({Signal.INDOOR_TEMPERATURE, Signal.INDOOR_HUMIDITY, Signal.CO2})
OUTDOOR_SIGNALS = frozenset(set(Signal) - ROOM_SIGNALS)


@dataclass(frozen=True, slots=True)
class Reading:
    """A measurement together with the two times Home Assistant can vouch for.

    ``observed_at`` is when the value last changed; ``reported_at`` is when the
    source last confirmed it. Freshness uses the later of the two so that a
    steady sensor that keeps reporting is not mistaken for a dead one.
    """

    value: float | str | None
    available: bool
    observed_at: datetime
    reported_at: datetime

    @property
    def confirmed_at(self) -> datetime:
        return max(self.observed_at, self.reported_at)


@dataclass(frozen=True, slots=True)
class ContactReading:
    is_open: bool | None = None
    seen: bool = False
    changed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class OpeningStatus:
    """Committed opening state of a room.

    ``pending`` holds a differing aggregate that has not yet survived the
    settle window; it never influences decisions.
    """

    state: Opening = Opening.UNKNOWN
    since: datetime | None = None
    reason: str = "no_data"
    pending: Opening | None = None
    pending_since: datetime | None = None


@dataclass(frozen=True, slots=True)
class AiringSession:
    started_at: datetime
    origin: Origin
    kind: Action = Action.OPEN
    planned_end: datetime | None = None


@dataclass(frozen=True, slots=True)
class Stabilizer:
    """Per-room hysteresis memory."""

    active: Action = Action.NONE
    active_since: datetime | None = None
    last_action: Action = Action.NONE
    last_action_at: datetime | None = None
    pending: Action = Action.NONE
    pending_since: datetime | None = None


@dataclass(frozen=True, slots=True)
class AirMemory:
    """Air-quality needs that are currently latched (hysteresis memory)."""

    needs: tuple[str, ...] = ()
    since: datetime | None = None


@dataclass(frozen=True, slots=True)
class RoomState:
    room_id: str
    readings: Mapping[Signal, Reading] = field(default_factory=dict)
    contacts: Mapping[str, ContactReading] = field(default_factory=dict)
    opening: OpeningStatus = field(default_factory=OpeningStatus)
    session: AiringSession | None = None
    restored_session: AiringSession | None = None
    stabilizer: Stabilizer = field(default_factory=Stabilizer)
    # Recent (time, indoor absolute humidity in g/m3) samples; not persisted.
    humidity_samples: tuple[tuple[datetime, float], ...] = ()
    air: AirMemory = field(default_factory=AirMemory)


@dataclass(frozen=True, slots=True)
class ForecastEntry:
    at: datetime
    condition: str | None = None
    precipitation_probability: float | None = None
    wind_speed_m_s: float | None = None
    wind_gust_m_s: float | None = None


@dataclass(frozen=True, slots=True)
class Forecast:
    fetched_at: datetime
    entries: tuple[ForecastEntry, ...] = ()


@dataclass(frozen=True, slots=True)
class HomeState:
    rooms: Mapping[str, RoomState] = field(default_factory=dict)
    outdoor: Mapping[Signal, Reading] = field(default_factory=dict)
    forecast: Forecast | None = None


# --- events -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReadingUpdated:
    """A measurement changed or was re-reported. ``room_id`` None means outdoor.

    ``value=None`` with ``available=True`` means the source is up but does not
    provide this signal (any earlier reading is forgotten, so it is *missing*,
    not *unavailable*). ``available=False`` means the source is broken.
    """

    at: datetime
    room_id: str | None
    signal: Signal
    value: float | str | None
    available: bool
    observed_at: datetime
    reported_at: datetime


@dataclass(frozen=True, slots=True)
class ContactUpdated:
    """A contact sensor changed. ``is_open`` has inversion already applied."""

    at: datetime
    room_id: str
    contact_id: str
    is_open: bool | None
    changed_at: datetime


@dataclass(frozen=True, slots=True)
class ForecastUpdated:
    at: datetime
    forecast: Forecast | None


@dataclass(frozen=True, slots=True)
class Tick:
    at: datetime


Event = ReadingUpdated | ContactUpdated | ForecastUpdated | Tick


# --- outputs ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Advice:
    action: Action = Action.NONE
    reason: str = "none"
    urgency: Urgency = Urgency.COMFORT
    score: float = 0.0
    since: datetime | None = None
    immediate: bool = False


@dataclass(frozen=True, slots=True)
class RoomMetrics:
    """Derived numbers exposed as sensors; ``None`` means not computable."""

    target_perceived_c: float | None = None
    indoor_perceived_c: float | None = None
    outdoor_perceived_c: float | None = None
    suggested_temperature_c: float | None = None
    moisture_delta_g_m3: float | None = None
    scores: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RoomDecision:
    room_id: str
    opening: OpeningStatus
    session: AiringSession | None
    desired: Advice
    active: Advice
    metrics: RoomMetrics
    issues: tuple[str, ...] = ()
    trace: tuple[str, ...] = ()
    # Air-quality section: CO2 and moisture needs, separate from comfort.
    air: Advice = field(default_factory=Advice)


@dataclass(frozen=True, slots=True)
class HomeDecision:
    at: datetime
    rooms: Mapping[str, RoomDecision]
    best_room_id: str | None
    safety: str
    safety_reason: str | None
    next_deadline: datetime | None
    issues: tuple[str, ...] = ()
    best_air_room_id: str | None = None
