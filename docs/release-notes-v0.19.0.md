# VentWise v0.19.0-beta.1 release notes

## Safety-focused forecast and contact handling

- Added a hard safety veto for dangerous near-term forecasts from the
  configured Home Assistant `weather` entity.
- Missing, stale, or temporally invalid forecast evidence fails closed when a
  weather safety source is configured.
- A known-open window receives an urgent close recommendation when a forecast
  veto becomes active; closed windows receive no opening recommendation.
- Added deterministic aggregation for multiple window contacts, including an
  explicit `unknown` state for mixed or unavailable evidence.
- Added per-contact inversion for installations whose contact wiring or
  template reports the physical state in reverse.

The release does not add another forecast provider and does not use forecasts
to optimize comfort score or ventilation duration.
