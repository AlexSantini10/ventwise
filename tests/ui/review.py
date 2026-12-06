"""Capture every VentWise flow screen for visual review (not a pass/fail test).

``capture <language>`` walks the setup and options flows of one Home Assistant
and saves a screenshot per screen. ``sheets`` then puts the same screen in all
languages side by side, so a reviewer can compare them at a glance. Run through
``python scripts/run_ui_tests.py review``; screenshots land in
``.test-artifacts/ui-review/``.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from tests.ui.conftest import HOSTS
from tests.ui.dialog import (
    catalog,
    click,
    close_dialog,
    dialog_text,
    ensure_entry,
    open_options,
    pick_entity,
    set_state,
    submit,
    wait_for_text,
)
from tests.ui.ha_bootstrap import onboard

OUT = Path("/artifacts/ui-review")
VIEWPORT = {"width": 1100, "height": 1150}
OPTION_SCREENS = ("units", "comfort", "notifications", "overrides", "rooms")


def _shot(page: Page, language: str, name: str) -> None:
    page.wait_for_timeout(700)  # let the frontend finish its progressive render
    target = OUT / language
    target.mkdir(parents=True, exist_ok=True)
    # A flow dialog is a fixed-width column centred in the viewport; cropping to
    # it keeps its text legible in the side-by-side sheets. Other pages are whole.
    clip = None
    if page.locator("ha-dialog[open]").count():
        clip = {"x": (VIEWPORT["width"] - 620) / 2, "y": 0, "width": 620, "height": VIEWPORT["height"]}
    page.screenshot(path=str(target / f"{name}.png"), clip=clip)
    (target / f"{name}.txt").write_text("\n".join(dialog_text(page)), encoding="utf-8")


def capture(language: str) -> None:
    session = onboard(HOSTS[language], language)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport=VIEWPORT)
        import json

        context.add_init_script(
            "localStorage.setItem('hassTokens', %s);localStorage.setItem('selectedLanguage', %s);"
            % (json.dumps(session.frontend_tokens()), json.dumps(json.dumps(language)))
        )
        context.set_default_timeout(30_000)
        page = context.new_page()
        steps = catalog(language)["config"]["step"]

        page.goto(f"{session.base_url}/config/integrations/dashboard/add?domain=ventwise")
        page.locator("ha-button[slot=primaryAction]").first.click()
        wait_for_text(page, steps["units"]["title"])
        _shot(page, language, "01-setup-units")
        submit(page)
        wait_for_text(page, steps["user"]["title"])
        _shot(page, language, "02-setup-user")
        pick_entity(page, "UI Weather")
        submit(page)
        wait_for_text(page, steps["outdoor"]["title"])
        _shot(page, language, "03-setup-outdoor")
        submit(page)
        wait_for_text(page, steps["rooms"]["title"])
        _shot(page, language, "04-setup-rooms-menu")
        click(page, steps["rooms"]["menu_options"]["finish"])
        page.wait_for_timeout(1500)
        _shot(page, language, "05-setup-done")
        close_dialog(page)

        ensure_entry(session)
        labels = catalog(language)["options"]["step"]["init"]["menu_options"]
        titles = catalog(language)["options"]["step"]
        screens = {
            "units": "units",
            "comfort": "comfort",
            "notifications": "notifications",
            "overrides": "overrides",
            "rooms": "edit_room_select",
        }
        open_options(page, session.base_url)
        wait_for_text(page, titles["init"]["title"])
        _shot(page, language, "10-options-menu")
        close_dialog(page)
        for index, option in enumerate(OPTION_SCREENS, start=11):
            open_options(page, session.base_url)
            wait_for_text(page, titles["init"]["title"])
            click(page, labels[option])
            wait_for_text(page, titles[screens[option]]["title"])
            _shot(page, language, f"{index}-options-{option}")
            close_dialog(page)

        # The unit-confirmation screen only appears once a room has sensors.
        set_state(session, "sensor.review_temperature", "21.5", {
            "friendly_name": "Review temperature",
            "unit_of_measurement": "°C",
            "device_class": "temperature",
        })
        open_options(page, session.base_url)
        wait_for_text(page, titles["init"]["title"])
        click(page, labels["rooms"])
        wait_for_text(page, titles["edit_room_select"]["title"])
        submit(page)  # the only option is "add room"
        wait_for_text(page, titles["add_room"]["title"])
        _shot(page, language, "16-options-add-room")
        pick_entity(page, "Review temperature")
        submit(page)
        wait_for_text(page, titles["room_units"]["title"])
        _shot(page, language, "17-options-room-units")
        close_dialog(page)

        page.goto(f"{session.base_url}/config/integrations/integration/ventwise")
        page.wait_for_timeout(2500)
        _shot(page, language, "20-integration-page")
        browser.close()


def sheets() -> None:
    """One image per screen with every language side by side."""

    languages = sorted(path.name for path in OUT.iterdir() if path.is_dir())
    names = sorted({png.stem for lang in languages for png in (OUT / lang).glob("*.png")})
    (OUT / "sheets").mkdir(exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1960, "height": 1000})
        for name in names:
            cells = []
            for language in languages:
                path = OUT / language / f"{name}.png"
                if not path.exists():
                    continue
                data = base64.b64encode(path.read_bytes()).decode()
                cells.append(
                    f"<figure style='margin:0'><figcaption style='font:700 18px sans-serif'>"
                    f"{language}</figcaption><img style='max-width:620px;border:1px solid #888' "
                    f"src='data:image/png;base64,{data}'></figure>"
                )
            page.set_content(
                "<body style='margin:12px;background:#fff'>"
                f"<h2 style='font-family:sans-serif'>{name}</h2>"
                f"<div style='display:flex;flex-wrap:wrap;gap:12px'>{''.join(cells)}</div></body>"
            )
            page.screenshot(path=str(OUT / "sheets" / f"{name}.png"), full_page=True)
        browser.close()
    index = "\n".join(f"- sheets/{name}.png" for name in names)
    (OUT / "INDEX.md").write_text(f"# UI review sheets\n\n{index}\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "capture":
        capture(sys.argv[2])
    else:
        sheets()
