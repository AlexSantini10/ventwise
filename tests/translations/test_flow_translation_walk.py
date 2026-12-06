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
