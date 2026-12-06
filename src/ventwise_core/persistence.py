"""Export and restore the small part of the state that must survive a restart.

Physical state (contacts, readings) is never persisted: it is re-read from the
source on startup. Only hysteresis memory and a running airing session are kept.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any, Mapping

from .model import Action, AiringSession, HomeState, Origin, Stabilizer, aware

VERSION = 1


def export_runtime(state: HomeState) -> dict[str, Any]:
    rooms: dict[str, Any] = {}
    for room_id, room in state.rooms.items():
        stab = room.stabilizer
        session = room.session or room.restored_session
        rooms[room_id] = {
            "stabilizer": {
                "last_action": stab.last_action.value,
                "last_action_at": _iso(stab.last_action_at),
                "pending": stab.pending.value,
                "pending_since": _iso(stab.pending_since),
            },
            "session": None
            if session is None
            else {
                "started_at": _iso(session.started_at),
                "origin": session.origin.value,
                "kind": session.kind.value,
                "planned_end": _iso(session.planned_end),
            },
        }
    return {"version": VERSION, "rooms": rooms}


def restore_runtime(state: HomeState, data: Mapping[str, Any]) -> HomeState:
    """Merge persisted memory into a freshly built state.

    Raises ``ValueError`` on malformed data so the caller can log it and start clean.
    """

    if not isinstance(data, Mapping) or data.get("version") != VERSION:
        raise ValueError("unsupported runtime state")
    saved = data.get("rooms")
    if not isinstance(saved, Mapping):
        raise ValueError("runtime state has no rooms")
    rooms = dict(state.rooms)
    try:
        for room_id, room in state.rooms.items():
            entry = saved.get(room_id)
            if not entry:
                continue
            raw = entry["stabilizer"]
            stab = Stabilizer(
                last_action=Action(raw["last_action"]),
                last_action_at=_parse(raw.get("last_action_at")),
                pending=Action(raw["pending"]),
                pending_since=_parse(raw.get("pending_since")),
            )
            session = None
            if entry.get("session"):
                item = entry["session"]
                session = AiringSession(
                    _parse(item["started_at"]),
                    Origin(item["origin"]),
                    Action(item["kind"]),
                    _parse(item.get("planned_end")),
                )
            rooms[room_id] = replace(room, stabilizer=stab, restored_session=session)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"malformed runtime state: {exc}") from exc
    return replace(state, rooms=rooms)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else aware(value).isoformat()


def _parse(value: str | None) -> datetime | None:
    return None if value is None else aware(datetime.fromisoformat(value))
