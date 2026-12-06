"""Event-script harness: scenarios are lists of (minutes, events) steps."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ventwise_core import (
    ContactUpdated, Engine, EngineConfig, Forecast, ForecastEntry, ForecastUpdated,
    ReadingUpdated, RoomSettings, Signal, Tick,
)

T0 = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
ROOM = "r1"


def config(**overrides) -> EngineConfig:
    room_kwargs = overrides.pop("room", {})
    room = RoomSettings(ROOM, "Living", contact_ids=("c1",), **room_kwargs)
    values = dict(settle_seconds=5, rooms={ROOM: room})
    values.update(overrides)
    return EngineConfig(**values)


class Scenario:
    """Drives an engine on a virtual clock; ``now`` is minutes after T0."""

    def __init__(self, cfg: EngineConfig | None = None) -> None:
        self.engine = Engine(cfg or config())
        self.state = self.engine.initial_state()
        self.t = T0
        self.decision = None

    def at(self, seconds: float):
        self.t = T0 + timedelta(seconds=seconds)
        return self

    def step(self, *events, seconds: float | None = None):
        if seconds is not None:
            self.at(seconds)
        self.state, self.decision = self.engine.step(self.state, events, self.t)
        return self.decision

    # event builders ---------------------------------------------------------
    def reading(self, signal, value, *, room=ROOM, available=True, age=0.0, confirmed_age=None):
        observed = self.t - timedelta(seconds=age)
        reported = self.t - timedelta(seconds=age if confirmed_age is None else confirmed_age)
        return ReadingUpdated(self.t, room if signal.value.startswith("indoor") else None, signal, value, available, observed, reported)

    def contact(self, is_open, *, cid="c1", room=ROOM):
        return ContactUpdated(self.t, room, cid, is_open, self.t)

    def env(self, indoor=26.0, outdoor=18.0, *, ih=None, oh=None, wind=2.0, gust=3.0, weather="sunny", co2=None):
        events = [
            self.reading(Signal.INDOOR_TEMPERATURE, indoor),
            self.reading(Signal.OUTDOOR_TEMPERATURE, outdoor),
            self.reading(Signal.WIND, wind),
            self.reading(Signal.GUST, gust),
            self.reading(Signal.WEATHER, weather),
            ForecastUpdated(self.t, safe_forecast(self.t)),
        ]
        if ih is not None:
            events.append(self.reading(Signal.INDOOR_HUMIDITY, ih))
        if oh is not None:
            events.append(self.reading(Signal.OUTDOOR_HUMIDITY, oh))
        if co2 is not None:
            events.append(self.reading(Signal.CO2, co2))
        return events

    @property
    def room(self):
        return self.decision.rooms[ROOM]


def safe_forecast(at, **entry) -> Forecast:
    return Forecast(at, (ForecastEntry(at, entry.get("condition", "sunny"), entry.get("precipitation_probability", 0.0),
                                       entry.get("wind_speed_m_s", 2.0), entry.get("wind_gust_m_s", 3.0)),))
