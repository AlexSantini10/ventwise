# Target decision architecture

**Phase:** phases 1-4 design and isolated pure-core work are complete locally. The current-state and temporal engines remain disconnected from the active Home Assistant runtime, which still uses `engine/decision_engine.py` until phase 5.

## 1. Dependency direction and data flow

```text
Home Assistant entities and config entry
        │ source state, options, time events
        ▼
Adapter: validate source identity, state, units, timestamps and quality
        ▼
Canonical effective configuration + immutable observation snapshot
        ▼
Pure domain core
  1. room needs (indoor-only)
  2. directional physical contributions (indoor/outdoor)
  3. hard constraints and operating limits
  4. explicit categorical policy/conflict resolution
  5. temporal reconciliation and per-room decisions
        ▼
Per-room decision set + aggregate display projection + next deadlines
        ├─────────────► HA entities / diagnostics
        ▼
Independent notification eligibility and delivery adapter
```

Dependencies point inward from Home Assistant to the core. The core imports no Home Assistant package, coordinator, network, filesystem, notifier, implicit clock, mutable global configuration or random source. It accepts explicit inputs and returns immutable typed outputs. It performs no persistence; the adapter owns versioned serialization and restores only validated state.

The phase 3 current-state evaluator is implemented in `src/ventwise_core/engine/rule_engine.py`. It resolves needs, independent physical effects, safety/operating constraints, categorical strategy selection, room results and a deterministic aggregate headline. It consumes `physical_effects.py` and `physical_contracts.py` only. It does not import the active legacy engine or notification/runtime packages. Session transitions, persistence, delivery, and runtime cutover remain outside this phase.

## 2. Core boundaries and contracts

### Adapter / configuration boundary

Resolve global settings, per-room override precedence and enabled capabilities once per evaluation. Validate configured entity identifiers, supported units, finite numeric values, physical/domain ranges, timezones and duplicate room IDs. Normalize all quantitative core values to C, %, Pa, ppmv, m/s, seconds and kg water/kg dry air (display may use g/kg). Do not silently coerce invalid or missing values to defaults. A product default is applied only when a setting is absent by design; a configured but unavailable source remains unavailable.

Each `Observation[T]` contains `value`, canonical `unit`, `source_id` or safe provenance token, `observed_at`, `DataStatus`, uncertainty bounds (if known), and optional derivation metadata. Configuration provenance distinguishes user value, retained migration, product default and unavailable. Forecast carries fetched/issued time and explicit validity intervals/coverage.

### Pure domain core

The immutable input consists of effective `DecisionConfig`, room snapshots, shared outdoor evidence, previous per-room temporal memory and an aware `evaluated_at`. Evaluation emits every enabled room's `needs`, `effects`, `constraints`, selected `action`, `strategy`, status/urgency, stable rule/reason identifiers, assumptions, stop conditions, observed state/session state and earliest reevaluation time. No untyped `score` or scalar confidence is needed. Trace must record which evidence and ordered rule produced the decision.

Separate stages and types:

| Stage | Responsibility | Must not do |
|---|---|---|
| Need assessment | Classify indoor goal status/severity from indoor evidence and user targets | Read outdoor conditions, resolve conflicts, rank goals |
| Physical assessment | Classify directional ventilation effect per goal from valid indoor/outdoor state | Predict realized change without exchange flow/source model; choose action |
| Constraint assessment | Mark applicable hard blocks, operational margins, safety uncertainty and forecast admissibility | Invent a physical benefit or convert unknown to safe |
| Decision policy | Apply master precedence and explicit categorical conflict policy | Add/severity-weight/sum/count numeric values |
| Temporal reconciliation | Incorporate verified contact events, prior accepted recommendation, session lifecycle and deadlines | Infer a physical transition from recommendation or notification |
| Aggregate projection | Preserve all room results and produce stable headline | Drop urgent rooms, re-evaluate rooms, use score ranking |
| Notification adapter | Decide delivery eligibility and send localized messages | Alter environmental action, strategy, need or constraint |

### Home Assistant adapter

The coordinator must invoke the replacement core once per consistent snapshot, serialize state transitions, update entities, and schedule the earliest returned deadline even when no sensor changes. Listener setup/unload/reload, config changes, restore, cancellation, notification retries and state races remain adapter concerns. Core cannot depend on HA's service response or entity registry.

Persist a versioned, minimal temporal projection: current known contact observation/time, session identity/opened time where observed, strategy, stop/cap deadline, prior categorical states needed for hysteresis, pending recommendation expiry, and independent notification markers. Validate restored timestamps and schema, reconcile with fresh current observations after restart, and do not serialize raw snapshots/private source IDs without a clear need. No assumed migration mapping may transform old score/guard state into an observed session.

### Entity and delivery boundary

Per-room decision entities expose authoritative action/status, strategy, needs, effect directions, constraint reason, input-quality summary and session/deadline state. A summary entity selects a headline while preserving room details and all simultaneous urgent actions. Diagnostics are useful, bounded and avoid secrets/private sensor details. A separate delivery status/trace may report sent, suppressed, failed, or not applicable.

Notification eligibility consumes a completed decision plus delivery preferences: enabled state, configured/available channel, quiet hours, urgency, semantic deduplication, persistence if explicitly a delivery rule, cooldown and retry outcome. `minimum_score` must disappear. Notification success/failure cannot become evidence that a window changed or that a user saw advice.

## 3. Semantic distinctions

- **Physical action:** opening, keeping open or closing a window; it is not executed by VentWise.
- **Recommendation:** `OPEN`, `VENTILATE`, `CLOSE`, `NONE`, with reason/status and urgency.
- **Strategy:** `SUSTAINED`, `BOUNDED`, or `IDLE`; VENTILATE is a bounded strategy recommendation, not predicted air-change performance.
- **Observed position:** `OPEN`, `CLOSED`, `UNKNOWN`, `NOT_CONFIGURED`; only a fresh contact is direct evidence.
- **Session:** temporal record created/reconciled from observations; recommendation pending is not session start.
- **Directional contribution:** qualitative sign under stated physics; actual room change is a later observation, not an engine assertion.
- **Delivery:** separate notification outcome; suppression does not change recommendation.

## 4. Determinism, ordering and concurrency

For identical configuration, evidence, prior state and evaluation time, the core output (including order, rule IDs and deadlines) is identical. Sort rooms by stable ID for serialization/display tie-break. Results for one room are invariant to other-room order/content except for explicitly shared evidence. Preserve multiple simultaneous safety-close recommendations. If the HA adapter receives duplicate or out-of-order events, it must prevent state regression; duplicate samples do not count as extra stability evidence. A valid timer event can change temporal output without new sensor data only where the existing evidence and declared deadline permit it.

## 5. Legacy transition and disposition

The old core and new core may coexist temporarily while isolated phases are implemented. Cutover is one authoritative path: coordinator creates one snapshot, one core evaluation, one session reconciliation, and one notification eligibility evaluation per result. Remove score contracts, selectors, weighted objectives, score sensors/attributes, score threshold delivery, obsolete guards, and stale score documentation once migration/integration gates pass. User authorized breaking changes; no compatibility engine/fallback may remain after completion. Historical docs may explain migration but cannot advertise score execution.

Public HA contracts, entity IDs, config entry schema, persistence and translation impacts require explicit phase 5 design/review before implementation. This phase only defines the intended boundaries; it does not migrate them.

## 6. Traceability

- Master sections 2–3 → adapter/core boundary, evidence model and pure core.
- Master sections 4–8 → needs, physical effects, constraints and ordered policy.
- Master sections 9–11 → temporal state, explainable output and room aggregation.
- Master section 12 → HA coordinator, entity and independent delivery boundaries.
- Master section 13 → breaking migration and obsolete-entity handling, phase 5.
- `repository-audit.md` identifies the observed legacy path; `behavioral-specification.md`, `decision-policy.md`, `physical-models.md`, `temporal-model.md`, and `validation-scenarios.md` are the independent acceptance contract.

## Phase 4 runtime boundary

`engine/temporal_engine.py` consumes the phase 3 `DecisionEngine`, an immutable snapshot, explicit safety evidence, explicit temporal policy, and optional previous `TemporalMemory`. It returns decisions, updated per-room state and the earliest `next_reevaluation_at`. All clock reads and timers remain outside the core. The in-memory state contract is not yet a persistence format; phase 5 must define validation, versioning, restore and HA scheduling before wiring it to a coordinator.