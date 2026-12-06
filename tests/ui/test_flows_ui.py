"""Walk VentWise's config and options flows in the real Home Assistant frontend.

Each screen must render the catalog's title, description and menu labels in the
language of the instance, and must never leak a raw translation identifier.
"""

from __future__ import annotations

from playwright.sync_api import Page

from tests.ui.dialog import (
    assert_screen,
    catalog,
    click,
    close_dialog,
    ensure_entry,
    open_options,
    pick_entity,
    submit,
    wait_for_text,
)
from tests.ui.ha_bootstrap import Session


def test_the_setup_flow_is_rendered_in_the_instance_language(
    page: Page, session: Session, language: str
) -> None:
    page.goto(f"{session.base_url}/config/integrations/dashboard/add?domain=ventwise")
    page.locator("ha-button[slot=primaryAction]").first.click()  # "configure VentWise?"

    assert_screen(page, language, "config", "units")
    submit(page)

    assert_screen(page, language, "config", "user")
    pick_entity(page, "UI Weather")
    submit(page)

    assert_screen(page, language, "config", "outdoor")
    submit(page)

    assert_screen(page, language, "config", "rooms", menu={"add_room", "finish"})
    click(page, catalog(language)["config"]["step"]["rooms"]["menu_options"]["finish"])
    wait_for_text(page, "VentWise")


OPTION_SCREENS = {
    "units": "units",
    "comfort": "comfort",
    "notifications": "notifications",
    "overrides": "overrides",
    "rooms": "edit_room_select",
}


def test_the_options_flow_is_rendered_in_the_instance_language(
    page: Page, session: Session, language: str
) -> None:
    ensure_entry(session)
    labels = catalog(language)["options"]["step"]["init"]["menu_options"]

    for option, screen in OPTION_SCREENS.items():
        open_options(page, session.base_url)
        assert_screen(page, language, "options", "init", menu=set(OPTION_SCREENS))
        click(page, labels[option])
        assert_screen(page, language, "options", screen)
        close_dialog(page)
