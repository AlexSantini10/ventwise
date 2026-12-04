"""User comfort preferences and room overrides."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory

from .application.coordinator import VentWiseCoordinator
from .entities.base import VentWiseEntity, VentWiseRoomEntity
from .units import display_value, temperature_from_celsius, temperature_to_celsius
from .const import DEFAULT_TEMPERATURE_UNIT, UNIT_CELSIUS
from .configuration.limits import MIN_TARGET_TEMPERATURE_C, MAX_TARGET_TEMPERATURE_C


class _TemperatureNumber:
    @property
    def native_unit_of_measurement(self):
        return self.coordinator.config.temperature_unit or DEFAULT_TEMPERATURE_UNIT

    @property
    def native_min_value(self):
        return display_value(temperature_from_celsius(MIN_TARGET_TEMPERATURE_C, self.native_unit_of_measurement))

    @property
    def native_max_value(self):
        return display_value(temperature_from_celsius(MAX_TARGET_TEMPERATURE_C, self.native_unit_of_measurement))

    @property
    def native_step(self):
        return 0.5 if self.native_unit_of_measurement == UNIT_CELSIUS else 1.0

    def to_celsius(self, value: float) -> float:
        return temperature_to_celsius(value, self.native_unit_of_measurement)

    def display_temperature(self, value: float) -> float:
        return display_value(temperature_from_celsius(value, self.native_unit_of_measurement))


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities) -> None:
    coordinator: VentWiseCoordinator = hass.data[entry.domain][entry.entry_id].coordinator
    entities: list[NumberEntity] = [ComfortTemperatureNumber(coordinator), ComfortHumidityNumber(coordinator)]
    for room in coordinator.config.rooms:
        entities.extend((RoomTemperatureOverrideNumber(coordinator, room), RoomHumidityOverrideNumber(coordinator, room)))
    async_add_entities(entities)


class ComfortTemperatureNumber(_TemperatureNumber, VentWiseEntity, NumberEntity):
    _attr_icon = "mdi:thermometer"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator):
        super().__init__(coordinator, "comfort_temperature", "comfort_temperature")

    @property
    def native_value(self):
        return self.display_temperature(self.coordinator.config.target_temperature_c)

    async def async_set_native_value(self, value: float):
        await self.coordinator.async_set_target_temperature(self.to_celsius(value))


class ComfortHumidityNumber(VentWiseEntity, NumberEntity):
    _attr_icon = "mdi:water-percent"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 20
    _attr_native_max_value = 80
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "%"

    def __init__(self, coordinator):
        super().__init__(coordinator, "comfort_humidity", "comfort_humidity")

    @property
    def native_value(self):
        return self.coordinator.config.target_humidity_percent

    async def async_set_native_value(self, value: float):
        await self.coordinator.async_set_target_humidity(float(value))


class RoomTemperatureOverrideNumber(_TemperatureNumber, VentWiseRoomEntity, NumberEntity):
    _attr_icon = "mdi:thermometer"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, room):
        super().__init__(coordinator, room, "target_temperature_override", "temperature_override")

    @property
    def native_value(self):
        value = self.room.target_temperature_override_c
        return None if value is None else self.display_temperature(value)

    async def async_set_native_value(self, value: float):
        await self.coordinator.async_set_room_target_temperature_override(self.room.room_id, self.to_celsius(value))


class RoomHumidityOverrideNumber(VentWiseRoomEntity, NumberEntity):
    _attr_icon = "mdi:water-percent"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 20
    _attr_native_max_value = 80
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "%"

    def __init__(self, coordinator, room):
        super().__init__(coordinator, room, "target_humidity_override", "humidity_override")

    @property
    def native_value(self):
        return self.room.target_humidity_override_percent

    async def async_set_native_value(self, value: float):
        await self.coordinator.async_set_room_target_humidity_override(self.room.room_id, value)
