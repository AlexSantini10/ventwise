# Replay CLI

`ventwise_core` is dependency-free and has no clock, so any scenario can be
replayed offline: feed it timestamped events and read back every decision. This
is how behaviour is explained, reproduced and regression-tested without Home
Assistant, Docker or a database.

```powershell
$env:PYTHONPATH = "src"
python -m ventwise_core scenario.json
Get-Content scenario.json | python -m ventwise_core
```

```bash
PYTHONPATH=src python -m ventwise_core scenario.json
```

## Script format

```json
{
  "config": {
    "ventilate_minutes": 10,
    "settle_seconds": 5,
    "rooms": [{"room_id": "bed", "name": "Bedroom", "contact_ids": ["window"]}]
  },
  "steps": [
    {"at": "2026-01-01T10:00:00+00:00", "events": [ ... ]}
  ]
}
```

- `config` takes any `EngineConfig` field (see `src/ventwise_core/config.py`);
  `rooms` takes `RoomSettings` fields.
- Each step has an ISO-8601 `at` — the engine's `now` for that step — and a list
  of `events`. A step with no events is a pure tick: time advances and deadlines
  fire.

Events:

| `type` | Fields |
|---|---|
| `reading` | `signal`, `value`, optional `room_id` (omit for outdoor), `available` (default true), `observed_at`, `reported_at` |
| `contact` | `room_id`, `contact_id`, `is_open` |
| `forecast` | `entries`: list of `{at, condition, precipitation_probability, wind_speed_m_s, wind_gust_m_s}` |
| `tick` | — |

Signals: `indoor.temperature`, `indoor.humidity`, `indoor.co2`,
`outdoor.temperature`, `outdoor.humidity`, `outdoor.pressure`, `outdoor.wind`,
`outdoor.gust`, `outdoor.weather`.

## Output

One JSON line, an array with an entry per step:

```json
{"at": "...", "safety": "safe", "best_room": "bed", "next_deadline": "...",
 "rooms": {"bed": {"opening": "closed", "desired": "ventilate", "active": "ventilate",
                   "reason": "comfort_ventilate", "desired_reason": "comfort_ventilate",
                   "session": null,
                   "air": "none", "air_reason": "air_ok"}}}
```

Keys are sorted, so output is stable and diff-friendly. `session` is `advised`,
`spontaneous` or `null`.

## Example: an advised ventilation that overstays

Closed bedroom at 28 °C / 55 %, outside 18 °C / 45 %, the window then opened and
left open:

1. 10:00:00 — the first step feeds the contact (closed), the readings and a
   forecast; the room is advised `ventilate`.
2. 10:01:00 — the contact opens; the opening is still `closed` (settle window).
3. 10:01:06 — the opening is committed `open` and an `advised` session starts
   with a planned end at 10:11:00.
4. 10:11:10 — the advice is `close`, reason `airing_complete`.

See [decision model](decision-model.md) for the rules behind each step.
