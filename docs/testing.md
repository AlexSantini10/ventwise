# Testing

The test suite is the safety net for the engine and the Home Assistant adapter.
It evolves with both.

## Layers

| Layer | Path | Runs | Proves |
|---|---|---|---|
| Unit | `tests/unit/` | Locally or in Docker | The pure engine (`test_state_engine.py` with `engine_harness.py`), source mapping, forecast parsing, delivery policy, engine configuration, the replay CLI, psychrometrics, units, packaging and runners. |
| Integration | `tests/integration/` | Docker only | Config and options flows, migration, entities and units, the coordinator with real Home Assistant state events, notifications. |
| System | `tests/system/` | Docker only | End-to-end journeys from submitted setup data to advice. |
| Translations | `tests/translations/` | Docker only | Catalog parity and placeholders, the UI field contract, and a walk of every real config and options flow screen (steps, menus, errors, aborts) against all seven locales. Also runs `scripts/check_localization.py --strict`. |
| UI | `tests/ui/` | Docker only | The real Home Assistant frontend in a browser: one pinned, onboarded Home Assistant per language renders the setup flow and every options menu and screen with the catalog's text and no raw translation identifier. |

Every behaviour change needs a focused regression in the narrowest layer that
proves it. Use integration or system tests when Home Assistant state delivery or
the full configuration journey matters.

## Engine scenarios

Core behaviour is tested as **event scripts**: timestamped events fed to
`Engine.step`, asserting opening, session, desired and active advice and
`next_deadline` after each step. Because the engine takes `now` as an argument,
these tests are deterministic and need no Home Assistant, sleeping or mocking.

Scenarios that must stay covered:

- contact bounce inside the settle window produces no transition;
- several contacts: one open wins even if another is unavailable; all
  unavailable is `unknown`; an inverted contact;
- an advised ventilation: window opens, `advised` session, `airing_complete`
  close at the planned end, session ends on close; a spontaneous opening;
- freshness: a steady sensor that keeps reporting stays fresh; a silent sensor
  expires at its maximum age and `next_deadline` equals that expiry; future
  timestamps are rejected;
- safety with the window open, unknown, closed and without contacts, plus a
  forecast hazard, each bypassing the stabilizer; `unverified` blocks openings
  without closing a window;
- stabilizer: reversal held by lockout then hold, same-direction change
  immediate, `none` clears pending, physical transition clears the lockout;
- directional humidity at the settled temperature, wind and tie/benefit thresholds;
- the air-quality section: CO₂ and humidity needs, rapid rise, hysteresis, safety block, bounded extension of an open window, rooms without contacts;
- restart: persisted memory round-trips; a stale persisted session is dropped.

Adapter tests separately prove that delivery filters suppress notifications
without changing the engine's decision, that notification sending never blocks
state updates, and that rapid state changes are processed in order.

## Supported Home Assistant Version

VentWise currently tests the latest stable Home Assistant release only.

The Home Assistant job uses Python 3.14.2 so the selected release can be
installed in CI.

## Local Workflow

One command runs everything, needs no manual step and no credentials, and runs
the layers concurrently. It needs Docker Desktop or Docker Engine:

```powershell
python scripts/run_tests.py
```

```bash
python3 scripts/run_tests.py
```

What it does, unattended:

1. builds the pinned test image (cached after the first run);
2. starts, at the same time, one container running the unit, integration,
   system and translation layers in a single shared pytest-xdist pool sized to
   the CPUs, and the UI layer;
3. for the UI layer, pulls the pinned Home Assistant image, installs the
   **release package** (not the source tree) into a throw-away profile per
   language, onboards each instance over HTTP, and drives Chromium through
   Playwright. The owner account and tokens live only in memory;
4. merges coverage, prints one table (tests, failures, skips per layer) with
   the tail of the log of any failing job, and always removes containers,
   networks and profiles.

Options:

```powershell
python scripts/run_tests.py --fast                      # no coverage: quickest feedback
python scripts/run_tests.py --skip-ui                   # everything except the browser layer
python scripts/run_tests.py --layer unit                # one layer
python scripts/run_tests.py --layer integration -- -k config_flow
$env:VENTWISE_UI_LANGUAGES = "it,en"                    # UI layer for some languages only
python scripts/run_ui_tests.py                          # UI layer on its own
```

The checkout is mounted read-only. Reports are written under `.test-artifacts/`:
`junit-*.xml`, `coverage.xml`, `htmlcov/`, `timing.json` and one `logs/<job>.log`
per job; start there when a layer fails. A failing job never stops the others
and the command exits non-zero. Coverage is a diagnostic report, not a
percentage gate.

Reference timings on a 4-CPU machine, warm caches: about 25 s for everything
except the UI layer with `--fast`, about 50 s with coverage, and about 2 minutes
for the complete run including the UI layer (Home Assistant boot is about
35 s of that, in parallel for all seven languages). The first run also builds
the images once (about 2 minutes).

Tests that cannot run reliably on Windows must be executed through this Docker
workflow. In particular, Home Assistant integration/system tests and checks
that depend on the pinned CI environment must not be validated only with the
host Python interpreter.

CI runs the same runner (`--skip-ui`) for the unit, integration, system and
translation layers and publishes `timing.json`. The UI layer is a separate CI
job; see `docs/development.md` for when it runs. Hassfest, HACS and package
validation remain separate CI-only gates and run in parallel with the tests.
Home Assistant tests create states in memory and require no physical sensors;
the UI layer uses only template entities.

### Visual review of the UI

The UI tests compare text; they cannot see a clipped label, an overlapped
button or an English word inside another language. For that,

```powershell
python scripts/run_ui_tests.py review
```

starts the same throw-away Home Assistant per language, walks every setup and
options screen, and writes `.test-artifacts/ui-review/<language>/<screen>.png`
plus the visible text (`.txt`) of each screen. `ui-review/sheets/<screen>.png`
puts one screen in all languages side by side; `INDEX.md` lists them. It takes
about two minutes, is not a pass/fail test and is not part of
`run_tests.py` or CI. A reviewer (a person, or Claude reading the sheets)
looks for clipped or overflowing text, untranslated or raw identifiers, covered
controls and mis-rendered scripts, and reports findings. Run it after
significant changes to flows, menus, translations or entity names.

### Writing translation and UI tests

- The language list lives in `scripts/check_localization.py`
  (`REQUIRED_LOCALES`); the UI runner and its tests derive from it.
- `tests/translations/flow_walker.py` drives the real flow managers and records
  every screen; extend it, rather than a hand-written list, when a flow gains a
  step or branch. Errors and abort reasons the code can raise are discovered
  statically from the flow sources. The same walk fails on dead catalog keys:
  every step and menu entry in a locale file must be reachable through a flow.
- User-facing words never live in flow code. Selectors with fixed options need a
  `translation_key` (and `selector.<key>.options` labels), and
  `description_placeholders` carry only language-neutral values such as unit
  symbols; the sentence around them belongs to the catalog.
  `scripts/check_localization.py` flags literal placeholder values and fixed-option
  selectors without a `translation_key`.
- `tests/ui/dialog.py` reads the open flow dialog across shadow roots. Assert
  against the catalog, never a hard-coded string, so a new language or wording
  needs no UI-test change. A menu must list only the options the flow offers at
  that point.
- Typing into Home Assistant's entity picker before its search box has focus
  triggers global shortcuts; use `pick_entity`.

## Manual testing

The [Docker Test Lab](docker-test-lab.md) is an isolated local Home Assistant for
manual and visual checks without hardware. It complements, and never replaces,
the automated layers above.

## Expectations

- keep the core testable without Home Assistant, with time passed as an argument
- add a focused regression test for every behaviour change and bug fix
- prefer parametrized tests and event scripts for scenario matrices
- keep tests isolated, deterministic and independent of wall-clock time
- `docs/project-rules.md` holds the pre-merge checklist
