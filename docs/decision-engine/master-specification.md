# VentWise Decision Engine V2: Master Specification

**Repository path:** `docs/decision-engine/master-specification.md`
**Document status:** complete consolidated design specification; proposed explicit product-policy defaults in section 7. These defaults are not validated against real homes. The maintainer accepts them for the initial experimental release by explicitly adopting this document.
**Scope:** complete replacement of the legacy decision system, including the Home Assistant integration.
**Release target:** an operational, testable advisory system, ready for experimental deployment after integration verification. No machine learning or predictive control is required.

## 1. Objective and normative scope

Replace the existing heuristic scoring architecture with a deterministic, physics-informed, constraint-based, rule-based and state-aware decision engine. The difficulty with the legacy system is not determinism itself, but the arbitrary aggregation of physical quantities, preferences, risks and needs into comparable scores.

VentWise must answer the following questions independently:

1. What does the room need?
2. What physical contribution can exchanging indoor and outdoor air provide?
3. What is admissible under configured constraints?
4. Which needs conflict, and which explicit product policy resolves those conflicts?
5. Should the user open, briefly ventilate, close, or take no action?
6. When should the recommendation be reconsidered or terminated?
7. Should the integration deliver a notification?

The system must work without training, historical data, room-specific calibration, measured air change rates or a predictive model. It must degrade gracefully when optional sensors are unavailable. It is an advisory system, not an actuator, certified safety system, or comprehensive indoor air quality monitor. Never infer that a recommendation has been executed.

Breaking changes are authorized. Replace the old engine, its contracts, configuration, score-based entities and attributes, score-dependent notification filters, tests and documentation. No legacy runtime, compatibility engine, feature flag or fallback to scoring may remain after cutover. Migration code may read old configuration solely to migrate or explicitly reject it.

### 1.1 Precedence of specifications

This document is the master design contract. The approved behavioral specification, decision table, physical models, temporal model and acceptance scenarios refine it. Where an existing derived document conflicts with this master, identify the conflict and resolve it explicitly before modifying implementation or expected test results. Section 7 and section 13 supply explicit initial product-policy and migration decisions that were not numerically fixed in the original design brief. They supersede older ambiguous suggestions, not valid user settings or more conservative configured safety requirements.

Do not change unrelated work or overwrite existing user changes. Follow repository instructions, including `AGENTS.md`. Do not automatically commit, merge, push or release. At each phase report tests passed, failed and not run, blockers, decisions, and a suggested Conventional Commit.

## 2. Repository audit and architecture

Read the current implementation rather than relying solely on documentation. Trace the active execution path from Home Assistant sensors to notifications. Inspect core models, configuration and overrides, validation, forecast, contact state, persistence, lifecycle, entities, localization, config and options flows, test suites, dependency pins, CI and packaging. Inspect, if present:

- `src/ventwise_core/engine/decision_engine.py`
- `custom_components/ventwise/application/runtime/integration_runtime.py`
- `custom_components/ventwise/application/coordinator.py`
- `custom_components/ventwise/application/notifications/policy.py`
- `docs/ddp-architecture.md`
- `docs/ddp-data-models.md`

Classify existing components as KEEP, REFACTOR, REPLACE or REMOVE. Record baseline checks and pre-existing problems. Preserve components that remain semantically correct, particularly sensor normalization and validated physical calculations.

Target pipeline:

```text
Environmental observations
    -> validation and normalization (adapter)
    -> room state and needs assessment
    -> physical impact assessment + constraint assessment
    -> explicit decision policy
    -> temporal reasoning / session lifecycle
    -> per-room recommendations + aggregate view
    -> Home Assistant entities
    -> notification policy
```

The temporal layer may supply previous need states, pending recommendation state and deadlines to the policy. Hard constraints must be evaluated before any ordinary stabilization can suppress an action. Avoid duplicate decision logic between policy and state machine.

Core responsibilities may be organized into `domain`, `physics`, `assessment` and `engine` packages. Names and boundaries are illustrative; adapt to the actual project. Prefer cohesive pure functions and small typed models over speculative abstractions. Do not introduce placeholder modules for future features.

### 2.1 Pure core contract

The core must not depend on Home Assistant, network, filesystem, notifications or an implicit clock. Its input consists of immutable validated observations, effective configuration, previous per-room temporal state, explicit timezone-aware current time and optional relevant history. Its output consists of immutable decisions, updated state, structured diagnostics and relevant next-evaluation deadlines.

Identical inputs must yield identical outputs, including IDs and ordering where relevant. Core logic must not use random IDs, current system time or hidden mutable state. IDs may be supplied by an adapter or derived deterministically from the session identity and observation time.

### 2.2 Remove scoring

Remove global/action scores, weighted sums, normalization for action ranking, score margins, score thresholds, score aggregation, score-based notification eligibility and arbitrary confidence scores. Do not replace them with counts of benefits, ordinal severity arithmetic or hidden weighted utilities. Physical quantities, meaningful tolerances, configured bounds, time limits and diagnostic counts remain legitimate. No uncalibrated duration or impact magnitude predictions.

## 3. Observations and data quality

Support indoor/outdoor dry-bulb temperature, relative humidity, local atmospheric pressure, indoor/outdoor CO2 where configured, wind, gusts, weather conditions, precipitation, forecast, window contact and timestamp/provenance metadata. Support global and per-room configuration. Store units canonically: degrees Celsius, RH fraction or percent with a single explicit contract, Pa, ppm by volume, m/s, seconds, and kg water/kg dry air (display g/kg if useful). Never mix units implicitly.

Distinguish observed valid, assumed/estimated, missing, stale, invalid, not configured and disabled. No numeric sentinel for missing data. Reject non-finite quantities, physically impossible values, incompatible units and invalid timestamps. Distinguish local absolute pressure from sea-level corrected pressure. Validate forecast issue time, time coverage and interval timestamps. A retained sensor value is not proof of freshness; use observation semantics supported by the actual HA version and integration, not the timestamp of an unrelated coordinator refresh.

Degrade per capability, not per snapshot. Missing RH disables RH-dependent analysis, not independent thermal analysis. Missing optional CO2 disables CO2-derived needs, not thermal or moisture reasoning. A configured but unavailable safety input blocks new opening when required. An independently established safety close must still be produced when the window is confirmed open even if temperature or RH is unavailable. Missing temperature prevents ordinary opening when its thermal admissibility cannot be established. Never silently disable a configured safety constraint.

## 4. Needs assessment

Determine needs from indoor observations and configured objectives, independent of outdoor conditions. Model at least `COOLING`, `WARMING`, `DEHUMIDIFICATION`, `HUMIDIFICATION`, `AIR_EXCHANGE`. Status/severity is an explicit category, e.g. `ABSENT`, `MODERATE`, `HIGH`, `UNKNOWN`; distinguish disabled and not configured through capability metadata. Each assessment records the observed value, target band, entry and exit conditions, severity, reason and provenance.

Thermal needs use measured indoor air temperature and a configurable band. This is a practical air-temperature proxy for comfort, not full thermal comfort or a universal health limit. Use separate operational bounds. No outdoor apparent temperature in heat exchange calculations.

Humidity needs use indoor RH and configurable bounds. Do not infer condensation or mold from RH alone; quantitative surface condensation requires surface temperature and appropriate vapor information.

CO2 needs are optional, disabled by default for new configurations, and enabled only when configured. Use hysteretic concentration thresholds. CO2 is an occupancy-related ventilation indicator, not complete IAQ; low CO2 does not establish safety. No periodic ventilation recommendation merely because a CO2 sensor is absent. Any future periodic ventilation policy must be explicit, not invented as a fallback.

## 5. Physical impact assessment

Keep direction (increase/decrease/neutral/unknown) separate from utility with respect to a need (beneficial/detrimental/neutral/conditional/unknown). A direction is a contribution of ventilation under stated assumptions, not a forecast of the net room trajectory. An adverse potential over the course of continued opening must not be confused with the current local direction.

### 5.1 Thermal model

A conceptual lumped model is:

$$\frac{dT_i}{dt}=k(T_o-T_i)+q(t)$$

`k` has units s^-1 and `q` K/s. Do not estimate either coefficient without evidence. The sign of `T_o - T_i` outside the configured tolerance establishes the direction of the ventilation contribution for positive exchange. Other heat sources and thermal mass can dominate the measured evolution. A colder exterior contributes to cooling; a warmer exterior contributes to warming. Near-zero differences are treated as practically neutral, not exact equality.

Assess whether that direction helps the indoor need. Separately assess whether continued exchange could move conditions outside comfort or operational limits. An extreme exterior temperature is not proof that the room will reach it, but it does justify a restricted strategy and monitored stop conditions where a useful intervention is otherwise admissible.

### 5.2 Psychrometric model

Use validated standard saturation vapor pressure relationships, including the documented convention for below-freezing RH and the supported temperature range. Reuse existing code only after checking against independently sourced references. In the ideal moist-air approximation:

$$p_v=\phi p_{sat}(T)$$
$$w=0.621945\frac{p_v}{p-p_v}$$
$$\phi=\frac{p\,w}{(0.621945+w)p_{sat}(T)}$$

Here pressure is absolute in Pa, RH is a fraction, and humidity ratio is kg water/kg dry air. Reject invalid domains such as `p_v >= p`. A shared local pressure is normally adequate for comparing indoor and outdoor air. If pressure is absent or not local, use the documented shared fallback, mark the assumption and avoid claims of precision. The sign of `w_o - w_i` indicates the ventilation moisture contribution, not RH direction.

### 5.3 Coupled humidity and temperature

For an ideal adiabatic mixing thought experiment at common pressure, parameterize by dry-air mass fraction `a` of outdoor air:

$$w(a)=(1-a)w_i+aw_o$$
$$h(a)=(1-a)h_i+ah_o$$
$$h(T,w)\approx 1.006T+w(2501+1.86T)$$
$$T(a)=\frac{h(a)-2501w(a)}{1.006+1.86w(a)}$$

Enthalpy is kJ/kg dry air; temperature is Celsius. Evaluate RH through the inverse relation above. The model describes a hypothetical mixing path, not time, flow, wall heat transfer, occupant moisture production or actual room dynamics. If a hypothetical mixture would be supersaturated or outside the model domain, do not claim a valid RH trajectory; mark it conditional/unknown. Never assign a fixed air replacement fraction to a number of minutes.

For humidity-only opening, require evidence that the moisture exchange and the local RH response in the idealized mixing model both support the active RH need, with meaningful tolerances. An analytic local derivative or a numerically verified equivalent may be used. Treat inconsistent or ambiguous directions as `CONDITIONAL`, not a guaranteed benefit. Also assess RH of outdoor air hypothetically brought to current indoor temperature at unchanged humidity ratio as a separate moisture-exchange diagnostic. If it disagrees with the mixing response, expose that distinction. Do not use this diagnostic as a prediction of indoor RH. Assess potential deterioration of the opposing humidity objective, and reevaluate from actual readings during ventilation.

Example: indoor 20 C / 65% RH and outdoor 5 C / 90% RH can have lower outdoor humidity ratio while immediate RH during mixing rises. It is not automatically a justified humidity-only opening. An independent thermal or CO2 benefit can still justify a monitored intervention if the policy allows the compromise.

### 5.4 CO2

Conceptual mass balance for well-mixed air:

$$\frac{dC_i}{dt}=\frac{Q}{V}(C_o-C_i)+S(t)$$

Concentrations in ppm, `Q/V` in s^-1, `S` in ppm/s. Positive exchange with lower outdoor concentration provides a dilution contribution. With unknown outdoor concentration, a clearly marked ambient assumption can establish plausibility only; it is not a measurement and does not guarantee net reduction. If configured outdoor CO2 is invalid, treat the dilution assessment as unknown rather than silently replacing a failed sensor. No invented Q, V, ACH, time-to-target or effective removal rate.

### 5.5 Scope limits

VentWise cannot establish airflow magnitude, future indoor conditions, thermal comfort in the full physiological sense, surface condensation, indoor pollution or building safety with these inputs alone. Forecasts are external conditions, not predictions of indoor response. Models should be replaceable or enriched later by calibrated adaptive models without changing the meaning of safety constraints.

## 6. Constraint assessment

Represent each constraint with stable ID, status (`SATISFIED`, `VIOLATED`, `UNKNOWN`, `NOT_APPLICABLE`), observed evidence, applicability and consequence. Distinguish block-new-opening, require-close, limit-strategy and preference. A constraint must never be offset by a benefit or numerical score.

- **Current meteorology:** enforce configured severe weather, precipitation, sustained wind and gust rules. A known violation requiring closure wins over all ordinary goals. At a confirmed closed window, it prohibits opening rather than generating a close request.
- **Unknown required safety data:** block new opening. If an observed window remains open and a required current safety signal becomes unavailable, recommend precautionary closure after the ordinary uncertainty grace period in section 7; use non-emergency uncertainty wording. A known dangerous observation overrides that grace period. Forecast-only failure blocks new opening if required and prevents an ongoing open-ended recommendation; do not label it an observed storm.
- **Operational temperature:** when already at/beyond a lower bound, forbid further cooling; when at/beyond an upper bound, forbid further warming. A beneficial recovery direction remains admissible. A margin near the boundary limits risky exchange even before the hard bound. Actual observations, not simulated durations, determine termination.
- **Humidity:** use desired RH and high-need thresholds for ordinary conflicts. No universal hard RH safety bounds are imposed by default. If a validated optional user-defined operational RH bound exists, enforce it when the adverse effect can be established; do not claim future RH safety from a mixing model.
- **Forecast:** look for imminent conditions that violate applicable weather rules. Unknown required coverage blocks opening. If the short horizon is adequately covered and safe but the longer horizon is unsafe or not adequately covered, allow at most a monitored limited strategy subject to all other requirements. If forecast checking is disabled, do not claim forecast safety. An adverse forecast is not a currently observed hazard; imminent closure timing and severity must be distinguishable from a current hazard.
- **Window state:** confirmed closed permits opening only; confirmed open permits continuation or closing only. A configured but unknown contact blocks new ordinary opening, not an independently justified conditional warning. An unconfigured contact permits explicitly conditional advisory recommendations.

## 7. Initial product policy and configuration defaults

The following are explicit proposed product choices for V2, not scientific constants, legal thresholds, guarantees or a claim that one comfort range suits all occupants. They allow implementation and migration without forcing a user to supply every internal parameter. They must be documented and centrally defined. Preserve existing explicit settings where their meaning is demonstrably equivalent. Do not overwrite stricter legacy safety limits with these defaults. If no equivalent user setting exists, these values apply once this specification is adopted by the maintainer.

Names below are semantic names, not mandatory Python or HA key names. Use the repository's naming conventions. Only expose understandable user preferences in UI; internal technical defaults need not be mandatory UI fields. All effective settings must be resolved and validated before evaluation.

| Setting | Initial value | Kind / interpretation |
| --- | --- | --- |
| Thermal comfort low / high | 20 / 24 C | User target band; global with room override |
| Thermal high-need deviation | 2 C beyond the corresponding comfort edge | Product severity threshold |
| Thermal operational low / high | 18 / 28 C | Product ventilation stop bounds; user-adjustable; not universal safe limits |
| Thermal need exit hysteresis | 0.5 C | Release when inside the band by this amount |
| Thermal impact deadband | 0.5 C | Minimum meaningful difference; sensor-dependent technical policy |
| Operational margin | 1 C | Do not initiate/continue an intervention with adverse thermal direction within this margin of the relevant operational limit |
| Desired RH low / high | 35 / 60% | User target band; not a mold guarantee |
| RH high-need low / high | 25 / 70% | Product severity thresholds |
| RH exit hysteresis | 3 percentage points | Release inside desired band |
| RH comparison tolerance | 3 percentage points | Sensor uncertainty / meaningful effect baseline |
| Humidity ratio deadband | 0.5 g/kg dry air | Technical moisture-exchange tolerance |
| Optional hard RH bounds | Disabled | No invented universal limits |
| CO2 feature | Disabled by default | Preserve valid explicit enabled setting on migration |
| CO2 moderate entry / exit | 1000 / 800 ppm | Advisory product thresholds; not ASHRAE limits |
| CO2 high entry / exit | 1500 / 1300 ppm | Advisory severity thresholds |
| CO2 dilution deadband | 100 ppm | Technical policy, not measurement uncertainty guarantee |
| Assumed outdoor CO2 | 450 ppm | Explicit assumption only when no outdoor sensor configured |
| Shared fallback absolute pressure | 101325 Pa | Estimated reference, not measurement |
| Limited ventilation maximum observed duration | 5 minutes | Precautionary cap; not an optimal duration or promise of sufficient exchange |
| Pending opening recommendation expiry | 10 minutes | Recommendation validity, not opening duration |
| Ordinary decision persistence | 60 seconds | Entry and ordinary worsening/exit stabilization; urgent closure and hard operational stop exempt |
| Required current safety data uncertainty grace | 60 seconds | For already open window; new openings blocked immediately |
| Active-session periodic reevaluation | At most 60 seconds between evaluations | Also evaluate relevant sensor events and earlier deadlines |
| Idle periodic reevaluation | At most 5 minutes | Also evaluate relevant sensor events and earlier deadlines |
| Indoor/outdoor temperature and RH freshness | 15 minutes | Technical default; use actual observation semantics |
| CO2 freshness | 10 minutes | Technical default |
| Weather / wind / precipitation observation freshness | 15 minutes | Technical default when configured |
| Forecast issue freshness | 120 minutes | Technical default when enabled; coverage also required |
| Short / ordinary forecast lookahead | 10 / 30 minutes | Weather coverage, not predicted indoor evolution |
| Current wind opening/closure limit | 8 m/s | Proposed conservative advisory default for configured wind input; preserve valid explicit threshold |
| Gust opening/closure limit | 12 m/s | Same qualification; no structural safety certification |
| Current rain / severe weather | Block new opening and recommend closure when observed and configured | Preserve explicit stricter configured rules |
| Forecast policy | Preserve configured enablement; disabled if not configured | Missing unconfigured forecast is not a failed safety signal |
| Optional contact freshness | Use HA's supported binary-state availability and report semantics | Event-driven contacts do not become stale merely because no state transition occurs; if a configured freshness guarantee exists, enforce it |
| Notifications enabled / quiet hours / channel | Preserve existing valid settings; for new setups use explicit opt-in and no quiet hours until configured | Delivery only |
| Ordinary notification repeat cooldown | 30 minutes | Per-room semantic deduplication; preserve valid legacy delivery preferences |
| Urgent delivery | Bypass ordinary persistence, cooldown and quiet hours by default, but respect disabled notifications and unavailable channels | Deduplicate identical active event; retry failures according to bounded delivery policy |

### 7.1 Required versus optional configuration

At minimum a configured room, an indoor temperature source and a usable outdoor temperature source (possibly shared) are required for ordinary comfort recommendations. Required source IDs must be selected by the user or preserved from the previous configuration; never fabricate entity IDs. Missing/unavailable runtime data is a degraded operating state, not permission to fabricate values. Optional sensors include humidity, CO2, window contact, local pressure and weather/forecast inputs. Safety policies apply when their sources/rules are configured. Expose which safety checks are not configured; do not claim unqualified safety. If a required safety rule is configured without a usable source, block opening until repaired. Weather safety defaults apply to configured capabilities, not fabricated observations or invented sensor mappings.

All defaultable policy values resolve centrally, with explicit room override > explicit global setting > documented default. Preserve override inheritance; do not materialize every inherited setting as a room override. Validate finite values, units, ordered thresholds, positive durations and hysteresis compatible with band widths. Require operational low < comfort low < comfort high < operational high, and operational margin no larger than the distance between each comfort and operational edge. If optional hard RH bounds are supported, validate that the comfort band is inside them. Require CO2 moderate exit < moderate entry < high exit < high entry, and ordered humidity severity thresholds. Validate migrated custom values without silently clipping or changing user intent. A conflicting explicit configuration requires repair/reconfiguration.

### 7.2 Threshold semantics

For a low need, enter below the lower comfort edge; clear at or above lower edge + hysteresis. For a high need, enter above the upper edge; clear at or below upper edge - hysteresis. At first evaluation within a comfort band, no need is active. HIGH temperature/RH severity starts at or beyond the high-need deviation/bound, and downgrades after moving inward by the corresponding hysteresis. CO2 enters at or above each entry threshold and leaves at or below each exit threshold. Hard thermal limits and wind/gust limits are inclusive; at a limit, an adverse effect is blocked. Near-limit margin is inclusive. Deadbands are inclusive neutral ranges. Unknown measurements do not clear a previously active need as if it were satisfied; mark it unknown and reconcile with fresh data.

### 7.3 Source interpretation

WHO's cold-season housing guidance provides context for the 18 C reference, not universal safety. EPA humidity guidance provides context for the RH targets. The selected CO2 thresholds are advisory product choices, not ASHRAE ventilation-compliance or medical thresholds. Wind limits, stop cap, hysteresis, tolerances, freshness and margins are explicit engineering defaults requiring empirical review and are not presented as standards. See section 18.

## 8. Decision policy

Use explicit precedence and a decision table or equivalent inspectable implementation. Priorities are product choices, not measured utility: P0 safety; P1 operational bounds; P2 high CO2 need; P3 high thermal/humidity needs; P4 ordinary needs; P5 minimize adverse effects; P6 minimize unnecessary interventions. No sum of severities, counts or weights.

### 8.1 Eligibility and conflicts

First establish whether the window is observed open, closed, unknown or unconfigured. Apply hard constraints before ordinary selection. Identify beneficial contributions to active needs with valid or explicitly allowed assumed evidence. Unknown effects cannot themselves justify opening. A missing optional capability does not automatically veto an independent benefit; required safety and thermal admissibility must still be established. Expose unassessed optional effects.

A thermal benefit is demonstrated directionally only when it moves toward the active thermal goal. A humidity-only benefit requires the coupled assessment in section 5.3. A CO2 benefit requires measured favorable outdoor concentration or the allowed ambient assumption; mark assumed benefits plausible, not guaranteed. A benefit ceases to justify continuation when the corresponding need is resolved or the contribution becomes neutral/adverse/unknown beyond the permitted uncertainty policy.

Treat a thermal direction away from an active thermal need, or an exterior temperature beyond the opposing comfort edge while moving toward an active need, as an adverse effect or potential overshoot requiring monitoring. For a currently comfortable room, an exterior temperature beyond its band in the direction of exchange creates a potential adverse comfort effect. Likewise a measured/model-supported RH trajectory worsening an active humidity need or a clear potential excursion beyond the desired RH band creates a conflict. For optional humidity data that were never configured, record unassessed rather than introducing a universal veto.

Resolve conflicts in this order:

1. No opening or continuation through a hard non-negotiable constraint. Known current weather hazard has highest priority. A hard operational stop requiring closure is immediate, but is not automatically classified as a meteorological emergency.
2. No relevant supported benefit: no new opening. For an existing session, stop when the objective is resolved or no benefit remains after ordinary stabilization; for spontaneous opening, follow section 9.
3. Supported benefit with no significant adverse effect or known potential comfort excursion: ordinary `OPEN` is allowed if forecast and other constraints permit.
4. Supported benefit with adverse effects or potential overshoot: `VENTILATE` is admissible only when effects are bounded operationally by current observations, margins, a cap and explicit stop conditions. Never claim these guarantee future compliance. A high CO2 need may justify a tolerable thermal or RH comfort compromise. A high thermal/humidity need may justify a tolerable ordinary comfort compromise of lower priority. A need may justify a limited strategy to prevent overshooting its own target. An ordinary need alone must not intentionally worsen a different active need of equal or greater priority. For a different currently absent need, an ordinary benefit may allow a limited strategy only if there is adequate measured margin from the relevant opposing comfort edge and operational bounds; stop at the opposing comfort edge. Use at least the relevant exit hysteresis as the comfort margin.
5. If high CO2 conflicts with a high thermal/RH need, a limited strategy is allowed only within the configured operational thermal margin, no known hard RH violation, and with monitoring. If two high thermal/RH needs conflict without higher-priority justification, do not invent a tie-breaking score: decline the new opening unless there is a strategy that avoids worsening either. Apply the same non-worsening principle to conflicting ordinary needs of equal priority.
6. If only a limited strategy is admissible due to forecast, require adequate short forecast coverage and a stop/recheck deadline. If no justified feasible strategy remains, `NONE` with structured reasons. If open and continuation is inadmissible, recommend closure as applicable.

For limited sessions initiated despite a lower-priority comfort conflict, monitor both the initiating goal and adverse observations. Stop when a hard operational margin is reached, when a newly worsening need becomes high and is not explicitly tolerated by the priority rule, when the permitted opposing comfort edge is reached, when benefit ceases, or when the time cap expires, whichever comes first. If an observation required to monitor the compromise becomes unavailable, stop/recommend conditional closure; no continued assertion of admissibility. Do not turn a limited session into an ordinary session solely to evade its time cap. A new strategy must be justified independently; a limited cap is binding for that session until closure is observed (unless the maintainer explicitly revises policy and tests).

### 8.2 Action decision table (precedence order)

| Condition | Observed state | Result |
| --- | --- | --- |
| Current known weather hazard requiring close | Open | `CLOSE`, urgent, bypass ordinary stabilization |
| Same hazard | Unknown or unconfigured | `CLOSE` conditional if a configured hazard is established; do not claim window open |
| Same hazard | Closed | `NONE`, blocked |
| Hard operational stop due to adverse direction | Open | `CLOSE` promptly |
| Required safety unknown / other opening block | Closed or configured unknown | `NONE`, blocked/insufficient data |
| Required safety unknown beyond grace | Open | `CLOSE`, precautionary, not proven hazard |
| Configured unknown contact without known urgent hazard | Unknown | `NONE`, insufficient state; conditional stop reminder if independently required for pending session |
| Supported ordinary strategy | Closed | `OPEN` |
| Supported limited strategy | Closed | `VENTILATE` |
| Supported strategy | Unconfigured contact | Conditional `OPEN` or `VENTILATE` |
| Active admissible session and continuing benefit | Open | `NONE`, continuing; keep strategy/session visible |
| Session stop condition, cap or lost monitoring | Open | `CLOSE` (immediate for hard stop/cap, stabilized for ordinary changes) |
| Session objective resolved after stabilization | Open | `CLOSE` unless an independently justified admissible continuation is allowed |
| No justified opening | Closed | `NONE`, reason distinguishes no need, conflict, unavailable, blocked |
| Spontaneously open, no justified continuation or adverse effect | Open | Follow section 9; no automatic closure solely because no need was detected |

This table is evaluated together with the explicit conflict rules, window-state semantics and temporal requirements. Create executable acceptance fixtures covering overlapping rules and precedence. Do not use incidental enum ordering as policy. `NONE` must never hide application errors or imply that unavailable data were safe.

## 9. Action semantics and temporal reasoning

Keep physical action, recommended strategy, observed window state and session state distinct. External vocabulary remains `OPEN`, `VENTILATE`, `CLOSE`, `NONE` unless repository analysis justifies an explicitly documented breaking contract. `OPEN` and `VENTILATE` request the same physical opening with different continuation constraints. `OPEN` is not unlimited; `VENTILATE` requires explicit monitored conditions and a maximum cap, not an estimated time-to-target.

Separate observed `OPEN`, `CLOSED`, `UNKNOWN`, `NOT_CONFIGURED` from pending recommendation and active session. Store session ID, observed opening time where known, strategy, initial conditions, initiating goals, stop conditions, deadlines and termination reasons. Store prior need states and pending ordinary decision changes for hysteresis. A pending recommendation does not create an observed session or start an observed-duration timer.

- Fresh closed-to-open contact observation: create an observed session or observational record. If a compatible unexpired recommendation exists, it can supply the strategy, not proof the user followed it. Otherwise mark spontaneous opening. A spontaneous open window can be assessed for useful continuation; recommend closing for actual adverse effects, hard stops or established monitored stop conditions, not merely because no need was detected.
- First observation already open, or open after an unobserved restart gap: opening time is unknown. Do not fabricate observed duration. A conservative monitoring deadline may start from the time of detection and be labeled as such. If a limited cap cannot be safely reconciled across a gap, recommend closure instead of resetting it as if freshly opened.
- Pending opening ignored: expire it; do not create an observed session. Reevaluation may still indicate the same recommendation; notification policy prevents repeated spam. A changed hazard immediately cancels incompatible pending opening.
- Observed closed: terminate the observed session, clear incompatible pending close, and reevaluate future needs. Do not assume closing was caused by VentWise.
- Unconfigured contact: issue explicitly conditional advice, never claim a physical state or observed duration. For limited advice, a timer from recommendation (or actual successful notification delivery if implemented at integration level) can schedule one conditional reminder; this is a reminder deadline, not a window-opening timer. Never claim closure or ventilation completion from that reminder. If no notification was delivered, do not assert user received it.
- Configured contact temporarily unknown: suspend new ordinary openings. Preserve previously known state as history, not current fact. A known hazard can justify conditional closure advice. Reconcile from a fresh observation.
- Hard safety and hard operational stop bypass ordinary persistence and cooldown. A time cap is not deferred by ordinary stabilization. Use hysteresis, ordinary condition persistence and deadbands to avoid flapping. Do not duplicate stabilization in the core and integration.

Explicit clock, timezone-aware timestamps, stable ordering, no dependence on local wall-clock changes for elapsed duration where a reliable monotonic clock can be supplied by the adapter. Treat out-of-order observations as such, do not regress state, and distinguish duplicate evaluations from fresh evidence. Time-based reevaluation may legitimately advance an existing deadline without a new sensor sample. Do not count duplicate samples as independent evidence of environmental improvement. Persist state with schema version and validity checks; reconcile on restart, settings changes, clock anomalies and data gaps. Expose the next required evaluation time, including freshness expiry, pending recommendation expiry, forecast boundaries, ordinary persistence and session cap. Integration schedules earliest relevant deadline and periodic fallback.

## 10. Decision output and explainability

Provide a typed, immutable, serializable per-room result containing room ID, evaluation timestamp, action, strategy, urgency, status, observed window state, active needs, assessed impacts, constraints, applied rule ID, stable reason codes, assumptions, data quality, stopping conditions, session state and next evaluation deadline. Numeric confidence is not required; provenance and availability are explicit categories. A result can be `NONE` while ventilation is continuing or opening is blocked; distinguish these states in diagnostics.

Representative reason codes (adapt names consistently): `COOLING_NEEDED`, `WARMING_NEEDED`, `DEHUMIDIFICATION_NEEDED`, `HUMIDIFICATION_NEEDED`, `AIR_EXCHANGE_NEEDED`, `OUTDOOR_AIR_COOLING_EFFECT`, `OUTDOOR_AIR_WARMING_EFFECT`, `OUTDOOR_AIR_LOWER_MOISTURE_CONTENT`, `RH_RESPONSE_CONDITIONAL`, `CO2_DILUTION_PLAUSIBLE`, `CONFLICTING_ENVIRONMENTAL_NEEDS`, `WIND_LIMIT_EXCEEDED`, `GUST_LIMIT_EXCEEDED`, `ADVERSE_WEATHER`, `ADVERSE_FORECAST`, `SAFETY_DATA_UNAVAILABLE`, `OPERATIONAL_LIMIT_REACHED`, `WINDOW_ALREADY_OPEN`, `WINDOW_ALREADY_CLOSED`, `WINDOW_STATE_UNKNOWN`, `WINDOW_CONTACT_NOT_CONFIGURED`, `VENTILATION_IN_PROGRESS`, `VENTILATION_GOAL_REACHED`, `VENTILATION_TIME_LIMIT_REACHED`, `VENTILATION_CONDITIONS_DETERIORATED`, `NO_ENVIRONMENTAL_NEED`, `NO_JUSTIFIED_INTERVENTION`, `INSUFFICIENT_DATA`.

Localized explanations must reflect actual executed rules, distinguish measured and assumed inputs, and describe conditional advice accurately. Never claim a known optimal duration, guaranteed comfort improvement, proven clean outdoor air or a certain future indoor state. Provide enough trace information to debug without exposing excessive or private history in HA entity attributes.

## 11. Multi-room evaluation

Evaluate each room with its own configuration, observations and state. Shared outdoor inputs are permitted. Independent assessment is a simplifying assumption, not a claim that communicating rooms are physically independent. Preserve every actionable per-room result, including simultaneous urgent closures. An aggregate entity is a summary view; use explicit urgency and policy priority, then stable room identifier as tie-breaker, not numeric score or input iteration order. Notifications may aggregate messages without dropping actionable rooms. Per-room results must be invariant under room ordering.

## 12. Home Assistant integration

The runtime adapter is responsible for readings, units, timestamps, quality, forecast normalization and resolving configuration into snapshots; no duplicated decision policy. The coordinator invokes the single new engine, updates per-room state atomically/serially, processes sensor events, schedules deadlines even without sensor updates, updates entities and delegates delivery. Avoid blocking I/O in the event loop, races and orphaned tasks. Correctly handle setup, reload, unload, cancellation, config changes and persistence.

Persist only meaningful state with explicit schema. Reconcile current observations after restart. Never treat restored contact state as confirmation of continuity across an unobserved gap; never reset an elapsed limited cap by accident. Preserve semantic notification deduplication where appropriate, without suppressing a newly detected urgent event.

Update config flow, options flow, reconfiguration/repair, translations, constants, sensor availability, entity registry/IDs and diagnostic serialization. Preserve IDs for entities with unchanged semantics where possible. Remove obsolete score entities and attributes; document affected dashboards and automations. Prefer a small number of useful entities over redundant diagnostic entities.

### 12.1 Notification policy

Environmental recommendations are independent of delivery preferences. Filter by enablement, channel availability, quiet hours, urgency, cooldown, semantic deduplication, notification success, meaningful changes and conditional reminders. Do not mutate environmental decisions because a message is suppressed. No score threshold. A small change in sensor value alone is not a new notification. Deduplicate using room, action, strategy, relevant semantic event/reason and episode identity, not raw measurements. Record successful delivery separately from attempt; retry failure in bounded fashion. Urgent known hazards bypass ordinary filters according to explicit settings in section 7 while respecting disabled channels. Preserve all simultaneous urgent room results. The engine is not an actuator and cannot guarantee delivery or action.

## 13. Configuration migration and breaking changes

Do not guess legacy field names or semantics. Audit actual supported config-entry versions, data, options, room overrides, entity IDs and persisted schema. Produce a migration mapping table in `migration.md` with every actual legacy key classified as KEEP, MAP, DROP, DEFAULT or RECONFIGURE. Preserve effective semantics and source precedence. No score-derived setting becomes a physical threshold unless an independently demonstrable semantic equivalence exists.

The following rules define the migration policy; they do not assert the repository currently has keys with these exact names:

| Legacy semantic field | Migration rule |
| --- | --- |
| Room IDs, names, entity/source IDs | Preserve unchanged where valid; never invent missing entity IDs |
| Global/per-room temperature setpoint and documented symmetric half-band | Convert to `low = target - half_band`, `high = target + half_band` if half-band semantics, units and role are equivalent |
| Documented full band width | Use half the width on each side only if documented as symmetric full width |
| Temperature target without equivalent band | Use target-centered +/-2 C as an explicit initial migration default, not an equivalent old policy; validate operational bounds and report the change |
| Explicit temperature low/high target band | Preserve if equivalent and valid |
| Explicit operational temperature limits | Preserve valid equivalent bounds; never silently relax existing explicit protection |
| Missing operational limits for a migrated custom target band | Use section 7 defaults if compatible; if not, request reconfiguration, do not silently widen operational bounds |
| RH target interval or documented target and tolerance | Preserve/convert only if equivalent; otherwise use new defaults for genuinely absent values or reconfigure ambiguous explicit values |
| CO2 feature enablement | Preserve valid explicit enablement and source IDs; never enable a previously disabled feature silently |
| Legacy CO2 threshold | Preserve as moderate entry if it is an equivalent concentration-based need threshold, not a score trigger; otherwise document change/reconfigure |
| New CO2 hysteresis and HIGH thresholds | Use section 7 defaults if coherent with preserved moderate threshold; if not coherent, request confirmation of a new ordered threshold set, rather than silently changing explicit settings |
| Weather, wind, gust, rain, severe-condition and forecast source/settings | Preserve equivalent valid settings and stricter explicit limits; default newly absent fields only where this master supplies defaults |
| Existing contact source | Preserve configured source; distinguish absent from unavailable |
| Delivery enablement, channel, quiet hours, cooldown | Preserve equivalent user preferences; remove minimum-score delivery filter |
| Legacy scoring weights, margins, normalization, thresholds, confidence | Drop. Do not convert to environmental thresholds |
| Legacy temporal settings | Preserve only where actual semantics match new settings; no conversion of an action cooldown to an observed session cap |
| Legacy scoring state or incompatible session state | Discard explicitly; do not infer executed interventions; reconcile live observed state |
| New absent internal/defaultable fields | Resolve section 7 defaults centrally; avoid forced new mandatory UI fields |
| Explicit invalid, ambiguous, contradictory or unsupported required settings | Do not fabricate a repair or overwrite valid user data; fail safely and provide clear repair/reconfiguration instructions |

Use Home Assistant config-entry migration/versioning APIs supported by the project's pinned minimum and target HA versions. Increment config schema version appropriately. Validate a complete candidate configuration before persisting it. Preserve `data`/`options` precedence; migrations must be deterministic and idempotent and avoid partial commits on error. Use supported APIs to update config entries and entity registry. If a migration cannot preserve a required meaning, either request explicit reconfiguration through supported mechanisms or fail setup with an actionable diagnostic. A breaking change is allowed; silent corruption is not. Never claim migration is verified without executing relevant tests.

Provide migration fixtures for each supported actual legacy version, custom overrides, disabled sensors, partial configurations, inconsistent bands, missing source IDs, invalid/unsupported values and repeat invocation. Test clean installation too. Preserve user configuration files and unrelated integrations. Document downgrade limitations and backup/rollback instructions appropriate to Home Assistant; do not automatically restore or delete user data.

## 14. Acceptance scenarios

Convert behavioral scenarios into executable fixtures before implementing the relevant policy. Each fixture supplies exact observations, effective configuration, window state, previous state, timestamp, expected needs/impacts/constraints/action/reasons and transition. Expected results derive from this specification, not from the implementation output. The following cases assume valid fresh data, default policy, sufficient ordinary persistence, closed contact unless stated and no unmentioned adverse conditions. Use explicitly chosen weather/forecast fixture settings, not assumed universal safety.

| ID | Scenario | Expected behavior |
| --- | --- | --- |
| T01 | Indoor 27 C, outdoor 23 C; other assessed effects benign | OPEN for cooling |
| T02 | Indoor 27 C, outdoor 31 C | No opening for cooling |
| T03 | Indoor 19 C, outdoor 22 C | OPEN for warming |
| T04 | Indoor 19 C, outdoor 10 C | No opening for warming |
| T05 | Indoor 22 C, outdoor 22 C, no other need | NONE |
| T06 | Indoor 27 C, outdoor 5 C, no conflict except overshoot of own target | VENTILATE, cap and monitored conditions |
| T07 | Indoor 18 C, exterior 24 C | Recovery warming may be OPEN, not blocked merely because indoor is at low operational bound |
| T08 | Temperature difference within 0.5 C | Thermally neutral; no opening for thermal need alone |
| H01 | Indoor high RH, exterior lower moisture content and beneficial local RH mixing response; thermal conditions compatible | OPEN or limited if independently established restriction |
| H02 | Indoor 20 C/65% RH, exterior 5 C/90% RH | Lower external moisture ratio is not enough to justify humidity-only opening; conditional RH effect |
| H03 | Indoor high RH, higher outdoor moisture ratio | No opening for dehumidification alone |
| H04 | Indoor low RH, exterior favorable moisture and coupled RH response | Consider humidification according to thermal constraints |
| H05 | Missing optional RH source | Independent thermal decision possible; moisture effects unassessed |
| C01 | CO2 enabled, 1700 ppm indoor, 450 ppm outdoor, 22 C indoor/outdoor | OPEN if no adverse effects |
| C02 | Same high CO2, indoor 22 C, outdoor 5 C | VENTILATE; limited cap, thermal margin and stop conditions |
| C03 | High CO2, indoor 18 C, outdoor 5 C | NONE, operational cooling block |
| C04 | High CO2, indoor 19 C, outdoor 5 C | NONE, inclusive adverse operational margin |
| C05 | CO2 high, outdoor CO2 higher than indoor | No CO2-driven opening |
| C06 | CO2 disabled/not configured | No invented CO2 or periodic need |
| C07 | Outdoor CO2 not configured | Explicit 450 ppm assumption and plausible dilution only |
| S01 | Confirmed open, configured current wind at/above threshold | CLOSE urgent, even with missing thermal data |
| S02 | Confirmed closed, same wind hazard and high CO2 | NONE blocked |
| S03 | Required current safety reading missing | Block new opening |
| S04 | Confirmed open, required current safety reading missing beyond grace | Precautionary CLOSE, distinct from known hazard |
| S05 | Short forecast unsafe | Opening prohibited |
| S06 | Short forecast safe/covered, longer forecast adverse or inadequately covered | At most VENTILATE if otherwise admissible |
| W01 | Confirmed open and useful ordinary session | NONE, continuing |
| W02 | Confirmed closed, no need | No CLOSE |
| W03 | Configured contact unknown | No ordinary new opening |
| W04 | Unconfigured contact, supported ventilation need | Conditional recommendation, no invented state/session |
| W05 | Recommendation ignored until expiry | No observed session or invented opening |
| W06 | Spontaneously open, no need and no adverse condition | NONE, no automatic close solely for absence of need |
| W07 | Confirmed open during limited session, cap expires | CLOSE immediately, no wait for new sensor event |
| W08 | Limited session, initiating need resolved | CLOSE unless independently justified continuation is allowed within cap |
| W09 | Open after unobserved restart gap | Reconcile; opening time unknown; no fake duration |
| W10 | Ordinary inputs jitter near a threshold | No repeated OPEN/CLOSE oscillation |
| W11 | Sudden hazard during ordinary cooldown | Immediate urgent CLOSE |
| W12 | Duplicate and out-of-order observations | No state regression or duplicate session |
| M01 | Two urgent rooms | Both actionable results preserved |
| M02 | Room order reversed | Individual decisions unchanged; aggregate tie-break stable |
| N01 | Same environmental state, notifications disabled | Identical environmental result; no delivery |
| N02 | Small sensor changes, same semantic recommendation | No duplicate notification within cooldown |
| X01 | Legacy config with valid target and known symmetric half-band | Preserve mapped physical band; drop scores |
| X02 | Migrated custom target incompatible with operational defaults | Explicit reconfigure/repair, no fabricated mapping |

Expand with exact numerical psychrometric fixtures (including freezing convention and estimated pressure), equal-priority conflicts, bounds at equality and just on either side, all source availability combinations, multiple simultaneous constraints, forecast coverage gaps, pressure invalidity, ignored recommendations, contact loss and notification errors. Test all reason codes and precedence, not just action values.

## 15. Testing, verification and environment limitations

### 15.1 Core

Use unit tests for physical calculations against independent reference data, config validation, normalization, assessments, constraints, decision policy, temporal reasoning, aggregation and serialization. Use deterministic parametrized scenarios and property-based tests where useful. Do not add unnecessary dependencies. Use a controllable clock. Validate numeric precision and dimensional consistency. Check all new behavior and existing unrelated regressions.

Required invariants:

- A non-negotiable opening block cannot produce OPEN or VENTILATE; additional benefits cannot compensate it.
- Confirmed open cannot receive a new opening action; confirmed closed cannot receive a close action.
- No missing observation becomes a favorable measured fact.
- No recommendation constitutes physical confirmation; no observed session starts before observed opening.
- Known hazards are not hidden by independent missing environmental inputs, ordinary persistence or cooldown.
- Hard stop and time cap are not postponed by ordinary stabilization.
- Pure core deterministic; per-room decisions independent of room ordering.
- Notification enablement cannot affect environmental decisions.
- Physical contribution directions agree with valid temperature/humidity ratio/CO2 differences and tolerances.
- Optional missing data do not invalidate unrelated assessments.
- No functional dependency on scoring.

### 15.2 Temporal and integration tests

Run complete sequences with timestamps, including opening recommended, confirmed or ignored, limited/ordinary session, objective satisfaction, cap, hazard, close recommendation and observed close. Test delayed/spontaneous intervention, input loss, duplicate/out-of-order updates, restart gaps, forecast change, noisy readings and multiple rooms. Test scheduling without a fresh sensor update.

Test through actual Home Assistant libraries using the repository's supported test harness and version pins. Verify config-entry setup, unload/reload, config/options flow, migration, registry, persistence, timers, notifications, adapter unit conversion, localized output and multi-room. Mock external sensor/services where appropriate, not the behavior under test. Passing core tests or ad hoc HA stubs is not evidence that HA integration passed.

### 15.3 Missing Home Assistant / Docker daemon unavailable

The reported development environment lacks Home Assistant and Docker daemon access. This is a verification blocker, not justification to remove integration requirements or invent a pass. Inspect the repository's test dependency groups, lockfiles, supported Python and HA versions, and CI commands. If permitted and feasible, install the pinned Home Assistant test dependencies in an isolated Python environment and execute integration tests without Docker. A pytest-based Home Assistant test harness can often run in Python directly; Docker is only required for workflows that explicitly depend on it. Do not change runtime dependency constraints merely to accommodate the current sandbox, use unapproved privilege escalation, or bypass sandbox permissions.

If installation or compatible runtime is unavailable:

1. Complete code changes and independent core tests, static checks and other available checks.
2. Implement genuine integration/migration tests even if they cannot run locally. Report them `NOT RUN / BLOCKED`, not skipped-as-success.
3. Record exact missing dependency/runtime, Docker error if observed, attempted commands, environment/version, and exact repository-derived commands for running the remaining tests in a supported local environment or CI. If the exact commands cannot be established, say so and provide the missing prerequisites rather than fabricating a run.
4. Keep an explicit release-blocking verification gate until required integration tests pass in a supported environment. Do not declare the cutover verified or production-ready based on static review.
5. A live test HA installation is an additional separate acceptance step: clean setup, migration from supported prior version with backup, sensor updates, deadlines, restart, notifications, entity changes, and unload/reload.

This document authorizes continued implementation despite environmental blockers; it does not authorize falsely marking verification complete. If an earlier phase is blocked only by unavailable HA integration execution, subsequent core work may proceed, but the final integration/release gate remains open.

### 15.4 Simulation and empirical validation

Create reproducible synthetic sequences covering seasons, weather changes, elevated RH/CO2, sensor noise, data loss and delayed user interventions. Replay available real historical observations in timestamp order without future leakage. Do not use the legacy engine as ground truth. Replay cannot prove counterfactual benefit for actions not executed. Synthetic dynamics do not demonstrate real-world accuracy.

Record diagnostic metrics outside the policy: recommendations per room/day, repeated/rapid transitions, suppressed duplicate notifications, observed session durations, constraint events, unknowns, conflicts and invariant violations. Investigate unjustified openings, premature closures and excessive conservatism. For each significant issue add a regression case, correct the root cause and document any justified specification change. Never tune expected tests to merely match output.

Define a real-world validation protocol: what observations and outcomes to collect (with appropriate user consent), session confirmation, feedback, false positives/negatives against explicitly reviewed scenario criteria, and distinctions between model, policy, sensing and configuration errors. Empirical validation remains outstanding until actual use and observations support it.

## 16. Implementation phases

Use the agreed roadmap; the branch may temporarily contain both implementations while the new isolated core is built, but only one active engine remains at cutover. Keep `roadmap.md` and `progress.md` current, including blockers and phase gates.

| Phase | Deliverable | Gate |
| --- | --- | --- |
| 0 | This master specification, roadmap, progress | Complete non-placeholder source |
| 1 | Repository audit, architecture, behavioral specification, physical models, decision policy, temporal model, validation scenarios | Review and approve behavioral expectations and product choices before implementation |
| 2 | Domain model and physical foundations | Independent physical and domain tests |
| 3 | Static decision engine | Scenario, precedence and invariants pass |
| 4 | Temporal reasoning | Session and transition tests pass |
| 5 | Home Assistant cutover, migration, legacy removal | Single active engine; core and integration tests pass, or explicit blocked integration verification recorded |
| 6 | Validation and hardening | Counterexamples resolved; reproducible simulation/replay report; real-world protocol |
| 7 | Final review and documentation | All applicable automatic and integration checks actually passed before verified experimental release |

Core test coverage is built incrementally, not postponed to phase 6. Preserve preexisting unrelated changes. Do not refactor unrelated components. At phase 5 remove legacy scoring entirely, not merely deactivate it. Do not create speculative ML packages, dummy predictive models or incompatible duplicate contracts.

Suggested Conventional Commits (adapt to actual diff):

```text
docs: initialize decision engine redesign roadmap
docs: define decision engine architecture and behavioral specification
feat(core): introduce physics-informed domain model and physical foundations
feat(core): implement physics-informed constraint-based decision engine
feat(core): implement temporal ventilation reasoning and session lifecycle
feat!: integrate physics-informed decision engine and remove legacy scoring
test(core): validate and harden environmental decision engine
refactor: finalize decision engine redesign and documentation
```

## 17. Deliverables and Definition of Done

Maintain these documents under `docs/decision-engine/` where appropriate: `master-specification.md`, `roadmap.md`, `progress.md`, `repository-audit.md`, `architecture.md`, `behavioral-specification.md`, `physical-models.md`, `decision-policy.md`, `temporal-model.md`, `validation-scenarios.md`, `migration.md`, `validation-report.md`, `real-world-validation.md`, `final-report.md`. Avoid unnecessary duplication; the master defines requirements, while derived docs record detailed approved behavior and actual implementation. Update README, configuration docs, architecture docs, translations and changelog. Remove or mark obsolete DDP descriptions that present scoring or unimplemented prediction as active. Search the repository for residual scoring, old configurations, stale imports, entities, fixtures, wrappers and unused dependencies. Historical/migration references may remain; no legacy decision path may execute.

Final report must include implemented architecture, policy and conflicts, physical assumptions, actual files/components added/changed/removed, breaking changes, configuration defaults and provenance, migration procedure, sample decisions, test counts and exact commands, lint/format/type/build results, simulation results, blockers, risks, empirical validation status and suggested commit. Provide a requirement traceability checklist with `VERIFIED`, `IMPLEMENTED_NOT_VERIFIED`, `NOT_IMPLEMENTED`, or `NOT_APPLICABLE`; justify every non-verified item.

Completion checklist:

- [ ] One active physics-informed engine, no scoring, no fallback legacy path.
- [ ] Separate needs, physical contributions, constraints, policy and temporal lifecycle.
- [ ] Non-compensable safety constraints, explicit operational limits and conflict resolution.
- [ ] OPEN / VENTILATE / CLOSE / NONE semantics and structured explanations.
- [ ] Controlled degradation, correct window-state handling and no invented session duration.
- [ ] Correct temporal deadlines, cap, hysteresis, restart reconciliation and urgent override.
- [ ] Independent multi-room results and no lost urgent recommendations.
- [ ] Fully integrated HA runtime, coordinator, config/options, entities, notification and persistence.
- [ ] Explicit configuration validation, migration, breaking changes and obsolete entity handling.
- [ ] Physical, unit, scenario, temporal, property/invariant and integration tests pass.
- [ ] Lint, format, type checks, packaging/build where applicable pass.
- [ ] Live HA smoke test completed before claiming live deployment verified.
- [ ] Actual documentation updated; no necessary placeholder, TODO or partial feature.
- [ ] Real-world validation protocol provided; empirical status accurately labeled.

Distinguish implementation complete from automatic verification complete, HA integration verified, experimental deployment and empirical validation. The target is a working system, not a demonstration architecture. No ML, MPC, reinforcement learning, system identification or calibrated forecasting is required for V2. Future adaptive models may improve impact assessment; they must not undermine the deterministic constraints or explainability. Do not declare production readiness solely from passing tests.

## 18. Technical references

Use references to verify actual implementations and document assumptions; do not claim compliance or derive universal thresholds where sources do not establish them.

- ASHRAE Handbook, Fundamentals (SI), Chapter 1, Psychrometrics: https://handbook.ashrae.org/handbooks/F25/SI/F25_Ch01/F25_Ch01_si.aspx
- ASHRAE Handbook, Fundamentals, Ventilation and Infiltration: https://handbook.ashrae.org/handbooks/F25/SI/F25_Ch16/F25_Ch16_si.aspx
- NIST, Quit Blaming ASHRAE Standard 62.1 for 1000 ppm CO2: https://www.nist.gov/publications/quit-blaming-ashrae-standard-621-1000-ppm-co2
- EPA, Biological Contaminants and Indoor Air Quality: https://www.epa.gov/indoor-air-quality-iaq/biological-contaminants-and-indoor-air-quality
- WHO Housing and Health Guidelines, Low indoor temperatures and insulation: https://www.ncbi.nlm.nih.gov/books/NBK535294/
- EnergyPlus Engineering Reference, Basis for Zone and Air System Integration: https://bigladdersoftware.com/epx/docs/25-2/engineering-reference/basis-for-the-zone-and-air-system-integration.html
- EnergyPlus Engineering Reference, Hybrid Model (future adaptive modeling context): https://energyplus.readthedocs.io/en/stable/guides/engineering-reference/13.4-hybrid-model.html
- Home Assistant contributors, Config entries: https://contributors.home-assistant.io/core/integrations/config-entries/
- Home Assistant contributors, Entity registry: https://contributors.home-assistant.io/core/integrations/entity-registry/
- Home Assistant contributors, Writing tests: https://contributors.home-assistant.io/core/development/tests/
- Home Assistant custom component testing harness: https://pypi.org/project/pytest-homeassistant-custom-component/ (use a version compatible with the repository, not automatically latest).

## 19. Final implementation directive

Prioritize a coherent, usable system over preservation of legacy abstractions. Do not reintroduce arbitrary scoring or an uncontrolled proliferation of ad hoc rules. Make physical assumptions explicit and minimize configuration burden through documented defaults. Do not invent missing observations, migration semantics or test outcomes. If information is insufficient, make the limitation observable and produce a conservative, meaningful recommendation when appropriate. Keep the system useful when optional capabilities are absent. A correct implementation must demonstrate both why it recommends intervention and why it refrains.
