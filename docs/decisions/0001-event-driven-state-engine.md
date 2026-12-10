# ADR 0001: Event-driven state engine

Status: accepted

## Context

The v0.19 engine recomputed advice from a memoryless snapshot. It could not
know when a window opened, tracked no airing, measured freshness with
`last_updated` (so steady sensors turned stale), applied one global stability
signature to all rooms and sent notifications inside the update cycle.

## Decision

Replace it with a pure `Engine.step(state, events, now)` core. Physical state
(contacts, airing sessions) is kept separately from advice. Time is an input
and the engine reports its `next_deadline`. The HA layer only feeds events and
publishes results. Runtime memory moves to `Store`; config entry version 8
drops `_runtime_state`.

## Consequences

- Breaking: removed `domain/`, `engine/`, `serialization/`, the legacy
  scores, `_apply_window_state` and `_apply_guardrails`.
- Scenarios are testable as event scripts without Home Assistant.
- Advice is advisory only; no actuation is introduced.
