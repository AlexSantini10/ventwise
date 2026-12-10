# Docker Test Lab

The Docker Test Lab is a local, isolated Home Assistant for trying VentWise by
hand, with no real sensors, devices or automations. It always installs the ZIP
built from the current checkout, so what you test is what users would install.

> [!IMPORTANT]
> The Lab never reads or changes your real Home Assistant profile. It has its own
> persistent profile on the local machine; `reset` deletes only that profile.

> [!NOTE]
> Since v0.20.0-beta.1 the Lab provisioning and presets follow the event-driven
> engine. The automated layers in [Testing](testing.md) remain the release gate;
> the Lab is for manual and visual checks.

## Prerequisites

- Docker Desktop (or Docker Engine) running: check with `docker info`;
- Python in the terminal;
- a checkout of the repository.

```powershell
python scripts/ha-local-docker-test.py up
```

The first start pulls the Home Assistant image if needed, builds
`ventwise-lab.zip`, installs it in the Lab profile (with the vendored core) and
starts Home Assistant at <http://localhost:8123>. The Lab server language is set
before VentWise entities are created, because Home Assistant stores the
translated entity name at first registration; after changing the language use
`reset` then `up`.

## First sign-in

A new profile has no users. Open the URL, complete onboarding and create a local
user. The profile persists across `down` and `restart`.

## Headless dashboard checks

Headless checks must use a dedicated Chrome profile, never a personal one.
Bootstrap it once, complete the local Home Assistant login manually in the
opened browser, close the window, then verify the session before every check:

```powershell
python scripts/ha-headless-browser.py bootstrap
python scripts/ha-headless-browser.py check
```

The profile is stored outside the repository under
`%LOCALAPPDATA%\VentWise-HA-Headless-Chrome`; the helper never stores or logs
credentials and exits non-zero if the Lab redirects to the authorization page.
Use `VENTWISE_HEADLESS_PROFILE` only for an equivalent dedicated profile outside
the repository. If `check` reports the profile in use, close the dedicated
Chrome window completely and retry.

With a valid session, run every preset or a selection against a running Lab:

```powershell
python scripts/ha-headless-dashboard-test.py
python scripts/ha-headless-dashboard-test.py --preset open --preset forecast-close
```

For each preset it prints the expected and actual **active** recommendation of
*Camera test*, the desired advice before the stabilizer, the reason, the window
state and the airing state, and exits non-zero if any preset fails. The airing
timeout after ten minutes is not part of the smoke check.

## What the Lab provides

Adjustable helpers and two ready-made VentWise entries:

- **VentWise Test Lab**: rooms *Camera test* (two window contacts) and *Living
  room* (one contact), with notifications to an isolated Lab device.
- **VentWise Units Lab**: Kelvin, ratio and km/h sources to check unit
  conversion.

Helpers: indoor temperature, humidity and CO₂ for both rooms; outdoor
temperature, humidity, wind and gust; a **weather condition** and a separate
**forecast condition** selector (`sunny`, `rainy`, `lightning-rainy`);
`weather.ventwise_test_weather`, which reads them; and window contacts as helpers
with derived binary sensors.

The Test Lab dashboard has preset buttons, window toggles, controls, per-room
result cards (recommendation, score, reason, window state, airing, desired
advice before the stabilizer, active flag), a *Data health* card and an engine
output block with scores, evidence issues and the decision trace.

The Test Lab entry sets each room's action lockout and hold to 0 minutes so
presets that follow each other within seconds are not held back. The
stabilizer's real timing is covered by the unit tests; to see it, set the room's
lockout and hold in the integration options.

Press **Receive recommendation now** after a preset to get an immediate
persistent notification with the current result.

### Presets

Each preset sets a complete scenario. Expected values are the **active**
recommendation of *Camera test* (the headless check asserts them).

| Preset | Scenario | Expected |
|---|---|---|
| Reset neutral | Everything at target, windows closed, sunny | `none` |
| Open recommendation | Bedroom 28 °C / 55 %, outside 18 °C / 45 % | `ventilate` (brief airing beats a full opening) |
| Humidity exchange | Rooms 24 °C / 75 %, outside 20 °C / 35 % | `open` or `ventilate` |
| CO2 influence / threshold | Bedroom CO₂ 1800 / 1000 ppm | air-quality advice `ventilate` (`co2_ventilation`); the comfort advice is unaffected |
| Weather / wind / gust block | Thunderstorm, 15 m/s wind or gust; windows closed | `none` (`window_closed`); *Data health* `hazard` |
| Urgent close | Thunderstorm, strong wind, bedroom window open | `close`, urgency `safety` |
| Multi-room split | Bedroom 28 °C, living room 18 °C, outside 22 °C | independent advice per room |
| Close recommendation | Window opened first (spontaneous airing), then bedroom 20 °C and outside 30 °C | `close` (`comfort_close`) |
| Ventilate recommendation | Bedroom 25 °C, outside 18 °C | `ventilate` |
| Winter symmetry | Bedroom 16 °C, outside 22 °C | `open` |
| Marginal benefit | Bedroom 22.3 °C, outside 22 °C | `none` (`insufficient_benefit`) |
| Window already open | Open scenario with one contact open | `none`; window state `open` |
| Multiple contacts | Open scenario with both contacts open | `none`; window state `open` |
| Advised airing | Advises a brief ventilation, then opens the window | airing `advised`; after 10 minutes advice `close` (`airing_complete`) |
| Forecast safety | Safe now, thunderstorm forecast, windows closed | `none`; *Data health* `hazard` (`forecast_weather`) |
| Forecast urgent close | Safe now, thunderstorm forecast, window open | `close` (`forecast_weather`) |

Because the forecast is read at most every 30 minutes, the two forecast presets
reload the VentWise entry so the new forecast is read immediately.

### Scenarios worth running by hand

| Scenario | Expected |
|---|---|
| Open one bedroom contact after an advice | The room becomes `open` after about 5 s; an `advised` session starts if the advice was open or ventilate. |
| Toggle a contact quickly | The window state follows real transitions only; a flip that reverts within 5 s is ignored. |
| Both bedroom contacts open, close one | The room stays `open` until every contact is closed. |
| Make a sensor unavailable | *Data health* turns `degraded` and the room's advice falls back towards `none`. |

## Commands

| Command | Effect |
|---|---|
| `python scripts/ha-local-docker-test.py up` | Build the ZIP from the checkout, install it and start the Lab. |
| `... restart` | Rebuild and reinstall the ZIP, recreate the container, keep the profile. |
| `... down` | Stop and remove the container; keep profile, user and data. |
| `... logs` | Stream the container log; stop with `Ctrl+C`. |
| `... reset` | Stop the Lab and delete its local profile, user and data. |

Use another port or image with `up --port 8124` or
`up --image ghcr.io/home-assistant/home-assistant:stable`.

## After changing code

Run `restart`. It rebuilds `ventwise-lab.zip`, replaces only
`custom_components/ventwise` in the Lab profile, checks that the installed
version matches the ZIP, and keeps the profile and user. Use `reset` then `up`
to test a first installation, a config-entry migration or new entity IDs. If the
log says the Lab entry is newer than the integration supports, the profile holds
data from an incompatible baseline: `reset`, then `up`.

## Entity IDs

IDs are deterministic and English; only labels follow the language. Examples:
`button.ventwise_test_lab_request_recommendation`,
`sensor.camera_test_recommendation`, `sensor.camera_test_window_state`,
`sensor.camera_test_airing`.

## Where the data lives

`%LOCALAPPDATA%\VentWise-HA-Test` on Windows, `~/.ventwise-ha-test` elsewhere.
Never edit `.storage` by hand; use the commands above or the Home Assistant UI.

## Troubleshooting

| Problem | Fix |
|---|---|
| Docker does not start | Start Docker Desktop; check `docker info`. |
| Port 8123 is busy | `up --port 8124`. |
| Changes are not visible | Run `restart`. |
| `Entity not found` after ID changes | `reset`, `up`, redo onboarding. |
| The Lab does not finish starting | Read `... logs`. |

The Lab is for manual, visual checks. It does not replace CI; the unit,
integration and system layers must pass before a release (see [Testing](testing.md)
and the [development workflow](development.md)).
