# Phase 04: Deterministic humidity rules

**Status:** COMPLETED.

## Approved behavior

- Indoor comfort uses relative humidity against the configured target and a
  symmetric ±5 percentage-point band. The band boundaries are inclusive and
  the same band clears the current humidity demand.
- Moisture exchange direction uses indoor and outdoor humidity ratio in g/kg
  dry air. A difference of 0.5 g/kg or greater is meaningful.
- The evaluator calculates humidity-ratio reference boundaries at the current
  indoor temperature. Those references are not predictions of later room
  conditions. Outdoor temperature can also change indoor RH, so a favorable
  moisture gradient does not guarantee a favorable final RH.
- Missing pressure may use the documented 1013.25 hPa fallback. The result
  retains `ESTIMATED` provenance. Invalid pressure does not fall back.
- Missing, stale, invalid, or physically unusable required temperature/RH
  evidence returns unknown moisture effects. Pressure fallback can be disabled
  in the evaluator configuration.
- This evaluator reports independent triggers, effects, trade-offs, and reason
  codes. It does not choose an action or predict trajectories, condensation,
  mold, moisture generation, energy savings, or time to a target.

## Implementation and verification

- Added humidity configuration and assessment contracts plus the pure
  `evaluate_humidity_comfort` function.
- Added table-driven coverage for dry/humid/in-band/unknown states, adverse and
  negligible gradients, cold outdoor air with high RH but low humidity ratio,
  recovery, overshoot, reference and gradient boundaries, pressure fallback,
  and invalid inputs/configuration.
- Validation passed: 278 unit tests, 201 integration tests, localization
  report/strict checks, Python compilation, and `git diff --check`.

## Phase completion report

- **Phase identifier:** 04 — Deterministic humidity rules
- **Status:** COMPLETED
- **Implemented:** Current-evidence RH classification and humidity-ratio
  exchange rules with configurable target, band, gradient threshold, and
  pressure fallback. No final action selection or future-state estimate.
- **Files added:** `src/ventwise_core/engine/humidity_evaluator.py`,
  `tests/unit/test_humidity_evaluator.py`, and this phase record.
- **Files updated:** `src/ventwise_core/domain/rule_contracts.py`,
  `src/ventwise_core/domain/__init__.py`, and `src/ventwise_core/__init__.py`.
- **Files removed:** None.
- **Tests added/updated:** Table-driven unit tests for the humidity rules and
  required psychrometric boundaries and failure cases.
- **Commands and results:**
  - `python scripts/run_tests.py --layer unit` — **278 passed**, exit code 0.
  - `python scripts/run_tests.py --layer integration` — **201 passed**, exit
    code 0.
  - `python scripts/check_localization.py --report` and `--strict` — passed.
  - `python -m compileall -q src/ventwise_core tests/unit/test_humidity_evaluator.py`
    — passed.
  - `git diff --check` — passed.
  - Direct host `pytest` could not load the Home Assistant test plugin because
    Windows lacks `fcntl`; the repository Docker runner completed both suites.
- **Acceptance:** Approved RH target band (±5 points), inclusive 0.5 g/kg
  gradient threshold, pressure fallback with estimated provenance, and all
  requested directional, in-band, recovery, overshoot, unknown, and physical
  input cases are implemented and covered. The evaluator does not select an
  action or predict future room conditions.
- **Breaking changes:** New public humidity evaluator contracts and exports;
  existing contracts and production action path are unchanged.
- **Assumptions/unresolved:** CO₂ recovery policy remains open from Phase 01
  and is outside this phase. The humidity target comes from existing
  user-configurable global/room settings when integrated by a later phase.
- **Remaining work:** Connect this independent evaluator to later rule
  integration only after its dedicated phase is authorized.
- **Suggested Conventional Commit:**
  `feat(core): add deterministic humidity evaluator`
- **Next phase:** Safe to begin; final action arbitration is not implemented.
