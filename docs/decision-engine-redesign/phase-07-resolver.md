# Phase 07: Deterministic decision resolver

**Status:** COMPLETED

## Implemented

- Added an ordered, qualitative resolver for current safety, required evidence, forecast admissibility, CO2, humidity, thermal demand, preservation, and NONE.
- Retained independent assessments, input quality, blocked triggers, trade-offs, reason codes, and the final safety invariant.
- Bounded ventilation prefers the configured default duration, otherwise the longest admissible configured duration below it. The default is 10 minutes.
- Continuous thermal benefit becomes bounded ventilation when required by forecast or adverse humidity. If no bounded duration is available, the thermal opening demand is suppressed.
- Home Assistant runtime now evaluates every room independently and presents per-room actions; it does not select a household-level environmental action.
- Removed score-based notification filtering, score entities, and the duplicate runtime window-state action gate.
- Removed aggregate environmental action/status, per-room action hold/lockout state, and obsolete score, objective, candidate-selection, and DDP engine modules and documentation.
- Kept notification cooldown and delivery stability as notification behavior, separate from environmental action resolution.
- Forecast safety buffer has no implicit default. When unset, forecast-required openings fail closed with `safety_buffer_not_configured`.
- Temporal stability and confirmed ventilation sessions are documented in [Phase 08](phase-08-temporal.md).

## Validation

- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest tests/unit tests/integration tests/system -q --tb=short --basetemp .pytest-tmp-phase07-final2`: 1,463 passed, 2 skipped (Home Assistant framework requires Unix), 1 warning (`asyncio_mode` is unknown because plugin autoload was disabled).
- `python -m ruff format --check` on modified Python files: passed.
- `python -m ruff check` on modified Python files: passed after removing stale imports and an unused test variable.
- `python scripts/check_localization.py --report` and `--strict`: passed.
- `python -m compileall -q src/ventwise_core custom_components/ventwise tests`: passed.
- `git diff --check`: passed; Git emitted only line-ending normalization notices for existing CRLF files.
- Home Assistant Docker Lab/headless checks were not run on this Windows runner.
