"""Browser fixtures: one onboarded, throw-away Home Assistant per language.

The host runner (``scripts/run_ui_tests.py``) starts the containers and passes
their URLs in ``VENTWISE_UI_HOSTS`` as ``language=url`` pairs.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import Browser, Page, sync_playwright  # noqa: E402

from tests.ui.ha_bootstrap import Session, onboard  # noqa: E402


def _hosts() -> dict[str, str]:
    raw = os.environ.get("VENTWISE_UI_HOSTS", "")
    return dict(pair.split("=", 1) for pair in raw.split(",") if "=" in pair)


HOSTS = _hosts()


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "language" in metafunc.fixturenames:
        metafunc.parametrize("language", sorted(HOSTS) or [pytest.param("", marks=pytest.mark.skip(
            reason="VENTWISE_UI_HOSTS is not set; run python scripts/run_tests.py --layer ui"
        ))])


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture(scope="session")
def sessions() -> dict[str, Session]:
    """Onboard each language's instance once per worker."""

    return {}


@pytest.fixture
def session(language: str, sessions: dict[str, Session]) -> Session:
    if language not in sessions:
        sessions[language] = onboard(HOSTS[language], language)
    return sessions[language]


@pytest.fixture
def page(browser: Browser, session: Session, language: str) -> Iterator[Page]:
    context = browser.new_context(
        viewport={"width": 1280, "height": 1100},
        locale=language if language != "zh-Hans" else "zh-CN",
    )
    context.add_init_script(
        "localStorage.setItem('hassTokens', %s);"
        "localStorage.setItem('selectedLanguage', %s);"
        % (json.dumps(session.frontend_tokens()), json.dumps(json.dumps(language)))
    )
    context.set_default_timeout(30_000)
    page = context.new_page()
    yield page
    context.close()


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Keep every test of one language on one xdist worker.

    Each instance can be onboarded exactly once, so its session must live in a
    single worker; separate languages still run in parallel. The marker must exist
    before xdist folds it into the node id, hence ``tryfirst``.
    """

    for item in items:
        language = getattr(getattr(item, "callspec", None), "params", {}).get("language")
        if language:
            item.add_marker(pytest.mark.xdist_group(name=language))
