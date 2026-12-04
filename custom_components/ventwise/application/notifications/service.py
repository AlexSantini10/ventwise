"""Home Assistant notification channel resolution and rendering."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable, Sequence
from pathlib import Path

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from ventwise_core.domain.physical_contracts import RecommendationKind
from ventwise_core.engine.rule_engine import RoomDecision

from ...const import LAB_NOTIFICATION_ENTITY_ID

_LOGGER = logging.getLogger(__name__)
_CATALOG_DIR = Path(__file__).parents[2] / "translations" / "notifications"
_CATALOGS = {path.stem.lower(): json.loads(path.read_text(encoding="utf-8")) for path in _CATALOG_DIR.glob("*.json")}
_LANGUAGES = ("en", "it", "es", "fr", "de", "ru", "zh-hans")


def notification_entity_ids_for_device_ids(hass, device_ids: Sequence[str]) -> tuple[str, ...]:
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    result: list[str] = []
    seen: set[str] = set()
    mobile_ids: set[str] = set()
    for configured in device_ids:
        if configured.startswith("notify."):
            if configured == LAB_NOTIFICATION_ENTITY_ID:
                result.append(configured)
                seen.add(configured)
                continue
            entry = entity_registry.async_get(configured)
            if entry is not None and entry.entity_id not in seen:
                result.append(entry.entity_id)
                seen.add(entry.entity_id)
            continue
        device = device_registry.async_get(configured)
        if device is not None:
            mobile_ids.update(str(identifier) for domain, identifier in device.identifiers if domain == "mobile_app")
        for entry in er.async_entries_for_device(entity_registry, configured):
            if entry.entity_id.startswith("notify.") and entry.entity_id not in seen:
                result.append(entry.entity_id)
                seen.add(entry.entity_id)
    if mobile_ids:
        for entry in entity_registry.entities.values():
            if entry.platform == "mobile_app" and str(entry.unique_id) in mobile_ids and entry.entity_id.startswith("notify.") and entry.entity_id not in seen:
                result.append(entry.entity_id)
                seen.add(entry.entity_id)
    return tuple(result)


def build_core_recommendation_payload(decision: RoomDecision, room_name: str, *, language: str | None = None) -> tuple[str, str]:
    texts = _texts(language)
    title = texts.get(decision.action.value, texts["none"])
    title = title.rstrip(". ").capitalize()
    reason = texts.get(
        f"reason_{decision.reason_code}",
        texts.get(f"reason_{decision.action.value}", texts["reason_default"]),
    )
    return title, f"VentWise · {room_name}: {reason}"


def home_assistant_notification_id_for_decision(decision: RoomDecision) -> str:
    safe = re.sub(r"[^a-z0-9_-]+", "_", decision.room_id.lower()).strip("_") or "room"
    return f"ventwise_recommendation_{safe}"


async def async_send_notification(
    hass,
    entity_ids: Iterable[str],
    *,
    title: str,
    message: str,
    device_ids: Sequence[str] | None = None,
    send_to_home_assistant: bool = False,
    home_assistant_notification_id: str = "ventwise_recommendation",
) -> bool:
    targets = list(dict.fromkeys(entity_ids))
    delivered = False
    failed: list[str] = []
    for entity_id in targets:
        try:
            if entity_id == LAB_NOTIFICATION_ENTITY_ID:
                await _persistent(hass, title, message, home_assistant_notification_id)
            else:
                await hass.services.async_call("notify", "send_message", {"title": title, "message": message},
                    target={"entity_id": entity_id}, blocking=True)
            delivered = True
        except Exception:
            failed.append(entity_id)
            _LOGGER.exception("VentWise notification delivery failed for a configured channel")
    if send_to_home_assistant:
        delivered = await _persistent(hass, title, message, home_assistant_notification_id) or delivered
    for target in failed:
        await _persistent(hass, title=_texts(getattr(getattr(hass, "config", None), "language", None))["failed_title"],
            message=f"{title}: {message}\n\n{target}", notification_id=f"ventwise_delivery_failure_{_safe(target)}")
    if not delivered and not targets and not send_to_home_assistant:
        _LOGGER.warning("VentWise has no available notification channel")
    return delivered


async def _persistent(hass, title: str, message: str, notification_id: str) -> bool:
    try:
        await hass.services.async_call("persistent_notification", "create", {
            "title": title, "message": message, "notification_id": notification_id,
        }, blocking=True)
        return True
    except Exception:
        _LOGGER.exception("VentWise could not create a persistent notification")
        return False


def _texts(language: str | None) -> dict[str, str]:
    normalized = (language or "en").lower().replace("_", "-")
    key = next((item for item in _LANGUAGES if normalized.startswith(item)), "en")
    return _CATALOGS.get(key, _CATALOGS["en"])


def _safe(value: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "_", value.lower()).strip("_") or "target"
