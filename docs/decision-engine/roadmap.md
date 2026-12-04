# Decision Engine Redesign Roadmap

This roadmap organizes the seven owner-defined phases. The master specification at `master-specification.md` is authoritative for design intent. Its source content was not available during initialization; phase details below are work structure and completion gates, not inferred engine requirements.

## Phases

| Phase | Dependencies | Deliverables | Completion criteria |
|---|---|---|---|
| 1. Repository Audit & Behavioral Specification | Master specification source available | Inventory of current decision behavior and dependencies; behavior specification; requirement-to-evidence traceability | Existing behavior and replacement scope are documented; ambiguities and migration/removal implications are recorded; owner requirements are traceable. |
| 2. Domain Model & Physical Foundations | Phase 1 | Domain model, units and quantities, physical assumptions and constraints | Model and physical foundations are explicit, internally consistent, and reviewed against the master specification; open questions are recorded. |
| 3. Decision Engine | Phase 2 | Engine design and implementation with observable decision outputs | Specified decision behavior is implemented with focused evidence for success, boundary, and failure cases; no unsupported rules are introduced. |
| 4. Temporal Reasoning | Phase 3 | Temporal model and implementation, including required time-dependent reasoning | Time semantics, transitions, and boundary behavior meet specification; deterministic validation evidence is recorded. |
| 5. Home Assistant Integration & Legacy Removal | Phases 3–4 | Integration changes, updated entities/interfaces as specified, removal of superseded legacy system | Integration uses the new engine; obsolete implementation is removed; no legacy compatibility path remains; user and operational docs reflect behavior. |
| 6. Validation & Hardening | Phases 1–5 | Regression, boundary, integration, and failure validation; hardening findings and resolutions | Acceptance criteria are covered; relevant repository quality checks pass or deviations are explicitly recorded; no blocking defects remain. |
| 7. Final Review & Documentation | Phase 6 | Final architecture and behavior documentation; review summary and release readiness evidence | Documentation matches delivered behavior; traceability is complete; residual risks and unrun checks are disclosed; final review is recorded. |

## Dependency flow

`1 → 2 → 3 → 4 → 5 → 6 → 7`

A phase may refine its own deliverables as evidence emerges, but changes to master requirements must be justified and recorded in `master-specification.md` and `progress.md`. Do not treat this sequence as authorization to begin implementation during the initialization phase.

## Persistent context

`master-specification.md`, this roadmap, and `progress.md` are the persistent context for subsequent development sessions. Read them before continuing redesign work and update progress and decision records as work advances.

## Phase 1 handoff

The seven phase 1 deliverables are in this directory. The repository audit and a proposed, independently testable policy are documented. **Phase 1 is not accepted as complete:** the authoritative master specification source is still absent, so requirement traceability and several categorical product choices cannot be frozen. See `progress.md` for the precise gates. Phase 2 must not treat provisional policy choices as approved requirements.

## Phase 2 handoff

The requested standalone contracts and physical primitives are implemented locally and tested in isolation. They do not consume unresolved policy thresholds and do not alter the active path. Acceptance against the authoritative master specification remains pending its source, and pressure uncertainty must be addressed before using a near-boundary moisture result to drive decisions. See `progress.md` for verification evidence.

## Phase 3 handoff

The current-state rule engine and executable static acceptance tests are implemented locally. Its policy is isolated from legacy scoring and Home Assistant. Full temporal session scenarios DE-014–DE-016 remain in phase 4; integration remains phase 5. Formal acceptance against the master specification is pending receipt of its source and confirmation of unresolved product choices noted in `progress.md`.

## Phase 4 handoff

The standalone temporal reconciler and deterministic sequence tests implement observed session lifecycle, explicit deadlines and stabilization. DE-014 and DE-015 are executable; DE-016 has static uncertainty and temporal oscillation coverage. The active HA adapter is unchanged. Formal acceptance against the missing master source and integration/persistence migration remain outstanding.
