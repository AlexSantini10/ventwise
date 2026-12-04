# Home Assistant migration design (phase 5 preflight)

## Status

This document records the concrete migration boundary found during repository inspection. The current master specification and phase 1 policy are available in `master-specification.md` and `decision-policy.md`. No installation should silently inherit a scoring parameter as a new physical or operational limit; phase 5 must trace each migrated value to an equivalent approved meaning or require reconfiguration.

## Current entry and path

The current config entry version is 7 (`custom_components/ventwise/__init__.py`). `VentWiseCoordinator._async_update_data` builds `DecisionConfig` and two `DecisionSnapshot` objects, runs the legacy `DecisionEngine` twice, projects results through `decision_to_summary`, then evaluates score-based notification delivery. `sensor.py` registers aggregate recommendation score, room score and room ventilation score entities. State persistence uses `_runtime_state` with action signatures, score-derived severity markers and action guards. New phase 2–4 contracts are not yet used by this path.

## Data migration map

| Existing value | Target handling | Reason |
|---|---|---|
| Weather source; outdoor temperature, humidity and wind source/units | Preserve with canonical conversion and source timestamps | Same physical observation role. |
| Room identity/name/enabled, indoor temperature/humidity/CO2 sources, window contacts and inversion | Preserve after validation | Same room and observation meaning. |
| Global and room target temperature/humidity | Preserve as preferences | Same goal meaning; not universal physical limits. |
| CO2 threshold | Preserve as room CO2 limit where CO2 was enabled | Same concentration boundary, after per-room source validation. |
| Quiet hours, cooldown, notification channels and enable flags | Preserve in delivery settings | They do not determine the environmental decision. |
| `minimum_score`, soft outdoor score threshold, score weights/margins, score-derived severity | Delete | No meaningful mapping to a constraint or categorical need. |
| Climate-adaptive perceived target heuristic | Require explicit product decision before preserving | Its target shift is a heuristic, not the physical temperature model. |
| Per-room action hold/lockout | Review for a documented temporal-policy mapping; do not copy automatically | Existing guard semantics differ from the new session and hysteresis model. |
| `_runtime_state` action signature, room guards and score severity | Discard as incompatible | Cannot reconstruct observed sessions or new categorical urgency. |
| Notification marker action/reason/time | Migrate only if semantic identity and room ID can be verified; otherwise reset with initial automatic delivery suppressed | Prevent false deduplication or an alert burst after upgrade. |

## Required new configuration decisions

`RoomPolicy` requires an explicit comfort band, severe thermal/humidity deviations and CO2 severe boundary. `SafetyPolicy` requires wind, gust and precipitation limits and the desired set of required safety sources; forecast needs a horizon if used. `TemporalPolicy` requires ordinary hold, bounded maximum, sensor-loss grace, observation freshness, maximum evaluation gap, periodic recheck and hysteresis. These values have no authoritative master defaults. A versioned migration must either obtain the owner's approved product defaults or mark the entry as requiring reconfiguration with a clear HA error/repair path. No weighted-score setting can fill any of these fields.

## Entity and persistence transition

The aggregate recommendation score, per-room recommendation score and per-room ventilation score entities must be removed from setup and the entity registry using their existing unique IDs. Their removal is a breaking change for user automations; document the replacement recommendation/urgency/need attributes and advise users to update automations. Calculated-versus-delivered score projections and score attributes must be removed. Preserve stable IDs for semantically equivalent recommendation, reason, observation and window-state entities where possible. New session state may be persisted only as a sanitized versioned projection; on restart, re-read contact observations and do not infer an opening time or elapsed duration from an old recommendation or persisted `OPEN` flag.

## Gates before migration code

1. Reconcile this map and the phase 1 policy with the authoritative master specification.
2. Approve explicit defaults or a mandatory reconfiguration path for the new required parameters.
3. Implement and test a version 7-to-new-version migration on local fixtures; verify idempotence, invalid/corrupt state handling and entity registry cleanup.
4. Run Home Assistant integration tests in the pinned Docker environment, including setup/unload/reload, source events, timed reevaluation, notification delivery and restart.
