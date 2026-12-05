# Phase 03: Deterministic temperature rules

**Status:** COMPLETED.

## Approved behavior

- The evaluator uses only validated indoor and outdoor temperature readings
  plus an explicit thermal configuration. Defaults reuse the approved target
  of 22 °C and comfort band of ±1 °C. The minimum meaningful gradient is 1 °C.
- Comfort-band boundaries are inclusive. A non-zero indoor/outdoor difference
  is meaningful when its absolute value is greater than or equal to the
  configured minimum.
- Indoor state, outdoor-air effect, and suitability for continuous or bounded
  opening are independent classifications. The evaluator does not choose an
  environmental action or estimate future room temperature, energy savings, or
  time to target.
- Cooler air benefits an overheated room and warmer air benefits an overcooled
  room when the gradient is meaningful. Air within the comfort band is
  suitable for continuous opening; air beyond the band in the improving
  direction still gives a continuous benefit but may not reach the target.
  Air beyond the opposite comfort boundary has an overshoot risk and is marked
  as suitable only for bounded opening.
- When indoor temperature is within the band, no thermal opening demand is
  reported. A meaningful gradient from outdoor air outside the band is reported
  as adverse and as a thermal-preservation condition.
- The evaluator is stateless. Re-entry into the comfort band reports cleared
  thermal demand from the current readings; a later evaluation classifies the
  current adverse direction if indoor temperature crosses the band.
- Missing, stale, invalid, or unusable temperature evidence returns unknown
  classifications for the affected rule and never substitutes a value.

## Implementation and verification

- Added `ThermalComfortConfiguration`, indoor-state/effect/opening-suitability
  classifications, and `ThermalComfortAssessment` contracts.
- Added the pure `evaluate_thermal_comfort` function and exported its public
  contracts from `ventwise_core`.
- Added table-driven coverage for hot, cold, in-band, boundary, overshoot,
  re-evaluation after band crossing, custom thresholds, and missing, stale, and
  invalid evidence.
- Validation: 227 unit tests and 201 integration tests passed. Localization,
  Python compilation, and `git diff --check` passed.
- No integration/runtime action resolver was changed in this phase.
