# Testing

The test suite is the safety net for the engine and the Home Assistant adapter.
It evolves with both.

## Layers

| Layer | Path | Runs | Proves |
|---|---|---|---|
| Unit | `tests/unit/` | Locally or in Docker | The pure engine (`test_state_engine.py` with `engine_harness.py`), source mapping, forecast parsing, delivery policy, engine configuration, the replay CLI, psychrometrics, units, packaging and runners. |
| Integration | `tests/integration/` | Docker only | Config and options flows, migration, entities and units, the coordinator with real Home Assistant state events, notifications, translations. |
| System | `tests/system/` | Docker only | End-to-end journeys from submitted setup data to advice. |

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
- CO₂, directional humidity, wind and tie/benefit thresholds;
- restart: persisted memory round-trips; a stale persisted session is dropped.

Adapter tests separately prove that delivery filters suppress notifications
without changing the engine's decision, that notification sending never blocks
state updates, and that rapid state changes are processed in order.

## Supported Home Assistant Version

VentWise currently tests the latest stable Home Assistant release only.

The Home Assistant job uses Python 3.14.2 so the selected release can be
installed in CI.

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
