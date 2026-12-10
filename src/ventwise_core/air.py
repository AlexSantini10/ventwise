"""Air-quality needs: CO2 and moisture, judged apart from the comfort objective.

Comfort asks "is the temperature better inside or outside?". Air quality asks
"does this room need fresh air?" and answers with its own advice, reason and
score. A need is latched with hysteresis so it does not flap around its limit.
The safety verdict still applies: a hazard or unverified weather evidence never
lets this section advise opening.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from . import constants as c, safety as safety_module
from .calculations.psychrometrics import absolute_humidity_g_m3
from .config import EngineConfig, RoomSettings
from .evidence import Evidence, evaluate
from .model import Action, AirMemory, Opening, RoomState, Signal, Urgency
from .policy import Desire

CO2_VENTILATION = "co2_ventilation"
HUMIDITY_SURGE = "humidity_surge"
HUMIDITY_HIGH = "humidity_high"
# Highest priority first; the first active need names the advice.
PRIORITY = (CO2_VENTILATION, HUMIDITY_SURGE, HUMIDITY_HIGH)


@dataclass(frozen=True, slots=True)
class AirResult:
    desire: Desire
    memory: AirMemory
    # True while an open window should stay open because a need persists.
    extends_airing: bool
    trace: tuple[str, ...]
    expires_at: tuple[datetime, ...]


def decide_air(
    room: RoomState,
    settings: RoomSettings,
    config: EngineConfig,
    outdoor: dict[Signal, Evidence],
    safety: safety_module.Safety,
    now: datetime,
) -> AirResult:
    indoor_t = evaluate(room.readings.get(Signal.INDOOR_TEMPERATURE), Signal.INDOOR_TEMPERATURE, now)
    indoor_h = evaluate(room.readings.get(Signal.INDOOR_HUMIDITY), Signal.INDOOR_HUMIDITY, now)
    co2 = evaluate(room.readings.get(Signal.CO2), Signal.CO2, now)
    expires: list[datetime] = [e.expires_at for e in (indoor_t, indoor_h) if e.expires_at is not None]
    if settings.co2_enabled and co2.expires_at is not None:
        expires.append(co2.expires_at)
    memory = room.air

    if safety.verdict != safety_module.SAFE:
        # Frozen, not cleared: the need is still real when the weather allows.
        return _result(Desire(Action.NONE, safety.reason or "safety_unverified"), memory, False, (), expires)
    if room.opening.state is Opening.UNKNOWN and room.opening.reason != "no_contacts":
        return _result(Desire(Action.NONE, "verify_window"), memory, False, (), expires)

    scores: dict[str, float] = {}
    trace: list[str] = []

    if settings.co2_enabled and co2.ok:
        threshold = config.co2_threshold_ppm
        limit = threshold * (c.AIR_CO2_RELEASE_FRACTION if CO2_VENTILATION in memory.needs else 1.0)
        ppm = float(co2.value)
        if ppm >= limit:
            scores[CO2_VENTILATION] = _score((ppm - threshold) / max(threshold, 1.0), 1.0)
            trace.append("air.co2")

    outdoor_t = outdoor[Signal.OUTDOOR_TEMPERATURE]
    outdoor_h = outdoor[Signal.OUTDOOR_HUMIDITY]
    if indoor_t.ok and indoor_h.ok and outdoor_t.ok and outdoor_h.ok:
        indoor_abs = absolute_humidity_g_m3(float(indoor_t.value), float(indoor_h.value))
        outdoor_abs = absolute_humidity_g_m3(float(outdoor_t.value), float(outdoor_h.value))
        if outdoor_abs <= indoor_abs - c.AIR_OUTDOOR_DRIER_MARGIN_G_M3:
            rh = float(indoor_h.value)
            rise = _rise(room, indoor_abs, now)
            surge_latched = HUMIDITY_SURGE in memory.needs
            surge_floor = c.AIR_HUMIDITY_SURGE_MIN_RH_PERCENT
            if rh >= surge_floor and (rise >= c.AIR_HUMIDITY_SURGE_G_M3 or surge_latched):
                scores[HUMIDITY_SURGE] = _score(rise - c.AIR_HUMIDITY_SURGE_G_M3, 4.0)
                trace.append("air.humidity_surge")
            high = c.AIR_HUMIDITY_RELEASE_PERCENT if HUMIDITY_HIGH in memory.needs else c.AIR_HUMIDITY_HIGH_PERCENT
            if rh >= high:
                scores[HUMIDITY_HIGH] = _score(rh - c.AIR_HUMIDITY_HIGH_PERCENT, 20.0)
                trace.append("air.humidity_high")
            if outdoor_t.expires_at is not None:
                expires.append(outdoor_t.expires_at)
            if outdoor_h.expires_at is not None:
                expires.append(outdoor_h.expires_at)

    needs = tuple(n for n in PRIORITY if n in scores)
    if not needs:
        return _result(Desire(Action.NONE, "air_ok"), AirMemory(), False, tuple(trace), expires)

    since = memory.since if memory.needs and memory.since is not None else now
    new_memory = AirMemory(needs, since)
    top = needs[0]
    desire = Desire(Action.VENTILATE, top, Urgency.COMFORT, scores[top])

    extends = False
    if room.opening.state is Opening.OPEN:
        started = room.session.started_at if room.session is not None else room.opening.since
        if started is not None:
            limit_at = started + c.AIR_MAX_EXTENSION
            if now >= limit_at:
                return _result(
                    Desire(Action.NONE, "air_extension_limit"), new_memory, False, (*trace, "air.limit"), expires
                )
            extends = True
            expires.append(limit_at)
    return _result(desire, new_memory, extends, tuple(trace), expires)


def _rise(room: RoomState, current_abs: float, now: datetime) -> float:
    """Increase of the indoor absolute humidity over the surge window."""

    horizon = now - c.AIR_HUMIDITY_SURGE_WINDOW
    recent = [value for at, value in room.humidity_samples if at >= horizon]
    return current_abs - min(recent) if recent else 0.0


def _score(excess: float, scale: float) -> float:
    """Map an excess over the limit to 0.5 (just over) ... 1.0 (far over)."""

    return round(min(1.0, 0.5 + max(0.0, excess) / scale * 0.5), 3)


def _result(desire, memory, extends, trace, expires) -> AirResult:
    return AirResult(desire, memory, extends, tuple(trace), tuple(expires))
