"""Sensor platform for VentWise."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory

from .application.constants import DEFAULT_VENTILATION_DURATION_MINUTES
from .application.coordinator import VentWiseCoordinator
from .application.notifications.service import build_advice_explanation, build_recommendation_status
from .application.runtime.integration_runtime import RoomConfig, room_key
from .entities.base import VentWiseEntity, VentWiseRoomEntity
try:
    from .ventwise_core import Action
    from .ventwise_core.calculations.psychrometrics import (
        absolute_humidity_g_m3,
        humidity_ratio_g_kg,
        moisture_exchange_direction,
        pressure_hpa_or_default,
        vapor_pressure_hpa,
    )
except ImportError:  # Local source-tree development uses the standalone package.
    from ventwise_core import Action
    from ventwise_core.calculations.psychrometrics import (
        absolute_humidity_g_m3,
        humidity_ratio_g_kg,
        moisture_exchange_direction,
        pressure_hpa_or_default,
        vapor_pressure_hpa,
    )
from .units import (
    display_value,
    temperature_from_celsius,
    wind_speed_from_m_s,
)
from .const import DEFAULT_TEMPERATURE_UNIT, DEFAULT_WIND_SPEED_UNIT


class TemperatureUnitMixin:
    @property
    def native_unit_of_measurement(self):
        return getattr(self.coordinator.config, "temperature_unit", DEFAULT_TEMPERATURE_UNIT)

    def _temperature(self, value):
        converted = temperature_from_celsius(value, self.native_unit_of_measurement)
        return None if converted is None else round(display_value(converted), 2)


class WindSpeedUnitMixin:
    @property
    def native_unit_of_measurement(self):
        return getattr(self.coordinator.config, "wind_speed_unit", DEFAULT_WIND_SPEED_UNIT)

    def _wind_speed(self, value):
        converted = wind_speed_from_m_s(value, self.native_unit_of_measurement)
        return None if converted is None else round(display_value(converted), 2)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
) -> None:
    """Set up sensor entities from a config entry."""

    coordinator = hass.data[entry.domain][entry.entry_id].coordinator
    entities: list[SensorEntity] = [
        AggregateRecommendationSensor(coordinator),
        AggregateRecommendationScoreSensor(coordinator),
        AggregateRecommendationReasonSensor(coordinator),
        AggregateCalculatedRecommendationSensor(coordinator),
        DataHealthSensor(coordinator),
        WeatherConditionSensor(coordinator),
        PerceivedIndoorTemperatureSensor(coordinator),
        PerceivedOutdoorTemperatureSensor(coordinator),
        PerceivedComfortTemperatureSensor(coordinator),
        SuggestedComfortTemperatureSensor(coordinator),
        OutdoorTemperatureSensor(coordinator),
        OutdoorHumiditySensor(coordinator),
        OutdoorPressureSensor(coordinator),
        OutdoorAbsoluteHumiditySensor(coordinator),
        OutdoorHumidityRatioSensor(coordinator),
        OutdoorVaporPressureSensor(coordinator),
        IndoorOutdoorHumidityDifferenceSensor(coordinator),
        MoistureExchangeDirectionSensor(coordinator),
        WindSpeedSensor(coordinator),
        WindGustSensor(coordinator),
        ForecastTemperatureSensor(coordinator),
    ]
    for room in coordinator.config.rooms:
        entities.extend(
            [
                RoomRecommendationStateSensor(coordinator, room),
                RoomRecommendationScoreSensor(coordinator, room),
                RoomVentilationScoreSensor(coordinator, room),
                RoomRecommendationReasonSensor(coordinator, room),
                RoomAirRecommendationSensor(coordinator, room),
                RoomAirReasonSensor(coordinator, room),
                RoomCalculatedRecommendationSensor(coordinator, room),
                RoomWindowStateSensor(coordinator, room),
                RoomAiringSensor(coordinator, room),
                RoomWeatherConditionSensor(coordinator, room),
                RoomPerceivedIndoorTemperatureSensor(coordinator, room),
                RoomPerceivedOutdoorTemperatureSensor(coordinator, room),
                RoomPerceivedComfortTemperatureSensor(coordinator, room),
                RoomSuggestedComfortTemperatureSensor(coordinator, room),
                RoomIndoorTemperatureSensor(coordinator, room),
                RoomIndoorHumiditySensor(coordinator, room),
                RoomIndoorAbsoluteHumiditySensor(coordinator, room),
                RoomIndoorHumidityRatioSensor(coordinator, room),
                RoomIndoorVaporPressureSensor(coordinator, room),
                RoomCo2Sensor(coordinator, room),
                RoomOutdoorTemperatureSensor(coordinator, room),
                RoomOutdoorHumiditySensor(coordinator, room),
                RoomOutdoorAbsoluteHumiditySensor(coordinator, room),
                RoomOutdoorHumidityRatioSensor(coordinator, room),
                RoomOutdoorVaporPressureSensor(coordinator, room),
                RoomIndoorOutdoorHumidityDifferenceSensor(coordinator, room),
                RoomMoistureExchangeDirectionSensor(coordinator, room),
                RoomWindSpeedSensor(coordinator, room),
            ]
        )
    async_add_entities(entities)








def _psychrometric_values(temperature_c, humidity_percent, pressure_hpa=None):
    """Return calculated moisture values for a normalized reading."""

    if temperature_c is None or humidity_percent is None:
        return None
    try:
        pressure, pressure_estimated = pressure_hpa_or_default(pressure_hpa)
        return {
            "absolute": round(absolute_humidity_g_m3(temperature_c, humidity_percent), 2),
            "ratio": round(humidity_ratio_g_kg(temperature_c, humidity_percent, pressure), 2),
            "vapor_pressure": round(vapor_pressure_hpa(temperature_c, humidity_percent), 2),
            "pressure_estimated": pressure_estimated,
        }
    except (TypeError, ValueError):
        return None


def _outdoor_psychrometrics(coordinator: VentWiseCoordinator):
    """Return outdoor calculated values from the published snapshot."""

    snapshot = coordinator.data
    return _psychrometric_values(
        snapshot.outdoor_temperature_c,
        snapshot.outdoor_humidity_percent,
        snapshot.outdoor_pressure_hpa,
    )


def _room_psychrometrics(coordinator: VentWiseCoordinator, room: RoomConfig):
    """Return room indoor calculated values from the published snapshot."""

    values = coordinator.data.rooms.get(room_key(room))
    if values is None:
        return None
    return _psychrometric_values(
        values.temperature_c,
        values.humidity_percent,
        coordinator.data.outdoor_pressure_hpa,
    )


def _room_outdoor_psychrometrics(coordinator: VentWiseCoordinator, room: RoomConfig):
    """Return the shared outdoor calculated values for a room device."""

    return _outdoor_psychrometrics(coordinator)


def _room_humidity_delta(coordinator: VentWiseCoordinator, room: RoomConfig):
    """Return outdoor minus indoor absolute humidity for a room."""

    outdoor = _outdoor_psychrometrics(coordinator)
    indoor = _room_psychrometrics(coordinator, room)
    if outdoor is None or indoor is None:
        return None
    return round(outdoor["absolute"] - indoor["absolute"], 2)


def _global_humidity_delta(coordinator: VentWiseCoordinator):
    """Return outdoor minus average indoor absolute humidity."""

    outdoor = _outdoor_psychrometrics(coordinator)
    if outdoor is None:
        return None
    values = []
    for room in coordinator.config.rooms:
        indoor = _room_psychrometrics(coordinator, room)
        if indoor is not None:
            values.append(indoor["absolute"])
    if not values:
        return None
    return round(outdoor["absolute"] - sum(values) / len(values), 2)


def _global_moisture_direction(coordinator: VentWiseCoordinator):
    """Return the moisture exchange direction against average indoor air."""

    outdoor = _outdoor_psychrometrics(coordinator)
    if outdoor is None:
        return None
    values = []
    for room in coordinator.config.rooms:
        indoor = _room_psychrometrics(coordinator, room)
        if indoor is not None:
            values.append(indoor["absolute"])
    if not values:
        return None
    return moisture_exchange_direction(sum(values) / len(values), outdoor["absolute"])


def _blocked_by(snapshot, decision=None) -> str | None:
    """Why no advice is active, as a key understood by the status texts."""

    if not snapshot.enabled:
        return "disabled"
    if snapshot.decision is None:
        return "unavailable"
    reasons = [decision.active.reason] if decision is not None else [
        r.active.reason for r in snapshot.decision.rooms.values()
    ]
    if any(r == "insufficient_evidence" for r in reasons):
        return "unavailable"
    return None


def build_room_attributes(snapshot, room_id: str) -> dict:
    """Structured, recorder-safe attributes of one room's decision."""

    decision = snapshot.room(room_id)
    if decision is None:
        return {}
    return {
        "desired": decision.desired.action.value,
        "desired_reason": decision.desired.reason,
        "reason": decision.active.reason,
        "urgency": decision.active.urgency.value,
        "since": decision.active.since.isoformat() if decision.active.since else None,
        "scores": dict(decision.metrics.scores),
        "window_state": decision.opening.state.value,
        "issues": list(decision.issues),
        "trace": list(decision.trace),
    }


def build_aggregate_attributes(coordinator) -> dict:
    snapshot = coordinator.data
    decision = snapshot.decision
    if decision is None:
        return {}
    return {
        "best_room": decision.best_room_id,
        "best_air_room": decision.best_air_room_id,
        "safety": decision.safety,
        "rooms": {
            rid: {
                "action": r.active.action.value,
                "reason": r.active.reason,
                "window": r.opening.state.value,
                "air_action": r.air.action.value,
                "air_reason": r.air.reason,
            }
            for rid, r in decision.rooms.items()
        },
    }


class AggregateRecommendationSensor(VentWiseEntity, SensorEntity):
    """Active recommendation of the most relevant room."""

    _attr_icon = "mdi:window-open-variant"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "recommendation", "recommendation")

    @property
    def native_value(self) -> str:
        best = self.coordinator.data.best_advice()
        return Action.NONE.value if best is None else best[1].action.value

    @property
    def extra_state_attributes(self) -> dict:
        return build_aggregate_attributes(self.coordinator)


class AggregateRecommendationScoreSensor(VentWiseEntity, SensorEntity):
    """Score of the active recommendation of the most relevant room."""

    _attr_icon = "mdi:chart-line"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "recommendation_score", "recommendation_score")

    @property
    def native_value(self) -> float:
        best = self.coordinator.data.best_advice()
        return 0.0 if best is None else round(best[1].score, 2)


class AggregateRecommendationReasonSensor(VentWiseEntity, SensorEntity):
    """Localized explanation of the most relevant active recommendation."""

    _attr_icon = "mdi:text-box-outline"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "recommendation_reason", "recommendation_reason")

    @property
    def native_value(self) -> str:
        snapshot = self.coordinator.data
        best = snapshot.best_advice()
        if best is not None:
            decision, advice = best
            return build_advice_explanation(
                decision,
                ventilate_minutes=DEFAULT_VENTILATION_DURATION_MINUTES,
                language=self.hass.config.language,
                advice=advice,
            )
        return build_recommendation_status(
            blocked_by=_blocked_by(snapshot), language=self.hass.config.language
        )


class AggregateCalculatedRecommendationSensor(VentWiseEntity, SensorEntity):
    """Desired recommendation before the per-room stabilizer."""

    _attr_icon = "mdi:calculator-variant"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "core_recommendation", "core_recommendation")

    @property
    def native_value(self) -> str:
        best = self.coordinator.data.best_desired()
        return Action.NONE.value if best is None else best.desired.action.value


class ForecastTemperatureSensor(TemperatureUnitMixin, VentWiseEntity, SensorEntity):
    """Nearest forecast temperature used by the runtime."""

    _attr_icon = "mdi:thermometer-chevron-up"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "forecast_temperature", "forecast_temperature")

    @property
    def native_value(self) -> float | None:
        return self._temperature(self.coordinator.data.forecast_temperature_c)


class OutdoorPressureSensor(VentWiseEntity, SensorEntity):
    """Current outdoor atmospheric pressure."""

    _attr_icon = "mdi:gauge"
    _attr_native_unit_of_measurement = "hPa"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "outdoor_pressure", "outdoor_pressure")

    @property
    def native_value(self) -> float | None:
        value = self.coordinator.data.outdoor_pressure_hpa
        return None if value is None else round(value, 2)


class WindGustSensor(WindSpeedUnitMixin, VentWiseEntity, SensorEntity):
    """Current outdoor wind gust."""

    _attr_icon = "mdi:weather-windy-variant"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "wind_gust", "wind_gust")

    @property
    def native_value(self) -> float | None:
        return self._wind_speed(self.coordinator.data.wind_gust_m_s)


class WeatherConditionSensor(VentWiseEntity, SensorEntity):
    """Current weather condition from the configured weather entity."""

    _attr_icon = "mdi:weather-partly-cloudy"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "weather_condition", "weather_condition")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.outdoor.weather_condition


class PerceivedIndoorTemperatureSensor(TemperatureUnitMixin, VentWiseEntity, SensorEntity):
    """Average perceived indoor temperature across configured rooms."""

    _attr_icon = "mdi:thermometer-lines"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(
            coordinator,
            "perceived_indoor_temperature",
            "average_perceived_indoor_temperature",
        )

    @property
    def native_value(self) -> float | None:
        return self._temperature(self.coordinator.data.active_indoor_perceived_c)


class PerceivedOutdoorTemperatureSensor(TemperatureUnitMixin, VentWiseEntity, SensorEntity):
    """Current perceived outdoor temperature."""

    _attr_icon = "mdi:thermometer-lines"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(
            coordinator,
            "perceived_outdoor_temperature",
            "perceived_outdoor_temperature",
        )

    @property
    def native_value(self) -> float | None:
        return self._temperature(self.coordinator.data.outdoor_perceived_c)


class PerceivedComfortTemperatureSensor(TemperatureUnitMixin, VentWiseEntity, SensorEntity):
    """Current effective comfort temperature target."""

    _attr_icon = "mdi:thermometer-check"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(
            coordinator,
            "perceived_comfort_temperature",
            "effective_comfort_temperature",
        )

    @property
    def native_value(self) -> float | None:
        return self._temperature(self.coordinator.data.target_perceived_c)


class SuggestedComfortTemperatureSensor(TemperatureUnitMixin, VentWiseEntity, SensorEntity):
    """Current suggested comfort temperature from the algorithm."""

    _attr_icon = "mdi:thermometer-auto"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(
            coordinator,
            "suggested_comfort_temperature",
            "suggested_comfort_temperature",
        )

    @property
    def native_value(self) -> float | None:
        return self._temperature(self.coordinator.data.suggested_comfort_temperature_c)


class OutdoorTemperatureSensor(TemperatureUnitMixin, VentWiseEntity, SensorEntity):
    """Parsed outdoor temperature from the configured source."""

    _attr_icon = "mdi:thermometer"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "outdoor_temperature", "outdoor_temperature")

    @property
    def native_value(self) -> float | None:
        return self._temperature(self.coordinator.data.outdoor_temperature_c)


class OutdoorHumiditySensor(VentWiseEntity, SensorEntity):
    """Parsed outdoor humidity from the configured source."""

    _attr_icon = "mdi:water-percent"
    _attr_native_unit_of_measurement = "%"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "outdoor_humidity", "outdoor_humidity")

    @property
    def native_value(self) -> float | None:
        value = self.coordinator.data.outdoor_humidity_percent
        return None if value is None else round(value, 2)


class OutdoorAbsoluteHumiditySensor(VentWiseEntity, SensorEntity):
    """Calculated outdoor absolute humidity."""

    _attr_icon = "mdi:water-opacity"
    _attr_native_unit_of_measurement = "g/m³"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "outdoor_absolute_humidity", "outdoor_absolute_humidity")

    @property
    def native_value(self) -> float | None:
        values = _outdoor_psychrometrics(self.coordinator)
        return None if values is None else values["absolute"]


class OutdoorHumidityRatioSensor(VentWiseEntity, SensorEntity):
    """Calculated outdoor humidity ratio."""

    _attr_icon = "mdi:water-percent"
    _attr_native_unit_of_measurement = "g/kg"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "outdoor_humidity_ratio", "outdoor_humidity_ratio")

    @property
    def native_value(self) -> float | None:
        values = _outdoor_psychrometrics(self.coordinator)
        return None if values is None else values["ratio"]

    @property
    def extra_state_attributes(self) -> dict:
        values = _outdoor_psychrometrics(self.coordinator)
        return {} if values is None else {"pressure_estimated": values["pressure_estimated"]}


class OutdoorVaporPressureSensor(VentWiseEntity, SensorEntity):
    """Calculated outdoor water vapor pressure."""

    _attr_icon = "mdi:gauge"
    _attr_native_unit_of_measurement = "hPa"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "outdoor_vapor_pressure", "outdoor_vapor_pressure")

    @property
    def native_value(self) -> float | None:
        values = _outdoor_psychrometrics(self.coordinator)
        return None if values is None else values["vapor_pressure"]


class IndoorOutdoorHumidityDifferenceSensor(VentWiseEntity, SensorEntity):
    """Calculated outdoor-minus-average-indoor absolute humidity."""

    _attr_icon = "mdi:water-sync"
    _attr_native_unit_of_measurement = "g/m³"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "indoor_outdoor_humidity_difference", "indoor_outdoor_humidity_difference")

    @property
    def native_value(self) -> float | None:
        return _global_humidity_delta(self.coordinator)


class MoistureExchangeDirectionSensor(VentWiseEntity, SensorEntity):
    """Calculated direction of moisture exchange with outdoor air."""

    _attr_icon = "mdi:water-sync"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "moisture_exchange_direction", "moisture_exchange_direction")

    @property
    def native_value(self) -> str | None:
        return _global_moisture_direction(self.coordinator)


class WindSpeedSensor(WindSpeedUnitMixin, VentWiseEntity, SensorEntity):
    """Parsed outdoor wind speed from the configured source."""

    _attr_icon = "mdi:weather-windy"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "wind_speed", "wind_speed")

    @property
    def native_value(self) -> float | None:
        return self._wind_speed(self.coordinator.data.wind_speed_m_s)


class RoomRecommendationStateSensor(VentWiseRoomEntity, SensorEntity):
    """Active recommendation for a single room."""

    _attr_icon = "mdi:window-open-variant"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "recommendation", "recommendation")

    @property
    def native_value(self) -> str:
        decision = self.coordinator.data.room(room_key(self.room))
        return Action.NONE.value if decision is None else decision.active.action.value

    @property
    def extra_state_attributes(self) -> dict:
        return build_room_attributes(self.coordinator.data, room_key(self.room))


class RoomRecommendationScoreSensor(VentWiseRoomEntity, SensorEntity):
    """Score of a room's active recommendation."""

    _attr_icon = "mdi:chart-line"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "score", "recommendation_score")

    @property
    def native_value(self) -> float:
        decision = self.coordinator.data.room(room_key(self.room))
        return 0.0 if decision is None else round(decision.active.score, 2)


class RoomVentilationScoreSensor(VentWiseRoomEntity, SensorEntity):
    """Benefit of a short ventilation for the room."""

    _attr_icon = "mdi:fan-clock"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "ventilation_score", "ventilation_score")

    @property
    def native_value(self) -> float | None:
        decision = self.coordinator.data.room(room_key(self.room))
        if decision is None or "ventilate" not in decision.metrics.scores:
            return None
        return round(decision.metrics.scores["ventilate"], 2)


class RoomRecommendationReasonSensor(VentWiseRoomEntity, SensorEntity):
    """Localized explanation of a room's active recommendation."""

    _attr_icon = "mdi:text-box-outline"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "reason", "recommendation_reason")

    @property
    def native_value(self) -> str:
        language = self.hass.config.language
        if not self.room.enabled:
            return build_recommendation_status(blocked_by="disabled", language=language)
        snapshot = self.coordinator.data
        decision = snapshot.room(room_key(self.room))
        if decision is None or decision.active.action is Action.NONE:
            return build_recommendation_status(blocked_by=_blocked_by(snapshot, decision), language=language)
        return build_advice_explanation(
            decision, ventilate_minutes=DEFAULT_VENTILATION_DURATION_MINUTES, language=language
        )


class RoomAirRecommendationSensor(VentWiseRoomEntity, SensorEntity):
    """Air-quality advice of a room (CO2 and moisture), separate from comfort."""

    _attr_icon = "mdi:air-filter"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "air_recommendation", "air_recommendation")

    @property
    def native_value(self) -> str:
        decision = self.coordinator.data.room(room_key(self.room))
        return Action.NONE.value if decision is None else decision.air.action.value

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.coordinator.data.room(room_key(self.room))
        if decision is None:
            return {}
        air = decision.air
        return {
            "reason": air.reason,
            "score": round(air.score, 2),
            "since": air.since.isoformat() if air.since else None,
        }


class RoomAirReasonSensor(VentWiseRoomEntity, SensorEntity):
    """Localized explanation of a room's air-quality advice."""

    _attr_icon = "mdi:text-box-outline"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "air_reason", "air_reason")

    @property
    def native_value(self) -> str:
        language = self.hass.config.language
        if not self.room.enabled:
            return build_recommendation_status(blocked_by="disabled", language=language)
        snapshot = self.coordinator.data
        decision = snapshot.room(room_key(self.room))
        if decision is None or decision.air.action is Action.NONE:
            return build_recommendation_status(blocked_by=None, language=language)
        return build_advice_explanation(
            decision,
            ventilate_minutes=DEFAULT_VENTILATION_DURATION_MINUTES,
            language=language,
            advice=decision.air,
        )


class RoomCalculatedRecommendationSensor(VentWiseRoomEntity, SensorEntity):
    """Desired room recommendation before the stabilizer."""

    _attr_icon = "mdi:calculator-variant"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "core_recommendation", "core_recommendation")

    @property
    def native_value(self) -> str:
        decision = self.coordinator.data.room(room_key(self.room))
        return Action.NONE.value if decision is None else decision.desired.action.value


class RoomCo2Sensor(VentWiseRoomEntity, SensorEntity):
    """Effective indoor CO₂ reading used by the engine."""

    _attr_icon = "mdi:molecule-co2"
    _attr_native_unit_of_measurement = "ppm"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "co2", "co2")

    def _values(self):
        return self.coordinator.data.rooms.get(room_key(self.room))

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Expose ppm only while the state contains a numeric reading."""

        values = self._values()
        return "ppm" if values is not None and values.co2_ppm is not None else None

    @property
    def native_value(self) -> float | str:
        values = self._values()
        if values is None:
            return "disabled"
        if values.co2_ppm is None:
            return "sensor_unavailable" if values.co2_status == "unavailable" else values.co2_status
        value = values.co2_ppm
        return int(value) if float(value).is_integer() else round(value, 2)


class RoomWindowStateSensor(VentWiseRoomEntity, SensorEntity):
    """Committed opening state of the room, from its contacts."""

    _attr_icon = "mdi:window-shutter-cog"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "window_state", "window_state")

    @property
    def native_value(self) -> str:
        decision = self.coordinator.data.room(room_key(self.room))
        if decision is None or decision.opening.reason == "no_contacts":
            return "not_configured"
        return decision.opening.state.value

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.coordinator.data.room(room_key(self.room))
        if decision is None:
            return {}
        opening = decision.opening
        return {
            "since": opening.since.isoformat() if opening.since else None,
            "reason": opening.reason,
            "pending": opening.pending.value if opening.pending else None,
        }


class RoomWeatherConditionSensor(VentWiseRoomEntity, SensorEntity):
    """Current weather condition shown on a room device."""

    _attr_icon = "mdi:weather-partly-cloudy"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "weather_condition", "weather_condition")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.outdoor.weather_condition


class RoomPerceivedIndoorTemperatureSensor(TemperatureUnitMixin, VentWiseRoomEntity, SensorEntity):
    _attr_icon = "mdi:thermometer-lines"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "perceived_indoor_temperature", "perceived_indoor_temperature")

    @property
    def native_value(self) -> float | None:
        decision = self.coordinator.data.room(room_key(self.room))
        return None if decision is None else self._temperature(decision.metrics.indoor_perceived_c)


class RoomPerceivedOutdoorTemperatureSensor(TemperatureUnitMixin, VentWiseRoomEntity, SensorEntity):
    _attr_icon = "mdi:thermometer-lines"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "perceived_outdoor_temperature", "perceived_outdoor_temperature")

    @property
    def native_value(self) -> float | None:
        decision = self.coordinator.data.room(room_key(self.room))
        return None if decision is None else self._temperature(decision.metrics.outdoor_perceived_c)


class RoomPerceivedComfortTemperatureSensor(TemperatureUnitMixin, VentWiseRoomEntity, SensorEntity):
    _attr_icon = "mdi:thermometer-check"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "perceived_comfort_temperature", "perceived_comfort_temperature")

    @property
    def native_value(self) -> float | None:
        decision = self.coordinator.data.room(room_key(self.room))
        return None if decision is None else self._temperature(decision.metrics.target_perceived_c)


class RoomSuggestedComfortTemperatureSensor(TemperatureUnitMixin, VentWiseRoomEntity, SensorEntity):
    _attr_icon = "mdi:thermometer-auto"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "suggested_comfort_temperature", "suggested_comfort_temperature")

    @property
    def native_value(self) -> float | None:
        decision = self.coordinator.data.room(room_key(self.room))
        return None if decision is None else self._temperature(decision.metrics.suggested_temperature_c)


class RoomIndoorTemperatureSensor(TemperatureUnitMixin, VentWiseRoomEntity, SensorEntity):
    """Current indoor temperature for a single room."""

    _attr_icon = "mdi:home-thermometer"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "indoor_temperature", "temperature")

    @property
    def native_value(self) -> float | None:
        values = self.coordinator.data.rooms.get(room_key(self.room))
        return None if values is None else self._temperature(values.temperature_c)


class RoomIndoorHumiditySensor(VentWiseRoomEntity, SensorEntity):
    """Current indoor humidity for a single room."""

    _attr_icon = "mdi:water-percent"
    _attr_native_unit_of_measurement = "%"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "indoor_humidity", "indoor_humidity")

    @property
    def native_value(self) -> float | None:
        values = self.coordinator.data.rooms.get(room_key(self.room))
        return None if values is None or values.humidity_percent is None else round(values.humidity_percent, 2)


class RoomIndoorAbsoluteHumiditySensor(VentWiseRoomEntity, SensorEntity):
    """Calculated indoor absolute humidity for a room."""

    _attr_icon = "mdi:water-opacity"
    _attr_native_unit_of_measurement = "g/m³"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "indoor_absolute_humidity", "indoor_absolute_humidity")

    @property
    def native_value(self) -> float | None:
        values = _room_psychrometrics(self.coordinator, self.room)
        return None if values is None else values["absolute"]


class RoomIndoorHumidityRatioSensor(VentWiseRoomEntity, SensorEntity):
    """Calculated indoor humidity ratio for a room."""

    _attr_icon = "mdi:water-percent"
    _attr_native_unit_of_measurement = "g/kg"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "indoor_humidity_ratio", "indoor_humidity_ratio")

    @property
    def native_value(self) -> float | None:
        values = _room_psychrometrics(self.coordinator, self.room)
        return None if values is None else values["ratio"]

    @property
    def extra_state_attributes(self) -> dict:
        values = _room_psychrometrics(self.coordinator, self.room)
        return {} if values is None else {"pressure_estimated": values["pressure_estimated"]}


class RoomIndoorVaporPressureSensor(VentWiseRoomEntity, SensorEntity):
    """Calculated indoor water vapor pressure for a room."""

    _attr_icon = "mdi:gauge"
    _attr_native_unit_of_measurement = "hPa"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "indoor_vapor_pressure", "indoor_vapor_pressure")

    @property
    def native_value(self) -> float | None:
        values = _room_psychrometrics(self.coordinator, self.room)
        return None if values is None else values["vapor_pressure"]


class RoomOutdoorTemperatureSensor(TemperatureUnitMixin, VentWiseRoomEntity, SensorEntity):
    """Parsed outdoor temperature shown on a room device."""

    _attr_icon = "mdi:thermometer"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "outdoor_temperature", "outdoor_temperature")

    @property
    def native_value(self) -> float | None:
        return self._temperature(self.coordinator.data.outdoor_temperature_c)


class RoomOutdoorHumiditySensor(VentWiseRoomEntity, SensorEntity):
    """Parsed outdoor humidity shown on a room device."""

    _attr_icon = "mdi:water-percent"
    _attr_native_unit_of_measurement = "%"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "outdoor_humidity", "outdoor_humidity")

    @property
    def native_value(self) -> float | None:
        value = self.coordinator.data.outdoor_humidity_percent
        return None if value is None else round(value, 2)


class RoomOutdoorAbsoluteHumiditySensor(VentWiseRoomEntity, SensorEntity):
    """Calculated outdoor absolute humidity shown on a room device."""

    _attr_icon = "mdi:water-opacity"
    _attr_native_unit_of_measurement = "g/m³"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "outdoor_absolute_humidity", "outdoor_absolute_humidity")

    @property
    def native_value(self) -> float | None:
        values = _room_outdoor_psychrometrics(self.coordinator, self.room)
        return None if values is None else values["absolute"]


class RoomOutdoorHumidityRatioSensor(VentWiseRoomEntity, SensorEntity):
    """Calculated outdoor humidity ratio shown on a room device."""

    _attr_icon = "mdi:water-percent"
    _attr_native_unit_of_measurement = "g/kg"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "outdoor_humidity_ratio", "outdoor_humidity_ratio")

    @property
    def native_value(self) -> float | None:
        values = _room_outdoor_psychrometrics(self.coordinator, self.room)
        return None if values is None else values["ratio"]

    @property
    def extra_state_attributes(self) -> dict:
        values = _room_outdoor_psychrometrics(self.coordinator, self.room)
        return {} if values is None else {"pressure_estimated": values["pressure_estimated"]}


class RoomOutdoorVaporPressureSensor(VentWiseRoomEntity, SensorEntity):
    """Calculated outdoor water vapor pressure shown on a room device."""

    _attr_icon = "mdi:gauge"
    _attr_native_unit_of_measurement = "hPa"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "outdoor_vapor_pressure", "outdoor_vapor_pressure")

    @property
    def native_value(self) -> float | None:
        values = _room_outdoor_psychrometrics(self.coordinator, self.room)
        return None if values is None else values["vapor_pressure"]


class RoomIndoorOutdoorHumidityDifferenceSensor(VentWiseRoomEntity, SensorEntity):
    """Calculated outdoor-minus-indoor absolute humidity for a room."""

    _attr_icon = "mdi:water-sync"
    _attr_native_unit_of_measurement = "g/m³"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "indoor_outdoor_humidity_difference", "indoor_outdoor_humidity_difference")

    @property
    def native_value(self) -> float | None:
        return _room_humidity_delta(self.coordinator, self.room)


class RoomMoistureExchangeDirectionSensor(VentWiseRoomEntity, SensorEntity):
    """Calculated direction of moisture exchange for a room."""

    _attr_icon = "mdi:water-sync"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "moisture_exchange_direction", "moisture_exchange_direction")

    @property
    def native_value(self) -> str | None:
        outdoor = _outdoor_psychrometrics(self.coordinator)
        indoor = _room_psychrometrics(self.coordinator, self.room)
        if outdoor is None or indoor is None:
            return None
        return moisture_exchange_direction(indoor["absolute"], outdoor["absolute"])


class RoomWindSpeedSensor(WindSpeedUnitMixin, VentWiseRoomEntity, SensorEntity):
    """Parsed outdoor wind speed shown on a room device."""

    _attr_icon = "mdi:weather-windy"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "wind_speed", "wind_speed")

    @property
    def native_value(self) -> float | None:
        return self._wind_speed(self.coordinator.data.wind_speed_m_s)


class RoomAiringSensor(VentWiseRoomEntity, SensorEntity):
    """Current airing session of a room."""

    _attr_icon = "mdi:timer-sand"

    def __init__(self, coordinator: VentWiseCoordinator, room: RoomConfig) -> None:
        super().__init__(coordinator, room, "airing", "airing")

    @property
    def native_value(self) -> str:
        decision = self.coordinator.data.room(room_key(self.room))
        if decision is None or decision.session is None:
            return "idle"
        planned_end = decision.session.planned_end
        if planned_end is not None and self.coordinator.data.last_updated >= planned_end:
            return "overdue"
        return decision.session.origin.value

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.coordinator.data.room(room_key(self.room))
        session = None if decision is None else decision.session
        if session is None:
            return {}
        return {
            "started_at": session.started_at.isoformat(),
            "planned_end": session.planned_end.isoformat() if session.planned_end else None,
            "kind": session.kind.value,
        }


class DataHealthSensor(VentWiseEntity, SensorEntity):
    """Whether the evidence behind the decisions is complete and fresh."""

    _attr_icon = "mdi:heart-pulse"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "data_health", "data_health")

    @property
    def native_value(self) -> str:
        decision = self.coordinator.data.decision
        if decision is None:
            return "unknown"
        if decision.safety == "hazard":
            return "hazard"
        if decision.safety == "unverified" or decision.issues or any(r.issues for r in decision.rooms.values()):
            return "degraded"
        return "ok"

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.coordinator.data.decision
        if decision is None:
            return {}
        return {
            "safety": decision.safety,
            "safety_reason": decision.safety_reason,
            "issues": list(decision.issues),
            "room_issues": {rid: list(r.issues) for rid, r in decision.rooms.items() if r.issues},
            "next_deadline": decision.next_deadline.isoformat() if decision.next_deadline else None,
        }
