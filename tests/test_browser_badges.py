"""The badges in the list of agents, on a desktop and on a phone, light and dark. Markup in a
flag text stays text. Pictures: test-results/shots/."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from agentctl_core.kernel.paths import Paths
from agentctl_core.model.ids import sid
from agentctl_core.testing import browser, web
from playwright.sync_api import expect

from world import TREE, home

pytestmark = pytest.mark.e2e

SHOTS = TREE / "test-results" / "shots"
FIXTURE = ("--fixture", "--seed", "7", "--clock", "manual", "--pair")
HOSTILE = '<img src=x onerror="document.title=1"><b>bold</b>'
TEXT = "idle with uncommitted changes"


def flag(text: str) -> dict:
    return {"rule": "r", "text": text, "since": None, "notify": False, "escalate": False}


@pytest.fixture(scope="module")
def one_browser():
    with browser.shared_browsers():
        yield


@pytest.fixture
def stored(own_home) -> tuple[str, str]:
    """A stored result that flags the first two agents of the made-up fleet, who clash."""
    paths: Paths = home("[plugins.triage]\npass_s = 0\n")
    with web.ServerProcess(*FIXTURE) as server:
        session = web.pair(server.url, server.pair_link)
        one, two = [c["ref"] for c in session.get("/api/fleet").json()["cards"][:2]]
    result = {
        "v": 1,
        "rev": 1,
        "at": 1,
        "flags": {one: [flag(TEXT)], two: [flag(HOSTILE), flag(TEXT)]},
        "partners": {one: [two], two: [one]},
        "clashes": [],
        "errors": [],
    }
    file: Path = paths.plugin_state_dir / "triage" / "flags.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(result))
    return one, two


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", ["desktop", "phone"])
def test_badges(stored, one_browser, size, theme):
    one, two = stored
    viewport = browser.DESKTOP if size == "desktop" else browser.PHONE
    with web.ServerProcess(*FIXTURE) as server:
        with browser.browser_page(viewport=viewport, color_scheme=theme) as page:
            watch = browser.watch_console(page)
            browser.paired_page(server, page)
            flags = page.locator(".badge", has_text="⚑")
            clash = page.locator(".badge", has_text="⚔")
            expect(flags).to_have_count(2)
            expect(clash).to_have_count(2)
            expect(flags.first).to_be_visible()
            expect(clash.first).to_be_visible()
            titles = [flags.nth(i).get_attribute("title") for i in range(2)]
            assert sorted(titles) == sorted([TEXT, f"{HOSTILE}; {TEXT}"])
            several = page.locator(".badge", has_text="⚑2")
            expect(several).to_have_count(1)
            partners = {clash.nth(i).get_attribute("title") for i in range(2)}
            host_one, host_two = one.split("/"), two.split("/")
            assert partners == {
                f"Shares a checkout or branch with {sid(*host)}" for host in (host_one, host_two)
            }
            assert page.locator(".badge img, .badge b").count() == 0
            assert page.title() != "1"
            flags.first.scroll_into_view_if_needed()
            page.evaluate("() => document.fonts.ready")
            SHOTS.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=SHOTS / f"triage-badges-{size}-{theme}.png")
            browser.assert_clean(watch)
        assert "Traceback" not in server.stderr, server.stderr
