# Ordered decision policy

**Normative basis:** `master-specification.md`, sections 6–9, and `behavioral-specification.md`. A rule is a categorical eligibility/precedence decision, never a scalar utility. The first applicable terminal rule decides the current action; nonterminal evidence and all applicable constraints remain in the trace.

## 1. Basis labels

- **P (physical):** direction or conservation relationship in `physical-models.md`.
- **D (product decision):** priorities, limits, defaults, acceptable tradeoffs, timing and user-facing action.
- **A (adapter contract):** source, contact, HA state, scheduling or delivery integration behavior.

No product threshold in the master is a law of physics, medical limit, building code or structural certification. Master section 7 is the source of default values; explicit valid user settings and stricter existing safety settings take precedence according to migration rules. Each value carries provenance (`USER`, `MIGRATED_EQUIVALENT`, `PRODUCT_DEFAULT`).

## 2. Assessment before selection

For each room, compute independently:

1. **Needs:** indoor-only categories and severity (`ABSENT`, `MODERATE`, `HIGH`, `UNKNOWN`, `DISABLED`, `NOT_CONFIGURED`).
2. **Effects:** per active goal, `IMPROVES`, `WORSENS`, `NEUTRAL`, `UNKNOWN`, `NOT_APPLICABLE`; include measured/estimated provenance and the reason for direction.
3. **Constraints:** `CLEAR`, `BLOCK`, `UNKNOWN`, `NOT_CONFIGURED`, `NOT_APPLICABLE`; include current hazard, required-data, operational bound/margin, current exposure, forecast coverage, contact state and session stop constraints.
4. **Temporal facts:** verified state/session, pending proposal/expiry, prior categorical state and next evaluation instant.

These assessments are retained even when a higher-precedence rule decides. Unknown effects do not count as improvements or worsenings; unknown required constraints do not count as clear.

## 3. Ordered decision table

Apply the rows top-to-bottom for each room. `Open` means either beginning a new session from `CLOSED`, conditional advice when contact is `NOT_CONFIGURED`, or maintaining a session only where explicitly stated. No rule may assert an unobserved physical transition.

For Home Assistant weather condition normalization, treat current `rainy`, `pouring`, `snowy-rainy`, `hail`, `lightning`, `lightning-rainy`, `exceptional`, and explicit `thunderstorm`, `tornado`, `hurricane`, or `blizzard` values as configured adverse exposure requiring P-01. This is a conservative VentWise product rule, not a meteorological danger classification. `windy` labels alone are not substituted for numeric wind/gust limits. A recognized clear/cloudy/fog/partly-cloudy/sunny condition is not by itself a complete safety clearance; numeric required inputs still apply. An unsupported/unparseable current condition from a configured required source is `UNKNOWN`, not clear. Apply equivalent codes to forecast only within valid issue/coverage horizon. The master does not define a forecast precipitation-probability threshold: if an explicit threshold is configured, block at `probability >= threshold`; otherwise probability is `NOT_CONFIGURED` and cannot silently inherit the legacy 60% setting. If a configured-required forecast probability is unavailable, classify it `UNKNOWN`. Current and forecast hazards remain separately reason-coded.

| Rule | Applicability / required evidence | `CLOSED` output | `OPEN` output | `UNKNOWN` contact output | `NOT_CONFIGURED` contact output | Basis / fallback |
|---|---|---|---|---|---|---|
| P-00 disabled | Integration or room disabled | `NONE/disabled` | `NONE/disabled`; no implied close | Same | Same | D/A; no environmental evaluation or delivery |
| P-01 verified current hazard | Fresh, measured configured weather/wind/gust/precipitation observation meets its inclusive configured protective threshold | `NONE/already_closed`, blocked | urgent `CLOSE/protective_weather` | conditional urgent `CLOSE/protective_weather`, state unverified | conditional urgent `CLOSE/protective_weather`, state unverified | D based on current evidence; hard block beats all goals, no ordinary hold/cooldown |
| P-02 hard operational stop | Measured current condition at/beyond configured hard operating bound, or monitored exchange direction would cross a hard stop; clear attribution | `NONE/blocked_operational_limit` | prompt `CLOSE/operational_limit` | conditional `CLOSE/operational_limit` only if a known session is tracked | Conditional advice only if a bounded reminder/session is tracked; never claim open | D; distinguish from weather emergency. An admissible recovery direction is evaluated independently |
| P-03 bounded cap expired | Known session reaches its explicit maximum deadline | `NONE/already_closed` | immediate `CLOSE/session_time_limit` | conditional close only for a tracked session; do not infer position | conditional close/reminder only if permitted; no actual duration claim | D/A; timer fires without sensor update; cannot be postponed by hold/cooldown |
| P-04 configured safety data unavailable | Required configured current safety evidence is missing/stale/invalid; no verified P-01 hazard | `NONE/insufficient_safety_evidence` | before uncertainty grace: retain monitored session only within specified grace; after grace: precautionary `CLOSE/safety_data_unavailable` | `NONE/contact_unknown` for new opening | New conditional opening blocked if the safety source is required | D/A; never call unknown a known hazard; verified P-01 still wins |
| P-05 required evidence unavailable | Essential indoor/outdoor temperature missing/stale/invalid, required contact unknown, or configuration invalid | `NONE/insufficient_evidence` | a verified stop may still close; otherwise keep only within its explicit grace/monitoring rule | `NONE/insufficient_evidence` | no new advice unless all required evidence is otherwise sufficient | D; optional unrelated RH/CO2 absence does not block thermal reasoning |
| P-06 hard adverse effect during session | Current supported evidence shows permitted hard operational margin or configured hard RH bound violated | `NONE/already_closed` | prompt `CLOSE/adverse_condition` | conditional close only if prior tracked session exists | conditional close only if tracked bounded reminder exists | P direction + D stop; no ordinary stabilization |
| P-07 high CO2 goal | Enabled valid indoor CO2 need is HIGH; lower outdoor CO2 is measured or explicit allowed estimate; no prior hard block | Consider `VENTILATE/high_co2_bounded` if thermal operational margin, RH constraint, forecast and monitoring requirements all pass; otherwise `NONE/conflict_or_blocked` | continue only within same bounded stop rules; otherwise `CLOSE` if inadmissible | no new ordinary action; conditional only if permitted policy says so | conditional `VENTILATE` advice if all conditions pass; bounded reminder not evidence of opening | P dilution direction; D priority P2. Does not assert target-time or health outcome |
| P-08 high thermal/moisture goal | Valid HIGH need has supported physical effect; all higher-priority blocks clear | `OPEN` if suitable sustained endpoint and no significant adverse effect; `VENTILATE` only for explicit monitored compromise | `NONE/continuing` if still admissible, else `CLOSE` on stop condition | no new opening; preserve tracked state history | conditional `OPEN`/`VENTILATE` if source and safety evidence allow | P directional sign + D P3; same-priority high conflict without non-worsening strategy => `NONE/conflict` |
| P-09 ordinary need | Valid MODERATE need has supported effect; no hard block; no equal/higher active need would be worsened; no unmonitored opposing comfort excursion | `OPEN` if ordinary endpoint admissible | `NONE/continuing` while benefit and constraints persist | no new opening | conditional `OPEN` if all evidence/policy conditions hold | P effect + D P4/P5; product comfort bounds are not safety claims |
| P-10 bounded-only feasible tradeoff | A supported need improves but sustained ventilation would cross an allowed lower-priority comfort edge or forecast permits only short horizon; all required monitoring present, operating margin passes, explicit cap/stop conditions set | `VENTILATE/bounded_tradeoff` | continue as bounded only before cap and while no stop condition; otherwise `CLOSE` | conditional advice only when policy explicitly permits and session tracked | conditional bounded advice; timer is recommendation/delivery reminder only | D; high CO2 may tolerate bounded lower-priority comfort effect; ordinary equal/higher needs are not intentionally worsened |
| P-11 no need / no justified effect | All enabled needs absent, or no active need has established improvement, or only neutral/unknown effects | `NONE/no_need` or `NONE/no_established_benefit` | spontaneous/open session is not closed solely for no detected need; stop only if established policy condition applies | `NONE/insufficient_evidence` if need state unknown | `NONE/no_need` | P for directional evidence, D for minimization; unknown must be reported separately |
| P-12 no rule justified | Any residual/ambiguous conflict, incomplete monitoring of a compromise, or no permitted feasible strategy | `NONE/conflict` or `NONE/no_justified_action` | `CLOSE` only if a specific stop row applies; otherwise preserve spontaneous session with explicit status | `NONE/contact_unknown` | `NONE/policy_undefined` if the unspecified rule is needed | D; fail closed for new opening, do not invent tie-breaking policy |

### Precedence notes

- A higher row decides action but does not erase lower-row needs/effects/constraints from the result.
- P-01 known current hazard outranks high CO2, comfort needs, ordinary hold, notification quiet hours and notification cooldown. A verified close must remain actionable and be notified according to its urgent delivery policy.
- P-02/P-03 also bypass ordinary stabilization; a product may distinguish their urgency and delivery wording from emergency weather.
- Missing optional data marks only that dimension `UNKNOWN`/`NOT_CONFIGURED`; it cannot veto an independently supported thermal action unless the user configured it as a required safety constraint.
- A stale forecast is not an observed hazard. If forecast checking is required, unknown coverage blocks a new opening; if only the longer horizon is adverse/unknown while short coverage is safe, only P-10 can apply.
- For an already-open window, `NONE/continuing` reports a strategy/session in progress; it is not the physical action “do nothing” and must not hide that the window is open.

## 4. Conflict resolution contract

For each candidate strategy, form a set of active needs it improves and active needs/effects it materially worsens. Do not rank the sets by size, severity sum, weights or scores. A strategy is admissible only when its worsening is within an explicit product exception from master P2–P5, is monitorable from fresh evidence, and has an explicit stop condition. Otherwise it is rejected and all competing causes are reported as `NONE/conflict`.

1. P0 protective constraints are non-compensable.
2. P1 hard operational limits are non-compensable for the forbidden direction.
3. High CO2 P2 may override lower-priority comfort only as monitored `VENTILATE` and only inside the operational thermal margin with no known hard RH violation and all monitored inputs available.
4. High thermal/moisture P3 may tolerate only explicitly approved lower-priority ordinary comfort effects.
5. Same-priority high opposing goals must not be worsened intentionally. If no strategy avoids worsening both, decline opening.
6. If material uncertainty prevents determining whether a compromise remains within its allowed boundary, treat the strategy as inadmissible.

The system has no universal priority between all possible pollutants or resident-specific preferences; only configured/approved categorical policy applies. A use case not covered here must be specified before code/tests freeze its result.

## 5. Inclusive thresholds and symbolic policy

Use the exact master section 7 defaults. Desired thermal band `[20,24] C` and RH `[35,60]%` are inclusive; a need begins strictly outside those bands. Thermal high need enters at `<=18 C` / `>=26 C`; high RH need enters at `<=25%` / `>=70%`; enabled CO2 moderate/high enter at `>=1000` / `>=1500 ppm`. Equality at a listed entry boundary is included. Thermal/RH/CO2 exit uses their separate hysteresis thresholds from master section 7. A measurement uncertainty interval straddling a threshold is not assigned a categorical side until it clears the boundary. Compare current wind/gust/precipitation at `>=` a configured block threshold where the setting is a maximum; temperature is at/beyond inclusive operational bounds; expiration is `evaluated_at >= deadline`. Physical direction uses uncertainty interval and deadband: full interval beyond zero/deadband is required for strict sign. Equality or overlap does not become a positive direction by rounding. Any individual threshold whose inclusive semantics are not stated in the master must be fixed in the scenario fixture and documented before implementation, not chosen implicitly.

The master policy defaults are:

| Domain | Defaults relevant to decision | Classification |
|---|---|---|
| Thermal | target band 20–24 C; high need 2 C beyond edge; operational 18–28 C; 1 C adverse margin; 0.5 C impact deadband and exit hysteresis | D engineering defaults; not universal safe/comfort boundaries |
| Moisture | desired RH 35–60%; high need below 25% / above 70%; RH exit 3 pp; comparison tolerance 3 pp; humidity-ratio deadband 0.5 g/kg_da; optional hard RH bound off | D, not mold/condensation diagnosis |
| CO2 | feature off by default; moderate enter/exit 1000/800 ppm; high 1500/1300 ppm; dilution deadband 100 ppm; outdoor assumption 450 ppm only if indoor CO2 enabled and no outdoor sensor | D advisory, not ASHRAE/medical limit |
| Exposure/timing | current wind 8 m/s, gust 12 m/s; bounded cap 5 min; proposal expiry 10 min; ordinary persistence 60 s; missing safety grace 60 s; active recheck <=60 s, idle <=5 min | D/A defaults; not physical guarantees |
| Freshness/forecast | T/RH 15 min; CO2 10 min; weather inputs 15 min; forecast issue age 120 min; short/ordinary lookahead 10/30 min | A engineering defaults; coverage still required |

No forecast precipitation-probability threshold is specified by the master. It is not in the default table and must not be copied from the current legacy `60%` constant. Policy contract: an explicitly configured threshold is inclusive; absent configuration is `NOT_CONFIGURED`, not evidence of clear skies and not an automatic veto. A future configuration UI that exposes this limit must define its provenance, validation and migration separately.

Moderate CO2 is an ordinary P4 need: when outdoor CO2 is demonstrably lower (or explicitly estimated under policy), other constraints are clear and no equal/higher active need would be worsened, it may support `OPEN`. Only HIGH CO2 is P2 and may receive the narrowly bounded priority over a high comfort need. Neither category is a universal health or ventilation threshold.

## 6. Required policy test oracles

The acceptance suite must include every rule row, overlapping constraints, both contact modes and boundary equality plus just-before/after cases. Assert action, strategy, status, urgency, reasons, full needs/effects/constraints, schedule/deadline and whether a contact transition/session is or is not recorded. No test may derive its expected result by calling the implementation's policy/selector.

## 7. Phase 3 implementation map

The pure current-state implementation is `src/ventwise_core/engine/rule_engine.py`; physical direction and coupled RH equations remain in `calculations/physical_effects.py`. `assess_needs` reads indoor observations only. An absent/unconfigured capability, configured-but-missing evidence, stale/invalid evidence and disabled capability produce distinct need severities. Thermal and CO2 entry intervals use inclusive high-entry boundaries; straddling intervals remain `UNKNOWN`. The configured room policy supplies effective targets/bands; the master temperature, humidity, CO2 and wind defaults are not treated as physical or universal limits.

`assess_constraints` checks configured current weather, wind, gust and precipitation independently from ambient needs. Current adverse exposure can require a close even when unrelated room evidence is missing. Configured safety evidence that is uncertain blocks a new opening; unconfigured optional evidence is retained as `NOT_CONFIGURED`. Forecast points are checked at the configured short and ordinary lookahead instants: a short adverse/uncovered horizon blocks a new opening, while an adverse/unknown ordinary horizon limits an otherwise admissible strategy to bounded ventilation. An explicit forecast precipitation cap is inclusive. With no cap, probability remains `NOT_CONFIGURED` and cannot inherit a legacy threshold.

The selector applies categorical cases in order: disabled room; verified current hazard; indoor operational stop; required/uncertain safety and essential evidence; admissible high CO2 bounded exception; high thermal/moisture priority over a permitted lower-priority comfort conflict; then ordinary beneficial need, no established benefit, or unresolved conflict. Humidity-only benefit requires both humidity-ratio and coupled-RH effects to improve. Physical effect count does not select a strategy. Room outcomes are sorted by room ID; the headline gives protective closes precedence, then closes/strategy terminations, elevated-urgency actions, and stable room ID. All room actions remain present.

The static evaluator has no prior session state. Hysteresis, persistence, pending-action expiry, observed session caps, lost-contact grace, restart reconciliation and timer transitions remain phase 4 responsibilities. Notification delivery and Home Assistant runtime wiring remain phase 5 responsibilities.

## 8. Phase 4 temporal policy integration

The static selector remains responsible for current needs, effects, and hard constraints. `TemporalEngine` wraps that output with explicit previous room state and `evaluated_at`; it does not duplicate physical assessment. Hard protective closes, hard operational stops and bounded caps bypass ordinary persistence. Ordinary opening/stop transitions use the configured hold, while need entry/exit hysteresis remains separate from notification delivery filters.

Temporal state cannot turn a recommendation into a window transition. `OPEN` is observed only from a fresh contact report. A `CLOSE` remains a request until contact reports `CLOSED`. Unknown contact preserves historical session state as unverified. Not-configured contact permits conditional advice but cannot create a session or elapsed duration. The bounded cap starts from observed opening time; if that time or deadline cannot be recovered, policy requests a reconciliation close. Exact stop reason is `session_time_limit`; without contact the close advice is marked conditional.

The evaluator returns the earliest reevaluation time from its explicit deadlines and active/idle fallback. It does not schedule timers itself. Persistence, timer integration and separate notification/delivery state belong to phase 5.