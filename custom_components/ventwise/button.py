"""On-demand advisory button."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .application.coordinator import VentWiseCoordinator
from .const import DOMAIN
from .entities.base import VentWiseEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities) -> None:
    coordinator: VentWiseCoordinator = hass.data[DOMAIN][entry.entry_id].coordinator
    async_add_entities([RequestRecommendationButton(coordinator)])


class RequestRecommendationButton(VentWiseEntity, ButtonEntity):
    _attr_icon = "mdi:message-text-fast-outline"

    def __init__(self, coordinator: VentWiseCoordinator) -> None:
        super().__init__(coordinator, "request_recommendation", "request_recommendation")

    async def async_press(self) -> None:
        await self.coordinator.async_send_on_demand_recommendation()
