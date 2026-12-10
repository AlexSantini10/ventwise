"""Helpers for reading and driving Home Assistant's data-entry-flow dialog."""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import Page

from tests.ui.ha_bootstrap import Session

TRANSLATIONS = Path(__file__).parents[2] / "custom_components" / "ventwise" / "translations"
NL = chr(10)
# Single-word selector option ids, which RAW_IDENTIFIER cannot recognise. A line
# that is exactly one of them means the selector lacks its translation_key.
RAW_OPTION_IDS = frozenset({"essential", "diagnostic"})
RAW_IDENTIFIER = re.compile(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b")

# Visible text of the open flow dialog, crossing shadow roots.
_DIALOG_TEXT = """() => {
  const out = [];
  const walk = (n) => {
    if (n.nodeType === 3) { const t = n.textContent.trim(); if (t) out.push(t); return; }
    if (n.nodeType !== 1) return;
    if (['style', 'script'].includes(n.tagName.toLowerCase())) return;
    if (n.shadowRoot) n.shadowRoot.childNodes.forEach(walk);
    n.childNodes.forEach(walk);
  };
  const find = (n) => {
    if (n.nodeType !== 1) return null;
    if (n.tagName.toLowerCase() === 'dialog-data-entry-flow') return n;
    for (const c of [...(n.shadowRoot ? n.shadowRoot.childNodes : []), ...n.childNodes]) {
      const hit = find(c); if (hit) return hit;
    }
    return null;
  };
  const root = find(document.body);
  if (root) walk(root);
  return out;
}"""

_CLICK = """(label) => {
  const find = (n) => {
    if (n.nodeType !== 1) return null;
    const tag = n.tagName.toLowerCase();
    if (['ha-button', 'ha-list-item-base', 'ha-list-item', 'mwc-list-item', 'ha-md-list-item', 'ha-select-box'].includes(tag)
        && (n.textContent || '').trim().startsWith(label)) return n;
    for (const c of [...(n.shadowRoot ? n.shadowRoot.childNodes : []), ...n.childNodes]) {
      const hit = find(c); if (hit) return hit;
    }
    return null;
  };
  const dialog = (function f(n) {
    if (n.nodeType !== 1) return null;
    if (n.tagName.toLowerCase() === 'dialog-data-entry-flow') return n;
    for (const c of [...(n.shadowRoot ? n.shadowRoot.childNodes : []), ...n.childNodes]) {
      const hit = f(c); if (hit) return hit;
    }
    return null;
  })(document.body);
  const target = dialog && find(dialog);
  if (!target) return false;
  target.click();
  return true;
}"""


def catalog(language: str) -> dict[str, Any]:
    return json.loads((TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8"))


def dialog_text(page: Page) -> list[str]:
    return page.evaluate(_DIALOG_TEXT)


def wait_for_text(page: Page, text: str, timeout_ms: int = 20_000) -> list[str]:
    """Wait until the dialog shows *text* and return everything it shows."""

    for _ in range(int(timeout_ms / 250)):
        lines = dialog_text(page)
        if any(text in line for line in lines):
            return lines
        page.wait_for_timeout(250)
    raise AssertionError(f"dialog never showed {text!r}; it shows {dialog_text(page)}")


def click(page: Page, label: str) -> None:
    for _ in range(40):
        if page.evaluate(_CLICK, label):
            return
        page.wait_for_timeout(250)
    raise AssertionError(f"no clickable {label!r} in the dialog; it shows {dialog_text(page)}")


def _screen_problems(lines: list[str], step: dict[str, Any], menu: set[str] | None) -> list[str]:
    text = NL.join(lines)
    problems = []
    if step["title"] not in text:
        problems.append(f"title {step['title']!r} missing")
    description = step.get("description", "")
    if description and "{" not in description and description not in text:
        problems.append(f"description {description!r} missing")
    if menu is not None:
        problems += [
            f"menu option {option!r} ({step['menu_options'][option]!r}) missing"
            for option in sorted(menu)
            if step["menu_options"][option] not in text
        ]
    leaked = {
        token
        for line in lines
        for token in RAW_IDENTIFIER.findall(line)
        if token not in description
    }
    leaked |= {line.strip() for line in lines if line.strip() in RAW_OPTION_IDS}
    if leaked:
        problems.append(f"raw identifiers shown: {sorted(leaked)}")
    if "[missing" in text.lower():
        problems.append("a missing-translation marker is shown")
    return problems


def assert_screen(
    page: Page,
    language: str,
    flow: str,
    step_id: str,
    *,
    menu: set[str] | None = None,
    timeout_ms: int = 20_000,
) -> None:
    """The screen shows the catalog's title, description and the *menu* options the flow offers.

    The frontend renders progressively, so the check is retried until it holds.
    """

    step = catalog(language)[flow]["step"][step_id]
    problems: list[str] = ["dialog never opened"]
    for _ in range(int(timeout_ms / 250)):
        lines = dialog_text(page)
        problems = _screen_problems(lines, step, menu) if lines else ["dialog is empty"]
        if not problems:
            return
        page.wait_for_timeout(250)
    raise AssertionError(f"{flow}.{step_id} [{language}]: {problems}; dialog shows {dialog_text(page)}")


def submit(page: Page) -> None:
    """Press the dialog's primary button, whatever the frontend language calls it."""

    page.locator("ha-button[slot=primaryAction], ha-button[appearance=accent]").last.click()


def pick_entity(page: Page, name: str) -> None:
    """Choose an entity in the first entity picker of the dialog by its friendly name."""

    page.locator("ha-entity-picker").first.click()
    # Typing before the search box has focus would trigger global shortcuts
    # (for example "a" opens the voice assistant), so wait for the popup.
    page.wait_for_timeout(1200)
    page.keyboard.type(name)
    page.get_by_text(name, exact=True).first.click()


def open_options(page: Page, base_url: str) -> None:
    """Open VentWise's options flow from its integration page (language independent)."""

    page.goto(f"{base_url}/config/integrations/integration/ventwise")
    page.locator("ha-config-entry-row ha-icon-button[slot=end] ha-button").first.click()


def set_state(session: Session, entity_id: str, state: str, attributes: dict[str, Any]) -> None:
    """Create a sensor state through the REST API so the entity pickers can offer it."""

    request = urllib.request.Request(
        f"{session.base_url}/api/states/{entity_id}",
        data=json.dumps({"state": state, "attributes": attributes}).encode(),
        headers={
            "Authorization": f"Bearer {session.access_token}",
            "Content-Type": "application/json",
        },
    )
    urllib.request.urlopen(request, timeout=20).close()


def close_dialog(page: Page) -> None:
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)


def ensure_entry(session: Session) -> None:
    """Create the integration through the REST flow API unless the setup test did."""

    request = urllib.request.Request(
        f"{session.base_url}/api/config/config_entries/entry?domain=ventwise",
        headers={"Authorization": f"Bearer {session.access_token}"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        if json.loads(response.read()):
            return

    def post(path: str, payload: dict) -> dict:
        request = urllib.request.Request(
            f"{session.base_url}{path}",
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": f"Bearer {session.access_token}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read())

    flow = post("/api/config/config_entries/flow", {"handler": "ventwise"})
    path = f"/api/config/config_entries/flow/{flow['flow_id']}"
    post(path, {"temperature_unit": "°C", "wind_speed_unit": "m/s"})
    post(
        path,
        {
            "outdoor_weather_entity_id": "weather.ui_weather",
            "target_temperature_c": 22,
            "auto_comfort_temperature": False,
            "target_humidity_percent": 50,
            "stability_minutes": 10,
            "notification_device_id": [],
        },
    )
    post(
        path,
        {
            "outdoor_temperature_override": False,
            "outdoor_humidity_override": False,
            "wind_speed_override": False,
        },
    )
    assert post(path, {"next_step_id": "finish"})["type"] == "create_entry"
