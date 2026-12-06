# Docker Test Lab

The Docker Test Lab is a local, isolated Home Assistant for trying VentWise by
hand, with no real sensors, devices or automations. It always installs the ZIP
built from the current checkout, so what you test is what users would install.

> [!IMPORTANT]
> The Lab never reads or changes your real Home Assistant profile. It has its own
> persistent profile on the local machine; `reset` deletes only that profile.

> [!WARNING]
> **Known gap in v0.20.0-beta.1.** The Lab provisioning and the headless
> dashboard check (`scripts/ha-local-docker-test.py`,
> `scripts/ha-headless-dashboard-test.py`) have not yet been updated for the
> event-driven engine. They still reference removed entities such as
> `sensor.camera_test_core_recommendation` and the `core_engine_room` entry, and
> lack presets for `airing_complete` and forecast safety. Treat their results as
> unreliable until they are aligned. The automated layers in
> [Testing](testing.md) are the release gate.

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

## What the Lab provides

Adjustable helpers and a ready-made two-room VentWise entry:

- indoor temperature, humidity and CO₂ helpers for a bedroom and a living room;
- outdoor temperature, humidity and wind helpers, and a weather-condition
  selector (`sunny`, `rainy`, `thunderstorm`);
- `weather.ventwise_test_weather`, which reads the outdoor helpers;
- window contacts: one in the living room and two in the bedroom, as helpers
  with derived binary sensors;
- the **VentWise Test Lab** dashboard with presets, window toggles, controls and
  per-room result cards, and a **VentWise Units Lab** entry that feeds Kelvin,
  ratio and km/h sources to check unit conversion.

Use the **Receive recommendation now** button after changing helpers to get an
immediate persistent notification with the current result.

### Scenarios worth running by hand

| Scenario | Expected |
|---|---|
| Bedroom warmer than outside, windows closed | An opening or ventilation advice. |
| Then open one bedroom contact | The room becomes `open` after about 5 s; no new opening advice; an `advised` airing session starts if the advice was open or ventilate. |
| Leave a ventilation window open for 10 minutes | Advice becomes `close` (`airing_complete`). |
| Toggle a contact quickly | The window state follows real transitions only; a flip that reverts within 5 s is ignored. |
| Both bedroom contacts open, close one | The room stays `open` until every contact is closed. |
| Thunderstorm or strong wind with a window open | Immediate urgent close, regardless of hysteresis. |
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
