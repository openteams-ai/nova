"""The part "Set up Nova" in headless Chrome (#789): on a phone its steps stand one under another, on a wide window side by side, the keyboard
alone reaches every lesson of it, and it reads the same where motion is turned down."""
import contextlib

import pytest

import test_lessons   # noqa: F401  (it puts the recorder's folder on the path)
import setup as world
from chrome_helper import chrome_tab
from lesson_play import KEYS, taking
from live_page import _serving

from nova import learn
from nova.hub import Hub
from nova.web.server import App, make_handler

from test_lessons_setup import few, secret  # noqa: F401  (fixtures)

pytestmark = pytest.mark.integration

WIDE, PHONE = (1440, 900), (390, 844)
STEPS = "[...document.querySelectorAll('.flow-head')].map((h) => { const r = h.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top)]; })"
ACROSS = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


@pytest.fixture
def hub(secret):
    centre = Hub(None, pack=str(world.PACK))
    world.build(centre, "all")
    return centre


def opened(hub, path: str, window, who: str = "david"):
    """A context with ``(chrome, tab, run)`` on the page at ``path``."""
    @contextlib.contextmanager
    def on():
        with _serving(make_handler(App(hub, dev=True))) as url, chrome_tab(url + path, cookie=("nova_as", who), window=window) as got:
            yield got
    return on()


@pytest.mark.parametrize("path", ["/learn", "/learn/setup"])
def test_on_a_phone_the_steps_stand_one_under_another(hub, few, path):
    with opened(hub, path, PHONE) as (_, _, run):
        steps = run(STEPS)
        assert len(steps) == 5
        assert len({x for x, _ in steps}) == 1 and [y for _, y in steps] == sorted({y for _, y in steps})
        assert run(ACROSS) <= 0


@pytest.mark.parametrize("path", ["/learn", "/learn/setup"])
def test_on_a_wide_window_the_steps_stand_side_by_side(hub, few, path):
    with opened(hub, path, WIDE) as (_, _, run):
        steps = run(STEPS)
        assert len({y for _, y in steps}) == 1 and [x for x, _ in steps] == sorted({x for x, _ in steps})
        assert run(ACROSS) <= 0


def key(chrome, tab, name: str) -> None:
    code, text = KEYS[name]
    for kind in ("keyDown", "keyUp"):
        chrome.call("Input.dispatchKeyEvent", {"type": kind, "key": name, "windowsVirtualKeyCode": code,
                                               **({"text": text} if text and kind == "keyDown" else {})}, tab)


@pytest.mark.parametrize("path", ["/learn", "/learn/setup"])
def test_the_keyboard_alone_reaches_every_lesson_in_the_order_of_the_steps(hub, few, path):
    with opened(hub, path, WIDE) as (chrome, tab, run):
        reached = []
        for _ in range(60):
            key(chrome, tab, "Tab")
            href = run("document.activeElement.closest('main') && document.activeElement.getAttribute('href')")
            if href and href.startswith("/learn/") and href != "/learn/setup":
                reached.append(href.removeprefix("/learn/"))
                if reached[-1] == "a-space":
                    break
        assert reached[reached.index("over"):] == ["over", "a-type", "a-space"]
        key(chrome, tab, "Enter")
        chrome.event("Page.loadEventFired")
        assert run("location.pathname") == "/learn/a-space"


@pytest.mark.parametrize("path", ["/learn", "/learn/setup"])
def test_the_part_is_the_same_where_motion_is_turned_down(hub, few, path):
    with opened(hub, path, WIDE) as (chrome, tab, run):
        as_it_was = run(STEPS)
        chrome.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]}, tab)
        assert run("matchMedia('(prefers-reduced-motion:reduce)').matches")
        assert run(STEPS) == as_it_was
        assert run("document.getAnimations().length") == 0


@pytest.mark.parametrize("window", [PHONE, WIDE])
def test_each_heading_of_the_picture_stands_over_its_own_steps(hub, few, window):
    with opened(hub, "/learn/setup", window) as (_, _, run):
        top = "((s) => Math.round(document.querySelector(s).getBoundingClientRect().top))"
        set_up, runs, spaces, execution = (run(f"{top}({x!r})") for x in (".flow-set", ".flow-runs", "#setup-spaces", "#setup-execution"))
        assert set_up < runs < execution if window == PHONE else set_up == runs < spaces == execution


@pytest.mark.parametrize("window", [PHONE, WIDE])
def test_the_four_specifications_stand_side_by_side_all_one_size(hub, few, window):
    with opened(hub, "/learn/setup", window) as (_, _, run):
        boxes = run("[...document.querySelectorAll('.flow-four li')].map((x) => { const r = x.getBoundingClientRect();"
                    " return [Math.round(r.left), Math.round(r.top), Math.round(r.width)]; })")
        assert len(boxes) == 4 and len({w for _, _, w in boxes}) == 1
        assert [y for _, y, _ in boxes] == [boxes[0][1]] * 2 + [boxes[2][1]] * 2 and boxes[0][0] == boxes[2][0] < boxes[1][0] == boxes[3][0]


@pytest.mark.parametrize("window", [PHONE, WIDE])
def test_the_space_specification_stands_under_the_four_it_names_across_both(hub, few, window):
    with opened(hub, "/learn/setup", window) as (_, _, run):
        of = "((s) => [...document.querySelectorAll(s)].map((x) => x.getBoundingClientRect()).map((r) => [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)]))"
        four, (one,) = run(f"{of}('.flow-four li')"), run(f"{of}('.flow-four + .flow-parts li')")
        assert one[0] == four[0][0] and one[2] == four[1][2] and one[1] >= four[2][3]


def test_a_record_specification_chosen_in_a_lesson_brings_the_three_written_for_it(secret):
    """The form draws itself again as it does in Nova: the lesson lets through what the page sends for the choice."""
    hub = Hub(None, pack=str(world.PACK))
    world.build(hub, "put-them-together")
    steps = learn.lesson(hub, "put-them-together").steps
    after = next(n for n, s in enumerate(steps) if s["do"] == "choose") + 1
    picked = "[...document.querySelectorAll('dialog[open] select')].map((s) => s.selectedOptions[0].text.split(' (')[0])"
    with taking(hub, "put-them-together", "david") as person:
        at = None
        while (at := int(person.step(at))) < after:
            person.do(steps[at])
        assert person.run("new Promise((go) => setTimeout(go, 1000))") is None
        assert person.inside(picked) == ["Repairs"] * 4


@pytest.mark.parametrize("window", [PHONE, WIDE])
def test_the_workflow_to_propose_is_shown_with_what_nova_says_of_it_as_it_stands(secret, window):
    """A check's answer is the one to the workflow on the page: no problem of an earlier moment stands beside the button to press."""
    hub = Hub(None, pack=str(world.PACK))
    world.build(hub, "make-a-workflow")
    steps = learn.lesson(hub, "make-a-workflow").steps
    propose = next(n for n, s in enumerate(steps) if s.get("at") == {"button": "Propose change"})
    with taking(hub, "make-a-workflow", "david", window) as person:
        at = None
        while (at := int(person.step(at))) < propose:
            person.do(steps[at])
        said = person.inside("new Promise((go) => setTimeout(() => go(document.querySelector('main').innerText), 1500))")
        assert "Propose change" in said and "problem" not in said.lower() and "Checking" not in said


def test_a_press_on_what_was_drawn_again_just_now_is_a_press_on_the_lit_part(secret):
    """A page draws a part of itself again while it is lit: the press that follows at once is on the new one, and counts."""
    hub = Hub(None, pack=str(world.PACK))
    world.build(hub, "make-a-workflow")
    steps = learn.lesson(hub, "make-a-workflow").steps
    to_setup = next(n for n, s in enumerate(steps) if s.get("at") == {"link": "Setup", "in": "#side"})
    with taking(hub, "make-a-workflow", "david", WIDE) as person:
        at = None
        while (at := int(person.step(at))) < to_setup:
            person.do(steps[at])
        # the light's own look every fifth of a second is put off for good, so that only the press can find the new one
        person.inside("(() => { const later = window.setTimeout; window.setTimeout = (f, ms, ...a) => ms === 200 ? 0 : later(f, ms, ...a);"
                      " return new Promise((go) => later(go, 600)); })()")
        person.inside("(() => { const old = document.querySelector('[data-lesson-here]'), now = old.cloneNode(true);"
                      " now.removeAttribute('data-lesson-here'); now.id = 'drawn-again'; old.replaceWith(now); })()")
        person.press_in_frame("#drawn-again")
        assert int(person.step(at)) == to_setup + 1
