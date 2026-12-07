"""Replay an event script and print every decision as deterministic JSON.

Script format::

    {"config": {...EngineConfig fields, "rooms": [{"room_id": ..}]},
     "steps": [{"at": ISO, "events": [{"type": "reading", ...}]}]}
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from typing import Any

from . import (
    ContactUpdated, Engine, EngineConfig, Forecast, ForecastEntry, ForecastUpdated,
    ReadingUpdated, RoomSettings, Signal, Tick,
)
from .model import aware


def _dt(value: str) -> datetime:
    return aware(datetime.fromisoformat(value))


def _event(item: dict[str, Any], at: datetime):
    kind = item["type"]
    if kind == "reading":
        observed = _dt(item["observed_at"]) if "observed_at" in item else at
        return ReadingUpdated(at, item.get("room_id"), Signal(item["signal"]), item.get("value"),
                              item.get("available", True), observed, _dt(item["reported_at"]) if "reported_at" in item else observed)
    if kind == "contact":
        return ContactUpdated(at, item["room_id"], item["contact_id"], item["is_open"], at)
    if kind == "forecast":
        entries = tuple(ForecastEntry(_dt(e["at"]), e.get("condition"), e.get("precipitation_probability"),
                                      e.get("wind_speed_m_s"), e.get("wind_gust_m_s")) for e in item.get("entries", ()))
        return ForecastUpdated(at, Forecast(at, entries))
    if kind == "tick":
        return Tick(at)
    raise ValueError(f"unknown event type {kind!r}")


def run(script: dict[str, Any]) -> list[dict[str, Any]]:
    raw = dict(script["config"])
    rooms = {r["room_id"]: RoomSettings(**{**r, "contact_ids": tuple(r.get("contact_ids", ()))}) for r in raw.pop("rooms")}
    engine = Engine(EngineConfig(**raw, rooms=rooms))
    state = engine.initial_state()
    out = []
    for step in script["steps"]:
        at = _dt(step["at"])
        state, decision = engine.step(state, [_event(e, at) for e in step.get("events", ())], at)
        out.append({
            "at": at.isoformat(),
            "safety": decision.safety,
            "best_room": decision.best_room_id,
            "next_deadline": decision.next_deadline.isoformat() if decision.next_deadline else None,
            "rooms": {
                rid: {"opening": d.opening.state.value, "desired": d.desired.action.value,
                      "active": d.active.action.value, "reason": d.active.reason or d.desired.reason,
                      "desired_reason": d.desired.reason,
                      "session": d.session.origin.value if d.session else None,
                      "air": d.air.action.value, "air_reason": d.air.reason}
                for rid, d in sorted(decision.rooms.items())
            },
        })
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay a VentWise event script.")
    parser.add_argument("script", nargs="?", help="JSON file; stdin when omitted")
    args = parser.parse_args(argv)
    try:
        payload = json.load(open(args.script, encoding="utf-8")) if args.script else json.load(sys.stdin)
        result = run(payload)
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
