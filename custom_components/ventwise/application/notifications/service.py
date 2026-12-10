"""Notification delivery helpers for VentWise."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable, Sequence
from pathlib import Path

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

try:
    from ...ventwise_core import Action, Advice, RoomDecision
except ImportError:  # Local source-tree development uses the standalone package.
    from ventwise_core import Action, Advice, RoomDecision
from ...const import LAB_NOTIFICATION_ENTITY_ID

_LOGGER = logging.getLogger(__name__)
_PERSISTENT_RECOMMENDATION_ID = "ventwise_recommendation"
_PERSISTENT_ON_DEMAND_RECOMMENDATION_ID = "ventwise_on_demand_recommendation"
_PERSISTENT_DELIVERY_FAILURE_ID = "ventwise_notification_delivery_failure"
_PERSISTENT_DIAGNOSTIC_ID = "ventwise_diagnostic"
_LANGUAGE_PREFIXES: tuple[str, ...] = ("en", "it", "es", "fr", "de", "ru", "zh-hans")
_AIR_REASON_TEXTS = {
    "co2_ventilation": "air_co2",
    "humidity_high": "air_humidity_high",
    "humidity_surge": "air_humidity_surge",
}
_NOTIFICATION_CATALOG_DIR = Path(__file__).parents[2] / "translations" / "notifications"
_NOTIFICATION_CATALOG: dict[str, dict[str, str]] = {
    path.stem.lower(): json.loads(path.read_text(encoding="utf-8"))
    for path in _NOTIFICATION_CATALOG_DIR.glob("*.json")
}


def notification_entity_ids_for_device_ids(
    hass,
    device_ids: Sequence[str],
) -> tuple[str, ...]:
    """Resolve configured device IDs to notify entity IDs."""

    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    entity_ids: list[str] = []
    seen: set[str] = set()

    mobile_app_unique_ids: set[str] = set()
    for device_id in device_ids:
        # New configurations persist the notify entity ID itself.  Unlike a
        # device-registry ID, this does not change when the Companion App
        # recreates its device entry.
        if device_id.startswith("notify."):
            if device_id == LAB_NOTIFICATION_ENTITY_ID:
                if device_id not in seen:
                    seen.add(device_id)
                    entity_ids.append(device_id)
                continue
            entry = entity_registry.async_get(device_id)
            if entry is not None and entry.entity_id not in seen:
                seen.add(entry.entity_id)
                entity_ids.append(entry.entity_id)
            continue
        device = device_registry.async_get(device_id)
        if device is None:
            continue
        mobile_app_unique_ids.update(
            str(identifier)
            for domain, identifier in device.identifiers
            if domain == "mobile_app"
        )

    for device_id in device_ids:
        for entry in er.async_entries_for_device(entity_registry, device_id):
            entity_id = entry.entity_id
            if not entity_id or not entity_id.startswith("notify."):
                continue
            if entity_id in seen:
                continue
            seen.add(entity_id)
            entity_ids.append(entity_id)

    # Home Assistant can split or recreate device-registry entries while the
    # Companion App notify entity keeps its stable mobile_app identifier. Match
    # that identifier too, so both previously saved and current device IDs stay
    # valid across such migrations.
    if mobile_app_unique_ids:
        for entry in entity_registry.entities.values():
            entity_id = entry.entity_id
            if (
                not entity_id
                or not entity_id.startswith("notify.")
                or entry.platform != "mobile_app"
                or str(entry.unique_id) not in mobile_app_unique_ids
                or entity_id in seen
            ):
                continue
            seen.add(entity_id)
            entity_ids.append(entity_id)

    if not entity_ids:
        _LOGGER.warning(
            "No notification entities were resolved for %d configured device(s)",
            len(device_ids),
        )
    return tuple(entity_ids)










def home_assistant_notification_id_for_room(room_id: str) -> str:
    """Return a stable persistent-notification ID for one room."""

    return f"{_PERSISTENT_RECOMMENDATION_ID}_{_safe_identifier(room_id, 'room')}"


def build_room_notification_payload(
    room_name: str,
    decision: RoomDecision,
    *,
    ventilate_minutes: int,
    language: str | None = None,
    advice: Advice | None = None,
) -> tuple[str, str]:
    """Build a notification title and body for one room's advice.

    ``advice`` selects the section: the active comfort advice by default, or
    the air-quality advice when the caller passes ``decision.air``.
    """

    advice = advice or decision.active
    return (
        _notification_action_title(advice.action.value, language),
        build_advice_explanation(
            decision,
            ventilate_minutes=ventilate_minutes,
            language=language,
            room_name=room_name,
            advice=advice,
        ),
    )


def build_on_demand_notification_payload(
    title_room: tuple[str, RoomDecision] | None,
    *,
    ventilate_minutes: int,
    blocked_by: str | None = None,
    language: str | None = None,
) -> tuple[str, str]:
    """Build an informational payload for a user-requested recommendation."""

    title = _notification_texts(language)["on_demand_title"]
    if title_room is None:
        return title, build_recommendation_status(blocked_by=blocked_by, language=language)
    _, message = build_room_notification_payload(
        title_room[0], title_room[1], ventilate_minutes=ventilate_minutes, language=language
    )
    return title, message


def build_advice_explanation(
    decision: RoomDecision,
    *,
    ventilate_minutes: int,
    language: str | None = None,
    room_name: str | None = None,
    advice: Advice | None = None,
) -> str:
    """Explain one advice of a room in the user's language (comfort by default)."""

    texts = _notification_texts(language)
    advice = advice or decision.active
    prefix = f"VentWise · {room_name}: " if room_name else ""
    reason = advice.reason
    if advice.action is Action.NONE:
        return f"{prefix}{texts['none']}"
    if reason == "airing_complete":
        return f"{prefix}{texts['airing_complete']}"
    if reason in {"severe_weather", "unsafe_wind"}:
        return f"{prefix}{texts['safety_close']}"
    if reason.startswith("forecast_"):
        return f"{prefix}{texts['forecast_reason']}"
    air_key = _AIR_REASON_TEXTS.get(reason)
    if air_key is not None:
        return f"{prefix}{texts[air_key].format(minutes=ventilate_minutes)}"
    if advice.action is Action.VENTILATE:
        return f"{prefix}{_ventilation_reason(language, ventilate_minutes)}"
    metrics = decision.metrics
    if None not in (metrics.indoor_perceived_c, metrics.outdoor_perceived_c, metrics.target_perceived_c):
        indoor = abs(metrics.indoor_perceived_c - metrics.target_perceived_c)
        outdoor = abs(metrics.outdoor_perceived_c - metrics.target_perceived_c)
        if advice.action is Action.OPEN and outdoor < indoor - 0.05:
            return f"{prefix}{texts['open_reason'].format(delta=indoor - outdoor)}"
        if advice.action is Action.CLOSE and indoor < outdoor - 0.05:
            return f"{prefix}{texts['close_reason'].format(delta=outdoor - indoor)}"
    return f"{prefix}{texts[advice.action.value].capitalize()}"


def home_assistant_on_demand_notification_id() -> str:
    """Return the stable ID for the latest on-demand recommendation."""

    return _PERSISTENT_ON_DEMAND_RECOMMENDATION_ID


def home_assistant_delivery_failure_id_for_target(target: str | None) -> str:
    """Return the persistent-notification ID for a delivery failure target."""

    if target is None:
        return f"{_PERSISTENT_DELIVERY_FAILURE_ID}_general"
    return f"{_PERSISTENT_DELIVERY_FAILURE_ID}_{_safe_identifier(target, 'target')}"


def home_assistant_diagnostic_notification_id(issue: str) -> str:
    """Return the stable persistent-notification ID for a diagnostic issue."""

    return f"{_PERSISTENT_DIAGNOSTIC_ID}_{_safe_identifier(issue, 'issue')}"


def build_diagnostic_notification_payload(
    issue: str,
    *,
    language: str | None = None,
) -> tuple[str, str]:
    """Build localised persistent-notification content for a diagnostic issue."""

    texts = _notification_texts(language)
    key = issue if issue in {"unavailable_data", "no_enabled_rooms"} else "unavailable_data"
    return texts[f"diagnostic_{key}_title"], texts[f"diagnostic_{key}_message"]




def build_recommendation_status(
    *,
    blocked_by: str | None,
    language: str | None = None,
) -> str:
    """Explain why no actionable recommendation is currently available."""

    texts = _notification_texts(language)
    if blocked_by in {"quiet_hours", "cooldown", "stability", "unavailable", "disabled"}:
        return texts[f"status_{blocked_by}"]
    return texts["none"]


async def async_send_notification(
    hass,
    entity_ids: Iterable[str],
    *,
    title: str,
    message: str,
    device_ids: Sequence[str] | None = None,
    send_to_home_assistant: bool = False,
    home_assistant_notification_id: str = _PERSISTENT_RECOMMENDATION_ID,
) -> bool:
    """Deliver a recommendation to selected devices and/or Home Assistant."""

    targets = list(dict.fromkeys(entity_ids))
    texts = _notification_texts(getattr(getattr(hass, "config", None), "language", None))
    try:
        if not targets and not send_to_home_assistant:
            raise RuntimeError("No notification entities resolved for configured devices")

        delivered_targets: list[str] = []
        failed_targets: list[str] = []
        for entity_id in targets:
            try:
                if entity_id == LAB_NOTIFICATION_ENTITY_ID:
                    await _async_create_persistent_notification(
                        hass,
                        title=title,
                        message=message,
                        notification_id=home_assistant_notification_id,
                    )
                    delivered_targets.append(entity_id)
                    continue
                service_data: dict[str, object] = {"title": title, "message": message}
                await hass.services.async_call(
                    "notify",
                    "send_message",
                    service_data,
                    target={"entity_id": entity_id},
                    blocking=True,
                )
                delivered_targets.append(entity_id)
            except Exception:
                failed_targets.append(entity_id)
                _LOGGER.exception("Failed to deliver a VentWise notification")

        home_assistant_delivered = False
        if send_to_home_assistant:
            home_assistant_delivered = await _async_create_persistent_notification(
                hass,
                title=title,
                message=message,
                notification_id=home_assistant_notification_id,
            )

        if failed_targets:
            for failed_target in failed_targets:
                await _async_create_persistent_notification(
                    hass,
                    title=texts["failed_title"],
                    message=(
                        f"{title}: {message}\n\n"
                        f"{texts['failed_targets']}: {failed_target}"
                    ),
                    notification_id=home_assistant_delivery_failure_id_for_target(
                        failed_target
                    ),
                )
        return bool(delivered_targets) or home_assistant_delivered
    except Exception:
        _LOGGER.exception("VentWise notification delivery failed")
        await _async_create_persistent_notification(
            hass,
            title=texts["failed_title"],
            message=f"{title}: {message}",
            notification_id=home_assistant_delivery_failure_id_for_target(None),
        )
        return False


async def _async_create_persistent_notification(
    hass,
    *,
    title: str,
    message: str,
    notification_id: str,
) -> bool:
    """Create or update the latest VentWise persistent notification."""

    try:
        await hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "title": title,
                "message": message,
                "notification_id": notification_id,
            },
            blocking=True,
        )
        return True
    except Exception:
        _LOGGER.exception("Failed to create VentWise persistent notification")
        return False


async def async_create_persistent_notification(
    hass,
    *,
    title: str,
    message: str,
    notification_id: str,
) -> bool:
    """Create or update a persistent notification without propagating service failures."""

    return await _async_create_persistent_notification(
        hass,
        title=title,
        message=message,
        notification_id=notification_id,
    )


async def async_dismiss_persistent_notification(hass, notification_id: str) -> bool:
    """Dismiss a persistent notification, returning whether Home Assistant accepted it."""

    try:
        await hass.services.async_call(
            "persistent_notification",
            "dismiss",
            {"notification_id": notification_id},
            blocking=True,
        )
        return True
    except Exception:
        _LOGGER.exception("Failed to dismiss VentWise persistent notification")
        return False


def _notification_texts(language: str | None) -> dict[str, str]:
    """Return localized notification text snippets."""

    language_key = _normalize_language_key(language)
    return _NOTIFICATION_CATALOG.get(language_key, _NOTIFICATION_CATALOG["en"])


def _notification_action_title(action: str, language: str | None) -> str:
    """Return the action text formatted as a notification title."""

    if action == "ventilate":
        return _notification_texts(language)["action_ventilate"]
    texts = _notification_texts(language)
    return texts.get(action, texts["none"]).rstrip(".。 ").capitalize()


def _normalize_language_key(language: str | None) -> str:
    """Normalize a Home Assistant language code to a supported prefix."""

    normalized = (language or "en").strip().lower().replace("_", "-")
    for prefix in _LANGUAGE_PREFIXES:
        if normalized.startswith(prefix):
            return prefix
    return "en"


def _safe_identifier(value: str, fallback: str) -> str:
    """Convert a user or entity identifier into a stable notification suffix."""

    return re.sub(r"[^a-z0-9_-]+", "_", value.lower()).strip("_") or fallback


def _ventilation_reason(language: str | None, minutes: int) -> str:
    """Return the localized bounded-duration ventilation guidance."""

    return _notification_texts(language)["ventilation_reason"].format(minutes=minutes)




