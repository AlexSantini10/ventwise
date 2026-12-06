"""Container-side test entry point shared by local runs and CI.

One invocation runs one layer, or every layer in a single shared pytest-xdist
pool (``--layer all``), with coverage data per invocation. ``--combine`` merges
the coverage data of several invocations.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


LAYER_PATHS = {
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
# Importing Home Assistant dominates a worker's start-up, so one shared pool
# sized to the CPUs beats one pool per layer. Work stealing keeps it balanced.
DEFAULT_WORKERS = "logical"


def _command(*args: str) -> int:
    return subprocess.run(args, check=False).returncode


def _pytest_command(
    layer: str,
    pytest_args: list[str],
    artifacts: Path,
    *,
    workers: str,
    coverage: bool,
) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "pytest",
        *LAYER_PATHS[layer],
        "-ra",
        "-p",
        "no:cacheprovider",
        "--junitxml",
        str(artifacts / f"junit-{layer}.xml"),
    ]
    if workers != "1":
        command += ["-n", workers, "--dist", "worksteal"]
    if coverage:
        command += ["--cov", "--cov-config=pyproject.toml", "--cov-report="]
    return [*command, *pytest_args]


def _run_layer(
    layer: str,
    pytest_args: list[str],
    artifacts: Path,
    *,
    workers: str,
    coverage: bool,
) -> tuple[int, float]:
    started = time.perf_counter()
    exit_code = 0
    if layer in {"translations", "all"}:
        # The static validator is part of the translation layer so one command
        # covers catalogs, runtime notification catalogs and the flow walk.
        exit_code = _command(sys.executable, "scripts/check_localization.py", "--strict")
    os.environ["COVERAGE_FILE"] = str(artifacts / f".coverage.{layer}")
    layer_exit = _command(
        *_pytest_command(layer, pytest_args, artifacts, workers=workers, coverage=coverage)
    )
    return exit_code or layer_exit, time.perf_counter() - started


def _combine(artifacts: Path) -> int:
    os.environ["COVERAGE_FILE"] = str(artifacts / ".coverage")
    data_files = sorted(str(path) for path in artifacts.glob(".coverage.*"))
    if not data_files:
        print("No coverage data to combine.")
        return 0
    exit_code = _command(sys.executable, "-m", "coverage", "combine", "--keep", *data_files)
    if not exit_code:
        exit_code = _command(
            sys.executable, "-m", "coverage", "xml", "-o", str(artifacts / "coverage.xml")
        )
    if not exit_code:
        exit_code = _command(
            sys.executable, "-m", "coverage", "html", "-d", str(artifacts / "htmlcov")
        )
    if not exit_code:
        exit_code = _command(sys.executable, "-m", "coverage", "report")
    return exit_code


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--layer", choices=LAYER_PATHS, default="all")
    parser.add_argument("--workers", help="pytest-xdist workers (default depends on the layer).")
    parser.add_argument("--no-coverage", action="store_true")
    parser.add_argument("--combine", action="store_true", help="Only merge coverage data.")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    pytest_args = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] else args.pytest_args
    artifacts = Path(os.environ.get("VENTWISE_TEST_ARTIFACTS", "/artifacts"))
    artifacts.mkdir(parents=True, exist_ok=True)

    if args.combine:
        return _combine(artifacts)

    layers = (args.layer,)
    started = time.perf_counter()
    results: dict[str, dict[str, float | int]] = {}
    test_exit = 0
    for layer in layers:
        print(f"Running {layer} tests...", flush=True)
        layer_exit, duration = _run_layer(
            layer,
            pytest_args,
            artifacts,
            workers=args.workers or DEFAULT_WORKERS,
            coverage=not args.no_coverage,
        )
        results[layer] = {"exit_code": layer_exit, "duration_seconds": round(duration, 3)}
        if layer_exit and not test_exit:
            test_exit = layer_exit

    timing = {
        "layers": results,
        "total_duration_seconds": round(time.perf_counter() - started, 3),
    }
    (artifacts / f"timing-{args.layer}.json").write_text(
        json.dumps(timing, indent=2) + "\n", encoding="utf-8"
    )
    return test_exit


if __name__ == "__main__":
    raise SystemExit(main())
