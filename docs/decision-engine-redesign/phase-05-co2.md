# Phase 05: Deterministic CO2 rules

**Status:** COMPLETED.

## Approved behavior

- CO2 monitoring is opt-in. The evaluator uses only validated indoor CO2
  readings and the existing configurable threshold (1000 ppm by default).
  The same threshold controls activation and recovery.
- At the exact threshold, an inactive CO2 demand activates; a previously active
  CO2 demand recovers and clears. This axis state is supplied to the evaluator
  as input and is not persisted or inferred from the final action.
- If monitoring is enabled without a configured source, the assessment is
  unavailable. Missing, stale, invalid, or physically unsupported readings
  produce an unknown assessment and no CO2 trigger.
- An optional diagnostic trend is derived from two valid, recent readings of
  the same indoor sensor with increasing timestamps. The trend does not change
  activation or recovery rules; without a reliable previous reading it is
  unknown.
- CO2 results are independent of thermal comfort and other environmental
  demands. The evaluator reports rule triggers and reasons only; it has no
  timers, session extensions, or final action selection.
- The configured threshold is product policy, not a universal health-safety
  limit. The evaluator does not model a reduction, guaranteed duration, or
  emergency gas detection.

## Implementation and verification

- Added CO2 monitoring, trend, configuration, and assessment contracts plus
  `evaluate_co2_ventilation`.
- Added table-driven coverage for monitoring configuration, quality states,
  threshold boundaries, prior-demand recovery, trend reliability and
  diagnostics, and independence from outdoor thermal conditions.
- Validation passed: 304 unit tests, 201 integration tests, localization
  report/strict checks, Python compilation, and `git diff --check`.

## Phase completion report

- **Phase identifier:** 05 — Deterministic CO2 rules
- **Status:** COMPLETED
- **Implemented:** Independent opt-in CO2 assessment with unavailable/unknown
  quality states, configurable activation and recovery threshold, state-aware
  equality semantics, bounded ventilation triggers, and same-sensor trend
  diagnostics. It does not choose an action or predict ventilation outcomes.
- **Files added:** `src/ventwise_core/engine/co2_evaluator.py`,
  `tests/unit/test_co2_evaluator.py`, and this phase record.
- **Files updated:** `docs/ddp-data-models.md`,
  `docs/decision-engine-redesign/phase-01-contracts.md`,
  `docs/decision-engine-redesign/phase-04-humidity.md`,
  `src/ventwise_core/__init__.py`, `src/ventwise_core/domain/__init__.py`,
  `src/ventwise_core/domain/input_validation.py`,
  `src/ventwise_core/domain/rule_contracts.py`, and
  `tests/unit/test_rule_decision_contracts.py`.
- **Files removed:** None.
- **Tests added/updated:** 25 table-driven CO2 evaluator tests; updated the
  input-contract test for enabled monitoring without a configured source.
- **Commands and results:**
  - `python scripts/run_tests.py --layer unit -- -k co2_evaluator` — **25
    passed**, exit code 0. An earlier targeted run had three assertion
    mismatches in expected quality reason codes; tests were aligned to the
    validator's actual quality vocabulary and then passed.
  - `python scripts/run_tests.py --layer unit` — **304 passed**, exit code 0.
  - `python scripts/run_tests.py --layer integration` — **201 passed**, exit
    code 0.
  - `python scripts/check_localization.py --report` and `--strict` — passed.
  - `python -m compileall -q src/ventwise_core tests/unit/test_co2_evaluator.py`
    — passed.
  - `git diff --check` — passed.
  - The repository has no configured formatter, linter, or type-check command;
    those checks were not run.
- **Acceptance:** Disabled, unconfigured, missing, invalid, stale, below,
  threshold, recovery, persistent-demand, and trend cases are implemented and
  covered. Trends do not activate or cancel demand. Thermal conditions cannot
  cancel the CO2 trigger, and no duration, predicted reduction, universal
  health threshold, emergency gas detection, or final action is introduced.
- **Breaking changes:** The input validator now permits enabled CO2 monitoring
  without a configured CO2 source so the evaluator can return `UNAVAILABLE`.
- **Assumptions/unresolved:** None within this phase. Trends are diagnostics
  derived only from prior readings of the same configured indoor sensor.
- **Remaining work:** Connect this independent evaluator to later rule
  integration only after its dedicated phase is authorized.
- **Suggested Conventional Commit:**
  `feat(core): add deterministic CO2 ventilation evaluator`
- **Next phase:** Safe to begin after this phase's validation passes; final
  action arbitration is not implemented.
