# Decision Engine Redesign Progress

These documents are the persistent context for subsequent development sessions. Read the master specification and roadmap before resuming work; update this log with evidence as each phase advances.

## Current status

- **Initialization:** Local documentation prepared; not committed or pushed.
- **Current phase:** 4 — Temporal Reasoning implemented locally; phase 1 master-source acceptance remains open.
- **Implementation:** Standalone phases 2–4 implemented; active HA path still uses the legacy engine.
- **Master specification source:** Not available in the initializing session. `master-specification.md` records this limitation and awaits the supplied source.

## Design decisions

| Decision | Rationale | Status |
|---|---|---|
| Treat the master specification as the general design authority. | Owner instruction. | Established |
| Permit breaking changes in later implementation phases. | Owner instruction. | Established |
| Remove the old system after redesign; do not preserve it for backward compatibility. | Owner instruction. | Established |
| Keep this initialization documentation-only. | Owner instruction. | Established |

## Open issues

- Obtain and incorporate the authoritative master specification source, then trace each requirement to policy and scenarios.
- Confirm severe need bands, freshness and sensor uncertainty rules, required safety evidence, unacceptable cross-domain worsening, categorical priority for CO2 versus thermal harm, and contactless session behavior. No arbitrary numeric value is approved by these drafts.
- Review HA public entity and persisted-state migration impacts before later implementation.

## Verification log

- Initial Git status: clean on `test/v0.19.0-beta.1`.
- Repository instructions reviewed: `AGENTS.md` and `AGENTS.local.md`.
- Application code changes: none.
- Automated tests/build/lint: not run; documentation-only initialization, with no request to test implementation.
- Initial document and diff review was pending at initialization; phase 1 files were subsequently reviewed by filename and `git diff --check` (no whitespace errors). Untracked files are not included in ordinary `git diff` output.

## Phase 1 local work (not remote completion)

- Created `repository-audit.md`, `architecture.md`, `behavioral-specification.md`, `physical-models.md`, `decision-policy.md`, `temporal-model.md`, and `validation-scenarios.md` as a proposed implementation-independent contract.
- Physical claims and product policy are marked separately. Primary NIST, DOE and CDC sources are cited in `physical-models.md`.
- Full local pytest: 152 passed, 9 skipped, 14 setup errors due to sandbox-denied pytest temporary directory; missing HA and pytest asyncio plugin caused skips and a config warning. Retry with repository-local `--basetemp` also failed on directory permissions. This is not a clean baseline.
- Localization `--report` and `--strict`: passed. Docker CI, HA integration/system and authenticated headless lab checks: not run.
- Final phase 1 acceptance is pending master-source reconciliation and owner decisions listed above. No application code was changed.

## Phase 2 local work (not remote completion)

- **Status:** implemented standalone domain contracts and directional physical calculations; not integrated into the active engine. Phase 1 remains draft because the authoritative master source is absent. The owner's phase 2 request is treated as authorization for this bounded implementation, not as evidence that phase 1 acceptance gates passed.
- Added immutable observation, status, snapshot, configuration, need, effect, constraint, recommendation and temporal vocabulary in `src/ventwise_core/domain/physical_contracts.py`. No new score, weight or numeric confidence fields.
- Added thermal, moisture and CO2 exchange-direction functions, explicit estimated pressure, and constant-water-content RH diagnostic in `src/ventwise_core/calculations/physical_effects.py`. No exchange rate, achieved change or duration estimate.
- Physical assumptions: well-mixed directional exchange; liquid-water Magnus saturation formula within the existing calculation domain; fixed pressure basis for humidity-ratio intervals. Estimated pressure is labeled, and its uncertainty is not yet propagated. No default outdoor CO2 concentration is invented.
- Verification: 49 focused tests passed across new physical, existing psychrometric and active decision-engine suites. Localization `--strict` passed. Full HA/CI suite was not rerun here; phase 1 baseline already showed local environment setup errors. `git diff --check` passed for tracked changes. New tests include independent reference values, boundaries, uncertainty, missing data, immutability and configuration validation.
- Open: master-source reconciliation and unresolved product policy from phase 1; pressure uncertainty propagation before moisture boundary decisions; broader CI/HA regression verification in the supported Docker environment. No active application behavior was changed.

## Phase 3 local work (not remote completion)

- **Status:** standalone current-state rule engine implemented in `src/ventwise_core/engine/rule_engine.py`; active HA and legacy score paths unchanged. The owner explicitly requested phase 3 while the phase 1 master-source gate remains open. This does not constitute acceptance of the missing master specification.
- Acceptance tests were written first in `tests/unit/test_rule_engine_acceptance.py`; the initial run failed at import because the engine module did not yet exist. Tests then drove the implementation. Scenario expectations were retained. A separate needs-assessment test fixture was corrected from RH 75 to 76 because 75 equals its configured severe boundary; `DE-003` uses CO2 disabled when no sensor is configured. Neither changed a normative scenario outcome.
- Implemented independently testable needs, directional impacts, safety/forecast and operating constraints; explicit `UNKNOWN` and `NOT_APPLICABLE`; ordered rule IDs P0, P1, P1B, P3–P8; categorical urgency; all-room aggregate with deterministic headline. No score, weight or numeric utility.
- Static cases DE-001–DE-013 and DE-017–DE-020 are covered where their expected action is specified. DE-014 and DE-015 require session lifecycle, and DE-016's static uncertainty portion is covered; full hysteresis belongs to phase 4. DE-005's conditional alternative is recorded in `decision-policy.md`.
- Focused validation: 92 tests passed across new acceptance, phase 2 physical, legacy engine and pipeline suites, with the preexisting local `asyncio_mode` plugin warning. Localization `--strict` passed. `git diff --check` passed for tracked changes. HA/Docker full suite not run in this phase; new untracked files are not included in ordinary Git diff checks.
- Open: missing authoritative master source; owner decisions on tradeoffs and default/configuration values; pressure uncertainty near moisture boundaries; phase 4 session termination and stability; supported-environment full regression run.

## Phase 4 local work (not remote completion)

- Added `src/ventwise_core/engine/temporal_engine.py`: immutable previous/next memory, pending proposals, observed sessions, separate strategy, stop requests, source freshness and explicit reevaluation deadline. It wraps the phase 3 engine and has no Home Assistant dependency or implicit clock access.
- Added `tests/unit/test_temporal_engine.py` before implementation; the first run failed at import as expected. Deterministic sequences cover DE-014, DE-015, DE-016 and ignored/delayed interventions, autonomous contact changes, weather urgency, objective completion, sensor loss, operating limit, strategy switch, advisory mode, restart, duplicate/out-of-order updates and invalid timestamps.
- Semantics: session duration starts at verified OPEN transition observation. Initial open after restart has unknown opening time; `detected_at` is never substituted for `opened_at`. CLOSE remains a request until contact confirms CLOSED. Maximum bounded duration is a precautionary limit, not a predicted optimum. Ordinary hold and need hysteresis are distinct from notification delivery filters.
- Verification and residual risks are recorded in the final phase 4 handoff below.

## Phase 4 handoff

- Master specification remains a placeholder. Temporal parameter values and unresolved phase 1 product policy cannot be reconciled with an authoritative source yet.
- Phase 5 must define persistence projection, timestamp migration and HA scheduling of `next_reevaluation_at`. It must not serialize raw snapshots with private source identifiers or treat advisory reminders as observed sessions.
- Final phase 4 checks: 114 focused tests passed across temporal, static acceptance, physical, psychrometric and legacy decision suites; `python scripts/check_localization.py --strict` passed; `python -m compileall` for the new module passed; `git diff --check` reported no whitespace errors for tracked files. The preexisting local `asyncio_mode` warning remains. The full HA/Docker suite was not run in this phase; new untracked files are not included in ordinary Git diff checks.
