"""Run VentWise's reproducible automated test suite through Docker Compose.

Every layer runs in its own container at the same time. The command needs no
manual step: it builds the pinned images, runs the layers concurrently, merges
coverage and prints one summary. A failing layer never stops the others and the
exit code is non-zero when any layer failed.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_ui_tests  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = ROOT / "docker-compose.ci.yml"
ARTIFACTS = ROOT / ".test-artifacts"
PROJECT = "ventwise-test"
CONTAINER_LAYERS = ("unit", "integration", "system", "translations")
LAYERS = ("all", *CONTAINER_LAYERS, "ui")
LOG_TAIL_LINES = 40
NL = chr(10)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the same isolated pytest suite used by GitHub Actions."
    )
    parser.add_argument("--layer", choices=LAYERS, default="all")
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Skip coverage collection (and its report) for the quickest feedback.",
    )
    parser.add_argument(
        "--skip-ui",
        action="store_true",
        help="With --layer all, leave out the real-frontend UI layer (it needs the browser image).",
    )
    parser.add_argument(
        "--workers",
        help="pytest-xdist workers per layer (default depends on the layer).",
    )
    parser.add_argument(
        "pytest_args",
        nargs=argparse.REMAINDER,
        help="Arguments forwarded to pytest; prefix them with --.",
    )
    return parser.parse_args()


def _compose(*args: str) -> list[str]:
    return ["docker", "compose", "-p", PROJECT, "-f", str(COMPOSE_FILE), *args]


def _run(command: list[str], *, env: dict[str, str], log: Path | None = None) -> int:
    if log is None:
        return subprocess.run(command, cwd=ROOT, env=env, check=False).returncode
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("wb") as handle:
        return subprocess.run(
            command, cwd=ROOT, env=env, check=False, stdout=handle, stderr=subprocess.STDOUT
        ).returncode


def _layer_command(layer: str, args: argparse.Namespace, build: bool) -> list[str]:
    suite = ["python", "scripts/run_test_suite.py", "--layer", layer]
    if args.fast:
        suite.append("--no-coverage")
    if args.workers:
        suite += ["--workers", args.workers]
    suite += args.pytest_args
    return _compose("run", "--rm", "-T", "--no-deps", *(["--build"] if build else []), "ci", *suite)


def _run_job(job: str, args: argparse.Namespace, env: dict[str, str]) -> int:
    """Run one job: the CI container (a layer or ``all``) or the UI layer."""

    started = time.perf_counter()
    if job == "ui":
        exit_code = run_ui_tests.run(
            run_ui_tests.LANGUAGES, args.pytest_args, ARTIFACTS.resolve()
        )
        duration = round(time.perf_counter() - started, 1)
        print(f"  {job:<13} {'ok' if exit_code == 0 else 'FAILED'} in {duration}s", flush=True)
        return exit_code
    log = ARTIFACTS / "logs" / f"{job}.log"
    exit_code = _run(_layer_command(job, args, build=False), env=env, log=log)
    duration = round(time.perf_counter() - started, 1)
    print(f"  {job:<13} {'ok' if exit_code == 0 else 'FAILED'} in {duration}s", flush=True)
    return exit_code


def _junit_by_layer() -> dict[str, dict[str, float]]:
    """Group every recorded testcase by its layer directory."""

    layers: dict[str, dict[str, float]] = {}
    for path in sorted(ARTIFACTS.glob("junit-*.xml")):
        try:
            root = ElementTree.parse(path).getroot()
        except (OSError, ElementTree.ParseError):
            continue
        for case in root.iter("testcase"):
            parts = str(case.get("classname", "")).split(".")
            layer = parts[1] if len(parts) > 1 and parts[0] == "tests" else "other"
            row = layers.setdefault(layer, {"tests": 0, "failures": 0, "skipped": 0, "seconds": 0.0})
            row["tests"] += 1
            row["seconds"] += float(case.get("time", 0))
            if case.find("failure") is not None or case.find("error") is not None:
                row["failures"] += 1
            if case.find("skipped") is not None:
                row["skipped"] += 1
    return layers


def _clean_artifacts() -> None:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    for pattern in (
        "junit-*.xml",
        "timing*.json",
        ".coverage*",
        "coverage.xml",
    ):
        for path in ARTIFACTS.glob(pattern):
            path.unlink(missing_ok=True)
    shutil.rmtree(ARTIFACTS / "htmlcov", ignore_errors=True)
    shutil.rmtree(ARTIFACTS / "logs", ignore_errors=True)


def _print_summary(jobs: dict[str, int], total: float) -> None:
    layers = _junit_by_layer()
    print(f"{NL}Layer          result   tests  failed  skipped  test-seconds")
    for layer in (*CONTAINER_LAYERS, "ui", "other"):
        row = layers.get(layer)
        if row is None:
            continue
        status = "ok" if not row["failures"] else "FAILED"
        print(
            f"{layer:<14} {status:<8} {int(row['tests']):>5}  {int(row['failures']):>6}  "
            f"{int(row['skipped']):>7}  {row['seconds']:>12.1f}"
        )
    print(f"Wall time: {total:.1f}s (test-seconds are summed across parallel workers)")
    for job, exit_code in jobs.items():
        if exit_code == 0:
            continue
        log = ARTIFACTS / "logs" / f"{job}.log"
        print(f"{NL}--- {job} FAILED (exit {exit_code}); last {LOG_TAIL_LINES} lines of {log.relative_to(ROOT)} ---")
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        print(NL.join(lines[-LOG_TAIL_LINES:]))


def main() -> int:
    args = _parse_args()
    if args.pytest_args[:1] == ["--"]:
        args.pytest_args = args.pytest_args[1:]
    if shutil.which("docker") is None:
        print("Docker is required. Install Docker Desktop/Engine and enable Docker Compose.", file=sys.stderr)
        return 2

    probe = subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode:
        detail = probe.stderr.strip() or "the Docker daemon is not running"
        print(f"Docker is unavailable: {detail}", file=sys.stderr)
        return 2

    _clean_artifacts()
    env = os.environ.copy()
    env["VENTWISE_TEST_ARTIFACTS"] = str(ARTIFACTS.resolve())
    image = env.get("VENTWISE_TEST_IMAGE")
    skip_build = env.get("VENTWISE_TEST_SKIP_BUILD") == "1"
    if skip_build and not image:
        print(
            "VENTWISE_TEST_SKIP_BUILD=1 requires VENTWISE_TEST_IMAGE to be set.",
            file=sys.stderr,
        )
        return 2

    if args.layer == "ui":
        jobs_to_run = ("ui",)
    elif args.layer == "all":
        jobs_to_run = ("all",) if args.skip_ui else ("all", "ui")
    else:
        jobs_to_run = (args.layer,)
    started = time.perf_counter()
    try:
        if not skip_build and jobs_to_run != ("ui",):
            print("Building the test image (cached after the first run)...", flush=True)
            build_exit = _run(_compose("build", "ci"), env=env, log=ARTIFACTS / "logs" / "build.log")
            if build_exit:
                print(f"Image build failed; see {ARTIFACTS / 'logs' / 'build.log'}", file=sys.stderr)
                return build_exit

        print(f"Running {', '.join(jobs_to_run)} tests...", flush=True)
        with ThreadPoolExecutor(max_workers=len(jobs_to_run)) as pool:
            futures = {job: pool.submit(_run_job, job, args, env) for job in jobs_to_run}
            results = {job: future.result() for job, future in futures.items()}

        if not args.fast:
            combine_exit = _run(
                _compose("run", "--rm", "-T", "--no-deps", "ci", "python", "scripts/run_test_suite.py", "--combine"),
                env=env,
                log=ARTIFACTS / "logs" / "coverage.log",
            )
            if combine_exit:
                print("Coverage merge failed; see .test-artifacts/logs/coverage.log", file=sys.stderr)
        total = time.perf_counter() - started
        (ARTIFACTS / "timing.json").write_text(
            json.dumps(
                {
                    "jobs": results,
                    "layers": _junit_by_layer(),
                    "total_duration_seconds": round(total, 1),
                },
                indent=2,
            )
            + NL,
            encoding="utf-8",
        )
        _print_summary(results, total)
        return next((code for code in results.values() if code), 0)
    finally:
        _run(_compose("down", "--remove-orphans"), env=env, log=ARTIFACTS / "logs" / "down.log")


if __name__ == "__main__":
    raise SystemExit(main())
