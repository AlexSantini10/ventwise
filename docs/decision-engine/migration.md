# Home Assistant migration (config entry v8)

Phase 5 upgrades all supported older VentWise config entries to version 8. This
is a breaking decision-domain change. There is no runtime fallback to the old
scoring engine and downgrade to an older VentWise version is not supported.

The integration preserves semantically equivalent sensor bindings and user
preferences. Removed score weights, margins, confidence, or timing behavior are
never translated into an unrelated environmental limit. Legacy runtime action
guards and session markers are discarded; current contacts are re-read after
startup and cannot establish how long a window was open before Home Assistant
restarted.

## Migration mapping

| Legacy setting/state | Outcome | Migration behavior |
|---|---|---|
| Configured rooms, room IDs/names, enabled state | KEEP | Preserve identity and enabled state. |
| Indoor temperature, humidity, CO2 sensors and units | KEEP | Preserve valid entity IDs and explicit units. |
| Per-room window contacts and inversion | KEEP | Preserve configured contacts; runtime reads determine current state. |
| Outdoor weather entity, override source/entity/unit choices | KEEP | Preserve valid selected sources and overrides. |
| Temperature target and room target override | KEEP | Preserve the Celsius semantic value; current schema continues to accept 10–30 °C. |
| Humidity target and room override | MAP | Keep configured target. The current policy uses 35–60% by default; a non-default target defines a ±10 percentage-point band. |
| CO2 enablement/entity | MAP | Existing global CO2 fields are moved to room fields by the earlier v5 migration. Room-specific sensor and enablement are retained. |
| CO2 concentration threshold | KEEP | Preserve as a concentration-based need threshold, never as a score trigger. |
| Temperature/wind display units | KEEP | Preserve preference; core values remain canonical. |
| Notification targets, Home Assistant notification channel | KEEP | Preserve valid channel selections. |
| Quiet-hours enablement and times | KEEP | Delivery-only behavior. |
| Notification enablement | DEFAULT | Existing entries missing this value receive `true` to preserve prior delivery behavior. New setup defaults to `false` (opt-in). |
| Notification cooldown | KEEP/DEFAULT | Preserve configured minutes; absent legacy value defaults to 30 minutes. |
| `minimum_score`, score weights, score thresholds/margins, normalization, confidence | DROP | No physical or policy equivalence; removed. |
| `auto_comfort_temperature`, `soft_outdoor_threshold_c` | DROP | Legacy adaptive perceived-temperature policy is removed. Explicit target temperature remains. |
| `stability_minutes` | DROP | It represented legacy delivery/decision timing. The new core applies documented 60-second ordinary persistence; urgent stops bypass it. |
| Room `action_change_hold_minutes`, `action_lockout_minutes` | DROP | Replaced by explicit core transition stabilization and urgent-stop precedence; not mapped to notification cooldown. |
| `safety_bypass_quiet_hours` | DROP | The v2 product policy bypasses quiet hours for verified protective closes by default; ordinary delivery still respects quiet hours. |
| Debug/diagnostic notification settings and debug buttons | DROP | Test controls and legacy diagnostic delivery removed. |
| Legacy `_runtime_state`, last-action and last-notification fields | DROP | Old action/session meaning is incompatible. The new coordinator stores only versioned notification event markers in HA Storage. |
| Legacy score, duplicate decision, perceived-temperature, derived-moisture and notification-state entity IDs | REMOVE | Matching registry entries for the config entry are removed during migration. Recreate dashboards/automations against current recommendation and input entities. |
| Legacy room `start_entity_id`/`stop_entity_id` | DROP | The integration is advisory; it does not execute room automations. |
| Legacy `macro_room` kind | MAP | Converted to `room`, preserving room ID and settings. |

## Restart and recovery

Temporal room/session state is deliberately reconstructed from current
observations instead of restoring an unverified physical state. A configured
contact reporting open creates a newly observed session with an unknown
opening time; a missing/unavailable contact remains unknown. No elapsed time or
session start is fabricated. A bounded session without a trustworthy start
time receives an explicit reconciliation close recommendation. Notification
deduplication markers use a separate HA Storage schema; incompatible or stale
storage is ignored and safely rebuilt.

## User action after migration

Review automations and dashboards that referenced removed entity IDs or legacy
score attributes. Confirm the room temperature, optional humidity/CO2,
weather/override and window-contact bindings. Choose notification targets and
enable delivery if desired. If an entry fails validation, correct its sensor
bindings or numeric values in the options flow; invalid configuration is
reported rather than silently replaced by defaults.
