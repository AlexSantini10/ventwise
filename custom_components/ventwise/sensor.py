"""Decision and observation entities for the V2 recommendation domain."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.util import dt as dt_util

from .application.coordinator import VentWiseCoordinator
from .application.notifications.service import build_core_recommendation_payload
from .application.runtime.decision_runtime import RoomConfig
from .entities.base import VentWiseEntity, VentWiseRoomEntity
from .units import display_value, temperature_from_celsius, wind_speed_from_m_s
from .const import DEFAULT_TEMPERATURE_UNIT, DEFAULT_WIND_SPEED_UNIT
from ventwise_core.domain.physical_contracts import DataStatus, NeedSeverity, RecommendationKind
from ventwise_core.engine.rule_engine import Urgency


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities) -> None:
    coordinator: VentWiseCoordinator = hass.data[entry.domain][entry.entry_id].coordinator
    entities: list[SensorEntity] = [
        AggregateRecommendationSensor(coordinator),
        OutdoorTemperatureSensor(coordinator),
        OutdoorHumiditySensor(coordinator),
        WindSpeedSensor(coordinator),
        WeatherConditionSensor(coordinator),
    ]
    for room in coordinator.config.rooms:
        entities.extend((RoomRecommendationSensor(coordinator, room), RoomTemperatureSensor(coordinator, room),
                         RoomHumiditySensor(coordinator, room), RoomCo2Sensor(coordinator, room),
                         RoomWindowSensor(coordinator, room)))
    async_add_entities(entities)


def _fresh_observation(observation, evaluated_at: datetime, maximum_age: timedelta):
    return observation.at(evaluated_at, maximum_age) if observation is not None else None


def _number(observation, evaluated_at: datetime, maximum_age: timedelta) -> float | None:
    observation = _fresh_observation(observation, evaluated_at, maximum_age)
    if observation is None or observation.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
        return None
    return float(observation.value)


def _decision_attributes(coordinator: VentWiseCoordinator, room: RoomConfig) -> dict[str, Any]:
    snapshot = coordinator.data
    decision = snapshot.decision_for(room.room_id)
    if decision is None:
        return {"data_available": False}
    state = next((item for item in snapshot.temporal_memory.rooms if item.room_id == room.room_id), None)
    observed_session = state.session if state else None
    elapsed = None
    if observed_session is not None and observed_session.opened_at is not None:
        elapsed = max(0, int((dt_util.utcnow() - observed_session.opened_at).total_seconds()))
    reason = build_core_recommendation_payload(decision, room.name,
        language=getattr(coordinator.hass.config, "language", None))[1]
    room_state = next((item for item in snapshot.observations.rooms if item.room_id == room.room_id), None)
    readings = {}
    if room_state is not None:
        for key in ("temperature_c", "humidity_percent", "co2_ppm"):
            value = getattr(room_state.environment, key)
            maximum_age = timedelta(minutes=10) if key == "co2_ppm" else timedelta(minutes=15)
            value = _fresh_observation(value, snapshot.evaluated_at, maximum_age)
            readings[key] = value.status.value if value is not None else DataStatus.NOT_CONFIGURED.value
    return {
        "room_id": decision.room_id,
        "action": decision.action.value,
        "urgency": decision.urgency.value,
        "decision_state": decision.state.value,
        "reason": reason,
        "reason_code": decision.reason_code,
        "applied_rule": decision.rule_id,
        "needs": [{"kind": item.kind.value, "severity": item.severity.value, "reason_code": item.reason_code} for item in decision.needs],
        "impacts": [{"need": item.need.kind.value, "outcome": item.outcome.value,
                     "quantity": item.effect.quantity, "direction": item.effect.direction.value} for item in decision.impacts],
        "constraints": [{"code": item.code, "state": item.state.value, "effect": item.effect.value} for item in decision.constraints],
        "assumptions": list(decision.assumptions),
        "missing_data": list(decision.missing_data),
        "stop_conditions": list(decision.stop_conditions),
        "ventilation_strategy": decision.strategy.value,
        "window_state": decision.observed_window_state.value,
        "session_id": observed_session.session_id if observed_session else None,
        "session_opened_at": _iso(observed_session.opened_at) if observed_session else None,
        "observed_duration_seconds": elapsed,
        "session_stop_requested": observed_session.stop_requested_reason if observed_session else None,
        "data_quality": readings,
        "next_reevaluation_at": _iso(snapshot.next_reevaluation_at),
    }


class AggregateRecommendationSensor(VentWiseEntity, SensorEntity):
    """Aggregate view; every room decision remains visible in attributes."""
    _attr_icon = "mdi:window-open-variant"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "recommendation", "recommendation")

    @property
    def native_value(self) -> str:
        headline = self.coordinator.data.headline
        return RecommendationKind.NONE.value if headline is None else headline.action.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        decisions = self.coordinator.data.decisions
        rooms = {room.room_id: room for room in self.coordinator.config.rooms}
        return {
            "recommendations": [_decision_attributes(self.coordinator, rooms[item.room_id]) for item in decisions if item.room_id in rooms],
            "urgent_room_ids": [item.room_id for item in decisions if item.urgency is Urgency.PROTECTIVE and item.action is not RecommendationKind.NONE],
            "next_reevaluation_at": _iso(self.coordinator.data.next_reevaluation_at),
        }


class RoomRecommendationSensor(VentWiseRoomEntity, SensorEntity):
    _attr_icon = "mdi:window-open-variant"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "recommendation", "recommendation")

    @property
    def native_value(self) -> str:
        decision = self.coordinator.data.decision_for(self.room.room_id)
        return RecommendationKind.NONE.value if decision is None else decision.action.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return _decision_attributes(self.coordinator, self.room)


class _RoomReading(VentWiseRoomEntity, SensorEntity):
    key = ""
    unit = ""
    maximum_age = timedelta(minutes=15)
    icon = "mdi:chart-box-outline"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig, suffix: str, translation: str) -> None:
        super().__init__(coordinator, room, suffix, translation)

    @property
    def native_unit_of_measurement(self) -> str:
        return self.unit

    @property
    def native_value(self) -> float | None:
        room = next((item for item in self.coordinator.data.observations.rooms if item.room_id == self.room.room_id), None)
        if room is None:
            return None
        return _number(getattr(room.environment, self.key), self.coordinator.data.evaluated_at, self.maximum_age)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        room = next((item for item in self.coordinator.data.observations.rooms
                     if item.room_id == self.room.room_id), None)
        observation = getattr(room.environment, self.key) if room else None
        observation = _fresh_observation(
            observation, self.coordinator.data.evaluated_at, self.maximum_age
        )
        return {
            "data_status": observation.status.value if observation else DataStatus.NOT_CONFIGURED.value,
            "source": observation.source_id if observation else None,
            "observed_at": _iso(observation.observed_at) if observation else None,
        }


class RoomTemperatureSensor(_RoomReading):
    key = "temperature_c"
    _attr_icon = "mdi:home-thermometer"

    def __init__(self, coordinator, room):
        super().__init__(coordinator, room, "temperature", "temperature")

    @property
    def native_unit_of_measurement(self):
        return getattr(self.coordinator.config, "temperature_unit", DEFAULT_TEMPERATURE_UNIT)

    @property
    def native_value(self):
        value = super().native_value
        converted = temperature_from_celsius(value, self.native_unit_of_measurement)
        return None if converted is None else round(display_value(converted), 2)


class RoomHumiditySensor(_RoomReading):
    key = "humidity_percent"
    unit = "%"

    def __init__(self, coordinator, room):
        super().__init__(coordinator, room, "humidity", "indoor_humidity")


class RoomCo2Sensor(_RoomReading):
    key = "co2_ppm"
    unit = "ppm"
    maximum_age = timedelta(minutes=10)

    def __init__(self, coordinator, room):
        super().__init__(coordinator, room, "co2", "co2")


class RoomWindowSensor(VentWiseRoomEntity, SensorEntity):
    _attr_icon = "mdi:window-shutter-cog"

    def __init__(self, coordinator, room):
        super().__init__(coordinator, room, "window_state", "window_state")

    @property
    def native_value(self) -> str:
        return self.coordinator.data.window_states.get(self.room.room_id, "unknown")


class OutdoorTemperatureSensor(VentWiseEntity, SensorEntity):
    _attr_icon = "mdi:thermometer"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        super().__init__(coordinator, "outdoor_temperature", "outdoor_temperature")

    @property
    def native_unit_of_measurement(self):
        return getattr(self.coordinator.config, "temperature_unit", DEFAULT_TEMPERATURE_UNIT)

    @property
    def native_value(self):
        value = _number(self.coordinator.data.observations.outdoors.temperature_c,
                        self.coordinator.data.evaluated_at, timedelta(minutes=15))
        converted = temperature_from_celsius(value, self.native_unit_of_measurement)
        return None if converted is None else round(display_value(converted), 2)


class OutdoorHumiditySensor(VentWiseEntity, SensorEntity):
    _attr_native_unit_of_measurement = "%"
    _attr_icon = "mdi:water-percent"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        super().__init__(coordinator, "outdoor_humidity", "outdoor_humidity")

    @property
    def native_value(self):
        return _number(self.coordinator.data.observations.outdoors.humidity_percent,
                       self.coordinator.data.evaluated_at, timedelta(minutes=15))


class WindSpeedSensor(VentWiseEntity, SensorEntity):
    _attr_icon = "mdi:weather-windy"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        super().__init__(coordinator, "wind_speed", "wind_speed")

    @property
    def native_unit_of_measurement(self):
        return getattr(self.coordinator.config, "wind_speed_unit", DEFAULT_WIND_SPEED_UNIT)

    @property
    def native_value(self):
        safety = self.coordinator.data.temporal_memory.last_safety
        reading = safety.wind_speed_m_s
        value = _number(reading, self.coordinator.data.evaluated_at, timedelta(minutes=15))
        converted = wind_speed_from_m_s(value, self.native_unit_of_measurement)
        return None if converted is None else round(display_value(converted), 2)


class WeatherConditionSensor(VentWiseEntity, SensorEntity):
    _attr_icon = "mdi:weather-partly-cloudy"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        super().__init__(coordinator, "weather_condition", "weather_condition")

    @property
    def native_value(self):
        return self.coordinator.data.weather_condition


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None
