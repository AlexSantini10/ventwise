"""Engine configuration. Plain data, validated at construction."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from . import constants as c


@dataclass(frozen=True, slots=True)
class RoomSettings:
    room_id: str
    name: str
    contact_ids: tuple[str, ...] = ()
    target_temperature_c: float | None = None
    target_humidity_percent: float | None = None
    co2_enabled: bool = False
    hold_seconds: int = c.DEFAULT_HOLD_SECONDS
    lockout_seconds: int = c.DEFAULT_LOCKOUT_SECONDS

    def __post_init__(self) -> None:
        if not self.room_id:
            raise ValueError("room_id is required")
        if self.hold_seconds < 0 or self.lockout_seconds < 0:
            raise ValueError("hold and lockout must not be negative")


@dataclass(frozen=True, slots=True)
class EngineConfig:
    target_temperature_c: float = c.DEFAULT_TARGET_TEMPERATURE_C
    target_humidity_percent: float = c.DEFAULT_TARGET_HUMIDITY_PERCENT
    auto_comfort: bool = False
    comfort_band_c: float = c.DEFAULT_COMFORT_BAND_C
    meaningful_benefit: float = c.DEFAULT_MEANINGFUL_BENEFIT
    winner_margin: float = c.DEFAULT_WINNER_MARGIN
    wind_preference_m_s: float = c.DEFAULT_WIND_PREFERENCE_M_S
    wind_block_m_s: float = c.DEFAULT_WIND_BLOCK_M_S
    gust_block_m_s: float = c.DEFAULT_GUST_BLOCK_M_S
    precipitation_block_percent: float = c.DEFAULT_PRECIPITATION_BLOCK_PERCENT
    co2_threshold_ppm: float = c.DEFAULT_CO2_THRESHOLD_PPM
    ventilate_minutes: int = c.DEFAULT_VENTILATE_MINUTES
    settle_seconds: int = c.DEFAULT_SETTLE_SECONDS
    # True when a weather or wind source exists. Safety evidence is then
    # mandatory: missing or stale evidence blocks new openings.
    safety_configured: bool = True
    rooms: Mapping[str, RoomSettings] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.ventilate_minutes <= 0:
            raise ValueError("ventilate_minutes must be positive")
        if self.settle_seconds < 0:
            raise ValueError("settle_seconds must not be negative")
        if self.comfort_band_c < 0:
            raise ValueError("comfort_band_c must not be negative")
