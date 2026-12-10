# Project rules

Product and UX rules that stay stable across releases. Engineering policy is in
`CLAUDE.md` and [CONTRIBUTING](../CONTRIBUTING.md); how the engine decides is in
the [decision model](decision-model.md).

## Product

- VentWise is advisory. It never actuates windows or devices; it observes,
  decides and notifies. Automation is the user's own Home Assistant automation
  on VentWise entities.
- Window state comes only from observed contacts, never from VentWise's own
  advice.
- Summer and winter must both work; the logic is bidirectional.
- Advice is based on perceived temperature (humidity-aware), not raw
  temperature, and only when the net benefit is meaningful. Otherwise `none`.
- Safety is a veto, not a score, and is never delayed by comfort logic,
  hysteresis or notification timing.
- Missing, stale or implausible data is reported and never invented.
- Anti-spam is central: advice is stabilised per room and notifications are
  deduplicated, stabilised and rate-limited. Cooldown, quiet hours and the
  stability window affect delivery only; the recommendation entities keep
  showing the engine's decision.
- The master enable disables the whole integration; the notification enable
  disables delivery only.

## User interface

- The Home Assistant UI is the only configuration path; normal use needs no YAML.
- Every user-facing field has a clear label and, when not obvious, a short
  description. Every user-facing string is translated; `en.json` is complete and
  the fallback for all locales.
- One obvious control per setting, with one source of truth. The only allowed
  duplicate is a global setting that a room may override. Remove legacy UI
  residue when a setting or flow is replaced.
- Optional stays optional. Do not force the user to create helpers the
  integration can provide itself.
- Setup is short: collect the minimum to work. Later settings are grouped by
  purpose, not by internal detail. A room can be added during setup but is not
  required.
- Supported forecast sources are explicit. Unsupported sources are requested
  through GitHub issues.
- Outdoor overrides are unlocked by a checkbox, and only then ask for the entity.

## Entities

- One global device for shared controls and sensors; one device per room for
  room-specific entities.
- Names are descriptive and non-technical; entity IDs are technical, English and
  independent of the interface language.
- Expose what helps the user act; avoid noise. Diagnostic category only for
  core/debug values.

## Data flow

- Event-driven by default. State changes are processed immediately and in order.
- Time-based work exists only for deadlines the engine reports (evidence expiry,
  settle window, airing end, stabilizer) and a 60 s heartbeat as a safety net.
- No fixed polling loops for internal state propagation.
- Slow work (forecast, notifications, storage) never blocks state updates.

## Maintenance

- Keep tests aligned with the current runtime API; every behaviour change and
  bug fix has a regression test in the narrowest layer that proves it.
- Remove obsolete constants, flow steps, translations and documents when the
  product model changes. Documentation describes the code as it is.
- A new UI setting ships with translations and documentation.
- The backlog lives in GitHub issues, not in the repository.
- Release version is driven by `custom_components/ventwise/manifest.json`.
  Stable releases come from `main`; experimental prereleases from the `test`
  branch family.

## Before merging

- [ ] Change is tracked by a GitHub issue or is a direct follow-up.
- [ ] `python scripts/run_tests.py` passes (unit, integration, system).
- [ ] `python scripts/check_localization.py --strict` passes for UI changes.
- [ ] Docs that describe the changed behaviour are updated.
- [ ] No obsolete branch, constant, step or translation remains.
- [ ] Commit messages follow Conventional Commits.
