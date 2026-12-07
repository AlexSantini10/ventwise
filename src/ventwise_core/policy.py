"""Single-pass desire for one room, from safety down to comfort."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from . import comfort, safety as safety_module
from .config import EngineConfig, RoomSettings
from .evidence import Evidence, evaluate
from .model import (
    Action,
    AiringSession,
    Opening,
    RoomMetrics,
    RoomState,
    Signal,
    Urgency,
)
from .calculations.psychrometrics import perceived_temperature_c

ORDER = (Action.OPEN, Action.VENTILATE, Action.CLOSE)


@dataclass(frozen=True, slots=True)
class Desire:
    action: Action
    reason: str
    urgency: Urgency = Urgency.COMFORT
    score: float = 0.0
    immediate: bool = False


@dataclass(frozen=True, slots=True)
class RoomResult:
    desire: Desire
    metrics: RoomMetrics
    issues: tuple[str, ...]
    trace: tuple[str, ...]
    expires_at: tuple[datetime, ...]


def decide_room(
    room: RoomState,
    settings: RoomSettings,
    config: EngineConfig,
    outdoor: Mapping[Signal, Evidence],
    safety: safety_module.Safety,
    now: datetime,
    air_extends: bool = False,
) -> RoomResult:
    indoor_t = evaluate(room.readings.get(Signal.INDOOR_TEMPERATURE), Signal.INDOOR_TEMPERATURE, now)
    indoor_h = evaluate(room.readings.get(Signal.INDOOR_HUMIDITY), Signal.INDOOR_HUMIDITY, now)
    co2 = evaluate(room.readings.get(Signal.CO2), Signal.CO2, now)
    evidence = [indoor_t, indoor_h, *outdoor.values()]
    if settings.co2_enabled:
        evidence.append(co2)
    issues = tuple(f"{e.signal.value}:{e.status}" for e in evidence if e.bad)
    expires = tuple(e.expires_at for e in evidence if e.expires_at is not None) + safety.expires_at

    def result(desire: Desire, metrics: RoomMetrics = RoomMetrics(), *trace: str) -> RoomResult:
        return RoomResult(desire, metrics, issues, tuple(trace), expires)

    opening = room.opening.state
    trace: list[str] = [f"opening.{opening.value}:{room.opening.reason}"]

    # 1. Hard safety. Never needs comfort evidence.
    if safety.verdict == safety_module.HAZARD:
        trace.append(f"block.{safety.reason}")
        if opening is Opening.CLOSED:
            return result(Desire(Action.NONE, "window_closed"), RoomMetrics(), *trace)
        # OPEN, or UNKNOWN: a failed or missing contact must not hide a safety close.
        return result(Desire(Action.CLOSE, safety.reason, Urgency.SAFETY, 1.0, True), RoomMetrics(), *trace)

    # 2. An advised airing that has run its course.
    session: AiringSession | None = room.session
    if (
        opening is Opening.OPEN
        and session is not None
        and session.planned_end is not None
        and now >= session.planned_end
        and not air_extends
    ):
        trace.append("airing.complete")
        return result(Desire(Action.CLOSE, "airing_complete", Urgency.COMFORT, 1.0, True), RoomMetrics(), *trace)

    # 2b. A CO2 or moisture need keeps an open window open (bounded by the air
    # section), so comfort must not ask to close it meanwhile.
    if opening is Opening.OPEN and air_extends:
        trace.append("air.need_pending")
        return result(Desire(Action.NONE, "air_need_pending"), RoomMetrics(), *trace)

    # 3. Comfort needs both temperatures.
    outdoor_t = outdoor[Signal.OUTDOOR_TEMPERATURE]
    if not indoor_t.ok or not outdoor_t.ok:
        return result(Desire(Action.NONE, "insufficient_evidence"), RoomMetrics(), *trace)

    # 4. Candidate set follows from the observed baseline.
    if opening is Opening.OPEN:
        allowed = [Action.CLOSE]
    elif opening is Opening.CLOSED:
        allowed = [Action.OPEN, Action.VENTILATE]
    elif room.opening.reason == "no_contacts":
        # Without contacts the engine cannot know whether the window is open,
        # and no airing session can ever start, so "close" would have nothing
        # to end. Only advice that asks for an opening is meaningful; hazards
        # still close the window above.
        allowed = [Action.OPEN, Action.VENTILATE]
    else:
        allowed = []

    if safety.verdict == safety_module.UNVERIFIED:
        trace.append(f"block.{safety.reason}")
        allowed = [a for a in allowed if a is Action.CLOSE]

    outdoor_h = outdoor[Signal.OUTDOOR_HUMIDITY]
    pressure = outdoor[Signal.OUTDOOR_PRESSURE]
    ih = float(indoor_h.value) if indoor_h.ok else None
    oh = float(outdoor_h.value) if outdoor_h.ok else None
    target_h = settings.target_humidity_percent or config.target_humidity_percent
    out_p0 = perceived_temperature_c(float(outdoor_t.value), oh, config.target_temperature_c, target_h)
    suggested = comfort.suggested_temperature(config.target_temperature_c, out_p0)
    if settings.target_temperature_c is not None:
        target = settings.target_temperature_c
    else:
        target = suggested if config.auto_comfort else config.target_temperature_c
    wind = outdoor[Signal.WIND]
    gust = outdoor[Signal.GUST]
    winds = [float(e.value) for e in (wind, gust) if e.ok]

    assessment = comfort.assess(
        comfort.ComfortInput(
            indoor_c=float(indoor_t.value),
            outdoor_c=float(outdoor_t.value),
            target_c=target,
            target_humidity=target_h,
            indoor_humidity=ih,
            outdoor_humidity=oh,
            pressure_hpa=float(pressure.value) if pressure.ok else None,
            wind_m_s=max(winds) if winds else None,
            band_c=config.comfort_band_c,
            wind_preference_m_s=config.wind_preference_m_s,
            wind_block_m_s=config.wind_block_m_s,
        ),
        open_factor=0.25 if session is not None and session.kind is Action.VENTILATE else 1.0,
    )
    trace.extend(assessment.trace)
    metrics = RoomMetrics(
        target_perceived_c=assessment.target_perceived_c,
        indoor_perceived_c=assessment.indoor_perceived_c,
        outdoor_perceived_c=assessment.outdoor_perceived_c,
        suggested_temperature_c=suggested,
        moisture_delta_g_m3=assessment.moisture_delta_g_m3,
        scores={a.value: round(v, 6) for a, v in assessment.benefits.items()},
    )

    if not allowed:
        reason = safety.reason if safety.verdict == safety_module.UNVERIFIED else "verify_window"
        return result(Desire(Action.NONE, reason or "verify_window"), metrics, *trace)

    ranked = sorted(allowed, key=lambda a: (-assessment.benefits[a], ORDER.index(a)))
    best = ranked[0]
    best_benefit = assessment.benefits[best]
    if best_benefit < config.meaningful_benefit:
        return result(Desire(Action.NONE, "insufficient_benefit"), metrics, *trace)
    if len(ranked) > 1 and best_benefit - assessment.benefits[ranked[1]] < config.winner_margin:
        return result(Desire(Action.NONE, "tied_benefit"), metrics, *trace)
    return result(Desire(best, f"comfort_{best.value}", Urgency.COMFORT, min(1.0, best_benefit)), metrics, *trace)
