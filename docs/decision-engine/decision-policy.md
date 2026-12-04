# Ordered decision policy

This is a product policy proposal grounded in directional physics. Rows are evaluated in order; the first applicable row wins. Physical claims are marked **P**; choices about acceptable risk and messaging are **D** (product decision). Numeric target bands, wind/precipitation limits, duration and freshness windows require explicit configuration/approval; none are universal standards.

| Priority | Applicability and evidence | Result | Fallback and conflict rule | Basis |
|---|---|---|---|---|
| 0 | Integration/room disabled | `NONE/disabled` | No notification | D |
| 1 | Verified adverse weather/exposure block | `CLOSE` if known open; `NONE/already_closed` if known closed | Unknown contact: `NONE/contact_unknown`, report protection concern; never assert closure | D |
| 2 | Known open and session end, or verified worsening outside configured tolerance | `CLOSE/session_end` or `CLOSE/worsening` | Contactless: advisory `CLOSE` only if a tracked session exists; label unverified | D/P |
| 3 | Essential temperature/outdoor evidence missing, invalid, stale; configured contact unknown; required safety evidence unavailable | `NONE/insufficient_evidence` | Still allow row 1 if independently verified | D |
| 4 | No present need | `NONE/no_need` | Unknown need cannot count as absent | D |
| 5 | Need present but all relevant effects unknown or neutral | `NONE/no_established_benefit` | Keep detailed uncertainty | P/D |
| 6 | Any improvement conflicts with an unacceptable worsening under explicit configured priority | `NONE/conflict` | No score or improvement count decides | D |
| 7 | Improvement has a suitable sustained endpoint and no higher-priority block | `OPEN` from known closed; continuation from known open | Contactless `OPEN` advisory with unverified state | P/D |
| 8 | Improvement is directional but sustained endpoint is unsuitable; a bounded session is explicitly permitted | `VENTILATE` with reevaluation event | If duration/termination policy unresolved: `NONE/policy_undefined` | P/D |
| 9 | Remaining cases | `NONE/no_justified_action` | Stable, explicit reason | D |

“Suitable endpoint” means the outdoor state lies within or moves toward the configured acceptable state for the relevant need and no configured hard limit is violated. “Bounded” is a policy choice to sample and reassess; no fixed duration is physically derived. For concurrent needs, a verified protective block dominates. Otherwise a single unacceptable worsening vetoes opening unless a documented explicit priority authorizes the tradeoff. An authorized priority is a categorical rule (for example urgent air-quality concern), not an implicit weight. If no such rule exists, the conflict result is mandatory. The owner must settle the acceptable tradeoffs and categories before implementation.

Eligibility and effect assessment are separate. A forecast warning can make an option ineligible but cannot produce a beneficial thermal/moisture effect. Unknown is never coerced to zero. A missing optional dimension cannot veto a supported decision unless that dimension is designated a required protective constraint. Reason codes and all contributing effects must be exposed for independent acceptance testing.

## Phase 3 static-policy interpretation

The standalone implementation requires explicit comfort bands, severe bounds, CO2 limits, wind/gust/precipitation limits, optional operating-temperature bounds, required safety sources and optional forecast horizon. These are configuration values supplied by the caller, not defaults or claims of universal safety. Missing optional sources are `NOT_APPLICABLE`; missing configured required safety sources are `UNKNOWN` and prevent opening. A verified weather block requires closure when the contact is known open even if unrelated indoor/outdoor evidence is stale. An operating-temperature block prevents opening but is not treated as an independently verified emergency requiring closure. An active need with an improving effect and an independently worsening active need returns `NONE/conflict`; an unconfigured categorical override is never assumed. For a thermal need, outdoor temperature beyond the opposite comfort bound selects a bounded strategy only when enabled. The engine currently returns a reevaluation stop code rather than a numeric session deadline; phase 4 owns the lifecycle.

The phase 1 wording around `DE-005` explicitly allowed either `OPEN` or `NONE/conflict` depending on thermal tradeoffs. The implementation uses the latter when indoor temperature is within its band and outdoor temperature lies outside the opposite bound. `DE-003` tests disable CO2 need when no CO2 input is configured; an absent configured CO2 sensor would instead remain `UNKNOWN`. These are fixture/configuration clarifications, not adjustments to expected actions. The master specification source is still absent, so these policy interpretations require reconciliation before integration.

A known open window with a verified worsening active need or a verified departure from an otherwise satisfied thermal band receives `CLOSE/worsening` under P2. This static rule precedes ordinary benefit/conflict selection. Configured operating-temperature bounds produce `BLOCK_OPENING` rather than `REQUIRE_CLOSE`; their protective meaning is a product choice that must be revisited against the missing master source.
