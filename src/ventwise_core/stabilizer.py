"""Per-room hysteresis between the desired and the active advice.

Rules:
* A first advice, or a change in the same direction (OPEN <-> VENTILATE), is
  active immediately.
* A reversal (opening <-> CLOSE) is blocked for ``lockout`` after the last
  accepted action, then needs ``hold`` seconds of consistent desire.
* A desire of NONE clears any pending reversal.
* Safety closes and airing-complete closes are ``immediate`` and bypass it all.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .config import RoomSettings
from .model import Action, Advice, Stabilizer, Urgency


def _direction(action: Action) -> int:
    if action in (Action.OPEN, Action.VENTILATE):
        return 1
    if action is Action.CLOSE:
        return -1
    return 0


def apply(
    stab: Stabilizer,
    action: Action,
    reason: str,
    urgency: Urgency,
    score: float,
    immediate: bool,
    settings: RoomSettings,
    now: datetime,
) -> tuple[Stabilizer, Advice, datetime | None]:
    """Return the new stabilizer, the active advice and the next deadline."""

    if action is Action.NONE:
        new = replace(
            stab,
            active=Action.NONE,
            active_since=stab.active_since if stab.active is Action.NONE else now,
            pending=Action.NONE,
            pending_since=None,
        )
        return new, Advice(Action.NONE, reason, urgency, 0.0, new.active_since), None

    if action is stab.active:
        new = replace(stab, pending=Action.NONE, pending_since=None)
        return new, Advice(action, reason, urgency, score, stab.active_since, immediate), None

    if immediate:
        return _accept(stab, action, reason, urgency, score, immediate, now)

    last_direction = _direction(stab.last_action)
    if last_direction == 0 or last_direction == _direction(action):
        return _accept(stab, action, reason, urgency, score, immediate, now)

    if stab.last_action_at is not None:
        lockout_until = stab.last_action_at + timedelta(seconds=settings.lockout_seconds)
        if now < lockout_until:
            blocked = replace(stab, active=Action.NONE, pending=Action.NONE, pending_since=None)
            return blocked, Advice(Action.NONE, "action_lockout", urgency, 0.0, stab.active_since), lockout_until

    hold = timedelta(seconds=settings.hold_seconds)
    if hold == timedelta(0):
        return _accept(stab, action, reason, urgency, score, immediate, now)
    if stab.pending is not action or stab.pending_since is None:
        held = replace(stab, active=Action.NONE, pending=action, pending_since=now)
        return held, Advice(Action.NONE, "action_hold", urgency, 0.0, stab.active_since), now + hold
    if now - stab.pending_since < hold:
        held = replace(stab, active=Action.NONE)
        return held, Advice(Action.NONE, "action_hold", urgency, 0.0, stab.active_since), stab.pending_since + hold
    return _accept(stab, action, reason, urgency, score, immediate, now)


def _accept(
    stab: Stabilizer,
    action: Action,
    reason: str,
    urgency: Urgency,
    score: float,
    immediate: bool,
    now: datetime,
) -> tuple[Stabilizer, Advice, datetime | None]:
    new = Stabilizer(
        active=action,
        active_since=now,
        last_action=action,
        last_action_at=now,
        pending=Action.NONE,
        pending_since=None,
    )
    return new, Advice(action, reason, urgency, score, now, immediate), None
