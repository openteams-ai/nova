"""Lessons in Chrome (``nova/web/lesson_player.py``, #601): a person takes one to its end with a mouse and a keyboard, at computer and phone
width, and the organization is as it was; the frame it is shown in reaches nobody."""
import time

import conftest
import pytest
from lesson_play import PHONE, WIDE, taking

from nova import learn
from nova.web import lesson_player

pytestmark = pytest.mark.integration

# what a lesson asks Nova for besides its own page: the files every page has, and one word at the end
FILES = ("/static/",)


def held(hub) -> dict:
    """The organization, a digest for each kind of thing it holds; apart from what was finished of the lessons, and from the lease of the
    process that writes, which it renews as time passes (``Store``)."""
    return {k: v for k, v in conftest._hashes(hub.db.name).items() if k not in ("lessons_done", "locks")}


@pytest.mark.parametrize("window", [WIDE, PHONE], ids=["computer", "phone"])
@pytest.mark.parametrize("lid", [x.id for x in learn.in_folder(learn.HERE)])
def test_a_person_takes_the_lesson_and_the_organization_is_as_it_was(hub, lid, window):
    it = learn.lesson(hub, lid)
    before = held(hub)
    with taking(hub, lid, "amara", window) as person:
        at, seen = None, []
        while (at := person.step(at)) != "over":
            seen.append(int(at))
            person.do(it.steps[int(at)])
        person.run("new Promise((go) => { const look = () => performance.getEntriesByType('resource').some((r) => r.name.endsWith('/finished'))"
                   " ? go(1) : setTimeout(look, 20); look(); })")
        said = [a for a in person.asked if not a[1].startswith(FILES)]
    assert seen == [n for n, s in enumerate(it.steps) if n in seen or not s.get("if_shown")]   # none left out but those for another window
    assert said == [("GET", f"/learn/{lid}"), ("POST", f"/learn/{lid}/finished")]
    assert held(hub) == before
    assert learn.finished(hub, hub.member("amara")) == {lid}


def test_a_press_beside_the_lit_part_does_nothing_and_says_where(hub):
    with taking(hub, "find-your-way", "amara") as person:
        person.do({"do": "read"})
        assert person.step(0) == "1"   # write in the search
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
        assert person.step(0) == "1"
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
