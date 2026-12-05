# Phase 02: Current environmental safety rules

**Status:** COMPLETED.

## Approved scope and behavior

- Implement a pure, independent safety evaluator over current supported outdoor
  observations. Forecast rules remain out of scope for this phase.
- Return `SAFE`, `UNSAFE`, or `UNKNOWN`, retaining every matching reason.
- Reuse the legacy hard-block policies: current condition tokens `thunder`,
  `lightning`, `storm`, `hail`, `tornado`, `hurricane`, and `blizzard`; wind at
  or above 12 m/s; gust at or above 15 m/s.
- Current conditions `rainy`, `pouring`, `snowy`, and `snowy-rain` are advisory
  findings, not hard safety blocks. They may accompany an opening
  recommendation.
- Add user-editable global modes for severe weather, rain/snow conditions,
  sustained wind, and gusts. Each mode is `DISABLED`, `ADVISORY`, or
  `BLOCKING`. Defaults preserve the approved behavior: severe weather, wind,
  and gust block; rain/snow is advisory. Wind thresholds remain fixed at 12
  and 15 m/s.
- Put these controls in a dedicated, localized `Outdoor safety` options
  section. Apply settings to the current-weather safety evaluator immediately.
  The existing forecast conditions and thresholds remain unchanged; missing or
  stale forecast evidence produces an error with no action recommendation.
- A missing/stale/invalid required input is an error/unknown result. Missing
  evidence alone must not request `CLOSE`. A known valid hard-block condition
  requests urgent `CLOSE` when the window is open.
- If window state is unconfigured or unknown, surface any applicable action
  recommendation without suppressing it based on presumed physical state. If
  a state is known, do not recommend an action already in effect.
- Do not evaluate forecast fields in this phase. There is no current
  precipitation amount/probability field in the active runtime path.
- The repository has no current PM/pollen readings, source configuration, or
  policy; these inputs are unsupported and remain outside the evaluator.
- Safety evidence quality uses the established availability vocabulary.
  Disabled policies do not require their inputs; enabled blocking policies
  require valid configured inputs.

## Implementation and validation

- Added `evaluate_safety` as a pure current-weather evaluator. It checks all
  enabled conditions independently, preserves concurrent blocks and advisory
  reasons, and only requests urgent closure for known unsafe evidence.
- Connected the evaluator before legacy comfort and CO₂ decisions so safety
  uncertainty stops recommendations and known hard blocks take precedence.
- Added global mode selectors under Home Assistant's Outdoor safety options,
  translated for all supported locales. Defaults are severe weather blocking,
  rain/snow advisory, sustained wind blocking at 12 m/s, and gust blocking at
  15 m/s.
- Preserved the weather entity's condition source and timestamp. Unknown or
  unavailable weather states remain missing evidence.
- Automated coverage includes policy modes, thresholds and boundaries,
  simultaneous unsafe findings, stale/missing/invalid evidence, window state,
  recovery, configuration persistence, runtime provenance, and translation
  contracts. Integration fixtures that exercise recommendations now provide
  current gust observations; missing-input scenarios continue to omit them.
- Validation: `python scripts/run_tests.py --layer unit` passed (193 tests),
  and `python scripts/run_tests.py --layer integration` passed (201 tests).
  `python scripts/check_localization.py --strict`, Python compile checks, and
  `git diff --check` passed. The first integration run exposed incomplete test
  weather fixtures without current gust evidence; those fixtures were corrected
  and the full integration layer then passed.

## Repository findings

- Current weather condition is read from the selected Home Assistant weather
  entity's state. Wind and gust are read from its supported fields/attributes
  or the existing wind override source and normalized to m/s.
- The current engine has no separate advisory policy mode. Rain is only a
  forecast hard-block condition in the legacy implementation; the approved
  Phase 02 policy treats current rain/snow conditions as advisory.
- PM and pollen have no runtime fields or configuration in the repository.
