# Temporal model and session lifecycle

**Phase 1 contract:** temporal behavior is part of the decision specification, not an implementation detail. Values below come from master section 7. A request/notification is never evidence that a user moved a window.

## 1. Independent state dimensions

Per room, keep these concepts distinct:

| State | Values / fields | Source of truth |
|---|---|---|
| Observed contact | `OPEN`, `CLOSED`, `UNKNOWN`, `NOT_CONFIGURED`; observation time and quality | Fresh configured HA contact observation only |
| Recommendation | action, reason/rule, issue time, expiry, pending/accepted/expired/superseded | Core output and optional integration acknowledgement; never physical state |
| Strategy | `IDLE`, `SUSTAINED`, `BOUNDED` | Current policy/session reconciliation |
| Observed session | stable ID, opened time if observed, detection time, strategy, initiating needs, starting/latest conditions, stop conditions, cap/deadline, termination reason/time | Verified contact transition and temporal core |
| Stability/hysteresis | prior categorical need/decision, candidate transition, `since`, evidence signature | Unique current observations under configured persistence; notification state excluded |
| Delivery | semantic notification key, last attempted/successful time, channel, suppression/failure | Notification adapter only |

Never collapse recommendation persistence into session duration, session timer into notification cooldown, or observed contact into desired state.

## 2. Clock and observation ordering

The core receives explicit aware `evaluated_at`; no wall-clock reads. Compare elapsed intervals in a timezone-safe manner (prefer a monotonic elapsed-clock projection supplied by adapter where reliable). Every reading has its own `observed_at`; a coordinator update time does not refresh unchanged sensor data. A forecast has source/fetch time, issue time if available, valid-from/to and coverage.

- Future-dated evidence is invalid for current decisions until reconciled.
- Evidence older than its capability-specific freshness default becomes `STALE`.
- Duplicate event/evaluation cannot count as a second independent persistence sample.
- An older contact observation cannot replace a newer known position.
- Out-of-order inputs never regress stored state; reject or record as historical.
- On clock discontinuity/restart, validate timestamps and deadlines. Do not extend an expired session or reset its cap as newly opened.
- A timer/deadline callback must reevaluate even without sensor change. Return/schedule the earliest relevant future deadline: source freshness expiry, pending recommendation expiry, forecast boundary, stability completion, safety grace expiry, bounded cap, or active periodic recheck.

## 3. Events and transitions

Events are: fresh contact transition, sensor update, weather/forecast update, config change, scheduled reevaluation, notification outcome, integration restart/unload. Environmental evaluation and delivery outcome are separate transitions.

| Event | Required transition |
|---|---|
| Verified `CLOSED -> OPEN` | Start observed session at contact observation time. Attach compatible unexpired strategy if present; otherwise classify spontaneous open. The recommendation itself is not evidence that caused the opening. |
| First observation `OPEN` / restart gap | Record `detected_at`; `opened_at` remains unknown. Do not claim elapsed duration. Reconcile cap conservatively; if a bounded cap cannot safely be recovered, request close rather than restart the cap. |
| Fresh `OPEN -> CLOSED` | End observed session at contact time, clear incompatible pending close, and evaluate future need from closed state. Do not attribute user action to VentWise without evidence. |
| `OPEN` recommendation pending | Create proposal expiry (default 10 min); do not create session, start cap or say window open. On expiry clear proposal; later reevaluation may produce same advice without duplicate notification. |
| Contact temporarily `UNKNOWN` | Preserve last observation as historical, suspend new ordinary openings. A verified hazard may generate conditional close advice. Existing session is marked unverified; apply safety-data grace only where configured. |
| No contact configured | Advice remains conditional; no observed session or elapsed-open claim. A bounded reminder deadline starts from recommendation creation (master default validity/cap semantics); it is only a conditional reminder, not a physical-open timer. A notification retry/failure does not move or prove the timer was received. |
| Strategy becomes `BOUNDED` in an existing session | Same observed session identity/opened time. Do not reset cap. If cap already expired, close immediately. |
| Need resolves / benefit is lost / ordinary adverse trend | Start ordinary persistence where specified (60 s default); if sustained at expiry, close a known-open session. Higher-priority independent justification may continue only if it satisfies policy and cap. |
| Verified current hazard / hard operational stop / bounded cap expiry | Immediate close request; bypass ordinary persistence and notification cooldown. |
| Required safety evidence lost | Block new opening immediately. For already open, start safety uncertainty grace (60 s); after grace recommend precautionary close, distinctly labeled unknown and not known hazard. A known adverse reading bypasses grace. |
| Ignored open advice | Proposal expires; no session/time estimate. Re-evaluate current observations normally. |
| Duplicate/backward timestamp or changed input at same timestamp | Do not advance persistence; reject/record invalid ordering according to core input contract, with deterministic output/error. |

## 4. Stabilization, hysteresis and deadlines

Ordinary need entry/exit uses configured bands and separate hysteresis. Ordinary recommendation transitions require continuously matching current evidence for the configured persistence (default 60 s); a contradictory/stale evidence event resets the pending proposal. Hard protective close, operational hard stop and session cap do not wait. Ordinary persistence must be implemented in one authoritative temporal layer, not separately in engine, coordinator and notification policy.

Separate timing parameters and meanings:

| Parameter | Default | Starts from | Effect |
|---|---:|---|---|
| Thermal need exit hysteresis | 0.5 C | boundary evidence | Avoid boundary flapping |
| RH need exit hysteresis | 3 percentage points | boundary evidence | Avoid boundary flapping |
| CO2 moderate entry/exit | 1000 / 800 ppm | current CO2 evidence | Product need hysteresis |
| CO2 high entry/exit | 1500 / 1300 ppm | current CO2 evidence | Product severity hysteresis |
| Ordinary persistence | 60 s | first continuous qualifying proposal | Confirm ordinary state/stop; not urgent stop |
| Safety evidence grace | 60 s | required current safety evidence becomes unavailable while session open | Then precautionary close; known hazard closes immediately |
| Bounded-session cap | 5 min | verified opening observation when known | Binding maximum; recheck sooner on evidence/stop |
| Open recommendation expiry | 10 min | recommendation creation | Expire pending advice; not opening duration |
| Active/idle reevaluation | <=60 s / <=5 min | last evaluation | Fallback timer in addition to earlier deadlines/events |

Do not treat these defaults as calibrated estimates or universal durations. Tests use injected instants exactly at, just before and just after each deadline.

## 5. Session termination and continuation

A bounded session closes at the earliest applicable condition: verified protective hazard, hard operational limit, cap expiry, loss of a required observation needed to monitor the tradeoff after its applicable grace, material adverse condition/overshoot, or stabilized completion/loss of initiating benefit, unless a separately allowed higher-priority goal supports a new strategy. A bounded session cannot be converted to sustained merely to evade the cap; a later session requires observed close and fresh evaluation. A verified open window with no need and no adverse condition is not automatically closed only because no need was detected.

A `CLOSE` result is a stop request. Session end is recorded only when contact confirms closed. Without contact, retain “unverified” and never report closed, elapsed ventilation, completed session or achieved target. For a known-open session restored after restart, preserve a trustworthy earlier `opened_at`; if continuity is uncertain, mark discontinuity and do not claim duration.

## 6. Restart and durable state

Persist a versioned minimal projection, not full raw snapshots by default: room key, verified contact position/time, session ID/opened time if known, detected time, strategy, cap/stop deadlines, initiating needs, pending recommendation expiry, categorical previous states needed for hysteresis, and separate delivery markers. Validate schema, unique room IDs, aware timestamps, ordering and nonnegative durations on restore. Invalid/inconsistent state is discarded with diagnostic reason and conservative reconciliation from fresh sensors. State migration must not turn old action guards/signatures/notification timestamps into a physical opening/session. Migration is phase 5 and requires a field mapping/backup/recovery plan.

## 7. Temporal acceptance invariants

1. Recommendation alone never creates observed session or opening time.
2. Session duration starts only at verified opening; first-open/restart-gap has unknown opening time.
3. Verified close ends session; close recommendation alone does not.
4. Hard stop and bounded cap cannot be delayed by ordinary persistence, cooldown or quiet hours.
5. Duplicate events do not satisfy persistence; out-of-order events do not regress state.
6. Every pending item and active session has an explicit deadline or event that can change it.
7. Contactless output remains conditional; a reminder is not proof of receipt or window position.
8. Restore never silently resets elapsed cap or asserts continuity across a gap.

See `validation-scenarios.md` for fixed sequences and exact transition oracles. Persistence representation, HA timer API and options migration remain phase 5 decisions, not phase 1 implementation.
