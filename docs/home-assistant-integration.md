# Home Assistant Integration

VentWise uses the pure core in `src/ventwise_core` for current needs, physical
effects, constraints, recommendations, and temporal session reasoning. The HA
adapter only normalizes state/configuration into immutable snapshots. The
coordinator serializes sensor and deadline refreshes, keeps temporal state per
room, publishes entities, and hands independent room recommendations to the
notification policy.

## Configuration

The config and options flows manage the weather entity, outdoor measurement
overrides and units, per-room temperature and optional humidity/CO2/contact
sensors, comfort targets, notification channels, cooldown, and quiet hours.
Notification delivery is opt-in for new entries. Environmental decisions do
not depend on notification enablement, cooldown, or quiet hours. Existing valid
preferences are preserved by entry migration; removed scoring fields are not
converted into physical limits.

The entity set is intentionally small: an aggregate recommendation, a
per-room recommendation with needs/effects/constraints/data quality/session
attributes, per-room input readings/contact state, shared outdoor readings,
comfort controls, integration/notification switches, and an on-demand advisory
button. Recommendation state is one of `open`, `ventilate`, `close`, or `none`.
An observed session and elapsed duration are exposed only after a valid open
contact observation.

## Runtime and persistence

All configured sensor state changes trigger a serialized coordinator refresh.
The coordinator also schedules core deadlines so stabilization, observation
expiry, pending-action expiry, and session caps are evaluated without waiting
for another sensor event. Timers, state listeners, and an in-flight refresh are
cancelled during unload/reload.

Observed ventilation sessions are not persisted across a Home Assistant
restart. On startup, live window contacts are reconciled as new observations;
an open contact does not reveal when the window opened, so elapsed duration is
unknown. A bounded session that cannot be reconstructed with a reliable start
time receives a reconciliation close recommendation. Only successful
notification semantic markers are stored, separately from environmental state,
to deduplicate active events across restart.

## Notification policy

Delivery checks explicit enablement and channel availability first. Ordinary
messages respect semantic deduplication, configured cooldown, quiet hours, and
the persistence already applied by temporal reasoning. Protective close
recommendations bypass ordinary persistence, cooldown, and quiet hours, while
still requiring enabled notifications and an available channel. Each room is
sent independently so one channel failure does not discard another room's
urgent recommendation. Suppression never changes the recommendation entity.

## Core vs adapter boundary

- **Core:** deterministic current-state policy and explicit temporal state
  transitions; no Home Assistant imports, storage, notifications, or system
  clock access.
- **Adapter:** entity/state reads, unit normalization, freshness/provenance,
  weather forecast acquisition, and resolved global/room configuration.
- **Coordinator:** sequential snapshot evaluation, deadlines, restart
  reconciliation, entity refresh, and notification handoff.
- **Notification policy:** channel and delivery filtering only.

For setup and migration details, see the [user guide](user-guide.md) and
[`decision-engine/migration.md`](decision-engine/migration.md).
