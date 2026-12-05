"""Tests for the dependency-free rule evaluator contract."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone

from ventwise_core.serialization.json_codec import (
    evaluate_scenario,
    snapshot_from_dict,
    snapshot_to_dict,
)


NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
CELSIUS = chr(176) + "C"


def _observation(value, unit, source):
    return {
        "value": value,
        "unit": unit,
        "observed_at": NOW.isoformat(),
        "source_id": source,
    }


def scenario(*, indoor=28.0, outdoor=20.0):
    return {
        "evaluated_at": NOW.isoformat(),
        "config": {
            "co2_enabled": True,
            "forecast_safety_buffer_minutes": 10,
        },
        "rooms": [
            {
                "room_id": "bedroom",
                "name": "Bedroom",
                "temperature_c": _observation(
                    indoor, CELSIUS, "sensor.bedroom_temperature"
                ),
                "humidity_percent": _observation(50.0, "%", "sensor.bedroom_humidity"),
                "co2_ppm": _observation(1800.0, "ppm", "sensor.bedroom_co2"),
                "window_open": _observation(False, "", "binary_sensor.bedroom_window"),
                "window_contact_configured": True,
            }
        ],
        "outdoor": {
            "temperature_c": _observation(outdoor, CELSIUS, "weather.home"),
            "humidity_percent": _observation(50.0, "%", "weather.home"),
            "wind_speed_m_s": _observation(1.0, "m/s", "weather.home"),
            "wind_gust_m_s": _observation(1.0, "m/s", "weather.home"),
            "weather_condition": _observation("clear", "", "weather.home"),
            "safety_evidence_configured": True,
        },
    }


def test_evaluator_output_is_json_stable_and_score_free():
    first = evaluate_scenario(scenario())
    second = evaluate_scenario(scenario())

    assert json.dumps(first, sort_keys=True, separators=(",", ":")) == json.dumps(
        second, sort_keys=True, separators=(",", ":")
    )
    assert first["schema_version"] == "ventwise.rules.v1"
    assert first["normalized_input"]["rooms"][0]["temperature_c"]["source_id"] == (
        "sensor.bedroom_temperature"
    )
    assert len(first["room_results"]) == 1
    result = first["room_results"][0]
    assert result["room_id"] == "bedroom"
    assert result["action"] in {"open", "ventilate", "close", "none"}
    assert result["reason_codes"]
    assert not {"score", "candidate_scores", "objective_assessment"} & result.keys()


def test_snapshot_serialization_round_trip_preserves_engine_input():
    snapshot = snapshot_from_dict(scenario())
    assert snapshot_from_dict(snapshot_to_dict(snapshot)) == snapshot


def test_cli_emits_only_deterministic_json():
    completed = subprocess.run(
        [sys.executable, "-m", "ventwise_core"],
        input=json.dumps(scenario()),
        text=True,
        capture_output=True,
        env={**os.environ, "PYTHONPATH": "src"},
        check=True,
    )
    parsed = json.loads(completed.stdout)
    assert parsed["room_results"][0]["room_id"] == "bedroom"
    assert completed.stderr == ""
