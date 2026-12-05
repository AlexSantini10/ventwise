# Phase 00: Decision Engine Audit

**Status:** COMPLETED (read-only audit)
**Audit date:** 2026-12-05
**Implementation changes:** None. No files were modified or deleted during the audit.
**Validation executed:** Repository inspection only; tests and validation commands were not run.

## Executive summary

VentWise has one active decision engine, `ventwise_core.engine.DecisionEngine`,
composed by the Home Assistant coordinator. It is deterministic and has no
Home Assistant I/O, but its decision behavior conflicts with the redesign
requirements: it computes aggregate scores, applies weights and modifiers,
assesses objectives and candidates, and selects results by ranking.

Replacing the decision method affects more than the core. Scores currently
flow into Home Assistant sensors, diagnostic attributes, JSON scenario output,
notification thresholds, notification severity, and multi-room aggregation.
The data collection, normalization, Home Assistant UI flows, persistence, and
notification delivery can remain integration responsibilities while the
decision policy changes.

No implementation should begin until the material policy questions in
[Required clarifications](#required-clarifications) are answered.

## Audit scope and repository state

The repository was inspected in read-only mode. The tracked implementation is
organized into:

- `src/ventwise_core/`: canonical decision contracts, engine, psychrometrics,
  and JSON serialization/CLI.
- `custom_components/ventwise/`: Home Assistant configuration, runtime
  coordinator, entities, notifications, and translations.
- `tests/unit/`, `tests/integration/`, and `tests/system/`: core, adapter, and
  end-to-end coverage.
- `docs/`: architecture, integration, DDP/scoring plans, user, development,
  test, and release guidance.

There is no custom frontend directory or HTTP API implementation in the
repository. Home Assistant's config/options flows and native entities provide
the UI. The standalone core CLI is a JSON input/output interface.

## Active engine and entry points

- `DecisionEngine.evaluate(snapshot)` evaluates rooms and selects one
  aggregate result. `evaluate_room()` computes each room result in
  [decision_engine.py](../../src/ventwise_core/engine/decision_engine.py).
- The Home Assistant coordinator builds configuration and snapshots, invokes
  the engine, updates runtime memory, and evaluates notification delivery in
  [coordinator.py](../../custom_components/ventwise/application/coordinator.py).
- `build_decision_snapshot()` maps normalized integration values to core
  contracts; `decision_to_summary()` maps core results to integration summary
  models in
  [integration_runtime.py](../../custom_components/ventwise/application/runtime/integration_runtime.py).
- `python -m ventwise_core` reads a JSON scenario from a file or stdin through
  `serialization/json_codec.py`. No server endpoint or second active engine
  was found.
- The release builder vendors `src/ventwise_core` into the integration
  package. The package is duplicated only as a build artifact, not as a second
  source implementation.

## Existing rules and DDP/scoring components

The active engine has deterministic checks for required input, availability,
freshness, plausible values, window contact state, current weather/wind, and
forecast constraints. These checks are interleaved with scoring behavior:

- Perceived-temperature distance produces `open_score`, `close_score`, and
  `ventilate_score`.
- Humidity can increase opening or ventilation scores; wind can increase or
  reduce opening score.
- COâ‚‚ contributes to ventilation scoring and, at its threshold, directly
  forces `VENTILATE` after earlier safety checks.
- `HighestNetBenefitSelector` compares candidate benefits against a minimum
  and a runner-up margin; `_select()` separately ranks projected action scores.
- The aggregate engine result selects the room with the highest score.

Components associated with the score/objective architecture include:

- `CandidateScores`, `HighestNetBenefitSelector`, `ObjectiveRegistry`, and
  `ThermalComfortObjective`, `MoistureExchangeObjective`,
  `CarbonDioxideObjective`.
- `CandidateAssessment`, `BaselineAssessment`, `ImpactEstimate`,
  `OptionEvaluation`, `ExpectedEffect`, and `ExistingScoreProjection`.
- `HeuristicImpactEstimator`, score/benefit constants, objective
  contributions, score traces, and penalty traces.

These are not all merely dead legacy: several belong to the currently active
DDP and are consumed by adapters and tests. Remove or replace them only after
their consumers migrate.

## Runtime data inventory

| Classification | Data | Observed behavior/limits |
|---|---|---|
| Implemented and available | Indoor temperature per configured room | Required for a room decision; normalized to Celsius. |
| Implemented and optional | Indoor humidity | Used by perceived-temperature and moisture calculations when present. |
| Implemented and optional | Indoor COâ‚‚ | Sensor can be configured per room; COâ‚‚ decision influence is globally enabled/disabled in the composed engine. |
| Implemented and optional | Window contact sensors | Multiple contacts aggregate per room; individual sensors may be inverted. |
| Implemented and available | Outdoor temperature and humidity | Read from the selected weather source or configured override entity. |
| Implemented but optional | Current outdoor wind | Weather entity or configured override. |
| Implemented but optional | Current gust and pressure | Extracted from weather entity attributes when exposed. |
| Implemented but provider-dependent | Near-term hourly forecast | Coordinator asks the selected weather entity for hourly data and selects the most adverse usable point within two hours. Fields include temperature, humidity, wind, gust, condition, precipitation probability, and valid time. |
| Configured but unavailable as a source | Particulate matter and pollen | No sensor mapping, source selection, configuration, policy, or decision contract was found. |
| Does not exist in current model | Occupancy, room volume, window area, air-exchange rate, thermal inertia, causal room-response observations | Mentioned as future calibration ideas in older DDP documentation; not available as runtime decision input. |

The audit found no implemented PM2.5/PM10, pollen, smoke, or outdoor air
quality data. Introducing those would require new sources and is excluded by
the current no-new-data-source requirement.

### Normalization, quality, provenance, and freshness

Home Assistant adapters normalize supported temperature, humidity, wind,
pressure, and COâ‚‚ units and validate values/device classes before creating the
core snapshot. `Observation` retains canonical unit/value, timestamp, source
ID, availability, validity, quality reason, and original value/unit.

The core rejects unavailable/invalid values, future timestamps, stale data,
non-finite numbers, and implausible ranges. Default core freshness is 15
minutes when an observation has no per-field freshness override. The adapter
uses Home Assistant source timestamps where available and can substitute the
refresh timestamp for older adapters/test doubles without `last_updated`.
Forecast fetching is cached for 15 minutes; the selected forecast has its
valid time and a fetch/observation time.

Quality is less uniformly represented for weather condition and forecast
fields than for normalized numeric `Observation` values. This needs explicit
contract review in the migration; do not assume every forecast field already
has full source-quality propagation.

## Psychrometric functions

Pure functions in
[psychrometrics.py](../../src/ventwise_core/calculations/psychrometrics.py)
cover saturation vapor pressure, vapor pressure, perceived temperature,
absolute humidity, humidity ratio, conversion between humidity ratio and RH,
conversion from absolute humidity to RH, and pressure fallback. The perceived
temperature function is documented as a modest heuristic, not PMV or a
certified heat-index calculation. Standard atmospheric pressure is used when
measured pressure is absent.

## Window state and decision memory

The integration aggregates configured contacts: any open contact means the
room is open; all closed means closed; mixed or unavailable evidence yields
unknown. A configured but unknown contact blocks ordinary open/ventilate
advice. Known-open state suppresses duplicate open/ventilate advice, while a
known-closed state suppresses close advice. A hard safety event can request an
urgent `CLOSE` only when open state is known.

Per-room action hold/lockout memory is represented by `RoomGuardrailState` and
persisted with runtime markers in the Home Assistant config entry. The entry
also stores the last aggregate action signature/time, notification markers,
and diagnostic issue. There is no separate signal for whether a window was
opened manually. Manual opening is detectable only through a configured
contact sensor; no contact means the engine cannot observe it.

## Safety behavior currently implemented

- Current weather condition uses substring matching for severe tokens such as
  thunder, lightning, storm, hail, tornado, hurricane, and blizzard.
- Current wind defaults to a 12 m/s blocking threshold; gust defaults to 15
  m/s. These are core constants, not currently exposed as user settings.
- Forecast safety checks freshness and valid time. Forecast rain/pouring or
  storm/thunder/lightning/hail condition blocks. Precipitation probability at
  or above 60% blocks. Forecast wind/gust use the same configured wind/gust
  thresholds.
- If safety evidence is marked configured but current safety evidence is
  unusable, or configured forecast evidence is missing/stale, the core fails
  closed with `NONE` for new opening advice. If no safety evidence is
  configured, the current implementation can still permit ordinary opening.
- No particulate or pollen policy exists.
- `CLOSE` for a known-open room bypasses action hold/lockout. Notification
  safety can bypass stability/cooldown; bypass of quiet hours is controlled by
  a user setting and defaults off.

## Configuration and defaults

User configuration is handled by the Home Assistant config/options flows and
number entities. Available settings include global and room temperature and
humidity targets, selected indoor sensors, COâ‚‚ selection/enable/threshold,
outdoor weather or override sources and units, contact/inversion selection,
action hold/lockout, notification enable/targets, quiet hours, stability,
cooldown, and master enable.

Important existing defaults found in code:

| Setting | Current default/behavior |
|---|---|
| Global target temperature | 22 Â°C |
| Comfort temperature band in engine | Â±1 Â°C |
| Adapted temperature limits | 18â€“26 Â°C |
| Global target humidity | 50% |
| COâ‚‚ | Disabled; threshold 1000 ppm |
| Wind/gust block | 12 m/s / 15 m/s |
| Forecast precipitation block | 60% |
| Forecast cache/lookahead | 15 minutes / 2 hours |
| Ventilation prompt duration | 10 minutes, constant |
| Room action-change hold/lockout | 5 / 30 minutes |
| Notification stability/cooldown | 10 / 60 minutes |
| Minimum score | Config UI default is 0.35; the engine config receives it as meaningful-benefit threshold |

Some existing settings may be stale or have misleading names. In particular,
`soft_outdoor_threshold` is configured but did not appear in the active engine
path inspected. `minimum_score` affects both decision benefit threshold and
notification delivery. Verify exact UI exposure and migration compatibility
before changing these fields.

## Result contracts and coupled consumers

The action enum already has exactly `OPEN`, `VENTILATE`, `CLOSE`, and `NONE`.
Room and aggregate contracts also expose score, confidence, reason, trace,
candidate scores, baseline, option/candidate assessments, COâ‚‚ influence,
quality, urgency, and guardrail state.

Consumers tied to score or DDP internals include:

- Global and room Home Assistant score sensors, including ventilation score.
- Diagnostic attributes and serialized JSON scenario output such as
  `candidate_scores`, baseline, option evaluations, and trace.
- `decision_to_summary()` and multi-room aggregation, which use score to
  choose the best room.
- Notification `minimum_score` filtering and score-based severity/deduplication
  in coordinator/policy code.
- Tests for unit, integration, system, CLI schema, localization, and release
  package behavior.

Notification delivery is separate from environmental calculation in overall
flow, but its current decision to deliver still depends on score. No persistent
environmental history database, remote API, or automatic window control was
found. Runtime markers are stored in the config entry.

## Tests and validation commands

Existing test layers:

- Unit: `test_decision_engine.py`, `test_decision_pipeline.py`,
  `test_extensible_ddp.py`, `test_psychrometrics.py`, `test_units.py`,
  `test_standalone_evaluator.py`, `test_delivery_policy.py`, and adjacent
  runtime/localization/package tests.
- Integration: config flow/options, Home Assistant integration, coordinator
  runtime state, entity units, notifications, and translations.
- System: Home Assistant and user journey scenarios.

Documented validation commands include:

- `python scripts/run_tests.py` for all test layers through Docker Compose.
- `python scripts/run_tests.py --layer unit` for unit tests.
- `python scripts/run_tests.py --layer integration -- -k <filter>` for a
  focused integration run.
- `python scripts/check_localization.py --report` and `--strict` for catalog
  review and enforcement.
- CI also runs Home Assistant Hassfest, HACS validation, release packaging,
  and package tests.

No tests, lint, formatting, build, localization, or type-check commands were
run for this audit. The repository instructions describe the Docker test suite
as the reproducible path for Home Assistant integration/system tests.

## Documentation findings

Documentation does not consistently describe the current implementation or
the requested future design:

- `docs/ddp-architecture.md` and `docs/ddp-data-models.md` present scoring,
  objectives, baselines, and candidate selection as the active architecture.
- `docs/ddp-implementation-plan.md` describes the earlier DDP migration stages
  and optional calibrated estimator.
- `docs/scoring-model.md` explicitly defines the decision objective around a
  score and weights, contrary to the new requirements.
- `docs/INDEX.md`, `docs/ARCHITECTURE.md`, `docs/domain-model.md`,
  `docs/home-assistant-integration.md`, `docs/overview.md`,
  `docs/project-rules.md`, `docs/standalone-evaluator.md`, forecast guidance,
  and guardrail docs contain architectural or product claims to verify against
  the replacement.
- Development, testing, packaging, user, and release documents provide useful
  workflow facts, but are not authoritative descriptions of live decision
  behavior.
- `tests/fixtures/documentation_decision_matrix.yaml` should be reconciled
  against approved behavior; this audit did not verify every fixture row.

## Required clarifications

These are product decisions; no values or policies are inferred here.

1. **Missing safety evidence:** Which evidence must be present for
   `OPEN`/`VENTILATE`? Should the engine always fail closed without it, or only
   when a safety source is configured but unusable? Is forecast required?
2. **Weather/wind/gust/precipitation:** Which weather conditions block or
   request `CLOSE`? What exact sustained-wind, gust, and precipitation
   thresholds apply? Does any forecast rain block, or only probability above a
   threshold?
3. **Particulate/pollen:** Confirm these remain out of scope until supported
   sources exist, consistent with the no-new-data-source rule.
4. **Unknown window state:** With configured but unavailable contacts, should
   every action become `NONE`, or should specific actions remain possible?
5. **Comfort:** What global/per-room temperature band should apply? Should
   target humidity remain an input, become an explicit band, or cease to affect
   decisions?
6. **COâ‚‚:** Keep opt-in? What activation and recovery thresholds should apply?
   May elevated COâ‚‚ recommend `VENTILATE` when it is thermally unfavorable,
   provided safety checks pass?
7. **Ventilation duration:** What fixed duration should be used, should it
   vary per room, or should no duration be exposed?
8. **Forecast:** Keep the current two-hour window and 15-minute freshness? If
   hourly forecast is unavailable, block opening, ignore forecast, or use only
   current observations?
9. **Manually opened windows:** With a contact, should a manual opening simply
   count as an already-satisfied action, or may rules still recommend
   `CLOSE`/`VENTILATE`? Without a contact, manual opening is not observable.
10. **Multi-room aggregation:** How should one global action be chosen when
    rooms differ? Is an explicit action precedence desired, or should the
    global entity communicate that room-level results differ?
11. **Score-related UI/contracts:** Remove score sensors and fields, replace
    them with qualitative reasons/severity, or retain any score-like output
    strictly for compatibility? The decision engine itself must not use scores.

## Minimal target architecture proposal

1. Keep Home Assistant as the boundary that gathers and normalizes only
   currently supported data.
2. Keep an immutable snapshot with explicit validity, freshness, timestamp,
   and provenance; keep all I/O out of the core.
3. Replace scoring orchestration with one pure rule engine: validate evidence,
   apply safety veto/close precedence, evaluate approved COâ‚‚/comfort rules,
   apply window-state policy, and return explainable results.
4. Preserve the four-action enum and make per-room plus aggregate decisions
   deterministic under explicitly approved rules.
5. Keep notification delivery separate, replacing score filters/severity with
   approved discrete reasons or priorities.
6. Update JSON/diagnostic contracts to describe evaluated rules rather than
   candidates and scores. No HTTP API migration was identified.

## File-level incremental migration proposal

| Proposed step | Files/areas | Goal |
|---|---|---|
| Phase 01: approve policy and behavior matrix | This audit, `docs/ddp-implementation-plan.md` or replacement phase plan, decision matrix fixture, core behavior tests | Record approved rules and acceptance scenarios before changing behavior. |
| Phase 02: replace core decision path | `src/ventwise_core/engine/decision_engine.py`, engine modules, `src/ventwise_core/domain/decision_contracts.py` | Implement ordered deterministic rules while retaining `evaluate(snapshot)` composition initially. |
| Phase 03: adapt integration and memory | `custom_components/ventwise/application/runtime/integration_runtime.py`, `application/coordinator.py` | Preserve input collection, normalization, contacts, guardrail persistence, and delivery boundary; map new decisions into runtime. |
| Phase 04: migrate consumers/contracts | Core result contracts, `serialization/json_codec.py`, `sensor.py`, diagnostic attributes, notification policy/coordinator, unit/integration/system tests | Replace score-based surfaces and ensure UI/API/notification behavior matches rule results. |
| Phase 05: remove obsolete implementation/docs | Unreferenced score/objective/baseline/impact modules and exports, DDP/scoring docs, fixtures, translations if user-facing text changes | Delete legacy only after repository-wide consumer search and acceptance checks. |

Keep the integration operational by preserving collection and coordinator
responsibilities throughout. Cut over to a single decision source after the
new core and its tests are ready; do not run two engines in production.

## Phase 00 completion report

- **Phase identifier:** 00 â€” Decision engine audit
- **Status:** COMPLETED
- **Implemented changes:** None; read-only audit only.
- **Modified/removed files:** None during the audit.
- **Tests added/updated:** None.
- **Commands executed:** Read-only repository/status/file searches and source,
  configuration, tests, CI, and documentation inspection.
- **Actual validation results:** No tests, lint, formatter, build, localization,
  or type checks run; not required for this audit deliverable.
- **Acceptance criteria:** Engine/entry points, supported data, normalization,
  psychrometrics, window state/memory, config, safety behavior, consumers,
  UI/persistence/notifications, tests/commands, docs, legacy components,
  target architecture, and incremental file plan documented. Policy
  clarifications remain open by design.
- **Breaking changes:** None applied. Result schemas, JSON output, score
  sensors, diagnostics, and notification gating are identified as possible
  future breaking surfaces.
- **Assumptions/unresolved questions:** See Required clarifications; no new
  thresholds or product behavior assumed.
- **Remaining work:** Obtain policy decisions before implementation phases.
- **Suggested Conventional Commit:** `docs(audit): document decision engine redesign findings`
- **Can the next phase safely begin?** Not until safety, comfort, COâ‚‚,
  ventilation, forecast, window-state, aggregation, and score-surface policies
  are answered and accepted.
