# Decision Engine Redesign Progress

These documents are the persistent context for subsequent development sessions. Read the master specification and roadmap before resuming work; update this log with evidence as each phase advances.

## Current status

- **Current phase:** 2 — Domain Model & Physical Foundations.
- **Phase 1 status:** Complete locally. Required specifications and independent acceptance oracle are committed in `88607de`; current master remains authoritative.
- **Phase 2 status:** Complete locally; contracts and SI physical calculations are implemented and verified. They remain disconnected from the active Home Assistant legacy decision path.
- **Existing implementation status:** Standalone phases 2–4 core modules exist from earlier local work; active Home Assistant path still evaluates the legacy scoring engine.
- **Master specification:** Available and authoritative at `master-specification.md`; older entries saying it was absent describe an earlier state and are historical.

## Design decisions

| Decision | Rationale | Status |
|---|---|---|
| Treat the master specification as the general design authority. | Owner instruction. | Established |
| Permit breaking changes in later implementation phases. | Owner instruction. | Established |
| Remove the old system after redesign; do not preserve it for backward compatibility. | Owner instruction. | Established |
| Keep this initialization documentation-only. | Owner instruction. | Established |
| Use ASHRAE Fundamentals Chapter 1 SI/IAPWS saturation pressure: liquid water at `T >= 0 C`, ice below 0 C. | Explicit phase 1 reference convention; resolves the legacy liquid-water-only ambiguity and is testable against the cited source. | Established for phase 2 physical implementation |
| Treat moderate CO2 as an ordinary P4 need; only high CO2 receives the P2 bounded tradeoff priority. | Master section 8 lists ordinary needs separately from its explicit high-CO2 priority; preserves categorical precedence. | Established |
| A configured current HA weather code in the adverse set is a protective product constraint; unknown/unmapped code is not clear. | Conservative exposure policy; code set is explicit in `decision-policy.md`, and is not presented as a universal meteorological standard. | Established |
| Contactless bounded advice remains conditional; its reminder deadline starts at recommendation creation and never implies an observed session. | Deterministic choice permitted by master section 9; separates advisory timing from physical opening and delivery success. | Established |
| Forecast precipitation probability has no default threshold; use only an explicitly configured inclusive threshold and never inherit legacy 60%. | Master section 7 specifies forecast enablement/coverage but no probability limit; preserves user choice and avoids carrying an undocumented legacy policy. | Established |

## Open issues

- During phase 5, review HA public entities, config-entry/persisted-state migration, restart reconciliation, scheduler and notification retry behavior before implementation/cutover.

## Initialization verification log (historical)

- Initial Git status: clean on `test/v0.19.0-beta.1`.
- Repository instructions reviewed: `AGENTS.md` and `AGENTS.local.md`.
- Application code changes: none.
- Automated tests/build/lint: not run; documentation-only initialization, with no request to test implementation.
- Initial document and diff review was pending at initialization; phase 1 files were subsequently reviewed by filename and `git diff --check` (no whitespace errors). Untracked files are not included in ordinary `git diff` output.

## Earlier phase 1 initialization record (historical)

- Created `repository-audit.md`, `architecture.md`, `behavioral-specification.md`, `physical-models.md`, `decision-policy.md`, `temporal-model.md`, and `validation-scenarios.md` as a proposed implementation-independent contract.
- Physical claims and product policy are marked separately. Primary NIST, DOE and CDC sources are cited in `physical-models.md`.
- Full local pytest: 152 passed, 9 skipped, 14 setup errors due to sandbox-denied pytest temporary directory; missing HA and pytest asyncio plugin caused skips and a config warning. Retry with repository-local `--basetemp` also failed on directory permissions. This is not a clean baseline.
- Localization `--report` and `--strict`: passed. Docker CI, HA integration/system and authenticated headless lab checks: not run.

## Phase 1 audit/specification update (2026-12-04; local only)

- Reviewed repository instructions, current branch/status, master, roadmap and progress before editing. Audited source/config/runtime/entity/notification/persistence modules, tests, docs, manifests, scripts, dependency pins and CI workflow. Findings and KEEP/REFACTOR/REPLACE/REMOVE dispositions are in `repository-audit.md`.
- Replaced the abbreviated/contradictory derived specifications with a pure target architecture, typed behavioral contract, ordered categorical decision table, physical equations and applicability, temporal state machine contract, and independent acceptance scenarios DE-001 through DE-035 plus calculation vectors/invariants.
- Resolved product readings from the master: exact severity entry/equality semantics; ordinary P4 moderate CO2 vs P2 high CO2 bounded priority; adverse HA weather code set; inclusive safety/cap boundaries; humidity-only direction requires both humidity-ratio and idealized local RH response; contactless bounded advice is conditional and its reminder begins at recommendation issue time.
- Verified primary references: ASHRAE Fundamentals Ch. 1 equations for water/ice saturation and humidity ratio, Ch. 16 single-zone mass balance; NIST CO2 threshold paper; CDC/NIOSH CO2 limits; EPA outdoor ventilation cautions; WHO indoor cold guidance; EnergyPlus infiltration/ventilation heat balance. Links and applicability limitations are recorded in `physical-models.md`.
- Baseline this session: `python scripts/run_tests.py` blocked because Docker daemon pipe access returned permission denied. Host `python -m pytest -q tests/unit -p no:cacheprovider --basetemp=...` reached execution but emitted error markers and terminated in pytest temp-directory cleanup with `PermissionError`; no reliable final test summary is claimed. Localization `--report` and `--strict` passed. Hassfest/HACS/package, lint, formatter, type check, full HA integration/system, Docker Lab and headless checks were not run.
- `git diff --check` and final documentation review passed after the edits. No application code was changed. Do not commit automatically.
- Earlier gate status: phase 1 acceptance had been pending master-source reconciliation; this audit update reconciles it against the current master and closes the phase locally.

## Phase 2 local work (not remote completion)

- **Historical status at the time of this phase 2 entry:** standalone domain contracts and directional physical calculations were implemented, not integrated into the active engine. Phase 1 was then considered draft because the master source was absent; the current phase 1 audit above supersedes that source-status note.
- Added immutable observation, status, snapshot, configuration, need, effect, constraint, recommendation and temporal vocabulary in `src/ventwise_core/domain/physical_contracts.py`. No new score, weight or numeric confidence fields.
- Added thermal, moisture and CO2 exchange-direction functions, explicit estimated pressure, and constant-water-content RH diagnostic in `src/ventwise_core/calculations/physical_effects.py`. No exchange rate, achieved change or duration estimate.
- Physical assumptions: well-mixed directional exchange; liquid-water Magnus saturation formula within the existing calculation domain; fixed pressure basis for humidity-ratio intervals. Estimated pressure is labeled, and its uncertainty is not yet propagated. No default outdoor CO2 concentration is invented.
- Verification: 49 focused tests passed across new physical, existing psychrometric and active decision-engine suites. Localization `--strict` passed. Full HA/CI suite was not rerun here; phase 1 baseline already showed local environment setup errors. `git diff --check` passed for tracked changes. New tests include independent reference values, boundaries, uncertainty, missing data, immutability and configuration validation.
- Open: master-source reconciliation and unresolved product policy from phase 1; pressure uncertainty propagation before moisture boundary decisions; broader CI/HA regression verification in the supported Docker environment. No active application behavior was changed.

## Phase 3 local work (not remote completion)

- **Historical status at the time of this phase 3 entry:** the standalone current-state rule engine was implemented while its acceptance against the then-unavailable master source remained open. The active HA and legacy score paths were unchanged; current acceptance is governed by the phase 1 scenarios above.
- Acceptance tests were written first in `tests/unit/test_rule_engine_acceptance.py`; the initial run failed at import because the engine module did not yet exist. Tests then drove the implementation. Scenario expectations were retained. A separate needs-assessment test fixture was corrected from RH 75 to 76 because 75 equals its configured severe boundary; `DE-003` uses CO2 disabled when no sensor is configured. Neither changed a normative scenario outcome.
- Implemented independently testable needs, directional impacts, safety/forecast and operating constraints; explicit `UNKNOWN` and `NOT_APPLICABLE`; ordered rule IDs P0, P1, P1B, P3–P8; categorical urgency; all-room aggregate with deterministic headline. No score, weight or numeric utility.
- Static cases DE-001–DE-013 and DE-017–DE-020 are covered where their expected action is specified. DE-014 and DE-015 require session lifecycle, and DE-016's static uncertainty portion is covered; full hysteresis belongs to phase 4. DE-005's conditional alternative is recorded in `decision-policy.md`.
- Focused validation: 92 tests passed across new acceptance, phase 2 physical, legacy engine and pipeline suites, with the preexisting local `asyncio_mode` plugin warning. Localization `--strict` passed. `git diff --check` passed for tracked changes. HA/Docker full suite not run in this phase; new untracked files are not included in ordinary Git diff checks.
- Historical open items at that point: missing master source, product choices, pressure uncertainty, temporal behavior and supported-environment regression. The current master and phase 1 contract now resolve policy; implementation and regression evidence remain later-phase work.

## Phase 4 local work (not remote completion)

- Added `src/ventwise_core/engine/temporal_engine.py`: immutable previous/next memory, pending proposals, observed sessions, separate strategy, stop requests, source freshness and explicit reevaluation deadline. It wraps the phase 3 engine and has no Home Assistant dependency or implicit clock access.
- Added `tests/unit/test_temporal_engine.py` before implementation; the first run failed at import as expected. Deterministic sequences cover DE-014, DE-015, DE-016 and ignored/delayed interventions, autonomous contact changes, weather urgency, objective completion, sensor loss, operating limit, strategy switch, advisory mode, restart, duplicate/out-of-order updates and invalid timestamps.
- Semantics: session duration starts at verified OPEN transition observation. Initial open after restart has unknown opening time; `detected_at` is never substituted for `opened_at`. CLOSE remains a request until contact confirms CLOSED. Maximum bounded duration is a precautionary limit, not a predicted optimum. Ordinary hold and need hysteresis are distinct from notification delivery filters.
- Verification and residual risks are recorded in the final phase 4 handoff below.

## Phase 4 handoff

- Historical phase 4 handoff: the master source was then treated as absent, so its temporal parameters and unresolved product policy had not been reconciled. The current phase 1 documents supersede that source-status assessment.
- Phase 5 must define persistence projection, timestamp migration and HA scheduling of `next_reevaluation_at`. It must not serialize raw snapshots with private source identifiers or treat advisory reminders as observed sessions.
- Final phase 4 checks: 114 focused tests passed across temporal, static acceptance, physical, psychrometric and legacy decision suites; `python scripts/check_localization.py --strict` passed; `python -m compileall` for the new module passed; `git diff --check` reported no whitespace errors for tracked files. The preexisting local `asyncio_mode` warning remains. The full HA/Docker suite was not run in this phase; new untracked files are not included in ordinary Git diff checks.

## Phase 5 preflight (implementation pending)

- The phase 2–4 core remains green in a focused local run (65 passed, one preexisting pytest `asyncio_mode` warning). The working tree was clean before this preflight.
- The active HA coordinator still constructs and evaluates the legacy scoring engine twice per refresh; the new temporal engine is not wired in. The integration currently has about 62 Python lines referencing score/confidence terms, three score sensor classes, score-based notification filtering and version 7 persistence incompatible with observed-session semantics.
- Local environment has no `homeassistant` package, and Docker daemon access was denied. Thus the required setup, migration, coordinator, entity and notification integration tests cannot currently be executed here.
- Historical phase 5 preflight: `migration.md` was created with a field-by-field transition map; the master was then considered a placeholder and a source request was pending. The current master and phase 1 policy now supply those design inputs. No application code or active HA behavior was changed in that preflight.

## Persistent-context initialization audit (2026-12-04)

- The requested master specification is present at `master-specification.md` and is the general design authority for subsequent work. The roadmap and this progress log are also present and define the persistent context; future sessions should read all three before continuing.
- The master specification identifies itself as a complete consolidated specification, while earlier progress entries describe its source as unavailable or a placeholder. Those earlier entries are historical initialization notes; the current phase 1 audit has reconciled their source-related gates and recorded the chosen policy interpretations. Do not silently discard a future evidence-based reason to amend the specification.
- The roadmap records all seven requested phases, their dependencies, deliverables and completion criteria. The existing derived design and migration documents are retained as project context.
- This session reviewed `AGENTS.md`, `AGENTS.local.md`, the three requested documents and Git status. No application code was changed.
- Initial working tree was not clean: `master-specification.md` and `progress.md` had pre-existing local modifications; `migration.md` was pre-existing and untracked. These files were preserved and must not be overwritten as part of this initialization.
- Verification follow-up: updated the roadmap's present-tense source-status statements to match the available master while retaining earlier progress entries as historical records. Removed three trailing spaces from the master specification metadata; `git diff --check` now passes. Git reports a CRLF-to-LF normalization warning for `roadmap.md` only.
- No tests, builds or lint checks were run; this was documentation-only work.

## Phase 1 acceptance verification (2026-12-04)

- Confirmed `master-specification.md`, `roadmap.md`, `progress.md`, and all seven phase 1 deliverables exist and agree that the master is authoritative and phase 1 has a frozen, implementation-independent oracle.
- The phase 1 documentation commit is `88607de`. Its files were unchanged at the start of phase 2; Git status was clean.
- Ran the repository's canonical `python scripts/run_tests.py` under Docker with a new artifact directory after read-only inspection confirmed the `ventwise-test` Compose project had no running or stopped containers. Unit 190, integration 171, and system 6 passed (367 total); coverage 86.65%; exit code 0; the isolated Compose network was removed by the runner. This supersedes the earlier sandbox-blocked baseline attempts.

## Phase 2 implementation (2026-12-04; local only)

- Reviewed `AGENTS.md`, all documents in this directory, the phase 1 commit, and the clean pre-change working tree. Phase 1 acceptance was verified above.
- The repository already contained local phase 2–4 prototypes. Reviewed and refined the isolated phase 2 contracts and physical calculations; no active Home Assistant runtime, legacy psychrometric behavior, notification path, or persistence contract was connected or changed.
- Expanded immutable domain semantics for all data-quality states, estimates, time freshness, canonical unit validation, environmental needs/effects/constraints/recommendations, explicit pressure reference, global/per-room configuration and room overrides. Missing values use no numeric sentinel; there are no score, weight or numeric-confidence fields.
- Added `psychrometrics_v2.py` using ASHRAE Fundamentals Chapter 1 IAPWS-IF97 water saturation and IAPWS R14-08 ice saturation in Pa. Humidity ratio is kg/kg dry air. `physical_effects.py` propagates bounded T/RH/pressure intervals, labels the 101325 Pa reference pressure as estimated, rejects sea-level-corrected pressure for local psychrometrics, uses master comparison tolerances, and reports thermal, moisture-ratio, coupled RH and CO2 contributions independently. It predicts no exchange rate, achieved change or elapsed duration. The older `psychrometrics.py` remains unchanged for the live legacy path.
- Focused validation: 107 tests passed across new physical foundations, legacy psychrometric compatibility, static acceptance and temporal acceptance tests; one pre-existing host pytest warning reports unknown `asyncio_mode` because the host environment lacks the pinned pytest plugin.
- Final canonical Docker suite after the implementation: 220 unit, 171 integration, and 6 system tests passed (397 total); coverage 86.19%; exit code 0. Artifacts are isolated in `.test-artifacts-phase2-final-20261204`; Docker Compose removed its dedicated network.
- Remaining limitations: no humidity-effect policy integration is part of phase 2. Coupled RH direction is deliberately `UNKNOWN` when an input has a non-point uncertainty interval because the nonlinear derivative is not bounded by corner sampling. HA integration and temporal persistence remain phase 5. No formatter, linter or static type-check command is configured in the repository.

## Phase 3 implementation (2026-12-04; local only)

- Verified phase 2 physical foundations with focused unit tests before implementation; no active Home Assistant runtime was connected. The rule engine remains separate from legacy `engine/decision_engine.py` scoring.
- Added `engine/rule_engine.py`: immutable validated policy/configuration, independent indoor need assessment, physical impact assessment using phase 2 calculations, weather/forecast/operating/contact constraints, explicit precedence policy, per-room recommendations, and deterministic multi-room aggregation. The engine is pure and has no Home Assistant, persistence, notification, scoring, weight, or utility dependency.
- Began executable static acceptance tests from `validation-scenarios.md` before implementing the policy, then audited their coverage against the numbered scenario table and added missing static oracles. Expected actions and reasons are literal normative fixtures, not derived from engine output. Updated DE-033 and recorded rationale: its phase 1 interval `[-0.3, +0.5] degC` lies within the product's inclusive `0.5 degC` neutral comparison band, so the prior expected ambiguous sign was inconsistent with the declared comparator.
- Policy interpretation: high weather exposure takes precedence even with missing ambient sensors; unknown safety evidence blocks new opening; unknown window contact blocks physical OPEN but allows a conditional VENTILATE recommendation; conditions that require a bounded strategy are represented as strategy limits. High CO2 can justify bounded ventilation subject to thermal and operational margins. Humidity actions require agreement between moisture-ratio and coupled RH effects. No effect count or severity aggregation is used.
- Known product choices are configurable and are not represented as universal physical truths. Current precipitation has no implicit probability threshold; forecast probability is enforced only when explicitly configured. Forecast applicability uses timestamped points without interpolation. Current conditions use explicit adverse weather categories and wind/gust limits.
- Final verification: focused acceptance, assessment, temporal and phase 2 physical tests passed (145 passed; host pytest emitted one existing `asyncio_mode` unknown-option warning). `python -m compileall -q src tests` passed. The canonical Docker suite passed: 258 unit, 171 integration and 6 system tests (435 total); aggregate coverage 85.76%. Docker ran with the repository mounted read-only and reports under container `/tmp`; the temporary Compose network was removed afterward. `git diff --check` passes after whitespace cleanup. No formatter, linter or static type-check command is configured in the repository.
- Scope exclusions: no temporal session lifecycle beyond the static window-state policy, no HA runtime wiring, notifications, persistence migration or legacy removal. No commit was created.

## Phase 4 implementation (2026-12-04; local only)

- Verified phase 3 before temporal changes: the independent static acceptance, decision-engine, physical-foundation and psychrometric focused suite passed (145 passed, one existing host `asyncio_mode` warning). The previous phase 3 canonical Docker result is recorded above (435 total tests, 85.76% coverage).
- Audited the phase 1 temporal contract and found the existing prototype did not preserve forecast points, distinguish `NOT_CONFIGURED` contact, expire issued recommendations, stop a bounded session with unrecoverable timing, preserve a known contact through repeated old events, or enforce required-safety loss grace. Implemented those behaviors in the isolated temporal core without Home Assistant integration.
- Added explicit `PendingStage`, issue/expiry fields, and a `stabilized_decision` state name so policy debounce cannot be mistaken for user acceptance. Observed session identity and cap begin only from a valid contact transition timestamp. A first-open bounded session without recoverable opening time requests conditional reconciliation close.
- Added per-capability observation freshness, forecast preservation and point deadlines, source-order validation, duplicate idempotency, exact safety grace, active/idle recheck limits, sensor freshness deadlines, and conditional contactless bounded close reminders. Old contact observations do not regress the retained last-valid contact. Objective completion requires valid evidence for each initiating goal; spontaneous no-goal sessions are not auto-closed.
- Corrected the DE-014 oracle reason to normative `session_time_limit`. Added/expanded executable sequences for DE-015, DE-026, DE-028, DE-031 and DE-032. Expected results are based on temporal-model.md and validation-scenarios.md, including the exact 5-minute bounded cap and 10-minute advice expiry.
- Final verification after the latest code changes: focused temporal tests passed (37). The canonical Docker suite passed: 273 unit, 171 integration and 6 system tests (450 total), aggregate coverage 85.26%. The host run emits existing pytest warnings for unavailable `asyncio_mode` and an inaccessible `.pytest_cache`; the canonical container run has the required pytest plugins and no such warning. `python -m compileall -q src tests` and `git diff --check` passed. Docker reports were written under container `/tmp`.
- Boundary: no persistent serialization, HA timer scheduling, notification cooldown, migration, coordinator wiring or legacy removal was introduced. A bounded timer is maximum precautionary duration, not an optimal ventilation estimate. No commit was created.
## Phase 5 implementation (2026-12-05; local, acceptance pending)

- Read the repository instructions, master specification, roadmap, progress and all decision-engine specifications. Confirmed phase 4 implementation and the pre-change baseline of 450 canonical Docker tests from the previous handoff.
- Replaced the active coordinator runtime with `decision_runtime.py` plus the phase 3/4 temporal core. It now builds canonical observations from HA state, normalizes units and freshness, passes forecast evidence and room overrides, exposes current recommendation-domain entities, schedules core deadlines and reconciles physical session state from current contacts after restart. Temporal room sessions are intentionally not restored across an unobserved restart; only versioned notification event markers are persisted.
- Replaced score-based notification delivery with categorical recommendation delivery, quiet hours, cooldown and semantic event markers. Recommendation delivery remains separate from core decisions; each room recommendation is attempted independently. Added action-aware localized message fallbacks.
- Added config entry migration to version 8, including preservation of semantically equivalent values, explicit removal of score/action-guard fields and legacy entity registry cleanup. Added `migration.md` and updated current integration/user documentation.
- Removed the old runtime/scoring engine, score-oriented notification constants, score entity platform, obsolete score-only tests, old scoring docs and the old public core exports. Updated the release-package guard and unit conversion contract for the new core.
- Reworked integration tests around the current runtime and migration. Fixed deterministic HA timestamp fixtures so state observations are not accidentally in the future, and changed one stale need-kind assertion to the current `co2_dilution` contract. The first integration run was 193 unit passes, 102 integration passes/19 failures, and 3 system passes/1 failure. After fixes, the latest integration run passed 106 and failed 15; failures remain in config-setup observation availability, temporal deadline/event notification paths, and translation label/help contracts. The system journey oracle was updated to reflect the documented 60-second ordinary stabilization, but the updated system layer has not yet been rerun.
- `python scripts/check_localization.py --strict` passed before the latest localized notification catalog cleanup and notification-enabled labels. Re-run before acceptance. `python -m compileall` and `git diff --check` have not yet been rerun after the latest edits. No lint, formatter, type checker or hassfest check has been run.
- Remaining acceptance blockers: make all integration/system tests pass without weakening the documented behavior; verify multiple urgent room deliveries, setup/unload/reload and state event races; rerun localization, compile and canonical full suite; finish a functional source search for legacy scoring references. No commit was created.
- Latest canonical full run: unit 193/193 passed; integration 112 passed and 9 failed; system 3 passed and 1 failed. The remaining integration failures are `test_real_config_entry_setup_creates_entities_and_unloads_cleanly`, `test_coordinator_rechecks_after_temporal_hold_deadline`, `test_options_save_waits_for_updated_runtime_and_entities`, `test_clearing_optional_bindings_keeps_ventwise_entities_available`, `test_real_window_events_suppress_satisfied_advice_and_notifications`, `test_real_state_events_do_not_redeliver_an_unchanged_recommendation`, `test_quiet_hours_block_automatic_delivery_in_a_real_ha_runtime`, `test_channel_failure_is_reported_without_claiming_delivery`, and `test_comfort_target_help_is_present_and_removed_controls_are_absent`. The system failure is `test_onboarding_sensor_update_and_reload_journey`. Subsequent edits added localized notification enablement and removed old notification catalog keys; strict localization then passed, but the canonical suite has not been rerun after those edits.
- `python -m compileall -q custom_components/ventwise src/ventwise_core tests` and `git diff --check` passed before the latest catalog edits; strict localization passed after the latest catalog and strings changes. No lint/type-check/hassfest was run. Phase 5 remains in progress and acceptance blocked on the failures above.
- Verification update: after adding the missing localized notification labels and delivery-failure title, integration tests report 114 passed / 7 failed; the two focused notification and comfort-translation regressions pass. System tests report 3 passed / 1 failed (`test_onboarding_sensor_update_and_reload_journey`). Latest verified overall component counts are unit 193/193, integration 114/121, and system 3/4. The remaining seven integration failures are all in the real HA runtime/coordinator cases listed above. Localization strict, compileall and diff-check pass. Acceptance remains pending.
