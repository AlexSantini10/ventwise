# Architecture

VentWise is an advisory Home Assistant integration. It never actuates windows
or devices; it observes, decides and notifies.

## Layers

```
Home Assistant states ──► sources.py ──► Events ──► Engine.step ──► HomeDecision
                                                      (pure core)        │
                                      Store ◄── coordinator ──► entities / notifications
```

- **Core (`src/ventwise_core/`)** is pure and deterministic:
  `Engine.step(state, events, now) -> (state', HomeDecision)`. It performs no
  I/O and never reads a clock; time is an argument.
- **Adapter (`custom_components/ventwise/`)** maps HA states to events,
  feeds them in order and synchronously, publishes the decision and delivers
  notifications after the state is committed.

## Core modules

| Module | Responsibility |
|---|---|
| `model.py` | Immutable state, events and decision types |
| `reducer.py` | Physical state: contact aggregation, settle window, airing sessions |
| `evidence.py` | Freshness (`max(last_updated, last_reported)`), plausibility, future timestamps |
| `safety.py` | Verdict `safe` / `unverified` / `hazard` from weather, wind and forecast |
| `comfort.py` | Net-gain objectives: temperature, humidity after exchange, CO2, wind |
| `policy.py` | Per-room decision: safety, airing, comfort |
| `stabilizer.py` | Per-room hysteresis: reversal lockout and hold |
| `persistence.py` | Versioned export/restore of runtime memory |

## Opening state machine

Per room: any open contact means `OPEN`; `CLOSED` needs every contact closed;
otherwise `UNKNOWN` with a reason (`no_data`, `no_contacts`,
`contact_unavailable`, `contact_partial`). A change is committed only after a
5 s settle window, so a contact bounce produces no transition.

## Airing sessions

A CLOSED to OPEN commit starts a session. It is `ADVISED` when the active
advice was OPEN or VENTILATE, otherwise `SPONTANEOUS`. A VENTILATE session has
a planned end (default 10 min); once reached, the room gets an immediate
`CLOSE` with reason `airing_complete`. The session ends when the window closes.

## Safety

Hazards (severe weather, wind or gust above limits, forecast hazards within a
2 h lookahead) with an `OPEN` or `UNKNOWN` opening produce an immediate safety
`CLOSE`, even with a failed contact or no contacts. Missing or stale safety
evidence only blocks new openings.

## Stabilizer

Same-direction changes apply immediately. A reversal (open to close or back)
is blocked during a 30 min lockout, then held for 5 min. `NONE` clears any
pending change; safety and airing-complete advice bypass it. A physical
transition clears the lockout.

## Runtime and persistence

The coordinator has no polling interval. It processes state-change events,
a 60 s heartbeat and a single timer set to `next_deadline` (evidence expiry,
settle end, airing end, stabilizer hold). Stabilizer memory, the airing
session and notification markers are stored with `helpers.storage.Store`
(`ventwise.<entry_id>`), never in config entry options. Physical state is
always re-read from Home Assistant on startup.

Notifications are planned synchronously (a marker is reserved), then sent in
background tasks, so a hanging notifier cannot block state updates.
