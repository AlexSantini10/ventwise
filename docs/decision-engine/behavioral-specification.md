# Behavioral specification

**Status:** Normative phase 1 contract for the phase 3 current-state implementation. This document and the stable scenario rows remain the expected-behavior source; implementation changes do not revise these expectations by themselves. Temporal transitions and Home Assistant delivery/cutover remain in their later phases.

## 1. Inputs and evidence semantics

An evaluation is a pure function of an immutable room/environment snapshot, effective validated configuration, prior temporal state, and an explicit timezone-aware evaluation instant. Each observation carries a canonical unit, source identity/provenance, observation time, quality/status, and an optional uncertainty interval. The result is per-room and records the applicable rule, evidence, assumptions, and next evaluation deadline.

Use the following evidence states without numeric sentinels:

| State | Meaning | Permitted decision use |
|---|---|---|
| `MEASURED` | Valid source value with usable observation time | Use within configured freshness and uncertainty bounds |
| `ESTIMATED` | Explicitly derived or assumed value | Use only where policy permits; expose the assumption and limit |
| `MISSING` | Expected observation absent | Unknown; never zero or favorable |
| `STALE` | Observation older than its source-specific freshness limit | Unknown for current-state reasoning; preserve historical context |
| `INVALID` | Non-finite, out-of-domain, unit-invalid, future-dated, or otherwise rejected | Unknown; expose validation reason |
| `NOT_CONFIGURED` | User did not configure the capability | Not assessed; do not invent a source or let an optional capability veto unrelated decisions |
| `DISABLED` | Capability intentionally disabled | Excluded from need assessment; preserve the distinction from missing |

An uncertainty interval must be wholly beyond an entry/exit boundary before asserting the corresponding categorical fact. Overlap means `UNKNOWN` or boundary-pending, not rounded into a favorable result. Room-local requirements remain local; shared outdoor evidence may be reused with its provenance.

## 2. Needs and severity

Needs are assessed from indoor observations and configured resident targets, independently of outdoor conditions. A favorable outdoor condition cannot create an indoor need. Minimum needs are cooling, warming, dehumidification, humidification, and air exchange when an explicitly enabled CO2 capability is configured.

With the initial master defaults, the desired thermal interval is inclusive `[20, 24] C`; temperature outside it is a thermal need. A need is HIGH at or beyond `T <= 18 C` or `T >= 26 C`; between the comfort edge and high-entry boundary it is MODERATE. Desired RH is inclusive `[35, 60]%`; below/above is a moisture need, HIGH at or beyond `RH <= 25%` or `RH >= 70%`. Enabled CO2 has MODERATE entry at `>=1000 ppm` and HIGH at `>=1500 ppm`. The corresponding exit boundaries are hysteretic as listed in master section 7. A configured uncertainty interval that straddles a threshold is `UNKNOWN`/boundary-pending. At exact desired-band endpoints there is no need; at exact severe-entry/operational boundary, use the inclusive comparator shown here. All values remain product defaults, not health or safety laws.

Each need has one of `ABSENT`, `MODERATE`, `HIGH`, `UNKNOWN`, `DISABLED`, or `NOT_CONFIGURED`, an observed value/range, target band, entry/exit boundary, evidence quality, and stable reason. Mutually exclusive directions within one dimension must not both be active. Product target bands and severity thresholds are configurable policy, not physical constants, health diagnoses, or universal standards. Use hysteresis separately for entry and exit; do not sum or numerically rank unlike severities.

CO2 is an optional occupied-space ventilation proxy. With no enabled indoor CO2 observation, do not manufacture a need or a periodic ventilation request. An enabled but unavailable sensor yields `UNKNOWN`, not `ABSENT`. Outdoor CO2, if absent, may use only the master-approved labeled ambient assumption; that assumption supports plausible dilution, never measured proof or a guaranteed result.

## 3. Ventilative contribution versus realized change

For each active need, separately classify the direction of exchanging air as `IMPROVES`, `WORSENS`, `NEUTRAL`, `UNKNOWN`, or `NOT_APPLICABLE`. Direction refers to a simplified comparison of outdoor and indoor air under declared mixing assumptions. It is not a prediction that the room reaches an endpoint or changes by a numeric amount.

- Thermal contribution follows indoor/outdoor dry-bulb difference relative to a cooling or warming need, after uncertainty and configured deadband.
- Moisture contribution compares humidity ratio at the two states; RH alone cannot establish water removal. Report the coupled RH response as conditional because temperature changes saturation pressure.
- CO2 dilution is directionally possible only if outdoor concentration is lower than indoor, measured or under the explicitly labeled allowed estimate.
- A numerical future temperature/RH/CO2 change, duration-to-target, or air-change rate is out of scope without calibrated airflow, volume, source terms, mixing and envelope data.

Missing optional RH or CO2 does not invalidate an independent thermal assessment. Unknown required thermal evidence blocks ordinary opening. Unknown required safety evidence blocks new opening. Unknown is never treated as neutral, zero, safe, or an improvement.

## 4. Constraints and decision precedence

Evaluate hard constraints before ordinary needs. Keep constraints distinct from effects: a forecast can prohibit an option without constituting a physical benefit, and a constraint cannot be compensated by other goals.

The ordered policy is:

1. **P0 known current protective hazard:** if a configured and fresh current weather/wind/gust/precipitation observation violates its explicit limit, prohibit ventilation. If a window is observed open, recommend urgent `CLOSE`; if closed, `NONE/already_closed`. Unknown contact produces conditional close advice without claiming closure.
2. **P1 hard operational stop:** a configured operational boundary already reached, or a confirmed adverse direction that would cross it, prohibits the action. If observed open, request prompt `CLOSE`; distinguish operational stop from a verified meteorological emergency. A recovery direction remains admissible where it does not worsen another higher-priority constraint.
3. **Required evidence / safety availability:** block new ordinary opening when essential indoor/outdoor thermal evidence, configured contact state, or configured required safety input is missing, invalid, stale, or uncertain. A known P0 close remains available despite unrelated missing data. For an already-open window, use only the explicit safety-data grace policy, then precautionary close with uncertainty wording.
4. **Current high CO2 need (P2):** may take priority over a high thermal or humidity comfort need only through the master-approved monitored, bounded strategy, within operational thermal margin, with no known hard RH violation and all stop observations available. CO2 thresholds are advisory product policy, not an ASHRAE or medical limit.
5. **High thermal/humidity needs (P3), then ordinary configured needs (P4):** allow a supported beneficial direction when no higher-priority block or unacceptable worsening applies. A high thermal or humidity need may tolerate an explicitly allowed ordinary comfort compromise; do not permit intentional worsening of a different active need of equal or higher priority without an explicit categorical rule.
6. **Adverse effects and conflicts (P5):** a verified/material adverse effect, potential excursion across the opposing comfort edge, or an unmonitorable tradeoff vetoes sustained opening. A bounded session is allowed only if its permitted tradeoff is explicit, current observations can monitor it, the operational margin holds, and stop conditions and cap are active. If two same-priority high needs conflict and no strategy avoids worsening either, return `NONE/conflict`.
7. **Minimize unnecessary intervention (P6):** if no need is established, no directional contribution is established, or only neutral/unknown effects remain, choose `NONE` with an explicit reason. Do not close a spontaneously open window merely because no need was detected; close for a verified hazard, actual adverse effect, established stop condition, or expired bounded session.

No score, weighted sum, count of improvements, severity arithmetic, or hidden utility resolves a conflict. The decision table in `decision-policy.md` is normative and supplies applicability/fallback behavior.

## 5. Action, strategy, observed state

These are separate dimensions:

| Output | Meaning |
|---|---|
| `OPEN` | Recommend beginning a sustained, monitored ventilation strategy by opening the window. It is advisory and does not imply the window opened or that ventilation may continue indefinitely. |
| `VENTILATE` | Recommend beginning/continuing a bounded monitored session. Physical action is still opening/keeping open; the strategy adds a binding cap and stop/recheck conditions, not a predicted successful duration. |
| `CLOSE` | Recommend ending a known or conditionally inferred session. It is a request, never evidence that the window closed. Urgency and reason distinguish protective, operational, and ordinary session termination. |
| `NONE` | No new physical action is justified or available. A separate status explains `CONTINUING`, `NO_NEED`, `BLOCKED`, `CONFLICT`, `UNKNOWN`, `ALREADY_IN_STATE`, or `INSUFFICIENT_EVIDENCE`; `NONE` alone must not hide an error. |

Physical window position is `OPEN`, `CLOSED`, `UNKNOWN`, or `NOT_CONFIGURED`. Strategy is `IDLE`, `SUSTAINED`, or `BOUNDED`. Session state is separate from pending recommendation and notification state. A recommendation never asserts a physical state transition.

## 6. Window contact modes

- **Configured, confirmed closed:** only a justified `OPEN`/`VENTILATE` request is actionable; never emit actionable `CLOSE`.
- **Configured, confirmed open:** never emit a new opening action. Continue with `NONE/continuing` while admissible; recommend `CLOSE` when a stop condition applies.
- **Configured, unknown/unavailable:** no new ordinary opening. Preserve the last known state only as history. A verified hazard may produce conditional close advice. Apply the specified current-safety grace to an existing open session; do not call uncertainty a known hazard.
- **Not configured:** allow explicitly conditional advisory `OPEN`/`VENTILATE` when otherwise admissible. Do not claim position, opening, closure, elapsed-open time, or successful ventilation. A conditional reminder timer is not an observed session timer.
- **Spontaneous opening:** create an observed session only from a fresh contact transition. Assess it independently; do not auto-close merely for absence of need.
- **Already open on first observation/restart gap:** opening time is unknown. Do not fabricate elapsed duration. Reconcile conservatively; never restart a bounded cap as though freshly opened.

## 7. Forecast, weather, and missing evidence

Use current observations for current hazards and forecasts only for configured future exposure constraints. Forecast issue time, valid interval, horizon coverage, and freshness are separate facts. Stale, uncovered, or inapplicable forecast is not a verified storm. If forecast checking is configured as required, missing coverage blocks a new opening. If the short horizon is adequately covered and safe but longer coverage is adverse or insufficient, allow at most an otherwise-admissible monitored bounded strategy. An adverse forecast cannot create a thermal/moisture/CO2 benefit.

For unconfigured optional safety channels, report `NOT_CONFIGURED`; do not claim comprehensive safety. For configured required safety evidence unavailable, follow the evidence rule and expose why. Physical thresholds and their defaults in the master are product engineering choices, not structural safety certification.

## 8. Multi-room behavior

Evaluate every enabled room independently with its own targets, overrides, observations, contact/session state, and trace; shared outdoor observations may be common inputs. Preserve all simultaneous actionable recommendations, especially multiple protective closes. Room input order cannot affect results. Aggregate output is a display/notification summary only: headline precedence is protective close, session termination, high need, ordinary action, then stable room identifier. Aggregation never discards room-level actions and never uses numeric scores.

## 9. Environmental decisions and notifications

Environmental evaluation is complete before delivery policy runs. Notification enablement, notify target availability, quiet hours, deduplication, notification success, stability/cooldown and retries may suppress or delay delivery only; they cannot change room action, strategy, needs, constraints, or core result. Safety urgency bypasses ordinary persistence and cooldown; quiet-hours bypass follows explicit setting. Disabled notifications and unavailable channels still prevent delivery. A failed send is not a successful notification marker. Conditional advice and repeats must be identified as such.

Every delivered or suppressed result references the unchanged environmental decision and a delivery trace. Debug and entity surfaces distinguish core recommendation from delivery status.

## 10. Decision traceability and open policy

Each result must expose room ID, evaluation time, action, strategy, urgency, observed contact state, needs/severity, directional effects, constraints, selected rule, reason codes, assumptions, source quality, stop conditions, session identity/status, and earliest next reevaluation. Localized text explains what evidence was measured or assumed and why an action was allowed or blocked.

The initial numeric policy defaults are those explicitly listed in master specification section 7. They are product defaults and need empirical review; do not recast them as physical law. Before implementation freezes public behavior, resolve and record: categorical classification of any exact boundary condition not already defined by section 7; which source channels are mandatory for each safety mode; whether contactless bounded reminders require successful notification delivery; and how materially conflicting high non-CO2 needs are categorized when neither bounded strategy avoids worsening. If no approved rule resolves such a conflict, the specified result is `NONE/conflict`, not an invented tie-break.

## Temporal implementation status

Phase 4 implements the explicit temporal contract in `temporal-model.md` as a pure wrapper around the current-state evaluator. Recommendations expire independently of observed window state; sessions start and end only from valid contact observations. Timers, persistence and delivery state remain adapter responsibilities for phase 5.