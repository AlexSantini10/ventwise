"""Public entry point: ``Engine.step(state, events, now) -> (state, decision)``."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Iterable

from . import air as air_module, policy, safety as safety_module, stabilizer
from .config import EngineConfig
from .evidence import evaluate
from .model import (
    Action,
    Advice,
    Event,
    HomeDecision,
    HomeState,
    OUTDOOR_SIGNALS,
    RoomDecision,
    Urgency,
    aware,
)
from .reducer import initial_state, reduce_all


class Engine:
    """Deterministic and free of I/O: the caller supplies events and the clock."""

    def __init__(self, config: EngineConfig) -> None:
        self.config = config

    def initial_state(self) -> HomeState:
        return initial_state(self.config)

    def step(self, state: HomeState, events: Iterable[Event], now: datetime) -> tuple[HomeState, HomeDecision]:
        now = aware(now)
        state = reduce_all(state, events, now, self.config)
        outdoor = {signal: evaluate(state.outdoor.get(signal), signal, now) for signal in sorted(OUTDOOR_SIGNALS, key=lambda s: s.value)}
        safety = safety_module.assess(outdoor, state.forecast, self.config, now)

        rooms = {}
        decisions: dict[str, RoomDecision] = {}
        deadlines: list[datetime] = list(safety.expires_at)
        issues: list[str] = [f"{e.signal.value}:{e.status}" for e in outdoor.values() if e.bad]
        for room_id in sorted(state.rooms):
            room = state.rooms[room_id]
            settings = self.config.rooms[room_id]
            air = air_module.decide_air(room, settings, self.config, outdoor, safety, now)
            result = policy.decide_room(
                room, settings, self.config, outdoor, safety, now, air_extends=air.extends_airing
            )
            desire = result.desire
            new_stab, active, stab_deadline = stabilizer.apply(
                room.stabilizer, desire.action, desire.reason, desire.urgency, desire.score,
                desire.immediate, settings, now,
            )
            desired = _advice(desire, room.stabilizer.active_since if room.stabilizer.active is desire.action else now)
            rooms[room_id] = replace(room, stabilizer=new_stab, air=air.memory)
            air_since = air.memory.since if air.desire.action is not Action.NONE else None
            decisions[room_id] = RoomDecision(
                room_id, room.opening, room.session, desired, active, result.metrics, result.issues,
                (*result.trace, *air.trace), _advice(air.desire, air_since),
            )
            deadlines.extend(result.expires_at)
            deadlines.extend(air.expires_at)
            if stab_deadline is not None:
                deadlines.append(stab_deadline)
            if room.opening.pending_since is not None:
                deadlines.append(room.opening.pending_since + timedelta(seconds=self.config.settle_seconds))
            if room.session is not None and room.session.planned_end is not None:
                deadlines.append(room.session.planned_end)
        state = replace(state, rooms=rooms)
        future = [d for d in deadlines if d > now]
        decision = HomeDecision(
            at=now,
            rooms=decisions,
            best_room_id=_best_room(decisions),
            best_air_room_id=_best_air_room(decisions),
            safety=safety.verdict,
            safety_reason=safety.reason,
            next_deadline=min(future) if future else None,
            issues=tuple(sorted(set(issues))),
        )
        return state, decision


def _advice(desire: policy.Desire, since: datetime):
    return Advice(desire.action, desire.reason, desire.urgency, desire.score, since, desire.immediate)


def _best_air_room(decisions: dict[str, RoomDecision]) -> str | None:
    actionable = [d for d in decisions.values() if d.air.action is not Action.NONE]
    if not actionable:
        return None
    actionable.sort(key=lambda d: (-d.air.score, d.room_id))
    return actionable[0].room_id


def _best_room(decisions: dict[str, RoomDecision]) -> str | None:
    actionable = [d for d in decisions.values() if d.active.action is not Action.NONE]
    if not actionable:
        return None
    actionable.sort(key=lambda d: (d.active.urgency is not Urgency.SAFETY, -d.active.score, d.room_id))
    return actionable[0].room_id
