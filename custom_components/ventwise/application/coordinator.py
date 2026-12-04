"""Home Assistant coordinator for the V2 decision and temporal core."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_point_in_time, async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from ventwise_core.domain.physical_contracts import RecommendationKind
from ventwise_core.engine.rule_engine import DecisionState, RoomDecision, Urgency
from ventwise_core.engine.temporal_engine import TemporalMemory

from .notifications.policy import DeliveryRequest, evaluate_delivery
from .notifications.service import (
    async_send_notification,
    build_core_recommendation_payload,
    home_assistant_notification_id_for_decision,
    notification_entity_ids_for_device_ids,
)
from .runtime.decision_runtime import (
    IntegrationConfig,
    RuntimeSnapshot,
    build_engine,
    build_environment_snapshot,
    build_integration_config,
    forecast_evidence,
)
from ..const import (
    CONF_COOLDOWN_MINUTES,
    CONF_ENABLED,
    CONF_NOTIFICATION_ENABLED,
    CONF_ROOM_ENABLED,
    CONF_ROOM_ID,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
    CONF_ROOMS,
    CONF_TARGET_HUMIDITY_PERCENT,
    CONF_TARGET_TEMPERATURE_C,
    CONF_QUIET_HOURS_END,
    CONF_QUIET_HOURS_ENABLED,
    CONF_QUIET_HOURS_START,
)

_LOGGER = logging.getLogger(__name__)
_STORE_VERSION = 1
_DEFAULT_COOLDOWN_MINUTES = 30


class VentWiseCoordinator(DataUpdateCoordinator[RuntimeSnapshot]):
    """Serialize HA evidence updates through the one temporal decision engine."""

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry, data: dict[str, Any]) -> None:
        self.hass = hass
        self.config_entry = config_entry
        self._data = {**config_entry.data, **config_entry.options, **data}
        self.config: IntegrationConfig = build_integration_config(self._data, config_entry.entry_id)
        self._engine = build_engine(self.config)
        self._memory: TemporalMemory | None = None
        self._timer_unsub = None
        self._state_unsub = None
        self._refresh_task = None
        self._refresh_pending = False
        self._store = Store(hass, _STORE_VERSION, f"ventwise_{config_entry.entry_id}_delivery")
        self._notification_markers: dict[str, dict[str, Any]] = {}
        self._notifications_suppressed = False
        self._cooldown_minutes = max(0, int(self._data.get(CONF_COOLDOWN_MINUTES, _DEFAULT_COOLDOWN_MINUTES)))
        super().__init__(hass, config_entry=config_entry, logger=_LOGGER, name="VentWise", update_interval=None)
        config_entry.async_on_unload(self._remove_listeners)

    async def async_config_entry_first_refresh(self) -> None:
        stored = await self._store.async_load()
        if isinstance(stored, dict) and stored.get("version") == _STORE_VERSION:
            markers = stored.get("notifications", {})
            if isinstance(markers, dict):
                self._notification_markers = {
                    key: value for key, value in markers.items()
                    if isinstance(key, str) and isinstance(value, dict)
                }
        # Temporal sessions are deliberately reconciled from live contacts after a restart.
        self._memory = None
        await super().async_config_entry_first_refresh()
        self._refresh_state_listener()

    async def _async_update_data(self) -> RuntimeSnapshot:
        now = dt_util.utcnow()
        forecast_points = await self._async_forecasts(now)
        snapshot, safety, window_states = build_environment_snapshot(self.config, self.hass.states, now)
        if forecast_points:
            first = min(forecast_points, key=lambda item: item.valid_at)
            safety = safety.__class__(
                weather_condition=safety.weather_condition,
                wind_speed_m_s=safety.wind_speed_m_s,
                wind_gust_m_s=safety.wind_gust_m_s,
                precipitation_percent=safety.precipitation_percent,
                forecast_condition=first.condition,
                forecast_valid_at=first.valid_at,
                forecast_precipitation_percent=first.precipitation_percent,
                forecast_points=forecast_points,
            )
        try:
            evaluation = self._engine.evaluate(snapshot, safety, self._memory)
        except (ValueError, TypeError) as err:
            raise UpdateFailed(f"Invalid VentWise decision input: {err}") from err
        self._memory = evaluation.state
        result = RuntimeSnapshot(
            evaluated_at=now,
            decisions=evaluation.decisions,
            temporal_memory=evaluation.state,
            next_reevaluation_at=evaluation.next_reevaluation_at,
            window_states=window_states,
            observations=snapshot,
            weather_condition=(safety.weather_condition.value if safety.weather_condition else None),
        )
        self._schedule_reevaluation(result.next_reevaluation_at)
        delivered = await self._deliver_recommendations(result, now)
        return RuntimeSnapshot(
            evaluated_at=result.evaluated_at,
            decisions=result.decisions,
            temporal_memory=result.temporal_memory,
            next_reevaluation_at=result.next_reevaluation_at,
            window_states=result.window_states,
            observations=result.observations,
            weather_condition=result.weather_condition,
            notification_allowed=delivered,
        )

    async def _async_forecasts(self, now: datetime):
        entity_id = self.config.outdoor_weather_entity_id
        if not entity_id:
            return ()
        try:
            response = await self.hass.services.async_call(
                "weather", "get_forecasts", {"entity_id": entity_id, "type": "hourly"},
                blocking=True, return_response=True,
            )
        except (HomeAssistantError, TypeError, ValueError):
            _LOGGER.debug("VentWise forecast is unavailable for configured weather source")
            return ()
        entity = response.get(entity_id, {}) if isinstance(response, dict) else {}
        rows = entity.get("forecast", ()) if isinstance(entity, dict) else ()
        return forecast_evidence(list(rows), entity_id, now) if isinstance(rows, (list, tuple)) else ()

    async def _deliver_recommendations(self, snapshot: RuntimeSnapshot, now: datetime) -> bool:
        if self._notifications_suppressed:
            return False
        notification_ids = notification_entity_ids_for_device_ids(self.hass, self.config.notification_device_ids)
        channel_available = bool(notification_ids) or self.config.ha_notifications_enabled
        if not channel_available:
            return False
        quiet = self.config.quiet_hours_enabled and _quiet_hours_active(
            now, self.config.quiet_hours_start, self.config.quiet_hours_end
        )
        delivered = False
        markers_changed = False
        current_rooms = {item.room_id for item in snapshot.decisions}
        for stale_room in set(self._notification_markers) - current_rooms:
            self._notification_markers.pop(stale_room, None)
            markers_changed = True
        for decision in snapshot.decisions:
            signature = _semantic_signature(decision)
            previous = self._notification_markers.get(decision.room_id, {})
            same_signature = previous.get("signature") == signature
            if decision.action is RecommendationKind.NONE:
                if previous.get("active"):
                    previous["active"] = False
                    markers_changed = True
                continue
            previous_attempts = previous.get("failed_attempts", 0) if same_signature else 0
            if isinstance(previous_attempts, int) and previous_attempts >= 3:
                continue
            notified_at = _parse_datetime(previous.get("notified_at"))
            cooldown = bool(notified_at and now - notified_at < timedelta(minutes=self._cooldown_minutes))
            delivery = evaluate_delivery(DeliveryRequest(
                decision=decision,
                notification_enabled=self.config.notification_enabled,
                channel_available=channel_available,
                quiet_hours_active=quiet,
                cooldown_active=cooldown and same_signature,
                ordinary_persistence_elapsed=True,
                duplicate_active_event=same_signature and previous.get("active", True),
            ))
            if not delivery.should_notify:
                continue
            room = next((item for item in self.config.rooms if item.room_id == decision.room_id), None)
            title, message = build_core_recommendation_payload(
                decision, room.name if room else decision.room_id,
                language=getattr(self.hass.config, "language", None),
            )
            sent = await async_send_notification(
                self.hass, notification_ids, title=title, message=message,
                device_ids=self.config.notification_device_ids,
                send_to_home_assistant=self.config.ha_notifications_enabled,
                home_assistant_notification_id=home_assistant_notification_id_for_decision(decision),
            )
            if sent:
                self._notification_markers[decision.room_id] = {
                    "signature": signature,
                    "notified_at": now.isoformat(),
                    "active": True,
                    "failed_attempts": 0,
                }
                delivered = True
                markers_changed = True
            else:
                self._notification_markers[decision.room_id] = {
                    "signature": signature,
                    "failed_attempts": previous_attempts + 1,
                    "active": False,
                }
                markers_changed = True
        if markers_changed:
            await self._store.async_save({"version": _STORE_VERSION, "notifications": self._notification_markers})
        return delivered

    async def async_send_on_demand_recommendation(self) -> bool:
        if not self.config.notification_enabled:
            return False
        self._notifications_suppressed = True
        try:
            await self.async_request_refresh()
        finally:
            self._notifications_suppressed = False
        if self.data is None:
            return False
        ids = notification_entity_ids_for_device_ids(self.hass, self.config.notification_device_ids)
        if not ids and not self.config.ha_notifications_enabled:
            return False
        room_decisions = [item for item in self.data.decisions if item.action is not RecommendationKind.NONE]
        if not room_decisions:
            title, message = ("VentWise recommendation", "No ventilation action is currently recommended.")
            return await async_send_notification(self.hass, ids, title=title, message=message,
                device_ids=self.config.notification_device_ids,
                send_to_home_assistant=self.config.ha_notifications_enabled,
                home_assistant_notification_id=f"ventwise_on_demand_{self.config.entry_id}")
        delivered = False
        for decision in room_decisions:
            room = next((item for item in self.config.rooms if item.room_id == decision.room_id), None)
            title, message = build_core_recommendation_payload(decision, room.name if room else decision.room_id,
                language=getattr(self.hass.config, "language", None))
            delivered = await async_send_notification(self.hass, ids, title=title, message=message,
                device_ids=self.config.notification_device_ids,
                send_to_home_assistant=self.config.ha_notifications_enabled,
                home_assistant_notification_id=home_assistant_notification_id_for_decision(decision)) or delivered
        return delivered

    def _refresh_state_listener(self) -> None:
        if self._state_unsub:
            self._state_unsub()
        entity_ids = set()
        for room in self.config.rooms:
            entity_ids.update((room.temperature_entity_id, room.humidity_entity_id, room.co2_entity_id))
            entity_ids.update(room.window_entity_ids)
        entity_ids.update((self.config.outdoor_weather_entity_id, self.config.outdoor_temperature_entity_id,
                           self.config.outdoor_humidity_entity_id, self.config.wind_speed_entity_id))
        entity_ids.discard(None)
        self._state_unsub = async_track_state_change_event(self.hass, entity_ids, self._handle_state_change) if entity_ids else None

    @callback
    def _handle_state_change(self, event) -> None:
        self._refresh_pending = True
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = self.hass.async_create_task(self._async_drain_refreshes())

    async def _async_drain_refreshes(self) -> None:
        """Serialize event refreshes and replay changes that arrive during an update."""
        while self._refresh_pending:
            self._refresh_pending = False
            await self.async_refresh()

    def _schedule_reevaluation(self, due: datetime | None) -> None:
        if self._timer_unsub:
            self._timer_unsub()
            self._timer_unsub = None
        if due is not None and due > dt_util.utcnow():
            self._timer_unsub = async_track_point_in_time(self.hass, self._handle_deadline, due)

    @callback
    def _handle_deadline(self, _now: datetime) -> None:
        self._timer_unsub = None
        self._handle_state_change(None)

    @callback
    def _remove_listeners(self) -> None:
        if self._timer_unsub:
            self._timer_unsub()
            self._timer_unsub = None
        if self._state_unsub:
            self._state_unsub()
            self._state_unsub = None
        if self._refresh_task is not None and not self._refresh_task.done():
            self._refresh_task.cancel()
        self._refresh_task = None

    async def _async_apply_options(self, changes: dict[str, Any]) -> None:
        options = {**self.config_entry.options, **changes}
        self.hass.config_entries.async_update_entry(self.config_entry, options=options)
        await self.hass.config_entries.async_reload(self.config_entry.entry_id)

    async def async_set_enabled(self, value: bool) -> None:
        await self._async_apply_options({CONF_ENABLED: value})

    async def async_set_notification_enabled(self, value: bool) -> None:
        await self._async_apply_options({CONF_NOTIFICATION_ENABLED: value})

    async def async_set_quiet_hours_enabled(self, value: bool) -> None:
        await self._async_apply_options({CONF_QUIET_HOURS_ENABLED: value})

    async def async_set_quiet_hours_start(self, value: str) -> None:
        await self._async_apply_options({CONF_QUIET_HOURS_START: value})

    async def async_set_quiet_hours_end(self, value: str) -> None:
        await self._async_apply_options({CONF_QUIET_HOURS_END: value})

    async def async_set_target_temperature(self, value: float) -> None:
        await self._async_apply_options({CONF_TARGET_TEMPERATURE_C: value})

    async def async_set_target_humidity(self, value: float) -> None:
        await self._async_apply_options({CONF_TARGET_HUMIDITY_PERCENT: value})

    async def async_set_room_enabled(self, room_key: str, enabled: bool) -> None:
        await self._update_room(room_key, {CONF_ROOM_ENABLED: enabled})

    async def async_set_room_target_temperature_override_enabled(self, room_key: str, enabled: bool) -> None:
        await self._update_room(room_key, {"target_temperature_c_override_enabled": enabled})

    async def async_set_room_target_temperature_override(self, room_key: str, value: float) -> None:
        await self._update_room(room_key, {CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C: value})

    async def async_set_room_target_humidity_override_enabled(self, room_key: str, enabled: bool) -> None:
        await self._update_room(room_key, {"target_humidity_percent_override_enabled": enabled})

    async def async_set_room_target_humidity_override(self, room_key: str, value: float) -> None:
        await self._update_room(room_key, {CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE: value})

    async def _update_room(self, room_key: str, changes: dict[str, Any]) -> None:
        rooms = [dict(room) for room in self.config_entry.options.get(CONF_ROOMS, self.config_entry.data.get(CONF_ROOMS, ())) ]
        for room in rooms:
            if str(room.get(CONF_ROOM_ID) or room.get("name")) == room_key:
                room.update(changes)
                break
        await self._async_apply_options({CONF_ROOMS: rooms})


def _semantic_signature(decision: RoomDecision) -> str:
    return json.dumps({
        "action": decision.action.value,
        "strategy": decision.strategy.value,
        "reason": decision.reason_code,
        "urgency": decision.urgency.value,
        "needs": [(item.kind.value, item.severity.value) for item in decision.needs],
        "constraints": [(item.code, item.state.value) for item in decision.constraints],
    }, sort_keys=True, separators=(",", ":"))


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.utcoffset() is not None else None


def _quiet_hours_active(now: datetime, start: str, end: str) -> bool:
    try:
        current = now.timetz().replace(tzinfo=None)
        start_time = datetime.strptime(start, "%H:%M:%S").time()
        end_time = datetime.strptime(end, "%H:%M:%S").time()
    except ValueError:
        return False
    if start_time == end_time:
        return True
    return start_time <= current < end_time if start_time < end_time else current >= start_time or current < end_time
