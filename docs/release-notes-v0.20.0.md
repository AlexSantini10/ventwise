# VentWise v0.20.0-beta.1

Breaking rebuild of the decision engine as an event-driven state model. See
[ADR 0001](decisions/0001-event-driven-state-engine.md).

## Highlights

- Window state is observed truth: multi-contact aggregation, explicit
  unknown reasons and a 5 s settle window against contact bounce.
- Airing sessions: a VENTILATE advice that is followed is tracked and ends with
  an immediate "close the window" notice (`airing_complete`).
- Freshness uses `last_reported`, so steady sensors no longer expire.
- Safety closes are immediate, including rooms without contacts or with a
  failed contact.
- Stability is per room; reversals are held, same-direction changes are
  immediate.
- Notifications never block state updates.

## Breaking changes

- Config entry version 8: `_runtime_state` is removed from options; runtime
  memory lives in `Store`.
- New entities: per-room `airing`, global `data_health`.
- `soft_outdoor_threshold_c` is unused.
- Python API of `ventwise_core` is replaced (`Engine`, `HomeState`, events).
- Documentation rewritten around the new model; the DDP-era documents and
  older release notes were removed.

## Verification

Unit, integration and system layers pass in Docker. The Docker Lab was updated
for the new engine (new presets, Core Lab removed) but its startup and the
headless dashboard check were not run for this release.
