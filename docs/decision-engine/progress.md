# Decision Engine Redesign Progress

These documents are the persistent context for subsequent development sessions. Read the master specification and roadmap before resuming work; update this log with evidence as each phase advances.

## Current status

- **Initialization:** Local documentation prepared; not committed or pushed.
- **Current phase:** 1 — Repository Audit & Behavioral Specification (draft; acceptance blocked by missing master source and unresolved product policy).
- **Implementation:** Not started; explicitly out of scope for initialization.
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
