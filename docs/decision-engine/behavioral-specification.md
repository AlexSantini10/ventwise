# Behavioral specification (phase 1)

## Needs and effects

Each room has separately classified thermal, moisture and CO2 needs: `ABSENT`, `PRESENT`, `SEVERE`, or `UNKNOWN`. Severity is determined by configured target bands and observation uncertainty, not by adding unlike quantities. A target is a resident preference or product policy, never a physical constant. A need is `UNKNOWN` if required evidence is invalid, stale or absent. Ventilation effects per dimension are `IMPROVES`, `WORSENS`, `NEUTRAL`, `UNKNOWN` and refer to directional exchange, not achieved room state. Thermal sign follows `T_out-T_in` relative to the needed direction. Moisture sign follows humidity-ratio difference relative to a dry/humid need; RH alone is insufficient. CO2 sign requires outdoor concentration or an explicitly qualified low-outdoor assumption.

## Constraints and priority

1. A verified protective weather block forbids starting/continuing ventilation and requests `CLOSE` only where closure is meaningful. This is a product protection policy, not a meteorological law.
2. Essential stale/invalid/missing data or uncertain window contact prevents a new opening. If an open contact is known and a verified protection block exists, close remains eligible despite unrelated missing comfort data.
3. If an active session has reached its configured end or a worsening condition emerges, recommend `CLOSE` when the window is known open; otherwise use `NONE` with an explicit reason.
4. With safe, sufficient evidence, select a strategy only when at least one configured need is present and ventilation improves it without a higher-priority unacceptable worsening. If several needs conflict and no configured priority resolves them, return `NONE/conflict` and report both effects. Never hide a worsening with a count of improvements.
5. If no need exists or exchange is neutral/uncertain, return `NONE`.

## Action meaning

`OPEN`: begin sustained ventilation where the endpoint is directionally suitable and a recheck is scheduled. `VENTILATE`: begin or continue a bounded exchange session when a limited interval is appropriate, with explicit reassessment; this is a strategy recommendation, not a claim that a duration will achieve an environmental target. `CLOSE`: end a verified open window session or respond to a verified protective block. `NONE`: no justified state change; reason distinguishes satisfied, uncertain, blocked, conflict and already-in-state. With a known closed contact, `CLOSE` becomes `NONE/already_closed`; with a known open contact, an `OPEN` request becomes `NONE/already_open` or session continuation. Without a contact, an actionable recommendation is advisory and must not claim current physical state or completion. A bounded session without contact uses elapsed recommendation state only and must be identified as unverified.

Outdoor temperature season labels do not change physics. Winter and summer scenarios follow actual indoor/outdoor gradients and configured targets. Weather and forecast observations may constrain exposure but forecast never substitutes for current indoor/outdoor readings. Forecast validity must include issue/observation time and valid interval; stale or inapplicable forecast is not a verified hazard. Missing safety evidence is distinguishable from verified safe conditions.

Per-room decisions are primary. Aggregate presentation contains the room decisions and a deterministic headline, prioritizing verified protection close, then session termination, then configured severe need, then stable room ID. Notification gating, quiet hours, deduplication and cooldown operate only after the environmental decision and do not rewrite it.

The precise severe bands, unacceptable tradeoffs, safety evidence requirements and contactless session behavior are unresolved product policies; `decision-policy.md` defines conservative behavior until explicitly settled. Do not invent numeric thresholds in implementation.
