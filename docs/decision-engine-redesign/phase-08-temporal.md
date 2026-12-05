# Phase 08: Temporal policy and ventilation lifecycle

**Status:** COMPLETED

## Implemented

- Added per-room deterministic activation/recovery persistence and recommendation stability after the Phase 07 resolver. Defaults are immediate activation, 2-minute recovery persistence, and 2-minute recommendation stability; these three values are configurable in Comfort options.
- Persisted trigger state, recommendation candidates, session deadlines, extension limits, and reopening restrictions in the existing Home Assistant config entry runtime state. Missing or malformed memories initialize safely without assuming a window is open.
- A ventilation recommendation is not a session. A session timer starts only after a configured window contact confirms OPEN; unconfigured or unavailable contacts do not create an advisory timer.
- Confirmed sessions use the existing 10-minute standard duration, extend by 5 minutes after reassessment, and stop at 30 minutes. The 5-minute reopening interval prevents immediate repeated sessions; reaching the maximum requires a confirmed close before another ventilation session.
- At session boundaries, the resolver's current action is shown without an automatic CLOSE. Urgent safety closure bypasses ordinary persistence. A continuous thermal opening benefit may replace a bounded session.
- Clock-driven coordinator refresh uses the next policy deadline. Notification cooldown, quiet hours, and notification delivery stability remain separate from environmental action selection.
- Notification copy now asks the user to reassess the current recommendation after ventilation, without presuming closure.

## Validation

See the phase completion report for the exact commands and results.
