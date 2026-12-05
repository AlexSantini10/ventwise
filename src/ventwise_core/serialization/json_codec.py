"""Stable JSON serialization for standalone VentWise evaluation."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Mapping

from ..engine.decision_engine import DecisionConfig, DecisionEngine
from ..domain.decision_contracts import (
    Availability,
    DecisionOutdoor,
    DecisionRoom,
    DecisionSnapshot,
    ForecastObservation,
    Observation,
    Validity,
)
from ..domain.rule_contracts import RuleDecisionResult

SCHEMA_VERSION = "ventwise.rules.v1"


def _datetime(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def _enum(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _json_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if is_dataclass(value):
        return {key: _json_value(item) for key, item in asdict(value).items()}
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    return value


def observation_to_dict(observation: Observation[Any] | None) -> dict[str, Any] | None:
    if observation is None:
        return None
    return {
        "value": observation.value,
        "unit": observation.unit,
        "original_value": observation.original_value,
        "original_unit": observation.original_unit,
        "observed_at": _datetime(observation.observed_at),
        "source_id": observation.source_id,
        "validity": observation.validity.value,
        "availability": observation.availability.value,
        "freshness_seconds": (
            observation.freshness.total_seconds()
            if observation.freshness is not None
            else None
        ),
        "quality_reason": observation.quality_reason,
        "provenance": list(observation.provenance),
    }


def snapshot_to_dict(snapshot: DecisionSnapshot) -> dict[str, Any]:
    def room_to_dict(room: DecisionRoom) -> dict[str, Any]:
        return {
            "room_id": room.room_id,
            "name": room.name,
            "temperature_c": observation_to_dict(room.temperature_c),
            "humidity_percent": observation_to_dict(room.humidity_percent),
            "window_open": observation_to_dict(room.window_open),
            "target_temperature_c": room.target_temperature_c,
            "target_humidity_percent": room.target_humidity_percent,
            "co2_ppm": observation_to_dict(room.co2_ppm),
            "window_contact_configured": room.window_contact_configured,
        }

    outdoor = snapshot.outdoor
    return {
        "rooms": [room_to_dict(room) for room in snapshot.rooms],
        "outdoor": {
            "temperature_c": observation_to_dict(outdoor.temperature_c),
            "humidity_percent": observation_to_dict(outdoor.humidity_percent),
            "wind_speed_m_s": observation_to_dict(outdoor.wind_speed_m_s),
            "wind_gust_m_s": observation_to_dict(outdoor.wind_gust_m_s),
            "weather_condition": observation_to_dict(outdoor.weather_condition),
            "forecast": _json_value(outdoor.forecast),
            "forecast_series": _json_value(outdoor.forecast_series),
            "safety_evidence_configured": outdoor.safety_evidence_configured,
            "pressure_hpa": observation_to_dict(outdoor.pressure_hpa),
        },
        "evaluated_at": snapshot.evaluated_at.isoformat(),
    }


def result_to_dict(result: RuleDecisionResult) -> dict[str, Any]:
    return _json_value(result)


def config_to_dict(config: DecisionConfig) -> dict[str, Any]:
    return _json_value(config)


def _parse_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string")
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 string") from exc


def _observation(value: Any, field: str) -> Observation[Any] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must be an object or null")
    observed_at = value.get("observed_at")
    freshness = value.get("freshness_seconds")
    try:
        validity = Validity(value.get("validity", Validity.VALID.value))
        availability = Availability(
            value.get("availability", Availability.AVAILABLE.value)
        )
    except ValueError as exc:
        raise ValueError(f"{field} has an unsupported quality value") from exc
    return Observation(
        value=value.get("value"),
        unit=str(value.get("unit", "")),
        observed_at=_parse_datetime(observed_at, f"{field}.observed_at")
        if observed_at
        else None,
        source_id=value.get("source_id"),
        validity=validity,
        availability=availability,
        freshness=timedelta(seconds=float(freshness))
        if freshness is not None
        else None,
        quality_reason=value.get("quality_reason"),
        provenance=tuple(str(item) for item in value.get("provenance", ())),
        original_value=value.get("original_value", value.get("value")),
        original_unit=value.get("original_unit", value.get("unit", "")),
    )


def snapshot_from_dict(data: Mapping[str, Any]) -> DecisionSnapshot:
    if not isinstance(data, Mapping):
        raise ValueError("scenario must be a JSON object")
    rooms = tuple(
        DecisionRoom(
            room_id=str(room["room_id"]),
            name=str(room.get("name", room["room_id"])),
            temperature_c=_observation(
                room["temperature_c"], f"rooms[{index}].temperature_c"
            ),
            humidity_percent=_observation(
                room.get("humidity_percent"), f"rooms[{index}].humidity_percent"
            ),
            window_open=_observation(
                room.get("window_open"), f"rooms[{index}].window_open"
            ),
            target_temperature_c=room.get("target_temperature_c"),
            target_humidity_percent=room.get("target_humidity_percent"),
            co2_ppm=_observation(room.get("co2_ppm"), f"rooms[{index}].co2_ppm"),
            window_contact_configured=bool(
                room.get("window_contact_configured", False)
            ),
        )
        for index, room in enumerate(data.get("rooms", ()))
    )
    raw_outdoor = data["outdoor"]
    raw_forecast = raw_outdoor.get("forecast")
    forecast = (
        ForecastObservation(
            temperature_c=raw_forecast.get("temperature_c"),
            humidity_percent=raw_forecast.get("humidity_percent"),
            wind_speed_m_s=raw_forecast.get("wind_speed_m_s"),
            wind_gust_m_s=raw_forecast.get("wind_gust_m_s"),
            weather_condition=raw_forecast.get("weather_condition"),
            precipitation_probability=raw_forecast.get("precipitation_probability"),
            valid_at=_parse_datetime(
                raw_forecast["valid_at"], "outdoor.forecast.valid_at"
            )
            if raw_forecast.get("valid_at")
            else None,
            observed_at=_parse_datetime(
                raw_forecast["observed_at"], "outdoor.forecast.observed_at"
            )
            if raw_forecast.get("observed_at")
            else None,
        )
        if isinstance(raw_forecast, Mapping)
        else None
    )
    forecast_series = tuple(
        ForecastObservation(
            temperature_c=item.get("temperature_c"),
            humidity_percent=item.get("humidity_percent"),
            wind_speed_m_s=item.get("wind_speed_m_s"),
            wind_gust_m_s=item.get("wind_gust_m_s"),
            weather_condition=item.get("weather_condition"),
            precipitation_probability=item.get("precipitation_probability"),
            valid_at=_parse_datetime(
                item["valid_at"], "outdoor.forecast_series.valid_at"
            )
            if item.get("valid_at")
            else None,
            observed_at=_parse_datetime(
                item["observed_at"], "outdoor.forecast_series.observed_at"
            )
            if item.get("observed_at")
            else None,
        )
        for item in raw_outdoor.get("forecast_series", ())
        if isinstance(item, Mapping)
    )
    outdoor = DecisionOutdoor(
        temperature_c=_observation(
            raw_outdoor["temperature_c"], "outdoor.temperature_c"
        ),
        humidity_percent=_observation(
            raw_outdoor.get("humidity_percent"), "outdoor.humidity_percent"
        ),
        wind_speed_m_s=_observation(
            raw_outdoor.get("wind_speed_m_s"), "outdoor.wind_speed_m_s"
        ),
        wind_gust_m_s=_observation(
            raw_outdoor.get("wind_gust_m_s"), "outdoor.wind_gust_m_s"
        ),
        weather_condition=_observation(
            raw_outdoor.get("weather_condition"), "outdoor.weather_condition"
        ),
        forecast=forecast,
        safety_evidence_configured=bool(
            raw_outdoor.get("safety_evidence_configured", False)
        ),
        pressure_hpa=_observation(
            raw_outdoor.get("pressure_hpa"), "outdoor.pressure_hpa"
        ),
        forecast_series=forecast_series,
    )
    return DecisionSnapshot(
        rooms=rooms,
        outdoor=outdoor,
        evaluated_at=_parse_datetime(data["evaluated_at"], "evaluated_at"),
    )


def evaluate_scenario(data: Mapping[str, Any]) -> dict[str, Any]:
    config = DecisionConfig(**dict(data.get("config", {})))
    snapshot = snapshot_from_dict(data)
    result = DecisionEngine(config).evaluate(snapshot)
    return {
        "schema_version": SCHEMA_VERSION,
        "evaluated_at": snapshot.evaluated_at.isoformat(),
        "config": config_to_dict(config),
        "normalized_input": snapshot_to_dict(snapshot),
        "room_results": [result_to_dict(item) for item in result],
    }
