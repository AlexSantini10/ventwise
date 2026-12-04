# Target decision architecture

## Boundary and contracts

`HA sources → validated observations → room/environment snapshot → physical directional effects → needs and constraints → ordered policy → room decision → aggregate view → HA entities → independent notification policy → delivery`.

The pure core accepts an explicit evaluation instant and immutable canonical snapshot. It performs no I/O, clock reads, HA calls, notification delivery or persistence. Each observation carries value, unit, source, observation time, validity and provenance. A room decision carries needs with severity, directional ventilative effects, hard constraints, selected action/strategy, confidence/quality and stable reason codes. The adapter owns source acquisition, config migration, scheduling and durable state. The notification layer consumes decisions without changing them.

## Model distinctions

- **Physical action:** open, keep open or close a window; contact state determines which is meaningful.
- **Strategy:** sustained exchange or bounded ventilation session with reassessment. Strategy is not an actuator command.
- **Recommendation:** `OPEN`, `VENTILATE`, `CLOSE`, `NONE`; `VENTILATE` means a bounded session with recheck, not a predicted duration or guaranteed effect.
- **Ventilative contribution:** sign of exchange toward outdoor air under mixing assumptions. **Realized environmental change:** requires an exchange rate, room volume, sources, envelope and observed follow-up; no numeric forecast without calibration.

Per-room decisions remain independently inspectable. Aggregate output identifies all actionable rooms and a stable display priority; it must never erase a room safety close. Ranking uses constraint class, active-session termination, need severity category and stable room identifier, never summed scores.

## Evolution and migration

Later phases may break existing contracts as authorized. Remove score artifacts and legacy execution only after new integration, migration path and validation are ready. No code change is part of phase 1. Design choices that affect HA public entities, persistence format or defaults require explicit review before those later changes.

## Phase 2 implementation boundary

`domain/physical_contracts.py` and `calculations/physical_effects.py` are new, standalone core modules. They coexist with the legacy `decision_contracts.py` and `decision_engine.py`; neither HA nor the active engine imports them. Observations distinguish measured, estimated, missing, stale, invalid, unconfigured and disabled states. Immutable snapshots and configurations carry room identity; need/effect/constraint/recommendation/temporal types are vocabulary only. `assess_goal` classifies a supplied need against a physical direction, without generating needs, deciding conflicts or selecting recommendations. Policy and session transitions remain later phases.

## Phase 3 implementation boundary

`engine/rule_engine.py` implements a separate `DecisionEngine` over the phase 2 contracts. It has pure `assess_needs`, `assess_impacts`, `assess_constraints`, and `assess_operating_constraint` functions. The engine is not imported by the active Home Assistant runtime or legacy score engine. All policy thresholds are explicit constructor inputs; the module has no score, utility, weight or wall-clock read. Its return value preserves every room result and selects a deterministic headline by protective urgency, severe-need urgency, action class and stable room ID. It emits stop-condition codes but does not manage a session lifecycle.

## Phase 4 temporal boundary

`engine/temporal_engine.py` reconciles phase 3 decisions with immutable prior state. It owns observation chronology, pending recommendations, observed sessions, strategy changes, stop requests and reevaluation deadlines. It does not own notification cooldown, physical actuation, HA event subscriptions or persistence serialization. The observed contact remains the only evidence of a physical opening/closure; a recommendation is never used as that evidence.
