"""Immutable snapshot published to entities after each engine step."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

try:
    from ...ventwise_core import Action, HomeDecision, RoomDecision
except ImportError:  # Local source-tree development uses the standalone package.
    from ventwise_core import Action, HomeDecision, RoomDecision


@dataclass(frozen=True, slots=True)
class OutdoorValues:
    temperature_c: float | None = None
    humidity_percent: float | None = None
    pressure_hpa: float | None = None
    wind_speed_m_s: float | None = None
    wind_gust_m_s: float | None = None
    weather_condition: str | None = None


@dataclass(frozen=True, slots=True)
class RoomValues:
    temperature_c: float | None = None
    humidity_percent: float | None = None
    co2_ppm: float | None = None
    co2_status: str = "disabled"


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    decision: HomeDecision | None
    outdoor: OutdoorValues = field(default_factory=OutdoorValues)
    rooms: Mapping[str, RoomValues] = field(default_factory=dict)
    forecast_temperature_c: float | None = None
    target_perceived_c: float | None = None
    suggested_comfort_temperature_c: float | None = None
    outdoor_perceived_c: float | None = None
    active_indoor_perceived_c: float | None = None
    notification_allowed: bool = False
    quiet_hours_active: bool = False
    cooldown_active: bool = False
    enabled: bool = True
    last_updated: datetime | None = None

    # Flat accessors keep the measurement sensors simple.
    @property
    def outdoor_temperature_c(self) -> float | None:
        return self.outdoor.temperature_c

    @property
    def outdoor_humidity_percent(self) -> float | None:
        return self.outdoor.humidity_percent

    @property
    def outdoor_pressure_hpa(self) -> float | None:
        return self.outdoor.pressure_hpa

    @property
    def wind_speed_m_s(self) -> float | None:
        return self.outdoor.wind_speed_m_s

    @property
    def wind_gust_m_s(self) -> float | None:
        return self.outdoor.wind_gust_m_s

    def room(self, room_id: str) -> RoomDecision | None:
        return None if self.decision is None else self.decision.rooms.get(room_id)

    def best(self) -> RoomDecision | None:
        if self.decision is None or self.decision.best_room_id is None:
            return None
        return self.decision.rooms.get(self.decision.best_room_id)

    def best_desired(self) -> RoomDecision | None:
        """Room whose pre-stabilizer desire is the most relevant."""

        if self.decision is None:
            return None
        pool = [r for r in self.decision.rooms.values() if r.desired.action is not Action.NONE]
        if not pool:
            return None
        return sorted(pool, key=lambda r: (-r.desired.score, r.room_id))[0]
