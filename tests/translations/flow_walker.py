"""Walk the real VentWise config and options flows and record what they show.

The walker drives Home Assistant's own flow managers, so every ``step_id``,
menu, error and abort that a user could see is recorded exactly as the frontend
would receive it. Translation tests then resolve those results against the
catalogs; nothing here duplicates the flow structure by hand except the inputs
needed to move forward.
"""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant

from custom_components.ventwise.const import (
    CONF_OUTDOOR_HUMIDITY_OVERRIDE,
    CONF_OUTDOOR_TEMPERATURE_OVERRIDE,
    CONF_OUTDOOR_WEATHER_ENTITY_ID,
    CONF_ROOM_ENABLED,
    CONF_ROOM_HUMIDITY_ENTITY_ID,
    CONF_ROOM_NAME,
    CONF_ROOM_REMOVE_CONFIRMATION,
    CONF_ROOM_SELECTION,
    CONF_ROOM_TEMPERATURE_ENTITY_ID,
    CONF_WIND_SPEED_OVERRIDE,
    DOMAIN,
)

COMPONENT_DIR = Path(__file__).parents[2] / "custom_components" / "ventwise"
FLOW_SOURCES = (
    COMPONENT_DIR / "config_flow.py",
    COMPONENT_DIR / "configuration" / "options_flow.py",
    COMPONENT_DIR / "configuration" / "configuration_helpers.py",
)


@dataclass(frozen=True)
class Seen:
    """One flow result as the frontend receives it."""

    flow: str  # "config" or "options"
    kind: str  # "form", "menu", "abort" or "create_entry"
    step_id: str | None
    fields: tuple[str, ...] = ()
    menu_options: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    placeholders: frozenset[str] = frozenset()
    reason: str | None = None
    selector_options: tuple[str, ...] = ()


def _selector_option_values(schema: Any, field: str) -> list[str]:
    """Option values of the selector named *field*, empty when the screen has none."""

    for key, value in getattr(schema, "schema", {}).items():
        if str(getattr(key, "schema", key)) == field:
            return [_option_value(option) for option in value.config["options"]]
    return []


@dataclass
class Walk:
    """Everything recorded while walking one flow family."""

    seen: list[Seen] = field(default_factory=list)

    def record(self, flow: str, result: dict[str, Any]) -> dict[str, Any]:
        kind = str(result["type"])
        schema = result.get("data_schema")
        fields = (
            tuple(str(getattr(key, "schema", key)) for key in getattr(schema, "schema", {}))
            if kind == "form"
            else ()
        )
        self.seen.append(
            Seen(
                flow=flow,
                kind=kind,
                step_id=result.get("step_id"),
                fields=fields,
                menu_options=tuple(result.get("menu_options") or ()),
                errors=tuple(sorted((result.get("errors") or {}).values())),
                placeholders=frozenset(result.get("description_placeholders") or ()),
                reason=result.get("reason"),
                selector_options=tuple(_selector_option_values(schema, "room_selection")),
            )
        )
        return result


def declared_error_and_abort_keys() -> tuple[frozenset[str], dict[str, frozenset[str]]]:
    """Statically collect every error key and per-flow abort reason the code can emit.

    Walking cannot reach every validation failure, so the sources are scanned
    for the literals that become ``error`` and ``abort`` translation keys.
    Errors are shared by both flows; abort reasons belong to one flow each.
    """

    errors: set[str] = {"invalid_input"}
    aborts: dict[str, set[str]] = {"config": set(), "options": set()}
    for path in FLOW_SOURCES:
        flow = {"config_flow.py": "config", "options_flow.py": "options"}.get(path.name)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if flow and name == "async_abort":
                    for keyword in node.keywords:
                        if keyword.arg == "reason" and isinstance(keyword.value, ast.Constant):
                            aborts[flow].add(str(keyword.value.value))
                if flow and name == "_abort_if_unique_id_configured":
                    aborts[flow].add("already_configured")
                if name == "ConfigValidationError" and len(node.args) > 1:
                    if isinstance(node.args[1], ast.Constant):
                        errors.add(str(node.args[1].value))
            if (
                isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
                and any(
                    isinstance(target, ast.Subscript)
                    and getattr(target.value, "id", "") == "errors"
                    for target in node.targets
                )
            ):
                errors.add(node.value.value)
    return frozenset(errors), {flow: frozenset(keys) for flow, keys in aborts.items()}


def seed_states(hass: HomeAssistant) -> None:
    """Create the entities the flows offer in their selectors."""

    hass.states.async_set(
        "weather.ventwise_walk",
        "sunny",
        {"temperature": 20.0, "humidity": 45.0, "wind_speed": 1.0},
    )
    hass.states.async_set("sensor.ventwise_walk_temperature", "21")
    hass.states.async_set("sensor.ventwise_walk_humidity", "50")
    hass.states.async_set("sensor.ventwise_walk_outdoor_temperature", "12")
    hass.states.async_set("sensor.ventwise_walk_outdoor_humidity", "60")
    hass.states.async_set("sensor.ventwise_walk_wind", "3")


def complete(schema: Any, given: dict[str, Any]) -> dict[str, Any]:
    """Fill required choice fields (such as unit selectors) with their first option."""

    data = dict(given)
    selectors = {str(getattr(key, "schema", key)): value for key, value in schema.schema.items()}
    for _ in range(len(selectors) + 1):
        try:
            schema(data)
            return data
        except Exception as err:  # voluptuous and probatio both expose .path
            path = getattr(err, "path", None)
            name = str(path[0]) if path else ""
            options = getattr(getattr(selectors.get(name), "config", None), "get", lambda *_: None)(
                "options"
            )
            if name in data or not options:
                raise
            first = options[0]
            data[name] = first["value"] if isinstance(first, dict) else first
    raise AssertionError(f"could not complete {given}")


class Driver:
    """Drive one flow manager, recording every result and completing forms."""

    def __init__(self, manager: Any, walk: Walk, flow: str) -> None:
        self.manager, self.walk, self.flow = manager, walk, flow
        self.flow_id = ""
        self.last: dict[str, Any] = {}

    async def start(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.last = self.walk.record(self.flow, await self.manager.async_init(*args, **kwargs))
        self.flow_id = self.last["flow_id"]
        return self.last

    async def send(self, **given: Any) -> dict[str, Any]:
        schema = self.last.get("data_schema")
        data = complete(schema, given) if schema is not None else given
        self.last = self.walk.record(
            self.flow, await self.manager.async_configure(self.flow_id, data)
        )
        if os.environ.get("WALK_DEBUG"):
            print("WALK", self.flow, given, "->", self.walk.seen[-1])
        return self.last


async def walk_config_flow(hass: HomeAssistant) -> Walk:
    """Walk setup: every menu option, room add/edit/remove and the abort path."""

    walk = Walk()
    seed_states(hass)
    flow = Driver(hass.config_entries.flow, walk, "config")
    await flow.start(DOMAIN, context={"source": SOURCE_USER})  # units
    await flow.send()  # -> user
    await flow.send(**{CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.ventwise_walk"})  # -> outdoor
    await flow.send(
        **{
            CONF_OUTDOOR_TEMPERATURE_OVERRIDE: True,
            CONF_OUTDOOR_HUMIDITY_OVERRIDE: True,
            CONF_WIND_SPEED_OVERRIDE: True,
        }
    )  # -> outdoor_overrides
    await flow.send()  # invalid: no sensors chosen -> error screen
    await flow.send(
        **{
            "outdoor_temperature_entity_id": "sensor.ventwise_walk_outdoor_temperature",
            "outdoor_humidity_entity_id": "sensor.ventwise_walk_outdoor_humidity",
            "wind_speed_entity_id": "sensor.ventwise_walk_wind",
        }
    )  # -> rooms menu (no rooms yet)
    await flow.send(next_step_id="add_room")
    await flow.send(
        **{
            CONF_ROOM_ENABLED: True,
            CONF_ROOM_NAME: "Walk room",
            CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.ventwise_walk_temperature",
            CONF_ROOM_HUMIDITY_ENTITY_ID: "sensor.ventwise_walk_humidity",
        }
    )  # -> room_units
    await flow.send()  # -> rooms menu with one room
    await flow.send(next_step_id="edit_room")
    await flow.send(**{CONF_ROOM_SELECTION: _first_option(flow.last)})
    await flow.send()  # edit form -> room_units
    await flow.send()  # -> rooms menu
    await flow.send(next_step_id="remove_room")
    await flow.send(**{CONF_ROOM_SELECTION: _first_option(flow.last)})
    await flow.send(**{CONF_ROOM_REMOVE_CONFIRMATION: False})
    result = await flow.send(next_step_id="finish")
    assert result["type"] == "create_entry", result

    # A second setup attempt exercises the single-instance abort.
    again = Driver(hass.config_entries.flow, walk, "config")
    await again.start(DOMAIN, context={"source": SOURCE_USER})
    await again.send()
    result = await again.send(**{CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.ventwise_walk"})
    assert result["type"] == "abort", result
    return walk


def _first_option(result: dict[str, Any]) -> str:
    assert result["type"] == "form", result
    selector = next(iter(result["data_schema"].schema.values()))
    return _option_value(selector.config["options"][0])


def _option_value(option: Any) -> str:
    """Selector options are plain strings or ``{"value", "label"}`` mappings."""

    return str(option["value"] if isinstance(option, dict) else option)


async def walk_options_flow(hass: HomeAssistant) -> Walk:
    """Walk every options-flow branch against a configured entry with one room."""

    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.ventwise.const import CONF_ROOMS

    seed_states(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=8,
        unique_id=DOMAIN,
        data={},
        options={
            CONF_OUTDOOR_WEATHER_ENTITY_ID: "weather.ventwise_walk",
            CONF_ROOMS: [
                {
                    CONF_ROOM_ENABLED: True,
                    CONF_ROOM_NAME: "Walk room",
                    CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.ventwise_walk_temperature",
                    CONF_ROOM_HUMIDITY_ENTITY_ID: "sensor.ventwise_walk_humidity",
                }
            ],
        },
    )
    entry.add_to_hass(hass)
    walk = Walk()

    async def start() -> Driver:
        flow = Driver(hass.config_entries.options, walk, "options")
        result = await flow.start(entry.entry_id)
        assert result["type"] == "menu", result
        return flow

    for option in ("units", "comfort", "notifications", "overrides"):
        flow = await start()
        result = await flow.send(next_step_id=option)
        assert result["type"] == "form", result
        result = await flow.send()
        assert result["type"] == "create_entry", result

    for action in ("edit_room", "remove_room"):
        flow = await start()
        await flow.send(next_step_id="rooms")
        await flow.send(**{CONF_ROOM_SELECTION: _first_option(flow.last)})
        assert flow.last["type"] == "menu", flow.last
        await flow.send(next_step_id=action)
        if action == "edit_room":
            await flow.send()  # edit form -> room_units
            await flow.send()
        else:
            await flow.send(**{CONF_ROOM_REMOVE_CONFIRMATION: False})
        assert flow.last["type"] in {"menu", "create_entry"}, flow.last

    flow = await start()
    await flow.send(next_step_id="rooms")
    selector = next(iter(flow.last["data_schema"].schema.values()))
    await flow.send(**{CONF_ROOM_SELECTION: _option_value(selector.config["options"][-1])})
    await flow.send(
        **{
            CONF_ROOM_ENABLED: True,
            CONF_ROOM_NAME: "Second walk room",
            CONF_ROOM_TEMPERATURE_ENTITY_ID: "sensor.ventwise_walk_temperature",
        }
    )
    result = await flow.send()
    assert result["type"] == "create_entry", result
    return walk

