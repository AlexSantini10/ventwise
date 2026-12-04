# VentWise Architecture

The current architecture has one decision path:

```text
Home Assistant states and configuration
    -> runtime adapter and immutable canonical snapshot
    -> pure needs / impact / constraint assessments
    -> ordered categorical decision policy
    -> per-room temporal reconciliation
    -> coordinator and recommendation entities
    -> independent notification delivery policy
```

The standalone core has no Home Assistant imports, storage access, notification
logic, or implicit system clock. It returns all room recommendations in stable
room order. The coordinator serializes sensor and deadline refreshes, stores
only notification event markers, reconciles physical window observations on
restart, and schedules the next required evaluation time.

The normative behavior, physical assumptions, decision rules, temporal model,
acceptance scenarios, and migration policy are maintained in
[`decision-engine/`](decision-engine/master-specification.md). Historical DDP
documents are superseded and are not an active architecture.
