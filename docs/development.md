# Development Workflow

## Goal

Keep the repository easy to work on, test, and package without making the Home
Assistant integration depend on the development setup.

## Local Setup

Install Python 3.11 or newer and Git. From a clone of the repository, create a
virtual environment and install the development dependencies.

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

## Agent Instructions

`CLAUDE.md` is the public, versioned guide for repository contributors and
coding agents. It contains only reproducible project rules and must not contain
secrets, personal paths, private endpoints, or machine-specific instructions.
It requires the documentation to be kept up to date with every change.

For owner- or machine-specific guidance, create `CLAUDE.local.md` at the
repository root. It is ignored by Git, optional, and must never be required to
build, test, or contribute to the project. The local `.claude/` directory
(skills, subagents, permissions) is ignored as well. Keep credentials in
environment variables or a local secret store, never in either instructions
file.

## Common Commands

Run the complete automated suite with the exact Python, Home Assistant, pytest,
and coverage versions used by CI. All tests are required to pass; coverage is
reported for inspection rather than enforced as a percentage threshold:

```powershell
python scripts/run_tests.py
```

```bash
python3 scripts/run_tests.py
```

The command needs Docker Desktop (Windows) or Docker Engine with Compose
(Linux/macOS) and no manual step. It builds the pinned Python 3.14.2 image,
mounts the checkout read-only, and runs the unit, integration, system and
translation layers in one disposable Linux container with pytest-xdist, while
the UI layer runs beside it against one pinned Home Assistant container per
language and a Playwright browser container. Reports are written under the
ignored `.test-artifacts/` directory. Use options for faster feedback or forward
pytest options after `--`:

```powershell
python scripts/run_tests.py --fast
python scripts/run_tests.py --skip-ui
python scripts/run_tests.py --layer unit
python scripts/run_tests.py --layer translations
python scripts/run_tests.py --layer integration -- -k notification
```

Tests that are not executable or reliable on Windows, including Home Assistant
integration/system tests and tests requiring the pinned CI dependencies, must
be run through this Docker workflow. Do not treat a host-Python run as
equivalent validation; use the disposable Linux container used by CI.

The run writes one `junit-*.xml` per job, aggregated `coverage.xml`, `htmlcov/`
and `timing.json`, and `logs/<job>.log` for every job. A failing layer does not
prevent the others from finishing; the command still exits non-zero and prints
the tail of each failing log. The UI layer needs a one-time build of
`Dockerfile.ui` (about 2 GB) and the Home Assistant image pinned in
`scripts/run_ui_tests.py`, which must equal `homeassistant` in
`requirements-test.txt`; a unit test enforces this.

GitHub Actions builds the same Docker image with a persistent BuildKit cache,
then invokes `python scripts/run_tests.py --skip-ui` with that pre-built image.
Local Docker's normal image cache provides the equivalent dependency reuse.

CI runs on pull requests and on pushes to `dev`, `main` and the `test` branch
family only (ordinary branches are validated in their pull request, which
avoids running everything twice). `hassfest`, `hacs`, `package` and the tests
run in parallel. The `ui` job also runs in parallel and only on pull requests
(or manually): always when the target is `main`, and for other targets only if
the change touches the config or options flow, `strings.json`, translations,
the UI tests or their runner and images, or the pinned Home Assistant version.
Its browser image is cached between runs.

On Windows, if Docker is unavailable or the daemon is stopped, start Docker
Desktop and retry. If a layer fails, read `.test-artifacts/logs/<job>.log` and
the JUnit file; run the affected layer directly (`--layer unit`, `integration`,
`system`, `translations` or `ui`) before rerunning the complete suite.

It is independent of the [Docker Test Lab](docker-test-lab.md), which remains
the packaged local Home Assistant environment for manual testing without
physical hardware.

## Repository Layout

- `src/ventwise_core/` for the canonical pure decision core (model, reducer,
  evidence, safety, comfort, policy, stabilizer, engine, persistence); the
  release builder embeds it at the archive root as `ventwise_core/`
- `custom_components/ventwise/application/` for the event-driven coordinator,
  source mapping, snapshot and notifications
- `custom_components/ventwise/configuration/` for shared config and options-flow logic
- `custom_components/ventwise/entities/` for shared entity behavior
- `custom_components/ventwise/` root for Home Assistant discovery entry points and platforms
- `tests/unit/`, `tests/integration/`, `tests/system/`, `tests/translations/`, and `tests/ui/` for focused test layers
- `docs/` for architecture, the decision model and project documentation (start at [INDEX](INDEX.md))

Keep only Home Assistant discovery entry points and platform modules at the
integration root. All implementation imports should target the internal module
that owns the behavior.

## CI / Release

- pushes to `main` run unit tests, HACS validation, Hassfest, and package build
- pushes to `test` branches run the same checks and publish one prerelease from
  the final CI job; Pull Requests run validation only and never publish releases
- tag pushes matching `v*` rerun validation, build the package, and create the GitHub Release
- release checks reuse the same packaging script as CI, and experimental
  publication is part of the push CI rather than a separate `workflow_run`
  workflow

## Working Rules

- keep the reusable core independent from Home Assistant APIs
- keep user-facing configuration in the integration UI
- keep the project rules documented in `docs/project-rules.md`
- keep documentation describing the code as it is; delete what no longer applies
- keep release and packaging concerns documented here rather than in ad hoc notes
- keep the backlog in GitHub issues

## Versioning

- The integration release version is driven by `custom_components/ventwise/manifest.json`.
- To create a new release, update the manifest version and let the release workflow publish from that value.
- To add release notes, create `docs/release-notes/v<manifest version>.md`
  (for example `v0.20.0.md`). The release workflow prepends it to the
  auto-generated list of merged pull requests; without the file only the
  generated list is published. Put a "Breaking release" callout at the top
  when users must reinstall or change their setup.
- the core package should remain versioned through `pyproject.toml`
- HACS publication continues to use the integration manifest version
  - experimental builds use prerelease tags derived from the manifest version and a zero-padded numeric `b` suffix
- release automation is handled by GitHub Actions
