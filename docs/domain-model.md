# Domain Model

The implementation contracts live in `src/ventwise_core/domain/physical_contracts.py`.
The normative field meanings and invariants are specified in
[`decision-engine/architecture.md`](decision-engine/architecture.md).

The core distinguishes canonical observations and their quality/provenance,
immutable room and environment snapshots, indoor needs/severity, directional
physical effects and their relationship to needs, independent constraints,
recommendations and strategies, observed window position, and temporal session
state. Missing, stale, invalid, estimated, not-configured, and disabled inputs
remain distinct; missing data is never encoded as a numeric sentinel.

Home Assistant configuration, entity IDs, channels, storage, and localized UI
are adapter concerns. The core contains no score, utility, arbitrary weight,
or Home Assistant dependency.
