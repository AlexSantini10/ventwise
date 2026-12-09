# Decision model

This document specifies how VentWise turns observations into advice. It is the
contract implemented by `src/ventwise_core/` and exercised by
`tests/unit/test_state_engine.py`. For how the pieces are wired into Home
Assistant, see the [architecture](ARCHITECTURE.md).

## Configuration surface

The engine exposes more parameters than the integration lets users change. In
Home Assistant the user controls the comfort temperature and humidity, the
climate-adaptive option, per-room overrides, the minimum benefit (the 0.35
selection threshold above, shown as the minimum score), the CO₂ threshold, and
per-room lockout and hold. Everything else uses the defaults in
`ventwise_core/constants.py`. The [replay CLI](replay-cli.md) can set any
engine parameter.

## Overview

VentWise keeps two things strictly apart:

- **Physical state** — what is true in the home: which windows are open, since
  when, and whether an advised airing is running. It is derived **only from
  observations**.
- **Advice** — what VentWise suggests: `open`, `ventilate`, `close` or `none`.
  It is derived from the physical state, the evidence and the comfort model.

Each room is evaluated independently. Per step and per room the engine produces
two pieces of advice:

| Name | Meaning |
|---|---|
| `desired` | What the policy wants right now, before hysteresis. |
| `active` | What is actually advised after the stabilizer. Entities and notifications use this one. |

```
observations ─► physical state ─┐
evidence ───────────────────────┼─► safety ─► airing ─► comfort ─► desired ─► stabilizer ─► active
config ─────────────────────────┘      │
                                       └─► air quality (CO₂, moisture) ─► air advice
```

Each room therefore has two sections of advice that never merge: **comfort**
(`desired` / `active`) and **air quality** (`air`, described below). The air
section only feeds back into comfort to keep an open window open.

Actions:

| Action | Meaning |
|---|---|
| `open` | Open the window and leave it open. |
| `ventilate` | Open briefly (default 10 minutes), then close. |
| `close` | Close the window. |
| `none` | No advice; the reason says why. |

Urgency is `comfort` or `safety`. Safety advice is immediate and bypasses every
delay.

## Evidence and freshness

A raw reading is trusted only after `evidence.evaluate` accepts it. Each reading
carries `observed_at` (last value change) and `reported_at` (last confirmation
from the source); **freshness uses the later of the two**, so a stable sensor
that keeps reporting is fresh and a silent one is not.

A reading is rejected with a named status:

| Status | Cause |
|---|---|
| `missing` | The signal is not configured. Not an error. |
| `unavailable` | The source is unavailable/unknown or has no value. |
| `stale` | Older than the signal's maximum age. |
| `future` | Timestamped more than 60 s in the future. |
| `invalid` | Not a finite number, or outside the plausible range. |

Maximum age and plausible range per signal:

| Signal | Max age | Plausible range |
|---|---|---|
| Indoor temperature / humidity | 2 h | −90…70 °C / 0…100 % |
| CO₂ | 30 min | 0…100 000 ppm |
| Outdoor temperature / humidity | 3 h | −90…70 °C / 0…100 % |
| Outdoor pressure | 3 h | 300…1100 hPa |
| Wind / gust | 1 h | 0…150 m/s |
| Weather condition | 3 h | non-empty text |
| Forecast | 75 min from fetch | — |
| Window contacts | no limit; availability only | — |

Every usable reading also reports when it will expire. That instant feeds the
engine's `next_deadline`, so expiry changes the decision even when no event
arrives.

Evidence problems are listed in the decision's `issues` as
`<signal>:<status>`; they never fabricate a value. A source that is up but does
not provide an optional signal (for example a weather entity without a
pressure attribute) clears that signal: it is `missing`, not `unavailable`, and
raises no issue.

## Window opening

### Per-room aggregation

Each configured contact reports `open`, `closed` or `unknown`; inversion is
applied before the engine sees it. The room aggregate is:

| Contacts | Aggregate | Reason |
|---|---|---|
| Any contact open | `open` | `contact_open` |
| Every contact closed | `closed` | `all_closed` |
| All unknown | `unknown` | `contact_unavailable` |
| Some closed, some unknown, none open | `unknown` | `contact_partial` |
| No contacts configured | `unknown` | `no_contacts` |
| No contact reported yet | `unknown` | `no_data` |

One open contact is sufficient proof that the room is open, even when others
are unavailable. Closed requires proof from **every** contact.

### Settle window

An aggregate that differs from the committed opening is not committed at once.
It becomes *pending* and is committed only if it is still the aggregate after
`settle_seconds` (default 5 s). A flip that reverts inside the window — contact
bounce, or a Zigbee open → closed → open burst — produces no transition. Only
the committed opening influences decisions. The first aggregate ever observed
is committed immediately, so startup is not delayed.

The committed state carries `since` (when the transition was committed) and
`reason`.

## Airing sessions

An airing session records that a window is open *and why*.

- **Start**: when the committed opening changes to `open` and no session exists.
  - `advised` if the active advice at that moment was `open` or `ventilate`;
  - `spontaneous` otherwise (the user opened it on their own).
  - An advised `ventilate` session has a **planned end** of
    `since + ventilate_minutes` (default 10). `open` and spontaneous sessions
    have none.
- **End**: when the committed opening changes to `closed`.
- **While `unknown`**: the session is kept; its planned end still applies.

When `now ≥ planned_end` and the room is still open, the policy emits
`close` with reason `airing_complete`. That advice is immediate: it skips the
stabilizer and the notification stability delay and cooldown.

A running ventilation session also changes how closing is scored: the window is
assumed to exchange only a quarter of the air it would if left open
(`open_factor = 0.25`), so the policy does not nag to close a brief airing that
is still doing its job.

## Safety

Safety is a **veto, not a score**. It is assessed once per step for the whole
home and has three outcomes.

| Verdict | Meaning | Effect |
|---|---|---|
| `hazard` | A verified hazard exists now or in the forecast. | Close an open or unknown window immediately. Never advise opening. |
| `unverified` | Configured safety evidence is missing, stale or invalid. | No new opening is advised. An open window is *not* closed on absence of evidence alone. |
| `safe` | Evidence is present and shows no hazard. | Comfort rules apply. |

**Hazards** (checked in this order):

1. Current condition contains a severe token: `thunder`, `lightning`, `storm`,
   `hail`, `tornado`, `hurricane`, `blizzard` → `severe_weather`.
2. Current wind ≥ 12 m/s or gust ≥ 15 m/s → `unsafe_wind`.
3. Forecast, looking ahead 2 h (an entry counts while its hour is not over):
   - condition contains a severe token or `rain` / `pouring` → `forecast_weather`;
   - precipitation probability ≥ 60 % → `forecast_precipitation`;
   - wind ≥ 12 m/s or gust ≥ 15 m/s → `forecast_wind`.

Current rain alone does not trigger a hazard; the forecast rule is deliberately
more cautious than the present-conditions rule because it is meant to warn
before the weather changes.

**Unverified** applies when a weather or wind source is configured and:

- the weather, wind and gust evidence is bad, or none of the three is usable
  (`safety_unverified`); or
- there is no usable forecast: none fetched, older than 75 min, or no entry in
  the lookahead window (`forecast_uncertain`).

The wind, gust and precipitation limits are engine parameters. The Home
Assistant integration runs them at the defaults above; it is not user-tunable
there. The forecast is only required when a weather or wind source is
configured at all.

Wind and gust are compared on separate axes. Precipitation probability and wind
speed are never compared with each other.

### Safety result per room

| Opening | Verdict `hazard` | Verdict `unverified` |
|---|---|---|
| `open` | `close` (safety, immediate) | `close` is the only comfort candidate |
| `unknown` (contact failed **or** no contacts) | `close` (safety, immediate) — "make sure it is closed" | no candidate; reason is the unverified reason |
| `closed` | `none` / `window_closed` | no candidate; reason is the unverified reason |

A failed contact or a room without contacts therefore cannot hide a safety
close.

## Comfort

If safety allows it, the policy compares candidate actions by **net benefit**.

### Candidates follow from the observed baseline

| Observed opening | Candidates |
|---|---|
| `closed` | `open`, `ventilate` |
| `open` | `close` |
| `unknown` with `no_contacts` | `open`, `ventilate` (the window state cannot be known and no airing session can start, so comfort never advises `close`; a safety hazard still closes) |
| `unknown` for any other reason | none; reason `verify_window` |

Advice that is already satisfied cannot be produced, because it is never a
candidate. Comfort additionally requires usable indoor **and** outdoor
temperature; otherwise the result is `none` / `insufficient_evidence`.

### Targets

The target temperature is, in order: the room override; the climate-adaptive
suggestion when automatic comfort is enabled; the global target. The adaptive
suggestion shifts the global target by a quarter of the outdoor perceived
temperature's distance from 20 °C, limited to ±2 °C and to 18…26 °C. The target
humidity is the room override or the global value (default 50 %).

### Perceived temperature

Comfort is judged on perceived temperature, not raw temperature:

```
perceived = T + clamp(0.08 · (vapour_pressure(T, RH) − vapour_pressure(target_T, target_RH)), −3, +3)
```

without humidity it equals the raw temperature. It is a deliberately modest
heuristic, not a certified heat-index or PMV.

### Exchange model

Opening is modelled as uniform mixing of indoor and outdoor air with exchange
fraction `f`: `1.0` for `open`, `0.25` for `ventilate` and for a window that is
only being aired briefly. After exchange the temperature is
`T_in + (T_out − T_in)·f` and the absolute humidity is mixed the same way. The
estimate is directional, not a forecast.

### Objectives

For an exchange fraction `f`:

- **Thermal gain** = `d(indoor) − d(after f)`, where
  `d(x) = max(0, |x − target_perceived| − band)` and `band` is the comfort band
  (default 1 °C). When the room starts outside the band and the exchange would
  carry it across the target to the *opposite* side, that remaining distance
  is weighted ×2 (overshoot penalty), so a brief ventilation can beat fully
  opening, and freezing air no longer "cools" a room that is only a little too
  warm (or hot air "warms" one that is a little too cool). The extra weight
  fades out smoothly as the exchange's humidity gain grows from 0.10 (no
  relief) to 0.30 (full relief), since a substantial moisture benefit is then
  the real reason to ventilate; a marginal one does not excuse the overshoot. There is no absolute outdoor
  temperature limit.
- **Humidity gain** = `e(indoor RH) − e(RH after f)`. The error `e` is
  asymmetric: below the target it is `0.5 · max(0, target_RH − rh − 10) / 10`
  (dry air is a comfort matter and counts half); above it is
  `(max(0, rh − target_RH − 10) + 2 · max(0, rh − 65)) / 10`, so humid air
  counts in full and, above the 65 % mould-risk threshold, three times as much.
  The gain is ignored when the absolute
  humidity difference is within 0.1 g/m³. The relative humidity after exchange
  is recomputed from the absolute humidity mixed as above, at the temperature
  the room settles at: `max(mixed temperature, min(indoor, target))`. Heating
  and the building mass bring the room back towards the comfort target (never
  above where it started), and the cooling itself is already charged by the
  thermal gain, so it is not counted a second time. Cold, dry outdoor air
  therefore dries a humid room instead of looking humidifying, and moister
  or equally moist air outdoors still does not.
- **Net gain(f)** = thermal gain + humidity gain.

Benefits per action:

| Action | Benefit |
|---|---|
| `open` | `net(1.0)`, scaled by wind when positive |
| `ventilate` | `net(0.25)` |
| `close` | `−net(open_factor)` — what is forfeited by closing |

**Wind modifier** on `open`: up to 4 m/s the benefit is multiplied by
`1 + 0.02 · wind` (a breeze helps); between 4 and 12 m/s it is multiplied by
`1 − smoothstep(wind, 4, 12)`, fading to zero. The wind used is the larger of
wind and gust.

### Selection

1. Rank candidates by benefit (ties broken in the order open, ventilate, close).
2. If the best benefit is below **0.35** → `none` / `insufficient_benefit`.
3. If the runner-up is within **0.05** of the best → `none` / `tied_benefit`.
4. Otherwise the best candidate wins. Its reason is `comfort_<action>`. The advice
   *score* is `min(1, benefit)`.

### Worked example

Bedroom 28 °C / 55 % RH, outside 18 °C / 45 % RH, wind 2 m/s, target
22 °C / 50 %, window closed:

| Candidate | Benefit |
|---|---|
| `open` | −1.46 |
| `ventilate` | 2.73 |

Perceived temperatures are 28.6 °C indoors, 17.7 °C outdoors, 22.0 °C target.
Opening fully would overshoot the target on the cold side, so the brief
exchange wins by more than the 0.05 margin: advice `ventilate`, reason
`comfort_ventilate`, score 1.0. If the user opens the window, an `advised`
session starts with a planned end 10 minutes later; at that instant the advice
becomes `close` / `airing_complete`.

Slightly warm room in winter: 22.8 °C / 51.8 % indoors, 3.1 °C / 86 %
outdoors, target 20 °C / 50 %. Indoors is 2.0 °C beyond the band; a brief
exchange would leave it 1.1 °C beyond the band on the cold side, charged ×2,
and the humidity gain is about 0. `ventilate` scores −0.12, so the advice is
`none` / `insufficient_benefit` (before the overshoot penalty it scored 0.95).

Merely dry room: 22.7 °C / 38 % indoors, 5.9 °C / 84 % outdoors, target
20 °C / 50 %. The brief exchange leaves the room 0.65 °C beyond the band on the
cold side, charged ×2. Its humidity gain is only +0.10 (dryness counts half and
the room settles at 20 °C), too small to relieve the penalty, so `ventilate`
scores +0.41 (it used to score 0.99): a weak advice, just above the 0.35
minimum. At 30 % indoors the advice is `none`.

Humid winter room, brief ventilation (room without contacts): 22.1 °C / 68 %
indoors (13.3 g/m³), 3.3 °C / 88 % outdoors (5.3 g/m³), target 20 °C / 50 %.
The thermal gain of `ventilate` is +0.31, the humidity gain +0.78 (68 % → 65 %
at the settled 20 °C, with the part above the 65 % mould threshold counted
triple), net 1.09: advice `ventilate`. Opening fully is
−30.6, so it is never advised, and without contacts `close` is not a
candidate.

## Air quality

CO₂ and moisture are judged apart from comfort. The section answers "does this
room need fresh air?" with its own advice (`air`: `ventilate` or `none`), reason
and score, independent of whether outside is more comfortable. Comfort keeps its
own humidity objective above; CO₂ is not part of comfort.

The safety verdict applies first: with a hazard or unverified weather evidence
the section never advises opening (the need is kept and resumes when the weather
allows). An unknown window state other than "no contacts" gives `verify_window`.

### Needs

A need is *latched* with hysteresis so it does not flap around its limit.

| Reason | Starts when | Ends when |
|---|---|---|
| `co2_ventilation` | The room's CO₂ is enabled, fresh and ≥ the threshold (default 1000 ppm). Needs no temperature evidence. | CO₂ < 90 % of the threshold. |
| `humidity_surge` | Indoor RH ≥ 55 % and the indoor absolute humidity rose ≥ 2 g/m³ within 15 minutes, while the outdoor air is drier. | Indoor RH < 55 % or the outdoor air is no longer drier. |
| `humidity_high` | Indoor RH ≥ 65 %, while the outdoor air is drier. | Indoor RH < 60 % or the outdoor air is no longer drier. |

"Outdoor air is drier" means the outdoor absolute humidity is at least 1 g/m³
below the indoor one, so moisture is only advised out into drier air. The rise
uses the absolute humidity (not RH) because a rapid moisture source
also raises the temperature. The cause (shower, cooking, ...) is never assumed. The engine keeps the last 30 minutes of samples per room; they are
not persisted and rebuild within minutes after a restart.

When several needs are active the first of `co2_ventilation`, `humidity_surge`,
`humidity_high` names the advice. The score runs from 0.5 just over the limit to
1.0 far over it (CO₂: +100 % of the threshold; humidity: +20 points of RH; surge:
+4 g/m³ beyond the limit).

### Open window

While the window is open and a need persists, the airing is extended: comfort
does not advise `close` (reason `air_need_pending`) and an advised airing does
not end with `airing_complete`. The extension is bounded to 30 minutes from
when the window opened; after that the air section reports
`air_extension_limit` and the normal close advice resumes. If the need ends
earlier, normal closing resumes at once.

A room without contacts can receive air advice (the window state is unknown, so
the extension rules do not apply). The home reports the room with the strongest
need as `best_air_room_id`.

## Stabilizer

The stabilizer sits between `desired` and `active` and exists to stop
flip-flopping, **per room**. A room's memory is its last accepted action and
when, plus any pending reversal.

| Situation | Result |
|---|---|
| Desire is `immediate` (safety, `airing_complete`) | Active at once; bypasses everything below. |
| Desire is `none` | Active is `none`; any pending change is cleared. |
| Desire equals the current active advice | Stays active. |
| First advice, or same direction as the last (open ↔ ventilate) | Active at once. |
| A reversal (open/ventilate ↔ close) within `lockout` (30 min) of the last accepted action | Held back: active is `none`, reason `action_lockout`. |
| A reversal after the lockout | Must persist for `hold` (5 min): active is `none`, reason `action_hold`, until then. |

A **physical transition** (a committed change between `open` and `closed`)
clears the lockout and pending state: observing the window actually change is
evidence, not a flip-flop, so the next honest decision is not artificially held.
`desired` is always visible alongside `active`, so a held change can be
inspected.

Lockout and hold durations are per room (`lockout_seconds`, `hold_seconds`,
configured in the integration as the room's action lockout and change hold
minutes). Their ends are reported through `next_deadline`.

## Best room

The home-level recommendation is the room with an active advice, preferring
safety urgency, then the highest score, then the room id for determinism.

## Outputs

Per room, `RoomDecision` contains: committed opening (`state`, `since`,
`reason`), the airing session, `desired` and `active` advice, metrics
(perceived temperatures, suggested temperature, moisture delta, per-action
scores), evidence `issues`, a human-readable `trace`, and the `air` advice of
the air-quality section.

For the home: the safety verdict and reason, the best room, the room with the
strongest air-quality need, `next_deadline` and home-wide `issues`.

## Reason codes

| Reason | Meaning |
|---|---|
| `comfort_open`, `comfort_ventilate`, `comfort_close` | Comfort benefit selected that action. |
| `co2_ventilation`, `humidity_high`, `humidity_surge` | Air-quality need that selected `ventilate` (air section only). |
| `air_ok` | No air-quality need (air section). |
| `air_need_pending` | Comfort holds back `close` because an air-quality need keeps the open window open. |
| `air_extension_limit` | The 30 minute extension of an open window is over (air section). |
| `airing_complete` | An advised ventilation reached its planned end. |
| `severe_weather`, `unsafe_wind` | Current hazard. |
| `forecast_weather`, `forecast_precipitation`, `forecast_wind` | Forecast hazard within 2 h. |
| `safety_unverified`, `forecast_uncertain` | Safety evidence missing or stale; openings blocked. |
| `window_closed` | Hazard present, window already closed; nothing to do. |
| `insufficient_evidence` | Indoor or outdoor temperature unusable. |
| `insufficient_benefit` | Best candidate below the 0.35 threshold. |
| `tied_benefit` | Best two candidates within the 0.05 margin. |
| `verify_window` | Opening unknown (contacts failed); cannot advise. |
| `action_lockout`, `action_hold` | A reversal is being held by the stabilizer. |
| `disabled` | The integration is switched off (adapter-level). |

## Invariants

- The engine never reads a clock or performs I/O; identical inputs give
  identical outputs.
- Observed physical state is never modified by advice.
- A safety hazard with an open or unknown window always yields an immediate
  `close`, regardless of contact health, hysteresis or comfort.
- A window already in the advised state is never advised again.
- Missing or untrusted data never produces a made-up value; it produces a
  named `issue` and, at worst, `none`.
- `next_deadline` is always in the future and is the earliest instant at which
  the output can change without a new event.

## Known limits

- Exchange estimates assume uniform mixing and ignore wind direction, room
  volume, thermal mass and radiation.
- The 18 °C and 26 °C limits only bound the adaptive *suggestion*; they are
  not applied to a user-chosen target.
- A room without contacts cannot know whether a window is open, so it may
  repeat advice the user has already followed.
- Safety evidence is only as good as the configured weather source.
