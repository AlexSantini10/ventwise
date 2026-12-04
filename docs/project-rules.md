# Project Rules

This document collects the working rules and product decisions that should stay
stable over time. It is derived from the project docs, the issue backlog, and
the implementation decisions agreed during development.

## Core Principles

- Keep the Home Assistant UI as the primary configuration path.
- Avoid manual YAML for normal setup and day-to-day changes.
- Keep the categorical decision and temporal core independent from Home Assistant APIs.
- Keep the repository backlog in GitHub issues, not duplicated as TODO lists in
  the repo.
- Keep the UX understandable for non-technical users.

## User-Facing UI Rules

- Every user-facing field must have a clear human-readable label.
- Every user-facing field must have a short explanation when the meaning is not
  obvious.
- Every user-facing string must be translated.
- Keep `en.json` complete and treat it as the fallback source of truth for all
  locales.
- If a locale file or a specific key is missing, Home Assistant must fall back
  to English automatically.
- When a UI element is added, it must be added once, with one clear source of
  truth.
- Do not keep legacy UI residues after replacing a setting or flow.
- Prefer one obvious control for each setting.
- The only allowed exception is a global setting that may also accept a room
  override.
- If a setting is optional, keep it optional.
- If a setting can be provided by the integration itself, do not force the user
  to create helpers manually.
- Helper entities created by the integration should be exposed in a simple and
  understandable way.

## Setup Flow Rules

- The setup flow should stay short, readable, and approachable.
- Initial setup should collect only the minimum needed to make VentWise work.
- Post-setup settings should be grouped by purpose, not by internal technical
  details.
- Rooms should be configurable independently from the UI.
- A room can be added during the initial setup, but it must not be required.
- Supported forecast sources should be explicit in the UI.
- Unsupported forecast sources should be requested through GitHub issues.

## Entity Exposure Rules

- Expose one global VentWise device for shared controls and global sensors.
- Expose one device per room for room-specific entities.
- Keep entity names descriptive and non-technical.
- Expose useful controls and sensors, but avoid exposing noise that does not
  help the user act.
- Global controls remain global by default.
- Room overrides are allowed only where they add real value.

## Data Flow Rules

- Prefer event-driven updates whenever possible.
- Entity state changes should refresh the integration immediately.
- Avoid periodic polling unless a small time-based refresh is required.
- Time-based refreshes are allowed for gates such as stability windows,
  cooldowns, and quiet hours.
- Do not introduce fixed polling loops for internal state propagation when an
  entity change or config change can trigger a refresh instead.

## Recommendation Rules

- Assess thermal, moisture, and air-exchange needs independently.
- Keep physical effect direction separate from room trajectory or guaranteed outcome.
- Use explicit constraints and categorical precedence; never aggregate needs into a score.
- Return `none` for no established benefit, an unresolved conflict, or a blocked/uncertain action with a reason.
- Notification cooldown must affect notifications only.
- Recommendation logic must keep working even when notifications are in
  cooldown.
- A master enable must disable the whole integration.
- A notification enable must control notifications only.
- Quiet hours must suppress notifications only; recommendation entities must
  continue to expose the core decision.

## Comfort Rules

- Comfort temperature is the global baseline comfort target.
- Rooms may override the comfort target if that is useful.
- Comfort humidity can also be configured.
- Temporal persistence, hysteresis, and observed duration are distinct from notification cooldown.
- Outdoor data can come either from the forecast or from manual numeric
  overrides.
- Outdoor manual overrides should be enabled with checkboxes and only then ask
  for the corresponding numeric entity.

## Room Rules

- A room must expose its own indoor sensors and room-specific recommendation
  data.
- Room-level temperature and humidity sensors should be exposed when available.
- Room-specific comfort overrides are allowed for temperature and humidity.
- Do not keep room automation patterns that are no longer part of the product
  model.

## Release Rules

- The integration release version is driven by `custom_components/ventwise/manifest.json`.
- To create a new release, update the manifest version and let the release
  workflow publish from that value.
- Stable releases are published from `main`.
- Experimental prereleases are published from the `test` branch family.
- Repositories should stay clean and reproducible for releases.

## Maintenance Rules

- Keep tests aligned with the current runtime API.
- Remove obsolete constants, flow steps, and translations when the product
  model changes.
- If a new UI setting is added, add translations and documentation at the same
  time.
- Keep recommendation behavior categorical and tied to the documented decision policy.
- If a new product decision is made in chat or an issue, record it here once it
  becomes a stable rule.

## Operational Checklist

Use this checklist before merging any change:

- [ ] The change is tracked by a GitHub issue, or it is a direct follow-up to
      an existing issue.
- [ ] The user-facing wording is human-readable.
- [ ] Every new UI field has a short description if needed.
- [ ] Every new UI string has translations.
- [ ] `en.json` stays complete and all locale files fall back to English.
- [ ] No old UI residue remains in the flow or entity labels.
- [ ] There is one clear source of truth for every setting.
- [ ] The UI stays consistent with the product model.
- [ ] Optional fields stay optional.
- [ ] Global settings and room overrides are the only intentional duplicate
      control path.
- [ ] The setup flow remains short and understandable.
- [ ] The flow only asks for entities or helpers when they are actually needed.
- [ ] Outdoor manual overrides use checkboxes to unlock the numeric selectors.
- [ ] Room settings remain separate from global settings.
- [ ] Entity names are descriptive for non-technical users.
- [ ] Global and room entities are exposed in the expected device structure.
- [ ] The data flow is event-driven wherever possible.
- [ ] Only stability, cooldown, and quiet-hours checks may rely on time-based
      refreshes.
- [ ] Needs, physical effects, constraints, recommendation, and notification delivery remain separate.
- [ ] No score, weight, sum of severities, or count of positive effects selects the recommendation.
- [ ] Missing optional observations do not invalidate independent assessments.
- [ ] Notification cooldown affects notifications only.
- [ ] Master enable disables the whole integration.
- [ ] Notification enable only controls notification delivery.
- [ ] Quiet hours and cooldown affect delivery only; verified protective closes bypass ordinary filters.
- [ ] Every new categorical policy rule has an independent regression test.
- [ ] Every bug fix that changes behavior has a regression test.
- [ ] Every config-flow or options-flow change includes valid, invalid, and
      persistence regression coverage in the appropriate test layer.
- [ ] The canonical `python scripts/run_tests.py` workflow passes for code
      changes; use a focused layer only for interim feedback.
- [ ] Tests still reflect the current runtime API.
- [ ] The repo tree stays clean after the change.
- [ ] Release-related changes update the manifest-driven versioning flow.

## PR / Merge Checklist

Before opening or merging a PR:

- [ ] `git status` is clean except for the intended change.
- [ ] The relevant unit tests pass locally.
- [ ] The relevant integration or runtime tests pass locally when available.
- [ ] `py_compile` or equivalent syntax checks pass for touched Python files.
- [ ] The docs that describe the changed behavior are updated.
- [ ] The issue list is updated if the change closes or splits work.
- [ ] Any obsolete branch, step, constant, or translation has been removed.
- [ ] The commit message is Conventional Commits style.
- [ ] The change has been reviewed for readable UI text and translations.
- [ ] The change has been reviewed for event-driven behavior and storage
      consistency.

## Related Sources

- `docs/ARCHITECTURE.md`
- `docs/home-assistant-integration.md`
- `docs/decision-engine/master-specification.md`
- `docs/development.md`
- GitHub issues `#16`, `#22`, `#23`, `#49`, `#50`, `#51`, `#52`, `#53`, `#54`, `#61`, `#62`, `#63`
