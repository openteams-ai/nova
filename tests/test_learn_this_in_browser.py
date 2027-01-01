""""Learn this" and "Not now" (#789) in Chrome: by the keyboard, what was typed stays, and the link takes no room from what is pressed."""

import pytest

import test_lessons   # (it puts the recorder's folder on the path)
import setup as world

from chrome_helper import chrome_tab
from live_page import _serving
from nova.hub import Hub
from nova.web.server import App, make_handler

pytestmark = pytest.mark.integration
WIDE, PHONE = (1440, 900), (390, 780)
NAME = "document.querySelector('dialog[open] input[name=name], main input[name=name]')"
LINK = "[...document.querySelectorAll('[data-learn-this]')].pop()"


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")


@pytest.fixture
def centre():
    hub = Hub(None, pack=str(world.PACK))
    world.build(hub, "make-a-space")
    with _serving(make_handler(App(hub, dev=True))) as url:
        yield hub, url


def until(run, what: str):
    return run(f"new Promise((go, no) => {{ const end = Date.now() + 15000, look = () => {{ const x = {what}; if (x) go(x);"
               f" else if (Date.now() > end) no(new Error('never')); else setTimeout(look, 30); }}; look(); }})")


def enter(chrome, tab) -> None:
    for kind in ("keyDown", "keyUp"):
        chrome.call("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "windowsVirtualKeyCode": 13,
                                               **({"text": "\r"} if kind == "keyDown" else {})}, tab)


def away_by_keyboard(run, chrome, tab) -> None:
    run(f"{LINK}.querySelector('button').focus()")
    enter(chrome, tab)
    until(run, "document.activeElement.matches('[data-learn-this]') && document.activeElement.textContent.trim() === 'Put away.'")
    assert run("document.activeElement.querySelector('[role=status]').textContent") == "Put away."


@pytest.mark.parametrize("dialog", [False, True])
def test_not_now_by_the_keyboard_keeps_what_was_typed(centre, dialog):
    hub, url = centre
    start = "/records/Space" if dialog else "/records/Space/new"
    with chrome_tab(url + start, cookie=("nova_as", "david"), window=WIDE) as (chrome, tab, run):
        if dialog:
            until(run, "document.querySelector('main a[data-modal][href=\"/records/Space/new\"]')")
            run("document.querySelector('main a[data-modal][href=\"/records/Space/new\"]').click()")
        until(run, f"{NAME} && ({'document.querySelector(`dialog[open] [data-learn-this]`)' if dialog else 'true'})")
        run(f"{NAME}.value = 'Half typed'")
        away_by_keyboard(run, chrome, tab)
        assert run(f"{NAME}.value") == "Half typed" and run("location.pathname") == start
    assert hub.db.lessons_done.find_one({"_id": "david|-make-a-space"})


@pytest.mark.parametrize("window", [WIDE, PHONE])
def test_the_link_moves_nothing_that_is_pressed(centre, window):
    hub, url = centre
    where = ("JSON.stringify([...document.querySelectorAll('main h1, main form#new input, main form#new button, main .btn')]"
             ".map((x) => { const r = x.getBoundingClientRect(); return [Math.round(r.x), Math.round(r.y)]; }))")
    with chrome_tab(url + "/records/Space/new", cookie=("nova_as", "david"), window=window) as (chrome, tab, run):
        if window == PHONE:
            chrome.call("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 780, "deviceScaleFactor": 1, "mobile": True}, tab)
        until(run, "document.readyState === 'complete' && document.querySelector('main form#new')")
        assert run(f"{LINK} !== undefined")
        with_link = run(where)
        run(f"{LINK}.remove()")
        assert run(where) == with_link
        assert run("document.documentElement.scrollWidth <= window.innerWidth")
