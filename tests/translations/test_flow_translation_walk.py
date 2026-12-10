"""Walk the real flows and require a translation for everything they show."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

if os.name == "nt":
    pytest.skip("Home Assistant's pytest framework requires a Unix runner", allow_module_level=True)

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant

from scripts.check_localization import REQUIRED_LOCALES
from tests.translations.flow_walker import (
    Seen,
    Walk,
    declared_error_and_abort_keys,
    walk_config_flow,
    walk_options_flow,
)

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


@pytest.fixture(autouse=True)
def _no_runtime_setup():
    """The walk checks screens only; creating an entry must not start the runtime."""

    with patch("custom_components.ventwise.async_setup_entry", return_value=True):
        yield

TRANSLATIONS_DIR = Path(__file__).parents[2] / "custom_components" / "ventwise" / "translations"
NL = chr(10)
PLACEHOLDER = re.compile(r"{(\w+)}")


def _catalog(locale: str) -> dict[str, Any]:
    return json.loads((TRANSLATIONS_DIR / f"{locale}.json").read_text(encoding="utf-8"))


def _get(tree: dict[str, Any], *path: str) -> Any:
    node: Any = tree
    for part in path:
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _problems(locale: str, seen: list[Seen]) -> list[str]:
    catalog = _catalog(locale)
    problems: list[str] = []
    placeholders_by_step: dict[tuple[str, str], set[str]] = {}
    for item in seen:
        if item.step_id:
            placeholders_by_step.setdefault((item.flow, item.step_id), set()).update(
                item.placeholders
            )
    checked: set[tuple[str, ...]] = set()

    def require(*path: str) -> Any:
        value = _get(catalog, *path)
        if path not in checked:
            checked.add(path)
            if not isinstance(value, str) or not value.strip():
                problems.append(f"missing {'.'.join(path)}")
        return value

    for item in seen:
        if item.kind == "abort":
            require(item.flow, "abort", str(item.reason))
        for error in item.errors:
            require(item.flow, "error", error)
        if item.kind not in {"form", "menu"} or not item.step_id:
            continue
        base = (item.flow, "step", item.step_id)
        require(*base, "title")
        for form_field in item.fields:
            require(*base, "data", form_field)
        for option in item.menu_options:
            require(*base, "menu_options", option)

    for (flow, step_id), provided in placeholders_by_step.items():
        step = _get(catalog, flow, "step", step_id)
        if not isinstance(step, dict):
            continue
        for text in _strings(step):
            unknown = set(PLACEHOLDER.findall(text)) - provided
            if unknown:
                problems.append(
                    f"{flow}.step.{step_id} uses placeholders the flow never passes: {sorted(unknown)}"
                )
    return sorted(set(problems))


def _strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [text for value in node.values() for text in _strings(value)]
    return []


@pytest.mark.parametrize("locale", REQUIRED_LOCALES)
async def test_every_config_flow_screen_is_translated(hass: HomeAssistant, locale: str) -> None:
    hass.config.language = locale
    walk: Walk = await walk_config_flow(hass)

    assert {item.step_id for item in walk.seen if item.kind == "menu"} == {"rooms"}
    problems = _problems(locale, walk.seen)
    assert not problems, NL.join(problems)


@pytest.mark.parametrize("locale", REQUIRED_LOCALES)
async def test_every_options_flow_screen_is_translated(hass: HomeAssistant, locale: str) -> None:
    hass.config.language = locale
    walk: Walk = await walk_options_flow(hass)

    assert {item.step_id for item in walk.seen if item.kind == "menu"} == {"init", "rooms"}
    problems = _problems(locale, walk.seen)
    assert not problems, NL.join(problems)


@pytest.mark.parametrize("locale", REQUIRED_LOCALES)
def test_every_error_and_abort_the_code_can_raise_is_translated(locale: str) -> None:
    errors, aborts = declared_error_and_abort_keys()
    catalog = _catalog(locale)

    missing = [
        f"{flow}.error.{key}"
        for flow in ("config", "options")
        for key in errors
        if not isinstance(_get(catalog, flow, "error", key), str)
    ] + [
        f"{flow}.abort.{key}"
        for flow, keys in aborts.items()
        for key in keys
        if not isinstance(_get(catalog, flow, "abort", key), str)
    ]
    assert not missing, NL.join(missing)


@pytest.mark.parametrize("locale", REQUIRED_LOCALES)
async def test_no_catalog_step_or_menu_entry_is_dead(hass: HomeAssistant, locale: str) -> None:
    """Every step and menu entry in the catalog must be reachable by a user.

    The walkers drive the real flows, so anything they never show (a removed
    feature, a renamed step) is a dead key that translators would keep paying for.
    """

    hass.config.language = locale
    catalog = _catalog(locale)
    walks = {"config": await walk_config_flow(hass), "options": await walk_options_flow(hass)}
    dead: list[str] = []
    for flow, walk in walks.items():
        steps = {item.step_id for item in walk.seen if item.step_id}
        menu_options = {
            (item.step_id, option)
            for item in walk.seen
            if item.kind == "menu"
            for option in item.menu_options
        }
        for step_id, step in catalog[flow]["step"].items():
            if step_id not in steps:
                dead.append(f"{flow}.step.{step_id}")
                continue
            for group in ("menu_options", "menu_option_descriptions"):
                dead.extend(
                    f"{flow}.step.{step_id}.{group}.{option}"
                    for option in step.get(group, {})
                    if (step_id, option) not in menu_options
                )
    assert not dead, NL.join(sorted(dead))


@pytest.mark.parametrize("locale", REQUIRED_LOCALES)
async def test_room_labels_come_from_the_catalog(hass: HomeAssistant, locale: str) -> None:
    """Saved-room labels and default names use the catalog's word for "room"."""

    from custom_components.ventwise.configuration.configuration_helpers import async_room_label

    hass.config.language = locale
    room = _get(_catalog(locale), "selector", "room_selection", "options", "room")
    assert room
    assert await async_room_label(hass) == room

    walk: Walk = await walk_options_flow(hass)
    labelled = [
        option
        for item in walk.seen
        for option in item.selector_options
        if option not in {"add_room"}
    ]
    assert labelled and all(option.endswith(f"({room})") for option in labelled), labelled
