# Independent acceptance scenarios

These are normative examples written before implementation. `safe` means verified no configured exposure block; `fresh` means within configured source-specific freshness. `T*`, `W*`, `C*`, `D` and `H` denote configured thermal, moisture, CO2, duration and stability policy values, not universal constants. Each row specifies configuration, observations, previous state, expected needs/effects/constraints, output, reason and transition. No legacy score is an oracle.

| ID | Configuration and observations | Previous state | Needs; effects; constraints | Expected recommendation, reason, transition |
|---|---|---|---|---|
| DE-001 | Fresh indoor hot beyond T*, outdoor cooler within acceptable endpoint; safe; contact closed | IDLE | Thermal PRESENT; cooling IMPROVES; none | `OPEN/thermal_improvement`; start sustained session and recheck |
| DE-002 | Fresh indoor cold, outdoor warmer toward T*; safe; contact closed | IDLE | Thermal PRESENT; warming IMPROVES; none | `OPEN/thermal_improvement`; same semantics in winter |
| DE-003 | Indoor at target; outdoor hotter; safe; contact closed | IDLE | All ABSENT; warming WORSENS; none | `NONE/no_need`; no session |
| DE-004 | Indoor hot, outdoor much colder across acceptable band; bounded strategy enabled; safe | IDLE, contact closed | Thermal PRESENT; cooling IMPROVES but sustained endpoint unsuitable | `VENTILATE/bounded_thermal`; start bounded session, recheck at D |
| DE-005 | Indoor RH high, outdoor RH also high but outdoor humidity ratio lower at different temperature | IDLE, contact closed | Moisture PRESENT; drying IMPROVES; none | `OPEN/moisture_improvement` only if endpoint/tradeoffs acceptable; otherwise `NONE/conflict` |
| DE-006 | Indoor dry, outdoor humidity ratio lower despite higher outdoor RH | IDLE | Moisture PRESENT; drying WORSENS; none | `NONE/no_established_benefit` |
| DE-007 | Indoor CO2 above C*, outdoor CO2 known lower; thermal exchange worsens beyond allowed tolerance | IDLE | CO2 PRESENT; dilution IMPROVES; thermal WORSENS; no weather block | `NONE/conflict` until explicit categorical priority permits tradeoff |
| DE-008 | Verified weather block, contact open, indoor CO2 high | BOUNDED | CO2 PRESENT; dilution possible; hard block | `CLOSE/protective_weather`; end session immediately |
| DE-009 | Verified weather block, contact closed | IDLE | Any need; hard block | `NONE/already_closed` |
| DE-010 | Contact configured but unavailable; otherwise beneficial and safe | IDLE | Thermal PRESENT; improvement; contact uncertainty | `NONE/insufficient_evidence`; no opening |
| DE-011 | Essential outdoor temperature stale; known open and verified severe weather | SUSTAINED | Thermal UNKNOWN; weather block | `CLOSE/protective_weather`; stale comfort input does not hide safety close |
| DE-012 | Essential temperature stale, no verified block | IDLE | Thermal UNKNOWN; effect UNKNOWN | `NONE/insufficient_evidence` |
| DE-013 | Missing pressure and moisture comparison straddles uncertainty boundary | IDLE | Moisture PRESENT; effect UNKNOWN; pressure estimated | `NONE/no_established_benefit` when moisture is sole need |
| DE-014 | Safe beneficial bounded session, elapsed time exactly D | BOUNDED, contact open | Need may remain; session end due | `CLOSE/session_end`; schedule independent of source update |
| DE-015 | Beneficial sustained session, contact confirms closed | SUSTAINED | Need PRESENT; effect IMPROVES; no block | Reevaluate as closed; `OPEN` only after configured stability, clear stale session |
| DE-016 | Reading oscillates across T* within uncertainty band | IDLE, contact closed | Need UNKNOWN/near boundary; effect uncertain | `NONE/no_established_benefit`; no alternating OPEN/CLOSE |
| DE-017 | Two rooms: one verified weather-blocked open, one thermal benefit closed | Mixed | First hard block; second benefit | First `CLOSE`, second no opening under shared exposure block; aggregate surfaces both and headlines protection |
| DE-018 | One safe room needs opening; quiet hours and notification cooldown active | IDLE | Need PRESENT; effect IMPROVES; no environmental block | Core `OPEN`; notification suppressed with reason; core unchanged |
| DE-019 | Contact absent, beneficial safe conditions | IDLE | Need PRESENT; effect IMPROVES; physical state unknown | Advisory `OPEN/unverified_window_state`; no claim of actual opening |
| DE-020 | Stale forecast predicts storm, current verified safe weather | IDLE | Need PRESENT; improvement; forecast inapplicable | Do not assert forecast hard block; apply explicitly configured unknown-safety policy |

## Invariants

1. Same snapshot, config, prior state and evaluation time produce identical decision, trace and next state.
2. Hard-blocked opening is impossible; verified safety close is never suppressed by comfort score, hold, quiet hours or notification cooldown.
3. No numeric realized room change or CO2 reduction is asserted without calibrated exchange and source terms.
4. Unknown/invalid/stale data never become measured zero or verified safe.
5. A room's recommendation is not altered by another room's score or notification state.
6. Notification suppression never changes environmental recommendation.
7. With known closed contact, `CLOSE` is not actionable; with known open contact, a new `OPEN` is not actionable.
8. Every actionable recommendation has a stable reason, evidence provenance and scheduled reevaluation condition.
9. Changing units without changing physical observations cannot change the decision.
10. Permuting rooms cannot change per-room results; aggregate tie resolution uses stable identifiers.

Before implementation, replace symbolic policy parameters with owner-approved configuration/defaults and freeze this suite. Any changed expectation requires a documented specification amendment with rationale, never a test adjustment made solely to match code.

## Phase 4 executable mapping

`tests/unit/test_temporal_engine.py` implements controlled-time sequences for DE-014 (exact bounded deadline and observed closure), DE-015 (closure clears a session and a new opening requires configured stability), and DE-016 (threshold oscillation remains pending). Additional sequences cover ignored and delayed recommendations, spontaneous contact changes, weather priority, emerging worsening, sensor-loss grace, contactless advice, restart with unknown opening time, strategy changes, duplicate and out-of-order events, future-dated sources, operating boundaries and invalid restored state. The fixtures supply explicit policy numbers to exercise boundaries; these numbers are test inputs, not endorsed defaults or universal limits.
