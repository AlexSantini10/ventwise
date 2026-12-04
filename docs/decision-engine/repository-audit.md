# Repository audit (phase 1)

## Scope and evidence

Audit of `src/ventwise_core`, `custom_components/ventwise`, `tests`, `docs`, scripts, manifests and CI on `test/v0.19.0-beta.1`. The master specification file still lacks the source document. Consequently this audit distinguishes observed behavior from proposed policy; it cannot assert conformance to the missing source.

## Active path

1. `config_flow.py` and `configuration/options_flow.py` collect global sources, room sources, targets, overrides, window contacts, CO2 options and notification settings. `configuration/configuration_helpers.py` and `limits.py` validate and normalize persisted options.
2. `application/coordinator.py` listens for HA state changes and timed refreshes, fetches and caches forecast data, and reads weather plus room sources. `units.py` converts temperature/wind units. `application/runtime/integration_runtime.py` builds `IntegrationConfig`, room profiles and a timestamped `DecisionSnapshot`, including source provenance and quality.
3. `src/ventwise_core/engine/decision_engine.py` evaluates rooms. It rejects missing/stale/invalid essential observations, handles weather/forecast and contact gates, computes perceived temperatures and moisture, produces candidate scores, then applies action guardrails. `evaluation_pipeline.py`, `objective_registry.py`, `heuristic_impact_estimator.py`, `candidate_selector.py` provide option and objective projections. Aggregation selects one room by score, with deterministic tie order.
4. Runtime converts the core result to `RecommendationSummary`, applies room recommendation gates, and separates calculated/core from delivered results. The coordinator evaluates `notifications/policy.py` for enabled channel, duplicates, quiet hours, stability, cooldown and minimum score; `notifications/service.py` renders localized messages and sends mobile/HA persistent notifications. Manual/debug notification paths are separate.
5. `sensor.py`, `binary_sensor.py`, `number.py`, `switch.py`, `time.py`, `button.py` expose recommendations, measurements, diagnostics, settings and manual requests. `__init__.py` sets up/migrates entries. Runtime markers and action guards are serialized through config entry state; options are persisted through HA config entries.

## Component disposition

| Area | Evidence | Disposition | Reason |
|---|---|---|---|
| HA source collection and unit conversion | `coordinator.py`, `units.py` | REFACTOR | Retain adapter role; make source quality and forecast provenance explicit. |
| Config and options flows | `config_flow.py`, `configuration/*` | REFACTOR | Preserve usable UI but revise contracts, validation and obsolete score controls after policy approval. |
| Canonical observations, provenance and result trace | `domain/decision_contracts.py` | REFACTOR | Useful immutable boundary; remove score and ambiguous core/delivered coupling. |
| Psychrometric primitives | `calculations/psychrometrics.py` | KEEP | Physically grounded conversions with explicit domain checks; document approximation and pressure uncertainty. |
| Perceived temperature heuristic | `psychrometrics.py` | REPLACE | `0.08` vapor pressure adjustment and clipping are product heuristics, not a physical temperature model. |
| Scoring, objective weighting, selector | `decision_engine.py`, `objective_registry.py`, `candidate_selector.py`, `evaluation_pipeline.py` | REPLACE | Selection depends on scores, net benefit, margins and arbitrary weights, contrary to requested policy. |
| Heuristic impact estimator | `heuristic_impact_estimator.py` | REMOVE | Assumed mixing factor and fixed `-500 ppm` CO2 effect are uncalibrated predictions. |
| Room action guards and persisted markers | `decision_engine.py`, `integration_runtime.py` | REFACTOR | Keep explicit transition state, correct priority of urgent safety and distinguish decision from delivery state. |
| Forecast and weather gates | `coordinator.py`, `decision_engine.py` | REFACTOR | Preserve protective intent; formalize freshness, applicability and uncertainty. |
| Notification policy and service | `notifications/*` | REFACTOR | Keep downstream delivery boundary; remove dependence on decision score and preserve reason identity. |
| HA entities and localization catalogs | entity modules, `translations/*` | REFACTOR | Keep observable interface where useful; score entities become obsolete after contract change. |
| Legacy score/compatibility contracts | `CandidateScores`, score sensors, `DecisionOutdoor` alias, DDP scoring docs | REMOVE | Superseded by typed needs/effects/policy; no post-redesign compatibility layer requested. |
| Tests, release packaging, CI | `tests/*`, scripts, `.github/workflows/*` | REFACTOR | Replace score-confirming assertions with independent acceptance scenarios; preserve integration and packaging checks. |

## Documentation and implementation discrepancies

- `docs/domain-model.md` lists only `open/close/none`, while the active enum and engine include `ventilate`.
- `docs/scoring-model.md` calls the engine pure but describes scoring as the goal; the requested replacement prohibits score-based policy.
- The impact estimator records a directional assumption yet emits numeric temperature, humidity and CO2 deltas without a measured exchange rate; these cannot be treated as realized room changes.
- `docs/scoring-model.md` calls 18–26 C an indoor safety range; that range is a product comfort setting, not a universal safety law.
- `docs/decision-engine/master-specification.md` contains a placeholder, not the promised master requirements. This is the principal traceability gap.

## Baseline and dependencies

`pyproject.toml` requires Python >=3.11 and declares pytest/coverage dev extras. CI uses a pinned Docker image with Home Assistant dependencies and runs localization, unit/integration/system and package checks. Local Python 3.12 lacks `homeassistant` and the pytest asyncio plugin: nine HA tests skipped and one `asyncio_mode` warning. `python -m pytest -q -p no:cacheprovider` yielded **152 passed, 9 skipped, 14 errors**; errors arise from `PermissionError` creating pytest temporary directories under the sandboxed Windows temp root. A retry with `--basetemp temp/phase1-pytest` also hit sandbox permissions. These are environment failures, not demonstrated application failures. `python scripts/check_localization.py --report` and `--strict` both passed. Docker CI and authenticated HA browser checks were not run.
