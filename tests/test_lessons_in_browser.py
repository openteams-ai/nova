"""Lessons in Chrome (``nova/web/lesson_player.py``, #601): a person takes one to its end with a mouse and a keyboard, at computer and phone
width, and the organization is as it was; the frame it is shown in reaches nobody."""
import json
import time

import conftest
import pytest
import test_lessons   # noqa: F401  (it puts the recorder's folder on the path)
import record
from lesson_play import PHONE, WIDE, taking

from nova import learn
from nova.web import lesson_player

pytestmark = pytest.mark.integration

# what a lesson asks Nova for besides its own page: the files every page has, and one word at the end
FILES = ("/static/",)
# what is lit is in the window whole, or from its top on when it is larger than that
IN_SIGHT = ("((r) => !r || r.top >= -1 && r.top < innerHeight && (r.bottom <= innerHeight + 1 || r.height > innerHeight / 2))"
            "(document.querySelector('[data-lesson-here]')?.getBoundingClientRect())")
every_lesson = pytest.mark.parametrize("lid", [x.id for x in record.every()])


@pytest.fixture
def place(hub, request):
    """The organization the lesson is taken in: with document control when the lesson is about that."""
    if "." in request.getfixturevalue("lid"):
        conftest.dms_org(hub)
    return hub


def held(hub) -> dict:
    """The organization, a digest for each kind of thing it holds; apart from what was finished of the lessons, and from the lease of the
    process that writes, which it renews as time passes (``Store``)."""
    return {k: v for k, v in conftest._hashes(hub.db.name).items() if k not in ("lessons_done", "locks")}


@every_lesson
@pytest.mark.parametrize("window", [WIDE, PHONE], ids=["computer", "phone"])
def test_a_person_takes_the_lesson_and_the_organization_is_as_it_was(place, lid, window):
    hub = place
    it = learn.lesson(hub, lid)
    before = held(hub)
    with taking(hub, lid, "amara", window) as person:
        at, seen = None, []
        while (at := person.step(at)) != "over":
            seen.append(int(at))
            assert person.inside(IN_SIGHT), f"step {at}: what is lit is not in sight"
            person.do(it.steps[int(at)])
        person.run("new Promise((go) => { const look = () => performance.getEntriesByType('resource').some((r) => r.name.endsWith('/finished'))"
                   " ? go(1) : setTimeout(look, 20); look(); })")
        said = [a for a in person.asked if not a[1].startswith(FILES)]
    assert seen == [n for n, s in enumerate(it.steps) if n in seen or not s.get("if_shown")]   # none left out but those for another window
    assert said == [("GET", f"/learn/{lid}"), ("POST", f"/learn/{lid}/finished")]
    assert held(hub) == before
    assert learn.finished(hub, hub.member("amara")) == {lid}


@every_lesson
def test_a_lesson_is_finished_with_the_keyboard_alone(place, lid):
    hub = place
    it = learn.lesson(hub, lid)
    with taking(hub, lid, "amara") as person:
        at = None
        while (at := person.step(at)) != "over":
            person.do_by_keyboard(it.steps[int(at)])
        assert person.run("document.activeElement.textContent") == "More lessons"   # and the focus is on where to go next


def test_a_screen_reader_is_told_the_step_and_where_it_is(hub):
    it = learn.lesson(hub, "find-your-way")
    with taking(hub, it.id, "amara") as person:
        person.do({"do": "read"})
        assert person.step("0") == "1"
        assert person.run("(() => { const s = document.getElementById('lesson-say'); return [s.getAttribute('role'), s.textContent]; })()") == [
            "status", it.steps[1]["say"]]
        lit = person.lit_as_read_out()
        assert lit["name"].startswith("Search people") and lit["description"] == it.steps[1]["say"]   # said with the field itself
        frames = person.run("[...document.querySelectorAll('#lesson-stage iframe')].map((f) => [f.title, f.getAttribute('aria-hidden'), f.tabIndex])")
        assert ["Practice copy of Nova: Your work", None, 0] in frames
        assert [f for f in frames if f[1] != "true" or f[2] != -1] == [["Practice copy of Nova: Your work", None, 0]]   # the spare one is not there
        person.do(it.steps[1])
        assert person.step("1") == "2" and person.lit_as_read_out()["description"] == it.steps[2]["say"]


@pytest.mark.parametrize("window", [WIDE, PHONE, (320, 640)], ids=["computer", "phone", "small-phone"])
def test_the_bar_fits_and_leaves_room_for_the_page(hub, window):
    it = learn.lesson(hub, "find-your-way")
    with taking(hub, it.id, "amara", window) as person:
        person.step()
        person.run("document.getElementById('lesson-say').textContent = " + json.dumps(max((s["say"] for s in it.steps if s["do"] != "read"), key=len)))
        wide, bar, small = person.run("[document.documentElement.scrollWidth, document.querySelector('.lesson-bar').offsetHeight,"
                                      " Math.min(...[...document.querySelectorAll('.lesson-acts .btn, .lesson-acts button')].filter((b) => b.offsetHeight).map((b) => b.offsetHeight))]")
        assert wide <= window[0] and bar <= window[1] * 0.4 and small >= 24
        assert person.inside("document.documentElement.scrollWidth <= innerWidth")


def test_nothing_moves_for_a_person_who_asked_for_that(hub):
    with taking(hub, "find-your-way", "amara") as person:
        person.step()
        moving = "getComputedStyle(document.querySelector('[data-lesson-here]')).animationName"
        assert person.inside(moving) == "lesson-here"
        person.chrome.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]}, person.tab)
        assert person.inside(moving) == "none"
        person.do({"do": "read"})
        assert person.step("0") == "1"
        person.inside("window.typed = 0, document.querySelector('[data-lesson-here]').addEventListener('input', () => { window.typed++; })")
        person.run("document.getElementById('lesson-show').click()")
        assert person.step("1") == "2" and person.inside("window.typed") == 1   # written at once, not letter by letter


def test_a_press_that_does_its_step_before_it_is_let_go_is_no_press_elsewhere(hub):
    """A name is picked from a list as the mouse goes down on it; a person lets go when the next step is lit already."""
    it = learn.lesson(hub, "comment-and-mention")
    pick = next(n for n, s in enumerate(it.steps) if "choice" in s.get("at", {}))
    with taking(hub, it.id, "amara", PHONE) as person:
        at = person.step()
        while int(at) != pick:
            person.do(it.steps[int(at)])
            at = person.step(at)
        x, y = person.press_in_frame("[data-lesson-here]", let_go=False)
        after = person.step(at)
        person.inside("(window.heard = new Promise((go) => window.addEventListener('mouseup', () => setTimeout(go, 0), {once: true}))) && 1")
        person.press(x, y, ("mouseReleased",))
        person.inside("window.heard.then(() => 1)")
        assert person.run("document.getElementById('lesson-aside').textContent") == "" and person.step() == after


def test_a_press_beside_the_lit_part_does_nothing_and_says_where(hub):
    with taking(hub, "find-your-way", "amara") as person:
        person.do({"do": "read"})
        assert person.step("0") == "1"   # write in the search
        for beside in ("a.btn.create", "#side a[href='/records/Job']"):
            person.press_in_frame(beside)
            person.run("new Promise((go) => { const look = () => document.getElementById('lesson-aside').textContent.trim() ? go(1) : setTimeout(look, 20); look(); })")
        assert "Not there: use the part that is lit." in person.words()
        assert person.inside("document.querySelector('dialog[open]')") is None and person.step() == "1"
        person.key("[")   # Nova's own key for the sidebar: not in a lesson
        assert person.inside("document.documentElement.classList.contains('side-icons')") is False


def test_show_me_does_the_step_and_back_goes_back_to_it(hub):
    with taking(hub, "find-your-way", "amara") as person:
        person.do({"do": "read"})
        assert person.step("0") == "1"
        person.run("document.getElementById('lesson-show').click()")
        assert person.step("1") == "2"
        assert person.inside("document.querySelector('header.top input[type=search]').value") == "chairs"
        person.do({"do": "send"})
        assert person.step("2") == "3"
        person.run("document.getElementById('lesson-back').click()")   # the page before, as it was then
        assert person.step("3") == "2"
        assert person.inside("document.querySelector('header.top input[type=search]').value") == "chairs"
        person.do({"do": "send"})
        assert person.step("2") == "3"


WAYS = """(async () => {
  const U = document.URL.replace(/\\/static\\/.*/, "/leak/");
  const put = (tag, more) => new Promise((go) => document.body.append(Object.assign(document.createElement(tag), {...more, onload: go, onerror: go})));
  await fetch(U + "fetch", {mode: "no-cors"}).catch(() => 0);
  navigator.sendBeacon(U + "beacon", "x");
  await put("img", {src: U + "image"});
  await put("link", {rel: "stylesheet", href: U + "style"});
  document.body.insertAdjacentHTML("beforeend", `<iframe name="there" hidden></iframe><form method="post" target="there" action="${U}form"></form>`);
  const there = document.querySelector("iframe[name=there]");
  await new Promise((go) => { there.onload = go; document.addEventListener("securitypolicyviolation", go); [...document.forms].at(-1).submit(); });
  let cookie = "none"; try { cookie = document.cookie; } catch (e) { cookie = "refused"; }
  return cookie;
})()"""


@pytest.mark.parametrize("sealed", [True, False], ids=["sealed", "without-its-policy"])
def test_the_frame_reaches_nobody(hub, monkeypatch, sealed):
    if not sealed:   # the same tries arrive without the policy, or the first half proves nothing
        headers, body = lesson_player.frame()
        monkeypatch.setattr(lesson_player, "frame", lambda: ({k: v for k, v in headers.items() if "Policy" not in k and "Allowlist" not in k}, body))
    with taking(hub, "find-your-way", "amara") as person:
        person.step()
        assert person.inside(WAYS) == "refused"   # it has no origin, so no cookie of Nova's either
        out, end = set() if sealed else {"fetch", "beacon", "image", "style", "form"}, time.monotonic() + 20

        def got():
            return {p.removeprefix("/leak/") for _, p in person.asked if p.startswith("/leak/")}
        while not out <= got() and time.monotonic() < end:   # the last of them may still be on its way
            person.run("fetch('/static/nova.svg').then(() => 1)")
        assert got() == out
