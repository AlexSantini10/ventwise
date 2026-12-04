# Decision Engine Redesign Roadmap

This roadmap organizes the seven owner-defined phases. The complete master specification at `master-specification.md` is authoritative for design intent. Earlier phase handoffs that say its source was unavailable record the state at the time they were written; use the current master and the latest status in `progress.md` for ongoing work.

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

The seven phase 1 deliverables are in this directory. The repository audit, independent architecture/behavior/physical/policy/temporal specifications and fixed acceptance scenarios are documented against the current master. **Phase 1 is complete locally.** The initial sandboxed baseline attempts were blocked, then the official Docker suite passed under approved elevated access during phase 2 (see `progress.md`). Phase 2 uses these documents as its frozen behavioral oracle; any required master change needs a rationale and progress record.

## Phase 2 handoff

Historical phase 2 handoff: standalone contracts and physical primitives were implemented locally and are not wired into the active path. Earlier acceptance notes predate the populated master. Current physical requirements and pressure uncertainty handling are specified in `physical-models.md`; phase 2 must demonstrate them with independent tests before moisture results drive decisions. See `progress.md` for local verification history and environment limitations.

**Current phase 2 result:** the isolated domain contracts and ASHRAE/IAPWS SI physical foundations have been reviewed against the current master and implemented locally. Independent physical reference/boundary tests and the canonical unit, integration and system suite pass. The active HA scoring path is unchanged. See the latest phase 2 entry in `progress.md` for exact commands, counts and limitations. Phase 3 may now implement the decision policy using these contracts; it must consume both water-content and coupled-RH effects for humidity goals and retain their distinct meanings.

## Phase 3 handoff

**Current phase 3 result:** the standalone current-state engine implements needs, directional effects, current/forecast safety constraints, categorical conflicts, recommendations, and deterministic multi-room results. Static DE scenarios have independent executable oracles and temporal sequence scenarios exercise the phase 4 lifecycle. Neither core is connected to active Home Assistant runtime. Phase 5 owns persistence, timer integration and legacy removal. See `progress.md` for verification and remaining limitations.

## Phase 4 handoff

**Current phase 4 result:** the standalone temporal reconciler tracks issued recommendations, observed contact, observed sessions, bounded caps, grace periods, hysteresis, out-of-order events and reevaluation deadlines. Fixed-time temporal sequence tests pass. No Home Assistant runtime or persistence wiring has been added; those are phase 5 deliverables. See `progress.md` for final verification evidence and limitations.

## Phase 5 handoff (in progress)

The implementation is being integrated into the active Home Assistant path and the old scoring modules/configuration are being removed. Do not treat phase 5 as accepted until the complete canonical suite and the runtime acceptance criteria pass. Current verified test and search results are recorded in `progress.md`.
