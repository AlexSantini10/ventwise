# Home Assistant integration

VentWise is a Home Assistant custom integration that advises whether opening,
briefly ventilating or closing a window will improve comfort. It is advisory:
it never opens windows, drives shutters or changes a thermostat. Installation
and everyday use are in the [user guide](user-guide.md); the internal design is
in the [architecture](ARCHITECTURE.md) and the [decision model](decision-model.md).

## What it reads

| Source | Used for |
|---|---|
| A `weather` entity (required) | Outdoor temperature, humidity, pressure, wind, gust and condition; hourly forecast through `weather.get_forecasts`. |
| Per-room temperature and humidity sensors | Indoor state. |
| Per-room window or door contacts (optional, several allowed) | The observed opening state. Each contact can be inverted. |
| Per-room CO₂ sensor, or one global CO₂ sensor (optional) | Air-quality section. A room's own sensor wins over the global one. |
| Outdoor overrides (optional) | Independent sensors for outdoor temperature, humidity and wind instead of the weather entity. |

Units are read from each entity's `unit_of_measurement` and converted. Missing or
unrecognised units must be chosen in the **Sensor units** step. Values are
checked against plausible ranges and freshness limits before they are used (see
[evidence and freshness](decision-model.md#evidence-and-freshness)).

## Configuration

Everything is configured in the UI; no YAML is needed.

- **Config flow** — first setup: weather entity, comfort temperature and
  humidity, units, climate-adaptive option, notification targets, optional first
  rooms.
- **Options flow** — later changes, grouped into Comfort, Notifications,
  Outdoor overrides, Units and Rooms. Each room is added, edited or removed
  independently; removal asks for confirmation.
- **Controls on the devices** — switches, numbers and time entities mirror the
  most common settings (master enable, notifications, quiet hours, comfort
  temperature and humidity, stability window, per-room overrides).

Every configuration save reloads the config entry, so entities always reflect
the saved settings and no removed source can linger. A config-entry migration
(current version **8**) upgrades older entries and removes the obsolete
runtime state that used to be stored in the entry.

### Settings that shape decisions

| Setting | Effect |
|---|---|
| Comfort temperature / humidity | Global target; rooms can override each. |
| Climate-adaptive comfort | Shifts the target with outdoor conditions (±2 °C, 18–26 °C). |
| Minimum score | Smallest benefit that justifies advice (default 0.35). |
| CO₂ threshold | Level at which the air-quality section advises ventilating (default 1000 ppm). |
| Room action hold / lockout | Per-room stabilizer timing (defaults 5 / 30 min). |
| Stability window, cooldown, quiet hours, safety during quiet hours | Notification delivery only; see [notifications](notifications.md). |

## Devices and entities

One **global device** and one **device per room**. Entity IDs are technical and
English, independent of the interface language; labels follow the Home
Assistant language.

### Per room

| Entity | Meaning |
|---|---|
| Recommendation | The **active** advice: `open`, `ventilate`, `close` or `none`. Attributes carry reason, score, urgency, opening state and evidence. |
| Recommendation score / reason | Strength (0–1) and a localised explanation. |
| Air quality - Recommendation / Reason | The separate air-quality advice (`ventilate` or `none`, driven by CO₂ and moisture; see the [decision model](decision-model.md#air-quality)) and its localised explanation. Attributes: reason, score, since. |
| Ventilation score | Benefit of a short ventilation. |
| Calculated recommendation (diagnostic) | The **desired** advice before the stabilizer; useful to see a held change. |
| Window state | `open`, `closed`, `unknown` or `not_configured`. Attributes: `since`, `reason`, `pending`. |
| Airing | `idle`, `advised`, `spontaneous` or `overdue`. Attributes: `started_at`, `planned_end`, `kind`. |
| Recommendation active (binary) | On when the room has actionable advice. |
| Indoor and outdoor measurements | Temperature, humidity, CO₂, wind, calculated absolute humidity, humidity ratio, vapour pressure, indoor/outdoor moisture difference, moisture exchange direction, perceived temperatures, suggested comfort temperature. |
| Enable and override controls | Room enable; temperature and humidity override switches and numbers. |

### Global

| Entity | Meaning |
|---|---|
| Recommendation, score, reason | The most urgent advice across the comfort and air-quality sections of all rooms: safety first, then highest score. |
| Calculated recommendation (diagnostic) | Desired advice of the best room. |
| Data health (diagnostic) | `ok`, `degraded`, `hazard` or `unknown`. Attributes list the safety verdict, evidence issues per signal, and the next engine deadline. |
| Outdoor and weather sensors | Weather condition, forecast temperature, pressure, wind, gust and the calculated moisture values. |
| Notification state | Binary sensors for notifications allowed, quiet hours and cooldown. |
| Controls | Master enable, notification enable, quiet hours and times, automatic comfort, comfort targets, stability window, **Receive recommendation now**. |
| Debug buttons | Per-room forced open/close notices, only when Debug mode is on. |

A room whose input is invalid stays visible as `unavailable`; it does not
disappear. All attributes are looked up by room id, never by position.

## Runtime behaviour

- **Event-driven.** There is no polling interval. State changes are processed
  immediately and in order; a 60 s heartbeat and a single deadline timer cover
  time-based changes such as an advised airing ending or a sensor going stale.
- **Master enable** disables all advice; **notification enable** disables
  delivery only. Quiet hours and cooldown also affect delivery only.
- **Restart.** Window and sensor state is re-read from Home Assistant. Hysteresis
  memory, the running airing session and notification markers are restored from
  the integration's storage (`Store`, `ventwise.<entry_id>`). A restored airing
  session is discarded unless the window is still open at about the same moment.
- **Failures** (unavailable sensors, stale data, a missing forecast, a failing
  notifier) are shown in *Data health* and the log. They degrade advice towards
  `none`; they never fabricate values.

## Notifications

See [notifications](notifications.md) for the delivery rules.

## Translations

Native translations exist for `de`, `en`, `es`, `fr`, `it`, `ru` and
`zh-Hans`, covering the config and options flows, entities, states and
notification text. English is the fallback. Entity names are resolved when an
entity is first registered; after changing the server language, reload or
recreate the entities to refresh stored names.
Run `python scripts/check_localization.py --strict` after touching any
user-facing string.

## Core / integration boundary

| Core (`ventwise_core`) | Integration |
|---|---|
| State, evidence, safety, comfort, stabilizer | Config flow, entities, units, scheduling |
| Pure, deterministic, no I/O | Home Assistant APIs, storage, notifications |

The integration contains no decision logic. See the
[architecture](ARCHITECTURE.md).
