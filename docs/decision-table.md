# Deterministic decision table

This document describes the behavior implemented by `DecisionEngine` and
`resolve_environmental_decision`. It is a readable summary of the rules, not a
separate source of truth: the implementation and its tests define exact
behavior. Each room is evaluated independently. The engine does not combine
rooms into a household-level action or calculate a single comfort score.

## Decision order

Rows are evaluated from top to bottom. The first matching row determines the
action. Independent temperature, humidity, and CO2 assessments are still
retained in the result, including when a higher-priority rule prevents them
from acting.

| Order | Current safety | Required forecast evidence | Environmental demand or condition | Window state | Recommendation | Meaning |
|---:|---|---|---|---|---|---|
| 1 | Unsafe, with a known blocking condition | Any | Any | Open | **Close** | A known current safety block takes precedence. |
| 1 | Unsafe, with a known blocking condition | Any | Any | Closed | **None / blocked** | No new opening is recommended; the window is already closed. |
| 1 | Unsafe, with a known blocking condition | Any | Any | State unknown/not configured | **None / blocked** | The resolver does not infer that the window is open in order to recommend closing it. |
| 2 | Unknown because required safety evidence is missing, stale, invalid, or unusable | Any | Any | Any | **None / insufficient data** | Missing safety evidence prevents new openings. It does not by itself cause a close recommendation. |
| 3 | Safe | Required forecast evidence missing, stale, invalid, incomplete, or safety buffer unconfigured | Any | Any | **None / insufficient data** | The engine fails closed for forecast evidence required by configured safety policies. |
| 4 | Safe | Required evidence passes, or forecast safety is optional and unavailable | Any active CO2, humidity, or bounded thermal demand; an admissible bounded duration exists | Any | **Ventilate for a bounded duration** | Uses the configured default duration when admissible; otherwise the longest admissible configured duration shorter than the default. |
| 5 | Safe | Required evidence passes | A ventilation demand exists, but no bounded duration is admissible and a forecast restriction is known | Window open | **Close** | A known upcoming restriction requires closure. |
| 5 | Safe | Required evidence passes | A ventilation demand exists, but no bounded duration is admissible and a forecast restriction blocks opening | Window not open | **None / blocked** | The restriction prevents opening; the blocked trigger is retained. |
| 6 | Safe | Continuous opening is admissible (or optional forecast is unavailable) | Thermal demand is continuous; humidity is not adverse | Window closed or not configured | **Open** | Outdoor air can help temperature without overshoot risk under the current thermal rule. |
| 6 | Safe | Same as above | Same continuous thermal demand | Window already open | **None / no change** | The beneficial opening is already in effect. |
| 7 | Safe | Any known forecast restriction requiring closure | No higher-priority ventilation recommendation | Window open | **Close** | The known forecast restriction requires closure even without an indoor demand. |
| 8 | Safe | No higher-priority rule applies | Outdoor effect on temperature or humidity is known adverse | Window open | **Close** | Preserves current indoor conditions. |
| 9 | Safe | No higher-priority rule applies | No supported demand, neutral/unknown axes, or window state does not support a further action | Any | **None / no change** | The engine does not infer a physical state or invent a reason to act. |

`None` is accompanied by a disposition such as `blocked`, `insufficient_data`,
or `no_change`; these are distinct outcomes. A required forecast failure is
checked before ventilation demands. Current hard safety is checked before
forecast admissibility.

## What creates an environmental demand

| Axis | Indoor condition | Outdoor comparison | Demand produced |
|---|---|---|---|
| Temperature | Below or above the configured comfort band | Outdoor temperature moves toward comfort by a meaningful gradient | Thermal opening benefit. It is **bounded** when continuing risks overshoot, and **continuous** when the rule judges continued opening suitable. |
| Temperature | Within the comfort band | Outdoor air is materially outside the band | No opening demand; outdoor effect is adverse, which can cause a currently open window to be closed if no higher-priority demand wins. |
| Temperature | Outside the comfort band | Outdoor air moves the wrong way, or the gradient is below minimum | No thermal opening demand. A materially adverse effect can support preservation/closure. |
| Humidity | Below its target band (too dry) | Outdoor humidity ratio is higher by at least the configured minimum gradient | Bounded humidifying ventilation demand. |
| Humidity | Above its target band (too humid) | Outdoor humidity ratio is lower by at least the configured minimum gradient | Bounded drying ventilation demand. |
| Humidity | Within target band | Outdoor moisture is outside reference boundaries | No humidity opening demand; effect is adverse (potential deterioration). |
| Humidity | Outside target band | Outdoor moisture gradient is too small or moves in the wrong direction | No humidity ventilation demand. A beneficial gradient can still carry overshoot/temperature caveats. |
| CO2 | Monitoring enabled and reading is at or above threshold | Trend does not affect demand | Bounded ventilation demand. If a prior demand is active, it clears at or below threshold; otherwise it activates at threshold. |
| CO2 | Monitoring disabled | Not applicable | No CO2 demand. |
| CO2 | Enabled but source unavailable, stale, or invalid | Not applicable | CO2 assessment is unavailable/unknown; this axis alone does not erase another valid demand. |

For temperature and humidity, a configured target band includes both
boundaries. Humidity exchange direction uses humidity ratio, not a direct
comparison of indoor and outdoor relative-humidity percentages. The indoor
humidity classification uses relative humidity. Missing or unusable axis
inputs make that assessment unknown; they do not automatically block an
independent valid CO2 or environmental demand. The exception is required safety
or forecast evidence, which blocks new openings as shown above.

## How simultaneous demands are resolved

| Simultaneous findings | Result when bounded ventilation is admissible | Primary reason selection |
|---|---|---|
| CO2 plus humidity and/or temperature demand | **Ventilate**; all active demand reasons and applicable trade-offs are retained | CO2 reason first |
| Humidity plus thermal bounded demand | **Ventilate**; thermal adverse effect can be recorded as a trade-off | Humidity reason first |
| Thermal bounded demand only | **Ventilate** | Thermal bounded demand |
| Continuous thermal benefit plus adverse humidity effect | Thermal request is bounded; if a bounded duration is admissible, **Ventilate** and record the humidity trade-off | CO2, then humidity if independently active; otherwise thermal benefit bounded by trade-off |
| Continuous thermal benefit plus forecast that disallows continuous opening | Thermal request is bounded; if duration is admissible, **Ventilate** | Any higher-ranked CO2/humidity demand, otherwise thermal benefit bounded by trade-off |
| Any bounded demand plus adverse outdoor effect on another active axis | **Ventilate** if admissible; the adverse effect is reported as a trade-off rather than cancelling the demand | CO2, then humidity, then thermal |
| No bounded demand; continuous thermal benefit is admissible and humidity is not adverse | **Open**, unless already open | Thermal benefit |
| CO2 demand plus adverse temperature or humidity effect | **Ventilate** if safety/forecast allow; report the adverse environmental effect as a trade-off | CO2 |

Thus CO2 can drive ventilation even when outdoor conditions are thermally or
moisture-wise unfavorable. The resolver does not calculate whether CO2 benefit
outweighs a thermal/humidity cost; it applies the ordered rules and exposes the
trade-off for the user.

## Safety and forecast cases

| Evidence or condition | Resolver effect |
|---|---|
| Configured current severe-weather, precipitation, wind, or gust policy reports a known blocking condition | Prevent opening; recommend closing if the window is open or its state cannot confirm it is closed. |
| Required current safety input is missing/unknown | Prevent new openings with insufficient-data outcome; do not close solely due to missing data. |
| Forecast safety is configured, but its safety buffer is unset | Required forecast opening evidence fails closed (`safety_buffer_not_configured`). |
| Required forecast is stale, invalid, or does not cover the requested duration/horizon | Prevent new openings with insufficient-data outcome. |
| A known forecast restriction falls before a usable duration | No bounded opening; if already open and closure is required, recommend close. |
| Forecast permits a configured bounded duration but not continuous opening | Bounded demands may use an admissible duration; a continuous thermal demand is reduced to bounded ventilation. |
| Forecast does not permit continuous opening and no bounded duration is available | Suppress the thermal opening demand. |
| Safety policies are disabled / forecast safety is optional and unavailable | The absence of that optional forecast check does not itself block otherwise valid decisions; result retains diagnostics. |
| Safety mode is advisory | Report the advisory; it does not act as a hard block. |

Current safety recognizes severe-condition provider text, rain/snow provider
condition text, wind at or above 12 m/s, and gust at or above 15 m/s when the
corresponding policy is configured. Forecast restrictions use the same policy
families and can additionally use the configured precipitation-probability
block threshold. Advisory policies report findings without blocking. The
configured policy determines whether a finding is blocking, advisory, or
disabled.

## Defaults and scope

The core defaults are a 22 °C temperature target with a ±1 °C band, a 50% RH
target with a ±5 percentage-point band, a 1 °C minimum meaningful thermal
gradient, a 0.5 g/kg minimum humidity-ratio gradient, a 1000 ppm CO2 threshold,
and a 10-minute default bounded ventilation duration. Integration or room
configuration can override targets and thresholds. CO2 monitoring defaults to
disabled. Forecast safety buffer has no implicit default; when required, it
must be configured.

This table covers the current deterministic core action selection. It does not
predict resulting room conditions, estimate ventilation effectiveness, choose
an automation, or include notification cooldown/quiet-hours behavior. For
implementation detail, see the [resolver phase](decision-engine-redesign/phase-07-resolver.md)
and the [individual evaluator notes](decision-engine-redesign/phase-03-thermal.md),
[humidity](decision-engine-redesign/phase-04-humidity.md),
[CO2](decision-engine-redesign/phase-05-co2.md), and
[safety](decision-engine-redesign/phase-02-safety.md).
