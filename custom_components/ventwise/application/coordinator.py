"""Event-driven runtime: feeds Home Assistant events into the core engine.

The coordinator owns no decision logic. It turns state changes into engine
events, processes them synchronously and in order, publishes the resulting
snapshot, and delivers notifications *after* the state is committed.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

try:
    from ..ventwise_core import (
        Action, Advice, Engine, ForecastUpdated, HomeDecision, Signal, Tick, Urgency,
        export_runtime, restore_runtime,
    )
except ImportError:  # Local source-tree development uses the standalone package.
    from ventwise_core import (
        Action, Advice, Engine, ForecastUpdated, HomeDecision, Signal, Tick, Urgency,
        export_runtime, restore_runtime,
    )

from ..const import (
    CONF_AUTO_COMFORT_TEMPERATURE,
    CONF_NOTIFICATION_ENABLED,
    CONF_QUIET_HOURS_ENABLED,
    CONF_QUIET_HOURS_END,
    CONF_QUIET_HOURS_START,
    CONF_ROOM_ENABLED,
    CONF_ROOM_ID,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE,
    CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C,
    CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED,
    CONF_ROOMS,
    CONF_STABILITY_MINUTES,
    CONF_TARGET_HUMIDITY_PERCENT,
    CONF_TARGET_TEMPERATURE_C,
    DEFAULT_TEMPERATURE_UNIT,
    DEFAULT_WIND_SPEED_UNIT,
    DIAGNOSTIC_NOTIFICATION_LEVEL_DIAGNOSTIC,
)
from ..units import state_unit
from .constants import DEFAULT_VENTILATION_DURATION_MINUTES
from .notifications.constants import ELEVATED_RECOMMENDATION_SCORE, URGENT_RECOMMENDATION_SCORE
from .notifications.policy import DeliveryRequest, evaluate_delivery
from .notifications.service import (
    async_create_persistent_notification,
    async_dismiss_persistent_notification,
    async_send_notification,
    build_diagnostic_notification_payload,
    build_on_demand_notification_payload,
    build_room_notification_payload,
    home_assistant_diagnostic_notification_id,
    home_assistant_notification_id_for_room,
    home_assistant_on_demand_notification_id,
    notification_entity_ids_for_device_ids,
)
from .runtime.engine_config import build_engine_config
from .runtime.forecast import first_temperature_c, parse_forecast
from .runtime.integration_runtime import (
    IntegrationConfig,
    build_integration_config,
    is_quiet_hours_active,
    room_key,
    state_to_float,
)
from .runtime.snapshot import OutdoorValues, RoomValues, RuntimeSnapshot
from .runtime.sources import build_bindings, event_for

_LOGGER = logging.getLogger(__name__)

HEARTBEAT = timedelta(seconds=60)
FORECAST_REFRESH = timedelta(minutes=30)
FORECAST_TIMEOUT_SECONDS = 15
STORAGE_VERSION = 1
SAVE_DELAY_SECONDS = 30


COMFORT_SECTION = "comfort"
AIR_SECTION = "air"


def _marker_key(room_id: str, section: str) -> str:
    """Marker and notification key; the comfort section keeps the legacy key."""

    return room_id if section == COMFORT_SECTION else f"{room_id}:{section}"


@dataclass(frozen=True, slots=True)
class Marker:
    """Last advice delivered for one room, kept to avoid duplicates."""

    action: str
    reason: str
    severity: str
    at: datetime


class VentWiseCoordinator(DataUpdateCoordinator[RuntimeSnapshot]):
    """Owns the engine state and publishes a snapshot after every step."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        config_entry_data: dict[str, Any],
    ) -> None:
        self._config_entry = config_entry
        self._config = build_integration_config(config_entry_data)
        self._engine = Engine(build_engine_config(self._config))
        self._engine_state = self._engine.initial_state()
        self._bindings = build_bindings(self._config)
        self._store: Store = Store(hass, STORAGE_VERSION, f"ventwise.{config_entry.entry_id}")
        self._markers: dict[str, Marker] = {}
        self._unsubs: list[CALLBACK_TYPE] = []
        self._deadline_unsub: CALLBACK_TYPE | None = None
        self._forecast_task: asyncio.Task | None = None
        self._forecast_fetched_at: datetime | None = None
        self._forecast_temperature_c: float | None = None
        self._delivery_lock = asyncio.Lock()
        self._diagnostic_issue: str | None = None
        self._last_decision: HomeDecision | None = None
        self._started = False
        config_entry.async_on_unload(self._async_stop)
        super().__init__(
            hass,
            config_entry=config_entry,
            logger=_LOGGER,
            name="VentWise",
            update_interval=None,
        )

    @property
    def config(self) -> IntegrationConfig:
        return self._config

    # -- lifecycle ---------------------------------------------------------

    async def async_config_entry_first_refresh(self) -> None:
        """Restore memory, read the physical state once, then start listening."""

        await self._async_restore()
        await self._async_fetch_forecast(dt_util.utcnow())
        self._ingest_all(dt_util.utcnow())
        self._started = True
        self._unsubs.append(
            async_track_state_change_event(
                self.hass, list(self._bindings), self._async_source_changed
            )
        )
        self._unsubs.append(async_track_time_interval(self.hass, self._async_heartbeat, HEARTBEAT))
        await super().async_config_entry_first_refresh()
        # First decision with delivery enabled: a startup advice must not wait for the heartbeat.
        self._step([Tick(dt_util.utcnow())])

    async def _async_update_data(self) -> RuntimeSnapshot:
        """A manual refresh is just a tick of the engine clock."""

        return self._step([Tick(dt_util.utcnow())], publish=False, deliver=False)

    @callback
    def _async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._deadline_unsub is not None:
            self._deadline_unsub()
            self._deadline_unsub = None
        if self._forecast_task is not None:
            self._forecast_task.cancel()
        self.hass.async_create_task(self._store.async_save(self._storage_payload()))

    # -- event ingestion -----------------------------------------------------

    def _ingest_all(self, now: datetime) -> None:
        events = []
        for entity_id, bindings in self._bindings.items():
            state = self.hass.states.get(entity_id)
            for binding in bindings:
                event = event_for(binding, state, now)
                if event is not None:
                    events.append(event)
        self._step(events, publish=False, deliver=False)

    @callback
    def _async_source_changed(self, event: Any) -> None:
        entity_id = event.data["entity_id"]
        state = event.data.get("new_state")
        now = dt_util.utcnow()
        events = [
            built
            for binding in self._bindings.get(entity_id, ())
            if (built := event_for(binding, state, now)) is not None
        ]
        if events:
            self._step(events)
        if state is not None and entity_id == self._config.outdoor_weather_entity_id:
            self._schedule_forecast_refresh()

    @callback
    def _async_heartbeat(self, now: datetime) -> None:
        self._step([Tick(dt_util.utcnow())])
        self._schedule_forecast_refresh()

    @callback
    def _async_deadline(self, now: datetime) -> None:
        self._deadline_unsub = None
        self._step([Tick(dt_util.utcnow())])

    # -- the single processing path ----------------------------------------------

    def _step(self, events: list, *, publish: bool = True, deliver: bool = True) -> RuntimeSnapshot:
        now = dt_util.utcnow()
        self._engine_state, decision = self._engine.step(self._engine_state, events, now)
        if not self._config.enabled:
            decision = _silence(decision)
        self._last_decision = decision
        snapshot = self._build_snapshot(decision, now)
        self._arm_deadline(decision.next_deadline)
        self._store.async_delay_save(self._storage_payload, SAVE_DELAY_SECONDS)
        jobs = self._plan_deliveries(decision, now, snapshot) if deliver and self._started else []
        if publish:
            self.async_set_updated_data(snapshot)
        for job in jobs:
            self.hass.async_create_background_task(self._async_deliver(job), name="ventwise_delivery")
        if self._started:
            self.hass.async_create_task(self._async_sync_diagnostics(decision))
        return snapshot

    def _arm_deadline(self, deadline: datetime | None) -> None:
        if self._deadline_unsub is not None:
            self._deadline_unsub()
            self._deadline_unsub = None
        if deadline is not None:
            self._deadline_unsub = async_track_point_in_utc_time(
                self.hass, self._async_deadline, deadline
            )

    def _build_snapshot(self, decision: HomeDecision, now: datetime) -> RuntimeSnapshot:
        outdoor = self._engine_state.outdoor
        values = OutdoorValues(
            temperature_c=_number(outdoor.get(Signal.OUTDOOR_TEMPERATURE)),
            humidity_percent=_number(outdoor.get(Signal.OUTDOOR_HUMIDITY)),
            pressure_hpa=_number(outdoor.get(Signal.OUTDOOR_PRESSURE)),
            wind_speed_m_s=_number(outdoor.get(Signal.WIND)),
            wind_gust_m_s=_number(outdoor.get(Signal.GUST)),
            weather_condition=_text(outdoor.get(Signal.WEATHER)),
        )
        rooms: dict[str, RoomValues] = {}
        for room in self._config.rooms:
            key = room_key(room)
            state = self._engine_state.rooms.get(key)
            readings = state.readings if state is not None else {}
            co2 = _number(readings.get(Signal.CO2))
            if not room.co2_enabled:
                co2_status = "disabled"
            elif not room.co2_entity_id:
                co2_status = "not_configured"
            else:
                co2_status = "available" if co2 is not None else "unavailable"
            rooms[key] = RoomValues(
                _number(readings.get(Signal.INDOOR_TEMPERATURE)),
                _number(readings.get(Signal.INDOOR_HUMIDITY)),
                co2,
                co2_status,
            )
        metrics = [r.metrics for r in decision.rooms.values()]
        perceived = [m.indoor_perceived_c for m in metrics if m.indoor_perceived_c is not None]
        local_now = dt_util.as_local(now)
        quiet = self._config.quiet_hours_enabled and is_quiet_hours_active(
            local_now, self._config.quiet_hours_start, self._config.quiet_hours_end
        )
        cooldown = timedelta(minutes=self._config.cooldown_minutes)
        return RuntimeSnapshot(
            decision=decision,
            outdoor=values,
            rooms=rooms,
            forecast_temperature_c=self._forecast_temperature_c,
            target_perceived_c=next((m.target_perceived_c for m in metrics if m.target_perceived_c is not None), None),
            suggested_comfort_temperature_c=next(
                (m.suggested_temperature_c for m in metrics if m.suggested_temperature_c is not None), None
            ),
            outdoor_perceived_c=next((m.outdoor_perceived_c for m in metrics if m.outdoor_perceived_c is not None), None),
            active_indoor_perceived_c=(sum(perceived) / len(perceived)) if perceived else None,
            notification_allowed=self._config.enabled
            and self._config.notification_enabled
            and not quiet
            and self._channel_available(),
            quiet_hours_active=quiet,
            cooldown_active=any(now - m.at < cooldown for m in self._markers.values()),
            enabled=self._config.enabled,
            last_updated=now,
        )

    # -- forecast ------------------------------------------------------------------

    def _schedule_forecast_refresh(self) -> None:
        now = dt_util.utcnow()
        if self._forecast_task is not None and not self._forecast_task.done():
            return
        if self._forecast_fetched_at is not None and now - self._forecast_fetched_at < FORECAST_REFRESH:
            return
        self._forecast_task = self.hass.async_create_task(self._async_fetch_forecast(now))

    async def _async_fetch_forecast(self, now: datetime) -> None:
        weather_entity_id = self._config.outdoor_weather_entity_id
        if weather_entity_id is None:
            return
        items = None
        try:
            async with asyncio.timeout(FORECAST_TIMEOUT_SECONDS):
                response = await self.hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"entity_id": weather_entity_id, "type": "hourly"},
                    blocking=True,
                    return_response=True,
                )
            payload = response.get(weather_entity_id) if isinstance(response, dict) else None
            items = payload.get("forecast") if isinstance(payload, dict) else None
        except Exception:  # A provider may not expose hourly forecasts.
            _LOGGER.debug("VentWise short-term forecast request failed", exc_info=True)
        weather_state = self.hass.states.get(weather_entity_id)
        if not isinstance(items, list) and weather_state is not None:
            attributes = getattr(weather_state, "attributes", {}) or {}
            items = attributes.get("forecast")
        forecast = parse_forecast(
            items,
            dt_util.utcnow(),
            wind_speed_unit=state_unit(weather_state, DEFAULT_WIND_SPEED_UNIT, "wind_speed"),
        )
        if forecast is not None:
            # Only a usable forecast starts the 30-minute throttle: a failed
            # fetch (for example while the weather entity is still starting)
            # is retried by the next heartbeat or weather change.
            self._forecast_fetched_at = now
        self._forecast_temperature_c = first_temperature_c(
            items, dt_util.utcnow(), state_unit(weather_state, DEFAULT_TEMPERATURE_UNIT, "temperature")
        )
        if self._started:
            self._step([ForecastUpdated(dt_util.utcnow(), forecast)])
        else:
            self._engine_state = replace(self._engine_state, forecast=forecast)

    # -- notifications ---------------------------------------------------------------

    def _channel_available(self) -> bool:
        return self._config.notification_enabled and (
            bool(self._config.notification_device_ids) or self._config.home_assistant_notification_enabled
        )

    @staticmethod
    def _severity(score: float) -> str:
        if score >= URGENT_RECOMMENDATION_SCORE:
            return "urgent"
        if score >= ELEVATED_RECOMMENDATION_SCORE:
            return "elevated"
        return "normal"

    def _plan_deliveries(self, decision: HomeDecision, now: datetime, snapshot: RuntimeSnapshot) -> list[tuple]:
        """Decide synchronously who to notify and reserve their marker.

        Reserving before the (slow) send makes delivery idempotent even when
        several engine steps happen while a notifier is still working.
        """

        if not self._config.enabled:
            return []
        jobs: list[tuple] = []
        pending_comfort: dict[str, tuple] = {}
        reserved_now: set[str] = set()
        for room, room_decision, advice, section in self._sections(decision):
            key = _marker_key(room_key(room), section)
            if advice.action is Action.NONE:
                continue
            severity = self._severity(advice.score)
            marker = self._markers.get(key)
            is_safety = advice.urgency is Urgency.SAFETY
            duplicate = (
                marker is not None
                and (marker.action, marker.reason, marker.severity)
                == (advice.action.value, advice.reason, severity)
            )
            bypass = marker is None or marker.action != advice.action.value or is_safety or advice.immediate
            cooldown_active = (
                marker is not None
                and now - marker.at < timedelta(minutes=self._config.cooldown_minutes)
                and not bypass
            )
            stable_for = (
                int((now - advice.since).total_seconds()) if advice.since is not None else 0
            )
            # The other section already told the user this action in an earlier step.
            other_section = COMFORT_SECTION if section == AIR_SECTION else AIR_SECTION
            other_key = _marker_key(room_key(room), other_section)
            other_marker = self._markers.get(other_key)
            other_advice = room_decision.active if other_section == COMFORT_SECTION else room_decision.air
            covered = (
                other_key not in reserved_now
                and other_marker is not None
                and other_marker.action == advice.action.value
                and other_advice.action is advice.action
                and now - other_marker.at < timedelta(minutes=self._config.cooldown_minutes)
            )
            outcome = evaluate_delivery(
                DeliveryRequest(
                    action=advice.action,
                    score=advice.score,
                    notification_enabled=self._config.notification_enabled,
                    channel_available=self._channel_available(),
                    quiet_hours_active=snapshot.quiet_hours_active,
                    cooldown_active=cooldown_active,
                    stable_for_seconds=stable_for,
                    stability_seconds_required=self._config.stability_minutes * 60,
                    duplicate=duplicate,
                    minimum_score=self._config.minimum_score,
                    is_safety=is_safety,
                    safety_bypasses_quiet_hours=self._config.safety_bypass_quiet_hours,
                    immediate=advice.immediate,
                    covered_by_other_section=covered,
                )
            )
            if outcome.suppressed_by == "covered":
                # Mark it as told, silently: otherwise this section would notify
                # the same action once the other section's cooldown expires.
                self._markers[key] = Marker(advice.action.value, advice.reason, severity, now)
                continue
            if not outcome.should_notify:
                continue
            previous = marker
            self._markers[key] = Marker(advice.action.value, advice.reason, severity, now)
            reserved_now.add(key)
            comfort_job = pending_comfort.get(room_key(room))
            if (
                section == AIR_SECTION
                and comfort_job is not None
                and room_decision.active.action is advice.action
            ):
                # Both sections advise the same action: send one notice with the
                # more specific air reason. The comfort marker stays reserved (so it
                # does not fire on the next step) and is restored if delivery fails.
                jobs.remove(comfort_job)
                absorbed = ((_marker_key(room_key(room), COMFORT_SECTION), comfort_job[2]),)
                jobs.append((room, room_decision, previous, section, absorbed))
                continue
            job = (room, room_decision, previous, section, ())
            if section == COMFORT_SECTION:
                pending_comfort[room_key(room)] = job
            jobs.append(job)
        return jobs

    def _sections(self, decision: HomeDecision):
        """Yield (room, decision, advice, section) for comfort and air-quality advice."""

        for room in self._config.rooms:
            room_decision = decision.rooms.get(room_key(room))
            if room_decision is None:
                continue
            yield room, room_decision, room_decision.active, COMFORT_SECTION
            yield room, room_decision, room_decision.air, AIR_SECTION

    async def _async_deliver(self, job: tuple) -> None:
        room, room_decision, previous, section, absorbed = job
        key = _marker_key(room_key(room), section)
        async with self._delivery_lock:
            delivered = await self._async_send_room(
                room, room_decision, send_to_home_assistant=self._config.home_assistant_notification_enabled,
                section=section,
            )
        if not delivered:
            # Roll the reservations back so the next step can retry.
            for marker_key, marker_before in ((key, previous), *absorbed):
                if marker_before is None:
                    self._markers.pop(marker_key, None)
                else:
                    self._markers[marker_key] = marker_before

    async def _async_send_room(
        self, room, room_decision, *, send_to_home_assistant: bool, forced: Action | None = None,
        section: str = COMFORT_SECTION,
    ) -> bool:
        language = getattr(getattr(self.hass, "config", None), "language", None)
        if forced is not None:
            room_decision = replace(
                room_decision,
                active=Advice(forced, "manual", Urgency.COMFORT, room_decision.active.score, room_decision.active.since),
            )
        title, message = build_room_notification_payload(
            room.name,
            room_decision,
            ventilate_minutes=DEFAULT_VENTILATION_DURATION_MINUTES,
            language=language,
            advice=room_decision.air if section == AIR_SECTION else None,
        )
        entity_ids = (
            notification_entity_ids_for_device_ids(self.hass, self._config.notification_device_ids)
            if self._config.notification_device_ids
            else ()
        )
        return await async_send_notification(
            self.hass,
            entity_ids,
            title=title,
            message=message,
            device_ids=self._config.notification_device_ids,
            send_to_home_assistant=send_to_home_assistant,
            home_assistant_notification_id=home_assistant_notification_id_for_room(
                _marker_key(room_key(room), section).replace(":", "_")
            ),
        )

    async def async_send_on_demand_recommendation(self) -> bool:
        """Evaluate the current state now and send it as an informational notice."""

        snapshot = self._step([Tick(dt_util.utcnow())], deliver=False)
        decision = snapshot.decision
        language = getattr(getattr(self.hass, "config", None), "language", None)
        actionable = [
            (room, room_decision, advice, section)
            for room, room_decision, advice, section in self._sections(decision)
            if advice.action is not Action.NONE and advice.score >= self._config.minimum_score
        ]
        # One notice per room when comfort and air advise the same action: keep the air one.
        air_actions = {room_key(room): advice.action for room, _, advice, section in actionable if section == AIR_SECTION}
        actionable = [
            item for item in actionable
            if not (item[3] == COMFORT_SECTION and air_actions.get(room_key(item[0])) is item[2].action)
        ]
        if not actionable:
            title, message = build_on_demand_notification_payload(
                None, ventilate_minutes=DEFAULT_VENTILATION_DURATION_MINUTES,
                blocked_by="disabled" if not self._config.enabled else None, language=language,
            )
            entity_ids = (
                notification_entity_ids_for_device_ids(self.hass, self._config.notification_device_ids)
                if self._config.notification_device_ids else ()
            )
            return await async_send_notification(
                self.hass, entity_ids, title=title, message=message,
                device_ids=self._config.notification_device_ids,
                # An explicit request is always shown in Home Assistant.
                send_to_home_assistant=True,
                home_assistant_notification_id=home_assistant_on_demand_notification_id(),
            )
        delivered = False
        for room, room_decision, advice, section in actionable:
            if await self._async_send_room(room, room_decision, send_to_home_assistant=True, section=section):
                delivered = True
                self._markers[_marker_key(room_key(room), section)] = Marker(
                    advice.action.value, advice.reason, self._severity(advice.score), dt_util.utcnow()
                )
        return delivered

    async def async_send_debug_room_notification(self, room, action: Action) -> bool:
        """Send a forced open/close notice for one room (debug mode)."""

        if action not in {Action.OPEN, Action.CLOSE}:
            return False
        room_decision = (self._last_decision.rooms.get(room_key(room)) if self._last_decision else None)
        if room_decision is None:
            _LOGGER.warning("VentWise has no current decision for debug room=%s", room.name)
            return False
        return await self._async_send_room(
            room, room_decision,
            send_to_home_assistant=self._config.home_assistant_notification_enabled,
            forced=action,
        )

    async def _async_sync_diagnostics(self, decision: HomeDecision) -> None:
        issue: str | None = None
        if not decision.rooms:
            issue = "no_enabled_rooms"
        elif any(i.startswith("outdoor.temperature:") for i in decision.issues) or all(
            room.desired.reason == "insufficient_evidence" for room in decision.rooms.values()
        ):
            issue = "unavailable_data"
        if self._config.diagnostic_notification_level != DIAGNOSTIC_NOTIFICATION_LEVEL_DIAGNOSTIC:
            issue = None
        if issue == self._diagnostic_issue:
            return
        previous, self._diagnostic_issue = self._diagnostic_issue, issue
        if previous is not None:
            await async_dismiss_persistent_notification(
                self.hass, home_assistant_diagnostic_notification_id(previous)
            )
        if issue is not None:
            _LOGGER.warning("VentWise diagnostic issue: %s", issue)
            title, message = build_diagnostic_notification_payload(
                issue, language=getattr(getattr(self.hass, "config", None), "language", None)
            )
            await async_create_persistent_notification(
                self.hass, title=title, message=message,
                notification_id=home_assistant_diagnostic_notification_id(issue),
            )

    # -- persistence -----------------------------------------------------------------

    def _storage_payload(self) -> dict[str, Any]:
        return {
            "engine": export_runtime(self._engine_state),
            "markers": {
                key: {"action": m.action, "reason": m.reason, "severity": m.severity, "at": m.at.isoformat()}
                for key, m in self._markers.items()
            },
        }

    async def _async_restore(self) -> None:
        try:
            saved = await self._store.async_load()
        except Exception:
            _LOGGER.warning("VentWise could not read its runtime state; starting clean", exc_info=True)
            return
        if not saved:
            return
        try:
            self._engine_state = restore_runtime(self._engine_state, saved.get("engine", {}))
            self._markers = {
                key: Marker(item["action"], item["reason"], item["severity"], datetime.fromisoformat(item["at"]))
                for key, item in saved.get("markers", {}).items()
            }
        except (KeyError, TypeError, ValueError):
            _LOGGER.warning("VentWise runtime state is malformed; starting clean", exc_info=True)
            self._markers = {}
            self._engine_state = self._engine.initial_state()

    # -- configuration writers ----------------------------------------------------
    async def async_set_enabled(self, enabled: bool) -> None:
        """Persist the master enable flag in config entry options."""

        await self._async_apply_options({"enabled": enabled})

    async def async_set_notification_enabled(self, enabled: bool) -> None:
        """Persist the notification enable flag in config entry options."""

        await self._async_apply_options({CONF_NOTIFICATION_ENABLED: enabled})

    async def async_set_quiet_hours_enabled(self, enabled: bool) -> None:
        """Persist the quiet-hours enable flag in config entry options."""

        await self._async_apply_options({CONF_QUIET_HOURS_ENABLED: enabled})

    async def async_set_stability_minutes(self, minutes: int) -> None:
        """Persist the global stability window in config entry options."""

        await self._async_apply_options({CONF_STABILITY_MINUTES: minutes})

    async def async_set_target_temperature(self, temperature_c: float) -> None:
        """Persist the global comfort temperature in config entry options."""

        await self._async_apply_options({CONF_TARGET_TEMPERATURE_C: temperature_c})

    async def async_set_auto_comfort_temperature_enabled(self, enabled: bool) -> None:
        """Persist the automatic comfort temperature flag in config entry options."""

        await self._async_apply_options({CONF_AUTO_COMFORT_TEMPERATURE: enabled})

    async def async_set_target_humidity(self, humidity_percent: float) -> None:
        """Persist the global comfort humidity in config entry options."""

        await self._async_apply_options({CONF_TARGET_HUMIDITY_PERCENT: humidity_percent})

    async def async_set_quiet_hours_start(self, value: str) -> None:
        """Persist the global quiet-hours start time in config entry options."""

        await self._async_apply_options({CONF_QUIET_HOURS_START: value})

    async def async_set_quiet_hours_end(self, value: str) -> None:
        """Persist the global quiet-hours end time in config entry options."""

        await self._async_apply_options({CONF_QUIET_HOURS_END: value})

    async def async_set_room_enabled(self, room_key: str, enabled: bool) -> None:
        """Persist the enabled flag for one room."""

        self._update_room(room_key, {CONF_ROOM_ENABLED: enabled})
        await self._async_reload_after_options_update()

    async def async_set_room_target_temperature_override_enabled(
        self,
        room_key: str,
        enabled: bool,
    ) -> None:
        """Persist the temperature override enable flag for one room."""

        self._update_room(room_key, {CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_ENABLED: enabled})
        await self._async_reload_after_options_update()

    async def async_set_room_target_temperature_override(
        self,
        room_key: str,
        temperature_c: float,
    ) -> None:
        """Persist the room comfort temperature override."""

        self._update_room(room_key, {CONF_ROOM_TARGET_TEMPERATURE_OVERRIDE_C: temperature_c})
        await self._async_reload_after_options_update()

    async def async_set_room_target_humidity_override_enabled(
        self,
        room_key: str,
        enabled: bool,
    ) -> None:
        """Persist the humidity override enable flag for one room."""

        self._update_room(room_key, {CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE_ENABLED: enabled})
        await self._async_reload_after_options_update()

    async def async_set_room_target_humidity_override(
        self,
        room_key: str,
        humidity_percent: float,
    ) -> None:
        """Persist the room comfort humidity override."""

        self._update_room(room_key, {CONF_ROOM_TARGET_HUMIDITY_PERCENT_OVERRIDE: humidity_percent})
        await self._async_reload_after_options_update()


    def _update_entry_options(self, updates: dict[str, Any]) -> None:
        self.hass.config_entries.async_update_entry(
            self._config_entry,
            options={**self._config_entry.options, **updates},
        )

    async def _async_apply_options(self, updates: dict[str, Any]) -> None:
        """Apply options and wait until all entities expose the new state."""

        self._update_entry_options(updates)
        await self._async_reload_after_options_update()

    async def _async_reload_after_options_update(self) -> None:
        """Schedule the standard Home Assistant config-entry reload."""

        self.hass.config_entries.async_schedule_reload(self._config_entry.entry_id)

    def _update_room(self, room_key: str, updates: dict[str, Any]) -> None:
        options = dict(self._config_entry.options)
        rooms = [dict(room) for room in options.get(CONF_ROOMS, [])]
        for room in rooms:
            if self._room_matches(room, room_key):
                room.update(updates)
                break
        self._update_entry_options({CONF_ROOMS: rooms})

    @staticmethod
    def _room_matches(room: dict[str, Any], room_key: str) -> bool:
        room_id = room.get(CONF_ROOM_ID)
        if room_id is not None and str(room_id) == room_key:
            return True
        return str(room.get("name", "")).strip() == room_key



def _number(reading) -> float | None:
    if reading is None or not reading.available or isinstance(reading.value, str):
        return None
    return reading.value


def _text(reading) -> str | None:
    if reading is None or not reading.available or not isinstance(reading.value, str):
        return None
    return reading.value


def _silence(decision: HomeDecision) -> HomeDecision:
    """Present every advice as none while the integration is switched off."""

    off = Advice(Action.NONE, "disabled")
    rooms = {rid: replace(r, desired=off, active=off) for rid, r in decision.rooms.items()}
    return replace(decision, rooms=rooms, best_room_id=None)
