# Phase 06: Forecast safety and admissible duration

**Status:** COMPLETED.

## Behavior

- The evaluator uses the hourly Home Assistant forecast samples already fetched
  by VentWise. It evaluates only declared `valid_at` points and does not fill
  gaps or interpolate between them.
- The standard bounded ventilation duration remains 10 minutes. A separately
  configurable safety buffer extends that interval. The buffer has no assumed
  value: until configured, forecast admissibility is unresolved.
- A bounded duration is admissible only when a forecast sample exists exactly
  at its duration-plus-buffer boundary and the observed sample gaps stay within
  the existing hourly cadence. This intentionally rejects coarse or incomplete
  coverage rather than claiming minute-level certainty.
- Continuous opening is admissible only when the full existing two-hour
  forecast lookahead is covered at the declared sample cadence and has no
  blocking forecast restriction. A finite forecast does not claim safety after
  that lookahead.
- Existing global safety modes govern forecast restrictions: blocking findings
  exclude the interval; advisory findings remain reason codes; disabled rules
  are ignored. Wind and gust limits remain 12 m/s and 15 m/s, and the existing
  precipitation probability threshold remains 60%.
- The legacy single-sample forecast view now selects the earliest point that
  matches an existing safety rule, or the nearest point when none match. It no
  longer compares forecast samples using a combined risk value; the full series
  is retained for the independent evaluator.
- Current `UNSAFE` and `UNKNOWN` safety results always prevent admissibility,
  regardless of a favorable forecast. A known open window requires closure
  when current safety requests it or a future restriction is present.
- The result reports the earliest forecast restriction and all matching reason
  codes at that valid time. It does not choose a final action.

## Implementation and verification

- Added the independent evaluator and exported its configuration, restriction,
  and result contracts.
- Retained normalized hourly samples, including their declared valid times, in
  the decision snapshot and JSON serialization. Added an optional localized
  safety-buffer setting; no default buffer is assumed.
- Added coverage for boundaries, buffer restrictions, stale/invalid data,
  missing coverage, current safety precedence, open-window closure, combined
  restrictions, safety modes, and forecast-series retention.

## Phase completion report

- **Phase identifier:** 06 — Forecast safety and admissible duration
- **Status:** COMPLETED
- **Implemented:** Independent forecast evaluator, hourly series retention in
  the decision snapshot, explicit configurable safety buffer, quality/reason
  reporting, current-safety precedence, and duration/continuous coverage rules.
- **Files added:** `src/ventwise_core/engine/forecast_safety_evaluator.py`,
  `tests/unit/test_forecast_safety_evaluator.py`, and this phase record.
- **Files updated:** Forecast domain contracts and serialization, coordinator
  parsing, runtime configuration, safety options and all locale catalogs.
- **Files removed:** None.
- **Tests added/updated:** Evaluator boundary, restriction, freshness, coverage,
  quality, window closure and current-safety precedence tests; runtime tests
  cover the configured buffer and retained forecast series.
- **Commands and results:**
  - `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest tests/unit tests/integration/test_coordinator_runtime_state.py tests/integration/test_ui_translation_contract.py -q --basetemp .pytest-tmp-phase06-verify` — **407 passed**, one warning for the disabled `asyncio_mode` plugin setting.
  - `python scripts/check_localization.py --strict` — passed for all supported locales.
  - `python -m compileall -q src/ventwise_core custom_components/ventwise tests/unit/test_forecast_safety_evaluator.py tests/unit/test_runtime.py tests/integration/test_coordinator_runtime_state.py tests/integration/test_ui_translation_contract.py` — passed.
  - `git diff --check` — passed; Git reported only its existing CRLF-to-LF normalization notices for JSON catalogs.
  - `python scripts/run_tests.py --layer unit -- tests/unit/test_forecast_safety_evaluator.py` — could not start because this environment denied access to the Docker engine. The native unit and focused integration tests above passed.
  - No formatter, linter, or type-check configuration exists in the repository; these checks were not run.
- **Acceptance:** The evaluator distinguishes current unsafe/unknown conditions from forecast restrictions, applies forecast freshness and safety policies, rejects incomplete duration coverage, filters the configured 10-minute duration against duration-plus-buffer, reports the next restriction and closure requirement, and never selects a final action. The shorter-duration case is not applicable because the approved configuration has one standard duration and no shorter duration is currently configured.
- **Breaking changes:** The internal outdoor forecast contract now retains the
  hourly series in addition to the legacy selected forecast sample.
- **Assumptions/unresolved:** The safety buffer is intentionally unset by
  default and must be configured before forecast admissibility can be claimed.
  Forecast sample validity is point-based; coarse hourly data may therefore
  leave a short ventilation interval uncovered.
- **Remaining work:** None in Phase 06. A shorter candidate duration can be
  evaluated only if a future phase adds it to the configured duration set.
- **Suggested Conventional Commit:**
  `feat(core): add deterministic forecast safety evaluation`
- **Next phase:** Safe to begin. Full Docker-backed regression execution remains
  unavailable in this environment; the relevant native tests and focused
  integration suites passed.
