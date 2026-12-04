# Testing

## Source of Truth

The test suite is the main safety net for the project. It should evolve with
the core engine and the Home Assistant runtime layer.

## What Must Be Verified

### Functional behavior

- open recommendation when outside is clearly more comfortable
- close recommendation when inside is already better
- no recommendation when the advantage is marginal
- room management keeps the saved configuration consistent
- config flow rejects invalid entity domains and out-of-range values

### Seasonal behavior

- summer scenario with outside cooler
- summer scenario with raw temperature and humidity effects assessed separately
- winter scenario with outside warmer or colder and explicit effect conflicts
- winter scenario with no real benefit

### Noise control

- notifications do not repeat too often
- cooldown works
- quiet hours block notifications correctly
- short-lived spikes do not trigger alerts
- notification deduplication markers survive restart; observed sessions are reconciled without inferred duration

## Test Types

- `tests/unit/`: independent needs, effects, constraint, physical, temporal, notification-policy, runtime-adapter, package, and runner tests
- `tests/integration/`: configuration, entities, coordinator, notifications, translations, and Home Assistant framework tests
- `tests/system/`: end-to-end journeys from normalized HA observations through the core to localized advice

Every user-visible behavior change needs a focused regression in the narrowest
layer that proves it; use integration or system tests when Home Assistant state
delivery or the full configuration journey matters.

The documentation-to-test traceability matrix is maintained in
`tests/fixtures/documentation_decision_matrix.yaml`. Core scenarios must be
executable without Home Assistant; adapter tests separately verify that
delivery filters suppress notifications without changing the core result.

## Supported Home Assistant Version

VentWise currently tests the latest stable Home Assistant release only.

The Home Assistant job uses Python 3.14.2 so the selected release can be
installed in CI.

## Recommended Test Matrix

- inside hotter, outside cooler
- inside cooler, outside hotter
- inside more humid, outside drier
- windy cold outside with warm inside
- neutral conditions near the target
- multi-room evaluation with rooms treated independently
- configured window contacts suppress only advice already satisfied; multiple
  contacts aggregate deterministically
- quiet hours and cooldown gate ordinary delivery without changing the core recommendation
- protective notifications bypass ordinary persistence, cooldown, and quiet hours, while respecting disabled delivery and unavailable channels
- identical active recommendations are deduplicated, including across restart
- Home Assistant state events trigger one eligible notification, suppress
  duplicates, and use the configured notify service target
- notification markers are restored after restart and sessions reconcile from current contact observations
- recommendation attributes expose needs, effects, constraints, data quality, session and stop state
- every configuration save completes only after the entry reload and entity states
  expose the new settings; no previous sensor value may remain visible
- verify the same behavior for Options Flow settings and direct switch, number,
  and time entity controls; ordinary source-sensor events use coordinator refresh

## Local Workflow

Run the complete local/CI-equivalent suite through Docker Desktop or Docker
Engine:

```powershell
python scripts/run_tests.py
```

```bash
python3 scripts/run_tests.py
```

It uses the Python, Home Assistant and test dependency versions pinned in
`requirements-test.txt`; no project Python packages are installed on the host.
The checkout is mounted read-only, the container is removed after every run,
and per-layer JUnit, XML/HTML coverage, and timing reports are saved under
`.test-artifacts/`. Select a layer or pass pytest flags after `--`:

Tests that cannot run reliably on Windows must be executed through this Docker
workflow. In particular, Home Assistant integration/system tests and checks
that depend on the pinned CI environment must not be validated only with the
host Python interpreter.

```powershell
python scripts/run_tests.py --layer unit
python scripts/run_tests.py --layer integration -- -k config_flow
```

CI invokes the same command for unit, integration and system tests. The
complete run executes the layers sequentially in that order, writes one JUnit
file per layer, and records per-layer plus total duration in `timing.json`. The
first failing layer determines the non-zero test exit status, while later
layers still run to preserve actionable diagnostics. Coverage is published as
a diagnostic report, not a percentage gate. Hassfest, HACS and package
validation remain separate CI-only gates. Home Assistant tests create states
in memory and require no physical sensors or an installed Home Assistant
profile.

## Local Home Assistant Sandbox

For complete startup, dashboard, update, reset, and troubleshooting
instructions, see [Docker Test Lab](docker-test-lab.md).

Use the local Docker Lab to test the integration manually without physical
hardware. It is completely isolated from any existing Home Assistant instance.

```powershell
python scripts/ha-local-docker-test.py
```

Every `up` or `restart` builds `ventwise-lab.zip` from the current checkout,
installs that package into the Lab profile, and starts Home Assistant. The
profile is persistent; reset it explicitly when a clean onboarding state is
needed:

```powershell
python scripts/ha-local-docker-test.py restart
python scripts/ha-local-docker-test.py reset
```

The script keeps all runtime data and the generated ZIP outside the repository
under `%LOCALAPPDATA%\VentWise-HA-Test`. It does not bind-mount integration
sources, use HACS, or inspect another HA profile.

The Lab verifies that the installed package version equals the generated ZIP
version before it reports success. A mismatch stops the command before manual
testing can use stale code.

VentWise entity IDs in the Lab are deterministic English technical IDs (for
example `sensor.camera_test_recommendation`), independent of the Home Assistant
UI language. Entity labels and supported sensor state labels are resolved from
Home Assistant's native translation catalog, so the frontend can reflect a
language change without changing the technical entity IDs. Automations and
dashboards therefore remain stable when users change language.

The sandbox automatically provisions adjustable test fixtures:

- `input_number.ventwise_test_bedroom_temperature` and `_humidity`
- bedroom and living-room CO₂ helpers
- `input_number.ventwise_test_living_room_temperature` and `_humidity`
- `input_number.ventwise_test_outdoor_temperature`, `_humidity`, and `_wind_speed`
- `input_select.ventwise_test_weather_condition` (`sunny`, `rainy`, or `thunderstorm`)
- `weather.ventwise_test_weather`, which reads the outdoor helpers
- one living-room and two bedroom window contacts, represented by adjustable
  `input_boolean` helpers and derived `binary_sensor` entities

VentWise is configured automatically on the first Lab startup with a two-room
test entry. Change the helpers from the **VentWise Test Lab** sidebar dashboard
to create repeatable open, close, humidity, CO₂, wind, and multiple-window
scenarios. The dashboard displays the resulting recommendation, reason, needs, constraints,
and observed window state for each room.

The Lab also provisions a **VentWise Units Lab** entry and sidebar dashboard.
Its adjustable helpers use Kelvin for temperature, ratio for humidity, and
km/h for wind speed. The corresponding VentWise entities must continue to use
the converted canonical values (Â°C, %, and m/s).

For immediate use, the first dashboard control is **Ricevi consiglio ora**: it
waits for pending Home Assistant state updates, refreshes the evaluation, and
creates a persistent notification with the current result. The same screen
offers quick window toggles, integration, notification, and
quiet-hours controls, and the quiet-hours time range.

For the window-contact regression scenario, keep all contacts closed, make a
room warmer than the outdoor data and press **Ricevi consiglio ora**. Then open
one bedroom contact and press it again: the room must not be advised to open a
window that is already open. Repeat with the other bedroom contact to verify
the multi-contact aggregate.

`tests/system/test_user_journey.py` covers normalized room/outdoor observations,
the standalone decision core, and localized recommendation text.

## Expectations

- keep the reusable core fully testable without Home Assistant
- add an independent regression test for every new categorical policy rule
- prefer parametrized tests for scenario matrices
- keep runtime helper tests small and deterministic
- use `docs/project-rules.md` as the pre-merge checklist for quality gates and
  product rules
