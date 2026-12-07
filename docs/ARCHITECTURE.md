# Architecture

VentWise is an **advisory** Home Assistant integration. It observes sensors and
window contacts, decides whether opening, ventilating or closing a window would
help, and tells the user. It never actuates windows, shutters, thermostats or
any other device.

This document describes how the system is built and why. The rules that turn
sensor data into advice are in the [decision model](decision-model.md); the
Home Assistant surface (entities, configuration, storage) is in
[Home Assistant integration](home-assistant-integration.md).

## Design goals

1. **Physical truth is observed, never inferred.** The state of a window comes
   only from contact sensors. VentWise never assumes a window is open because
   it advised opening.
2. **Coherent state.** What the integration shows is derived from one immutable
   state value, advanced by one function, so the represented state cannot
   drift from the observed one.
3. **Deterministic and replayable.** Same events in, same decisions out. Time
   is an input, not something the engine reads.
4. **Ordered, real-time event handling.** Every state change is processed
   immediately and in order. Nothing is debounced, merged or dropped.
5. **Failure containment.** A hanging notifier, a missing forecast or a dead
   contact degrades one capability; it never blocks or corrupts state.

## System context

```
 Home Assistant                          VentWise
 ─────────────                           ────────
 sensors, contacts ─┐
 weather entity    ─┼─► sources.py ─► Events ─► Engine.step ─► HomeDecision
 weather.get_forecasts ┘     (adapter)            (pure core)        │
                                                                     ▼
                   Store ◄──── Coordinator ────► snapshot ──► entities
                                   │
                                   └──► notification policy ──► notify services
```

## Two packages, one-way dependency

| Package | Path | Knows about Home Assistant |
|---|---|---|
| Core | `src/ventwise_core/` | No. Standard library only. |
| Adapter | `custom_components/ventwise/` | Yes. Imports the core. |

The core never imports from the adapter. In a release the core is vendored as
`custom_components/ventwise/ventwise_core/` (see [HACS packaging](hacs-packaging.md));
the adapter falls back to the top-level `ventwise_core` package in a source
checkout. Both import paths resolve to the same code, so Home Assistant runs
exactly what the standalone [replay CLI](replay-cli.md) and the unit tests run.

## Core (`src/ventwise_core/`)

The public entry point is

```python
Engine.step(state: HomeState, events: Iterable[Event], now: datetime)
    -> tuple[HomeState, HomeDecision]
```

It is a pure function of its arguments: no I/O, no clock, no globals. The
caller owns the clock and the persistence.

| Module | Responsibility |
|---|---|
| `model.py` | Immutable dataclasses: state, events, advice, decisions. No behaviour. |
| `config.py` | `EngineConfig` and `RoomSettings`, validated at construction. |
| `constants.py` | Every default, limit, freshness age and plausibility range in one place. |
| `reducer.py` | **Physical state**: ingests events, aggregates contacts, commits opening transitions after the settle window, starts and ends airing sessions. Makes no recommendation. |
| `evidence.py` | Turns a raw `Reading` into a trusted value or a named failure (`missing`, `unavailable`, `stale`, `future`, `invalid`) and reports when it will expire. |
| `safety.py` | Hard veto from severe weather, wind, gusts and the short-term forecast: `safe`, `unverified` or `hazard`. |
| `comfort.py` | Net-benefit objectives for OPEN, VENTILATE and CLOSE: thermal, humidity-after-exchange, wind. |
| `air.py` | The separate air-quality section: CO₂ and moisture needs (high humidity, rapid rise) with hysteresis; produces its own advice per room and tells the policy when a need keeps an open window open. |
| `policy.py` | Per-room **desire**: safety, then airing, then comfort, from the observed baseline. |
| `stabilizer.py` | Per-room hysteresis between *desired* and *active* advice. |
| `engine.py` | Orchestrates one step and computes `next_deadline`. |
| `persistence.py` | Versioned export/restore of the small part of state that survives a restart. |
| `calculations/psychrometrics.py` | Vapour pressure, absolute humidity, perceived temperature. |
| `__main__.py` | Replay CLI. |

### One step

```
events ──► reducer.reduce_all ──► evidence ──► safety ──► policy.decide_room ──► stabilizer ──► HomeDecision
           (physical state)       (per signal)  (verdict)   (desired, per room)   (active)       + next_deadline
```

1. **Reduce.** Events update readings, contacts and forecast. Each room's
   contact aggregate is compared with its committed opening; a differing
   aggregate is committed only after it has survived the settle window.
2. **Evaluate evidence** once per step for every outdoor signal; each room
   evaluates its own indoor signals.
3. **Assess safety** once for the whole home.
4. **Decide** each room: the *desired* advice.
5. **Stabilize** each room: the *active* advice that is actually published.
6. **Collect deadlines** (see below) and return the new state and decision.

### State, events, decisions

- `HomeState` holds, per room, the readings, per-contact readings, the committed
  `OpeningStatus`, the current `AiringSession` and the `Stabilizer` memory; plus
  the outdoor readings and the last `Forecast`.
- Events are `ReadingUpdated`, `ContactUpdated`, `ForecastUpdated` and `Tick`.
  A `Tick` carries no data: it only advances time so that deadlines are
  honoured without any new observation.
- `HomeDecision` holds, per room, the committed opening, the session, the
  `desired` and `active` advice, derived metrics, evidence issues and a trace;
  plus the home-wide safety verdict, the best room and `next_deadline`.

All of these are frozen dataclasses. A step returns new values; it never
mutates its input, which is what makes replay and testing trivial.

### Time is an input

The engine never reads a clock. `now` is passed in, and every observation
carries its own timestamps. The engine reports the earliest future instant at
which its output could change without new events (`next_deadline`), taken as
the minimum of:

- the expiry of any evidence in use (a sensor stops being fresh);
- the end of an opening settle window;
- the planned end of an airing session;
- the end of a stabilizer lockout or hold;
- the expiry of the forecast.

The adapter arms exactly one timer for that instant. This is what lets an
advised ventilation end on time and a silent sensor expire on time, with no
polling inside the core.

### Freshness

Freshness uses `max(last_updated, last_reported)` from Home Assistant. A sensor
that holds a steady value but keeps reporting stays fresh; one that stops
reporting expires after its signal's maximum age. Contacts are event-based and
have no age limit; they are judged only by availability. See the table in the
[decision model](decision-model.md#evidence-and-freshness).

## Adapter (`custom_components/ventwise/`)

The adapter translates between Home Assistant and the core. It contains **no
decision logic**.

| Area | Path | Responsibility |
|---|---|---|
| Entry points | `__init__.py`, `config_flow.py`, `configuration/` | Setup, config and options flows, config-entry migration (current version 8). |
| Runtime | `application/coordinator.py` | Owns the engine state; feeds events; publishes snapshots; schedules timers; plans and runs notification delivery; persists runtime memory. |
| Source mapping | `application/runtime/sources.py` | Stateless map from a Home Assistant `State` to an engine event (units, inversion, availability, timestamps). |
| Configuration | `application/runtime/integration_runtime.py`, `engine_config.py` | Parses the config entry into `IntegrationConfig` and builds `EngineConfig`. |
| Forecast | `application/runtime/forecast.py` | Parses `weather.get_forecasts` output into the core `Forecast`. |
| Snapshot | `application/runtime/snapshot.py` | The view model entities read: decision + outdoor/room values + notification flags. |
| Notifications | `application/notifications/` | Pure delivery policy, payload text, notify-service calls. |
| Entities | `sensor.py`, `binary_sensor.py`, `button.py`, `switch.py`, `number.py`, `time.py`, `entities/` | Pure projections of the snapshot, plus user controls. |

### Event pipeline

`VentWiseCoordinator` is a `DataUpdateCoordinator` with `update_interval=None`:
it never polls. Everything flows through one method, `_step`:

```
state change ─┐
heartbeat 60s ─┼─► events ─► Engine.step ─► snapshot ─► async_set_updated_data ─► entities
deadline timer ┤                  │
forecast task ─┘                  ├─► arm next deadline timer
                                  ├─► schedule delayed Store save
                                  └─► plan deliveries ─► background tasks
```

- **State changes** are delivered by `async_track_state_change_event` and
  processed synchronously in the event loop, in arrival order. A rapid
  open → close → open sequence therefore produces three ordered events; the
  *settle window* in the core, not a debouncer, decides which are real.
- **Heartbeat (60 s)** is a safety net: it sends a `Tick` so a missed timer can
  never leave stale advice on screen.
- **Deadline timer** is a single `async_track_point_in_utc_time` re-armed after
  every step to `next_deadline`.
- **Forecast** is fetched through `weather.get_forecasts` (hourly) at startup
  and then at most every 30 minutes, triggered by the heartbeat or a change of
  the weather entity, under a 15 s timeout. Only a *successful* fetch starts the
  30-minute throttle; a failed one (for example while the weather entity is
  still starting) is retried by the next heartbeat. Until a fetch succeeds the
  safety verdict is `unverified` (new openings blocked). It is never fatal.
- **Disabled integration**: the decision is replaced by `none / disabled` after
  the step, so the engine state stays consistent while nothing is advised.

### Startup

1. Restore runtime memory from `Store` (stabilizer, airing session, notification
   markers). Malformed data is logged and discarded; the engine starts clean.
2. Fetch the forecast.
3. **Re-read the physical state** from `hass.states`. Contacts and readings are
   never restored from disk: the world is observed again.
4. Subscribe to state changes, arm the heartbeat, take the first decision with
   delivery enabled.

A restored airing session is attached only if the contact aggregate becomes
`OPEN` within two minutes of the session's start; otherwise it is dropped. A
window that closed while Home Assistant was down therefore cannot leave a
phantom session behind.

### Persistence

Runtime memory lives in `homeassistant.helpers.storage.Store`
(`ventwise.<entry_id>`, versioned), saved with a 30 s delay and on unload. It
holds the per-room stabilizer memory, the running airing session and the
notification markers. Configuration stays in the config entry. Runtime memory
no longer lives in config-entry options, so an options-flow save cannot race
with it.

### Notification delivery

Delivery is **planned synchronously, sent asynchronously**:

1. After a step is committed, the coordinator evaluates the pure policy in
   `notifications/policy.py` for each room (see [notifications](notifications.md)).
2. Accepted rooms get their marker *reserved* immediately, which makes delivery
   idempotent even if several steps run while a notifier is slow.
3. Each send runs as a Home Assistant **background task**, so a hanging notify
   service cannot block setup, state publication or shutdown.
4. If a send fails, the reservation is rolled back so the next step can retry.

### Entities

Entities hold no state of their own. They read the latest `RuntimeSnapshot` and
project it. Lookups are by stable `room_id`, never by position. A room without
valid input stays visible as `unavailable` instead of disappearing.

## Concurrency model

Everything that touches engine state runs on the Home Assistant event loop in
`@callback` functions, so steps are strictly serial. Slow work (forecast fetch,
notification send, storage write) is asynchronous and communicates back only by
submitting a new event or by mutating its own reservation. A delivery lock
serialises notifier calls.

## Error handling

| Failure | Behaviour |
|---|---|
| Sensor unavailable, stale, future-dated, implausible | Named in `issues`; the signal is unusable. Comfort needs both temperatures, otherwise `none / insufficient_evidence`. |
| Contact unavailable | Opening becomes `unknown` unless another contact proves `open`. |
| Safety evidence unusable | Verdict `unverified`: new openings are blocked, an open window is not closed on absence of evidence alone. |
| Forecast fetch fails or the forecast is older than 75 minutes | Verdict `unverified`: new openings blocked until a fetch succeeds. |
| Notifier fails or hangs | Logged; marker rolled back; state unaffected. |
| Corrupt stored runtime state | Logged; engine starts clean. |

## Package layout

```
src/ventwise_core/           pure engine (vendored into the release)
custom_components/ventwise/  Home Assistant integration
tests/unit/                  engine, sources, forecast parser, delivery policy, tooling
tests/integration/           Home Assistant framework tests (Docker)
tests/system/                end-to-end journeys (Docker)
scripts/                     test runner, release builder, localization check, Docker Lab
docs/                        this documentation
```

## Decisions

Significant choices are recorded under [decisions/](decisions/). The
event-driven state engine is [ADR 0001](decisions/0001-event-driven-state-engine.md).
