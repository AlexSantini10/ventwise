"""Run the real-frontend UI tests against throw-away Home Assistant containers.

One pinned Home Assistant container is started per language, all at once, on a
private Docker network. The release package (not the source tree) is installed
into each profile, so the distributed artefact is what gets tested. A browser
container then runs ``tests/ui`` and everything is removed afterwards.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_release_package  # noqa: E402

HA_IMAGE = "ghcr.io/home-assistant/home-assistant:2026.7.2"  # keep equal to requirements-test.txt
UI_IMAGE = "ventwise-ui-tests:local"
LANGUAGES = ("en", "it", "es", "fr", "de", "ru", "zh-Hans")
PROJECT = f"ventwise-ui-{os.getpid()}"
BOOT_TIMEOUT = 240

CONFIGURATION = """\
homeassistant:
  name: VentWise UI
  language: {language}
  time_zone: Europe/Rome
  unit_system: metric
  country: IT
frontend:
config:
logger:
  default: warning
template:
  - weather:
      - name: UI Weather
        unique_id: ui_weather
        condition_template: "sunny"
        temperature_template: "{{{{ 20 }}}}"
        temperature_unit: "°C"
        humidity_template: "{{{{ 45 }}}}"
        wind_speed_template: "{{{{ 2 }}}}"
        wind_speed_unit: "m/s"
  - sensor:
      - name: UI Room Temperature
        unique_id: ui_room_temperature
        unit_of_measurement: "°C"
        device_class: temperature
        state: "21"
      - name: UI Room Humidity
        unique_id: ui_room_humidity
        unit_of_measurement: "%"
        device_class: humidity
        state: "50"
"""


def _docker(*args: str, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        check=check,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _image_exists(image: str) -> bool:
    return _docker("image", "inspect", image, check=False).returncode == 0


def ensure_images(*, build: bool = True) -> None:
    """Pull/build the pinned images once; later runs hit Docker's cache."""

    # CI builds the browser image with a layer cache and sets this to skip it.
    build = build and os.environ.get("VENTWISE_UI_SKIP_BUILD") != "1"
    jobs = []
    if not _image_exists(HA_IMAGE):
        jobs.append(lambda: _docker("pull", HA_IMAGE))
    if build:
        jobs.append(
            lambda: _docker(
                "build", "-f", str(ROOT / "Dockerfile.ui"), "-t", UI_IMAGE, str(ROOT)
            )
        )
    with concurrent.futures.ThreadPoolExecutor() as pool:
        for future in [pool.submit(job) for job in jobs]:
            future.result()


def _prepare_profile(root: Path, language: str, package: Path) -> Path:
    config = root / language
    shutil.rmtree(config, ignore_errors=True)
    integration = config / "custom_components" / "ventwise"
    integration.mkdir(parents=True)
    from zipfile import ZipFile

    with ZipFile(package) as archive:
        archive.extractall(integration)
    (config / "configuration.yaml").write_text(
        CONFIGURATION.format(language=language), encoding="utf-8"
    )
    return config


def _start_home_assistant(language: str, config: Path, network: str) -> str:
    name = f"{PROJECT}-ha-{language.lower()}"
    _docker(
        "run", "-d", "--name", name, "--network", network,
        "-v", f"{config}:/config", HA_IMAGE,
    )
    return name


def _wait_until_ready(container: str, network: str) -> None:
    """Poll from inside the network: ready once the onboarding endpoint answers."""

    deadline = time.monotonic() + BOOT_TIMEOUT
    probe = (
        "import urllib.request,sys;"
        f"sys.exit(0 if urllib.request.urlopen('http://{container}:8123/api/onboarding',timeout=3).status==200 else 1)"
    )
    while time.monotonic() < deadline:
        result = _docker(
            "run", "--rm", "--network", network, UI_IMAGE, "python", "-c", probe, check=False
        )
        if result.returncode == 0:
            return
        time.sleep(2)
    logs = _docker("logs", "--tail", "30", container, check=False).stdout
    raise TimeoutError(f"{container} not ready after {BOOT_TIMEOUT}s:\n{logs}")


@contextlib.contextmanager
def home_assistants(languages: tuple[str, ...], *, build: bool = True):
    """Start one onboarded-ready Home Assistant per language; always clean up.

    Yields ``(network, {language: container})``.
    """

    network = f"{PROJECT}-{time.monotonic_ns() % 10_000_000}"
    containers: list[str] = []
    started = time.perf_counter()
    profiles = Path(tempfile.mkdtemp(prefix="ventwise-ui-"))
    try:
        ensure_images(build=build)
        package = profiles / "ventwise.zip"
        build_release_package.build_package(ROOT, package)
        _docker("network", "create", network)
        configs = {language: _prepare_profile(profiles, language, package) for language in languages}
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(languages)) as pool:
            names = dict(
                zip(
                    languages,
                    pool.map(
                        lambda language: _start_home_assistant(language, configs[language], network),
                        languages,
                    ),
                )
            )
            containers = list(names.values())
            list(pool.map(lambda name: _wait_until_ready(name, network), containers))
        print(f"  home assistant ready for {', '.join(languages)} in {time.perf_counter() - started:.0f}s")
        yield network, names
    finally:
        for container in containers:
            _docker("rm", "-f", container, check=False)
        _docker("network", "rm", network, check=False)
        shutil.rmtree(profiles, ignore_errors=True)


def _ui_container(
    network: str, artifacts: Path, env: dict[str, str], command: list[str]
) -> list[str]:
    environment = [arg for key, value in env.items() for arg in ("-e", f"{key}={value}")]
    return [
        "docker", "run", "--rm", "--network", network, *environment,
        "-v", f"{ROOT}:/workspace:ro", "-v", f"{artifacts}:/artifacts",
        "-w", "/workspace", UI_IMAGE, *command,
    ]


def run(
    languages: tuple[str, ...],
    pytest_args: list[str],
    artifacts: Path,
    *,
    build: bool = True,
) -> int:
    """Start Home Assistant per language, run the UI tests, always clean up."""

    artifacts.mkdir(parents=True, exist_ok=True)
    with home_assistants(languages, build=build) as (network, names):
        hosts = ",".join(f"{language}=http://{name}:8123" for language, name in names.items())
        command = [
            "python", "-m", "pytest", "tests/ui", "-p", "no:cacheprovider", "-ra",
            "-n", str(min(len(languages), 4)), "--dist", "loadgroup",
            "--junitxml", "/artifacts/junit-ui.xml", *pytest_args,
        ]
        log = artifacts / "logs" / "ui.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("wb") as handle:
            return subprocess.run(
                _ui_container(network, artifacts, {"VENTWISE_UI_HOSTS": hosts}, command),
                stdout=handle,
                stderr=subprocess.STDOUT,
                check=False,
            ).returncode


def review(languages: tuple[str, ...], artifacts: Path, *, build: bool = True) -> int:
    """Capture every flow screen in every language and build comparison sheets.

    This is a visual aid for a human or an LLM reviewer, not a pass/fail test.
    """

    out = artifacts / "ui-review"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    with home_assistants(languages, build=build) as (network, names):
        def capture(language: str) -> int:
            hosts = f"{language}=http://{names[language]}:8123"
            return subprocess.run(
                _ui_container(
                    network, artifacts, {"VENTWISE_UI_HOSTS": hosts},
                    ["python", "-m", "tests.ui.review", "capture", language],
                ),
                check=False,
            ).returncode

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(languages)) as pool:
            codes = list(pool.map(capture, languages))
        sheets = subprocess.run(
            _ui_container(network, artifacts, {}, ["python", "-m", "tests.ui.review", "sheets"]),
            check=False,
        ).returncode
    print(f"Screenshots and sheets: {out}")
    return next((code for code in (*codes, sheets) if code), 0)


if __name__ == "__main__":
    args = sys.argv[1:]
    selected = tuple(os.environ.get("VENTWISE_UI_LANGUAGES", ",".join(LANGUAGES)).split(","))
    if args[:1] == ["review"]:
        raise SystemExit(review(selected, ROOT / ".test-artifacts"))
    raise SystemExit(run(selected, args, ROOT / ".test-artifacts"))
