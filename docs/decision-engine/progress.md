# Decision Engine Redesign Progress

These documents are the persistent context for subsequent development sessions. Read the master specification and roadmap before resuming work; update this log with evidence as each phase advances.

## Current status

- **Current phase:** 1 — Repository Audit & Behavioral Specification documents prepared locally; no application code changed in this phase.
- **Phase 1 status:** Deliverables and acceptance oracle are complete locally. Baseline limitations and remaining later-phase integration work are recorded below.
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

- Run the canonical Docker/HA suite in an environment with permitted Docker daemon access; current baseline is blocked by sandbox pipe permissions. Do not mark integration/system baseline passed until it runs.
- During phase 2, implement against the ASHRAE/IAPWS references and validate the numeric fixtures and uncertainty propagation before allowing near-freezing humidity effects into policy.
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
