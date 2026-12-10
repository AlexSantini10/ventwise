"""Event ingestion and physical-state transitions.

``reduce_all`` is the only place where observed state changes. It records
readings, aggregates contacts, commits opening transitions after the settle
window and starts or ends airing sessions. It makes no recommendation.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Iterable, Mapping

from . import constants as c
from .calculations.psychrometrics import absolute_humidity_g_m3
from .config import EngineConfig
from .model import (
    Action,
    AiringSession,
    ContactReading,
    ContactUpdated,
    Event,
    ForecastUpdated,
    HomeState,
    Opening,
    OpeningStatus,
    Origin,
    Reading,
    ReadingUpdated,
    RoomState,
    Signal,
    Stabilizer,
    Tick,
    ROOM_SIGNALS,
    OUTDOOR_SIGNALS,
    aware,
)

NO_DATA = "no_data"
NO_CONTACTS = "no_contacts"


def initial_state(config: EngineConfig) -> HomeState:
    rooms = {
        room_id: RoomState(
            room_id=room_id,
            contacts={contact_id: ContactReading() for contact_id in settings.contact_ids},
            opening=OpeningStatus(reason=NO_DATA if settings.contact_ids else NO_CONTACTS),
        )
        for room_id, settings in config.rooms.items()
    }
    return HomeState(rooms=rooms)


def reduce_all(state: HomeState, events: Iterable[Event], now: datetime, config: EngineConfig) -> HomeState:
    now = aware(now)
    for event in events:
        state = _apply(state, event, config)
    return _settle_all(state, now, config)


def _apply(state: HomeState, event: Event, config: EngineConfig) -> HomeState:
    if isinstance(event, ReadingUpdated):
        clear = event.value is None and event.available
        reading = Reading(event.value, event.available, aware(event.observed_at), aware(event.reported_at))
        if event.room_id is None:
            if event.signal not in OUTDOOR_SIGNALS:
                raise ValueError(f"{event.signal.value} is not an outdoor signal")
            outdoor = {k: v for k, v in state.outdoor.items() if k is not event.signal}
            if not clear:
                outdoor[event.signal] = reading
            return replace(state, outdoor=outdoor)
        if event.signal not in ROOM_SIGNALS:
            raise ValueError(f"{event.signal.value} is not a room signal")
        room = _room(state, event.room_id)
        readings = {k: v for k, v in room.readings.items() if k is not event.signal}
        if not clear:
            readings[event.signal] = reading
        room = replace(room, readings=readings)
        if event.signal in (Signal.INDOOR_TEMPERATURE, Signal.INDOOR_HUMIDITY):
            room = _sample_humidity(room, aware(event.at))
        return _with_room(state, room)
    if isinstance(event, ContactUpdated):
        room = _room(state, event.room_id)
        if event.contact_id not in room.contacts:
            raise ValueError(f"unknown contact {event.contact_id!r} for room {event.room_id!r}")
        contact = ContactReading(event.is_open, True, aware(event.changed_at))
        room = replace(room, contacts={**room.contacts, event.contact_id: contact})
        return _with_room(state, room)
    if isinstance(event, ForecastUpdated):
        return replace(state, forecast=event.forecast)
    if isinstance(event, Tick):
        return state
    raise TypeError(f"unsupported event {event!r}")


def _sample_humidity(room: RoomState, at: datetime) -> RoomState:
    """Record the indoor absolute humidity so a rapid rise can be recognised."""

    temperature = room.readings.get(Signal.INDOOR_TEMPERATURE)
    humidity = room.readings.get(Signal.INDOOR_HUMIDITY)
    if temperature is None or humidity is None or not temperature.available or not humidity.available:
        return room
    try:
        absolute = absolute_humidity_g_m3(float(temperature.value), float(humidity.value))
    except (TypeError, ValueError):
        return room
    horizon = at - c.HUMIDITY_HISTORY
    kept = tuple(s for s in room.humidity_samples if s[0] >= horizon and s[0] < at)
    return replace(room, humidity_samples=(*kept, (at, absolute)))


def _room(state: HomeState, room_id: str) -> RoomState:
    try:
        return state.rooms[room_id]
    except KeyError:
        raise ValueError(f"unknown room {room_id!r}") from None


def _with_room(state: HomeState, room: RoomState) -> HomeState:
    return replace(state, rooms={**state.rooms, room.room_id: room})


def _settle_all(state: HomeState, now: datetime, config: EngineConfig) -> HomeState:
    rooms = {room_id: _settle(room, now, config) for room_id, room in state.rooms.items()}
    return replace(state, rooms=rooms)


def aggregate(contacts: Mapping[str, ContactReading]) -> tuple[Opening, str, datetime | None]:
    """Aggregate contacts: any open proves open; closed needs every contact closed."""

    if not contacts:
        return Opening.UNKNOWN, NO_CONTACTS, None
    values = [contact.is_open for contact in contacts.values()]
    if any(value is True for value in values):
        since = min(
            (item.changed_at for item in contacts.values() if item.is_open is True and item.changed_at),
            default=None,
        )
        return Opening.OPEN, "contact_open", since
    if all(value is False for value in values):
        since = max((item.changed_at for item in contacts.values() if item.changed_at), default=None)
        return Opening.CLOSED, "all_closed", since
    if all(value is None for value in values):
        return Opening.UNKNOWN, "contact_unavailable", None
    return Opening.UNKNOWN, "contact_partial", None


def _settle(room: RoomState, now: datetime, config: EngineConfig) -> RoomState:
    status = room.opening
    if not room.contacts:
        return room
    if not any(contact.seen for contact in room.contacts.values()):
        return room
    raw, reason, raw_since = aggregate(room.contacts)

    if status.reason == NO_DATA:
        return _commit(room, raw, reason, raw_since or now, config)
    if raw is status.state:
        if reason == status.reason and status.pending is None:
            return room
        return replace(room, opening=OpeningStatus(status.state, status.since, reason))
    pending_since = status.pending_since if status.pending is raw and status.pending_since else now
    if now - pending_since >= timedelta(seconds=config.settle_seconds):
        return _commit(room, raw, reason, pending_since, config)
    return replace(
        room,
        opening=replace(status, reason=status.reason, pending=raw, pending_since=pending_since),
    )


def _commit(room: RoomState, new: Opening, reason: str, since: datetime, config: EngineConfig) -> RoomState:
    old = room.opening.state
    session = room.session
    stabilizer = room.stabilizer
    restored = room.restored_session
    if new is Opening.OPEN and old is not Opening.OPEN and session is None:
        if restored is not None and abs(restored.started_at - since) <= c.SESSION_RESTORE_TOLERANCE:
            session = restored
        else:
            advised = stabilizer.active in (Action.OPEN, Action.VENTILATE)
            kind = stabilizer.active if advised else Action.OPEN
            planned = (
                since + timedelta(minutes=config.ventilate_minutes) if kind is Action.VENTILATE else None
            )
            session = AiringSession(since, Origin.ADVISED if advised else Origin.SPONTANEOUS, kind, planned)
    if new is Opening.CLOSED:
        session = None
    if new is not Opening.UNKNOWN and new is not old:
        # A physical transition is evidence, not a flip-flop: it clears the
        # reversal lockout so the next honest decision is not artificially held.
        stabilizer = replace(
            stabilizer, last_action=Action.NONE, last_action_at=None, pending=Action.NONE, pending_since=None
        )
    return replace(
        room,
        opening=OpeningStatus(new, since, reason),
        session=session,
        restored_session=None,
        stabilizer=stabilizer,
    )
