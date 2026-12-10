"""Regression tests for the local/CI test-runner contract."""

from __future__ import annotations

import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_host_runner_exposes_every_documented_layer() -> None:
    runner = _load_script("run_tests")

    assert runner.LAYERS == ("all", "unit", "integration", "system", "translations", "ui")
    assert runner.COMPOSE_FILE.name == "docker-compose.ci.yml"


def test_container_runner_maps_layers_to_the_expected_directories() -> None:
    runner = _load_script("run_test_suite")

    assert runner.LAYER_PATHS == {
        "unit": ["tests/unit"],
        "integration": ["tests/integration"],
        "system": ["tests/system"],
        "translations": ["tests/translations"],
        "all": [
            "tests/unit",
            "tests/integration",
            "tests/system",
            "tests/translations",
        ],
    }


def test_container_runner_runs_every_layer_in_one_shared_worker_pool() -> None:
    runner = _load_script("run_test_suite")

    command = runner._pytest_command(
        "all", [], Path("/artifacts"), workers="logical", coverage=True
    )

    assert command[command.index("-n") + 1] == "logical"
    assert "worksteal" in command
    assert [path for path in command if path.startswith("tests/")] == runner.LAYER_PATHS["all"]
    assert "--cov" in command


def test_container_runner_can_skip_coverage_and_workers() -> None:
    runner = _load_script("run_test_suite")

    command = runner._pytest_command(
        "unit", ["-k", "x"], Path("/artifacts"), workers="1", coverage=False
    )

    assert "-n" not in command
    assert "--cov" not in command
    assert command[-2:] == ["-k", "x"]


def test_ui_layer_uses_the_home_assistant_version_the_tests_pin() -> None:
    ui_runner = _load_script("run_ui_tests")
    pinned = next(
        line.split("==")[1].strip()
        for line in (ROOT / "requirements-test.txt").read_text().splitlines()
        if line.startswith("homeassistant==")
    )

    assert ui_runner.HA_IMAGE.endswith(f":{pinned}")


def test_ui_layer_covers_every_language_the_integration_ships() -> None:
    ui_runner = _load_script("run_ui_tests")
    from scripts.check_localization import REQUIRED_LOCALES

    assert set(ui_runner.LANGUAGES) == set(REQUIRED_LOCALES)


def test_ui_profile_configuration_declares_the_instance_language() -> None:
    ui_runner = _load_script("run_ui_tests")

    rendered = ui_runner.CONFIGURATION.format(language="zh-Hans")

    assert "language: zh-Hans" in rendered
    assert "{language}" not in rendered
    assert 'temperature_template: "{{ 20 }}"' in rendered  # Jinja survives formatting
