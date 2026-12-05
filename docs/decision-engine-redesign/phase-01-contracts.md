# Phase 01: Decision Contracts and Input Validation

**Status:** COMPLETED
**Implementation:** New contracts and validator added; production decision path remains unchanged.

## Scope

This phase adds contracts for the forthcoming rule-based engine and pure input
validation. It does not evaluate environmental rules, resolve an action, or
replace the active production `DecisionEngine` path.

## Contract boundaries

The shared action enum keeps the approved meanings: `OPEN` recommends
continuous opening until reevaluation; `VENTILATE` recommends bounded opening
for a configured duration; `CLOSE` recommends closing an open window; `NONE`
recommends no state change.

- `DecisionInputs` carries one room's timestamped observations and observed
  `WindowState`. Window state is a separate typed input with its own quality
  entry; it is not inferred from the recommendation.
- `ValidatedDecisionInputs` retains canonical observations and per-field
  quality, with invalid/stale values cleared. The physical window state remains
  independent of recommendation state.
- `DecisionConfiguration` contains source selection, an observation-age
  limit, CO₂ enablement consistency, and the required ventilation duration.
  Environmental thresholds remain absent until their policy is approved.
- `EnvironmentalRuleResult`, `SafetyAssessment`, `EnvironmentalTrigger`,
  `DecisionTradeoff`, and `BlockingCondition` describe future rule evaluation
  without numeric ranking or aggregation.
- `RuleDecisionResult` distinguishes `RECOMMENDED`, `NO_CHANGE`, `BLOCKED`,
  and `INSUFFICIENT_DATA`. `VENTILATE` requires a positive integer duration;
  all other actions have no duration. A recommendation does not alter or infer
  `WindowState`.
- `DecisionMemory` stores a prior recommendation only, never actual physical
  window state.

The core validator accepts canonical units (`°C`, `%`, `ppm`, `m/s`, `hPa`, or
an empty unit for text and timestamps). Home Assistant's existing unit
normalizer remains at the integration boundary and must run before these
contracts are adapted into the rule engine.

Validation checks required temperature inputs, configured-source consistency,
canonical units, finite numeric values, supported physical ranges, timestamps,
freshness, source IDs, forecast timestamps, and forecast configuration
consistency. Missing required temperatures are reported as blockers. Missing,
stale, invalid, estimated, and unconfigured optional fields retain their
quality status without globally invalidating other inputs.

## Files and verification

- Contracts: `src/ventwise_core/domain/rule_contracts.py`
- Input validation: `src/ventwise_core/domain/input_validation.py`
- Focused unit coverage: `tests/unit/test_rule_decision_contracts.py`
- Existing runtime path remains in `src/ventwise_core/engine/decision_engine.py`
  and Home Assistant `application/coordinator.py`.

The focused tests cover quality vocabulary, canonical normalization,
measurement domains, time/freshness/source checks, configuration consistency,
optional input isolation, action/duration invariants, and score-free result
fields.

## Phase completion report

- **Phase identifier:** 01 — Decision contracts and input validation
- **Status:** COMPLETED
- **Implemented:** Typed contracts and input validation; no environmental rule
  evaluation or final action resolution.
- **Files added:** `src/ventwise_core/domain/rule_contracts.py`,
  `src/ventwise_core/domain/input_validation.py`,
  `tests/unit/test_rule_decision_contracts.py`, and this phase record.
- **Files updated:** `src/ventwise_core/__init__.py` and
  `src/ventwise_core/domain/__init__.py` export the new contracts.
- **Files removed:** None.
- **Tests added:** Focused coverage for normalization, quality states, optional
  input isolation, domains, timestamps/freshness, source/configuration
  consistency, action/duration invariants, and score-free contracts.
- **Commands and results:**
  - `python scripts/run_tests.py --layer unit` — **158 passed**, exit code 0.
  - `python -m compileall -q ...` on changed Python files — passed.
  - `git diff --check` and whitespace/encoding scan — passed.
  - Host `python -m pytest ...` could not load the Home Assistant test plugin
    because Windows lacks `fcntl`; the Docker test runner is the verified path.
  - One interim Docker invocation used an incorrect test path and one
    development run exposed test-fixture errors; both were corrected before
    the passing final run.
- **Acceptance:** Contracts, existing action/quality vocabulary, validation,
  focused tests, no-score fields, and production-path isolation — met.
- **Breaking changes:** None applied to existing production contracts. New
  package exports are additive.
- **Assumptions/unresolved:** The owner decisions below set policy direction;
  exact thresholds, duration estimation, and action arbitration remain open.
  CO₂ enablement is explicit and has no default in the new config. The existing
  integration normalizer must provide canonical units before adapting inputs
  to these contracts.
- **Remaining work:** Resolve the policy questions below before implementing
  environmental rules or final action resolution.
- **Suggested Conventional Commit:**
  `feat(core): add rule decision contracts and input validation`
- **Next phase:** Not ready for rule implementation until the remaining
  clarifications below are answered.

## Owner decisions recorded

Answers received after Phase 01; retain these as approved policy direction:

1. **Safety evidence:** Required. Forecast is required. Missing or stale data
   must be surfaced as an error. The exact mandatory safety fields and the
   resulting actions while evidence is invalid still need definition.
2. **Weather policies:** Use the weather and forecast data already consumed by
   the legacy model; do not add data sources. Weather may block a
   recommendation. The owner approved retaining the legacy safety conditions
   and fixed thresholds: sustained wind 12 m/s, gust 15 m/s, and forecast
   precipitation probability 60%. PM and pollen are optional future inputs
   and do not affect current rules.
3. **Window state:** Contacts are optional. If no usable state is supplied,
   treat the state conservatively for action eligibility: assume open when
   considering whether to close, and closed when considering whether to open.
   A contact error is surfaced and treated as absent. Observed state remains
   separate from recommendation state; use it to avoid redundant advice such
   as recommending opening an already-open window.
4. **Comfort settings:** Reuse the legacy model's settings and defaults, with
   global values and per-room overrides; these remain user-configurable.
5. **CO₂ and humidity:** CO₂ is optional. Elevated CO₂ may trigger
   `VENTILATE` even when outdoor air is thermally unfavorable; the same
   principle applies to humidity. Safety requirements still take precedence.
6. **Ventilation:** `VENTILATE` has no fixed duration. Send a follow-up
   `CLOSE` recommendation/notification once every trigger that caused
   ventilation has returned to normal. Recompute all axes whenever new source
   data arrives; notify once per room on that update. Recovery uses the same
   thresholds as activation. This supersedes Phase 01's initial contract
   invariant that required a positive duration for `VENTILATE`; that contract
   must be aligned before environmental-rule implementation.
7. **Forecast:** Forecast must be present and functioning; absence/staleness
   causes a total block. Reuse the legacy forecast checks and freshness policy.
8. **Scores:** Remove scores and use qualitative per-axis outcomes/triggers,
   for example temperature, humidity, CO₂, or safety each requesting an action;
   a deterministic rule resolver then chooses the recommendation. Score-based
   sensors/attributes should be migrated to these explanations.

9. **Missing safety evidence:** Missing/stale required weather or forecast
    evidence is an error and blocks all environmental recommendations (total
    block). The standard Home Assistant forecast is sufficient without every
    optional schema field; omitted values remain missing and are not imputed.
10. **Per-room decisions and action precedence:** Each room receives its own
    decision. Across axes within a room, safety takes precedence, then
    `VENTILATE`, then general comfort actions. PM and pollen remain excluded.
11. **Comfort and CO₂ configuration:** Approved legacy defaults are starting
    values, and all comfort/CO₂ settings should be user-configurable globally
    with per-room overrides.
12. **Outdoor input requirements:** Outdoor temperature, relative humidity,
    timestamp, and quality are required for thermal/humidity effects. Wind,
    gusts, condition, and precipitation are required when the active safety
    policy uses them; the current legacy safety policy uses all of these
    dimensions. Use the existing managed weather source, with no new source.
    Obtain forecast through Home Assistant's standard `weather.get_forecasts`
    response; no extended forecast API is required. Home Assistant documents
    `datetime` as a required forecast-entry field, while other fields can be
    omitted by a weather entity. The standard response is sufficient; do not
    require every optional field in the schema. Preserve omitted values as
    missing and never synthesize zero or safe values. See [Home Assistant
    forecast action fields and omissions](https://www.home-assistant.io/actions/weather.get_forecasts/).
13. **Notification scope:** Every notification is per room; no global combined
    recommendation/summary entity is needed. The notification engine sends
    once when new data arrives, after reevaluating all axes for that room.
14. **Humidity rules:** Use the configured target RH with a symmetric ±5
    percentage-point comfort and recovery band. A humidity-ratio difference
    is meaningful at 0.5 g/kg dry air or greater. Permit the documented
    1013.25 hPa pressure fallback when pressure is unavailable and retain its
    estimated provenance. Outdoor temperature can change indoor RH, so a
    favorable moisture gradient does not guarantee a favorable final RH.
15. **CO2 recovery and trend:** Use the configured activation threshold for
    recovery as well. At the exact threshold, activate a previously inactive
    CO2 demand and clear a previously active one. Derive a diagnostic trend
    only from two recent, valid readings from the same indoor CO2 sensor; never
    use that trend to activate ventilation.

## Clarifications still needed

### Safety threshold research

Public safety guidance does not define a universal numeric wind or gust
threshold for opening household windows. National Weather Service
wind-warning criteria are set locally and vary by region; those warning
categories are not a window-control standard. Its general guidance says to
close windows during high-wind warnings or severe storms. Therefore, legacy
VentWise thresholds should be described as explicit product policy, not as
universal standards. Sources: [NWS wind watches and warnings](https://www.weather.gov/safety/wind-ww),
[NWS guidance during high winds](https://www.weather.gov/safety/wind-during),
and [Met Office storm advice](https://weather.metoffice.gov.uk/warnings-and-advice/seasonal-advice/your-home/stay-safe-in-a-storm).

The legacy application defaults identified in the audit are sustained wind
12 m/s, gust 15 m/s, and forecast precipitation probability 60%. These exact
values and legacy blocking condition tokens are approved as fixed policy. The
current engine's hard safety checks use weather-condition tokens `thunder`,
`lightning`, `storm`, `hail`, `tornado`, `hurricane`, and `blizzard`; forecast
condition tokens `rain`, `pouring`, `thunder`, `lightning`, `storm`, and
`hail`; forecast precipitation probability at or above 60%; and forecast wind
or gust at the existing wind/gust limits. A forecast also needs valid,
freshness-checked `observed_at` and future `valid_at` timestamps. The current
implementation treats several fields as optional and has a `forecast_uncertain`
block for missing/stale forecast evidence; the redesigned contract must
require the approved weather/forecast evidence and total-block on its absence,
never substituting zero for missing data.

1. The outdoor values listed above are required from the existing managed
   weather source, and missing/stale required evidence causes a total block.
   Forecast is mandatory and the standard Home Assistant response is
   sufficient even when optional schema fields are omitted. Missing fields
   remain explicitly missing, without imputation. Apply the legacy 15-minute
   freshness check to available forecast data.
2. The approved legacy comfort defaults are temperature 22 °C with a ±1 °C
   band, humidity target 50%, CO₂ disabled, and CO₂ activation at 1000 ppm;
   the user can configure them globally and per room. The humidity band is
   resolved above; CO₂ recovery uses the activation threshold as clarified in
   the owner decisions.
3. Decisions and notifications are per room, with no global summary. All axes
   are reevaluated whenever source data changes; the notifier sends once per
   room on that update. Recovery uses the same thresholds as activation.
