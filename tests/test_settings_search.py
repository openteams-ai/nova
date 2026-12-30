"""The search of Setup (#588, #755): the pages of Setup and of the settings, every single setting on their forms, and what each kind in Setup
holds, by name; only what the person may open, and no setting's value. In headless Chrome: a result opens with the keyboard on that setting, by
keyboard alone, at a computer's and a phone's width."""
import contextlib
import html
import json
import re
import time
from html.parser import HTMLParser

import pytest

from conftest import M
from nova import frames, mcp
from nova import pack as packmod
from nova.setup_space import SETUP_REF
from nova.web import settings_fields
from nova.web.server import App
from nova.web.settings_pages import plain, rank
from test_settings_column import tab
from test_settings_policy import SCHEMA
from test_web import call, server, token  # noqa: F401 - server is a fixture

HOME = f"/records/{SETUP_REF}"


def test_words_find_a_name_whatever_their_capitals_accents_and_punctuation_the_closest_first():
    of = lambda q, name, more="": rank(plain(q).split(), name, more)
    assert [of(q, "Time zone", "when the day starts") for q in ("time zone", "Time-zone:", "tim", "zone", "timezone", "day", "night")] \
        == [0, 0, 1, 2, 3, 4, None]
    assert of("may also be given files:", "It may also be given files") is not None and of("reglage", "Réglage (général)") == 1


@pytest.fixture
def everything(hub, monkeypatch):
    """The workshop with every form a settings page can have: settings its overlay declares, an agent with internet access, a
    registry of Frames, an MCP server that is on, and a gateway that signs people in."""
    hub.pack.settings = packmod.settings_schema(SCHEMA, "the organization")
    hub.pack.internet = {"agents": ["scribe-agent"], "allow_domains": ["example.org"]}
    monkeypatch.setattr(frames, "is_set", lambda: True)
    hub.db.set_setting(hub.FRAMES_SEEN, {"at": "2026-11-20T09:00:00Z", "frames": [
        {"name": "house-words", "version": "1", "description": "What the workshop calls things"}]})
    hub.db.set_setting(mcp.ACCESS_SETTING, {mcp.CORE: {"roles": ["workshop-manager", "workshop-billing"], "members": [], "clients": []}})
    app = App(hub, dev=True)
    app.signed_in_by = "the gateway"
    return app


def page(app, who, path):
    code, _, body = app.handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
    assert code == 200, (path, body.decode()[:400])
    return body.decode()


class Labels(HTMLParser):
    """What each input of a page's forms is called: its label, or the legend it is under (once for all of them)."""
    def __init__(self, text):
        super().__init__()
        self.found, self.at, self.words, self.sets, self.quiet = [], None, [], 0, 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "fieldset":
            self.sets += 1
        elif tag == "legend" or tag == "label" and not self.sets:
            self.at, self.words, self.name = tag, [], None
        elif tag in ("input", "select", "textarea") and self.at == "label" and a.get("type") != "hidden":
            self.name = a.get("name")
        if tag in ("select", "textarea", "small"):
            self.quiet += 1

    def handle_endtag(self, tag):
        self.sets -= tag == "fieldset"
        self.quiet -= tag in ("select", "textarea", "small")
        if tag == self.at:
            said = " ".join("".join(self.words).replace("*", " ").split())
            # what is asked of a change (why it is made, what was checked) is no setting
            if said and self.name not in ("note", "reason", "acknowledged", "q"):
                self.found.append(said)
            self.at = None

    def handle_data(self, data):
        if self.at and not self.quiet:
            self.words.append(data)


FORMS = {"/settings/organization": 14, "/settings/data-location": 10, "/settings/declared/dock": 6, "/settings/sign-in-groups": 2,
         "/settings/frames": 1, "/settings/connections": 6}


def test_every_field_on_every_settings_form_is_found_by_its_label_and_opens_there(everything):
    app, rana = everything, M(everything.hub, "rana")
    pages = [href for href, *_ in app.settings_links(rana)]
    for path in pages:
        shown = page(app, "rana", path)
        labels = Labels(shown.split('<main id="main"', 1)[1].split("</main>")[0]).found if path in FORMS else []
        assert len(set(labels)) >= FORMS.get(path, 0), (path, labels)
        for label in labels:
            hits = [f.href.split("#")[1] for f in app.settings_search(rana, label) if f.href.split("#")[0] == path and "#" in f.href]
            assert hits, f"{path}: {label!r} is not found"
            assert all(shown.count(f'id="{h}"') == 1 for h in hits), (path, label, hits)
    # and nothing with a form of settings was left out above
    assert set(FORMS) <= set(pages)


def test_a_single_setting_is_shown_only_to_whoever_its_page_shows_it_and_is_there(everything):
    app = everything
    for who in ("rana", "sam", "billing-agent"):
        me = M(app.hub, who)
        for path, *_ in app.settings_links(me):
            fields = app.settings_on(me, path)
            shown = page(app, who, path) if fields else ""
            for s in fields:
                assert shown.count(f'id="{s.id}"') == 1, (who, path, s.key)
    sam = {f.name for q in ("logo", "export", "add addresses", "groups that may connect") for f in app.settings_search(M(app.hub, "sam"), q)}
    assert not sam & {"Logo file", "Export everything", "Add addresses", "Groups that may connect"}
    owner = {f.name for q in ("logo", "export", "add addresses", "groups that may connect") for f in app.settings_search(M(app.hub, "rana"), q)}
    assert {"Logo file", "Export everything", "Add addresses", "Groups that may connect"} <= owner


def test_it_finds_the_pages_the_settings_and_what_they_hold_and_says_where_each_is(hub):
    app, rana = App(hub), M(hub, "rana")
    first = lambda q, who=rana: next(((f.name, f.href, f.where) for f in app.settings_search(who, q)), None)
    assert first("time zone") == first("timezone") == first("ZONE time") == ("Time zone", "/settings/organization#setting-timezone", "Organization")
    assert first("jurisdiction") == ("Jurisdiction", "/settings/data-location#setting-jurisdiction", "Where data goes, The law")
    assert first("start work")[:2] == ("Shortcuts", "/settings/organization#setting-shortcuts")
    assert first("track") == ("Track", "/track", "Audit") and first("what the organization keeps records of")[1] == "/records/TypeDefinition"
    for q, got in (("referral", ("Referral", "/define/types/ServiceRequest", "Record types")),
                   ("referral to", ("Referral to a specialist", "/workflows/workshop-referral", "Workflows")),
                   ("referral workflow", ("Referral to a specialist", "/workflows/workshop-referral", "Workflows")),
                   ("Calibration", ("Calibration", "/define/types/Calibration", "Record types")),
                   ("liam", ("Liam Fraser", "/records/Person/liam", "People")), ("scribe", ("Scribe agent", "/records/Agent/scribe-agent", "Agents")),
                   ("scheduler", ("Scheduler", "/records/UserGroup/workshop-scheduler", "Groups"))):
        assert first(q) == got, q
    for page_ in ("/blocks", "/define/skills", "/modules"):
        x = app.settings_held(rana, page_)[0]
        assert x.href in [f.href for f in app.settings_search(rana, x.name)], page_
    # the name of a setting finds its page, not everything it holds
    assert [f.name for f in app.settings_search(rana, "workflows")][0] == "Workflows"
    assert not [f for f in app.settings_search(rana, "workflows") if f.href.startswith("/workflows/")]
    assert app.settings_search(rana, "") == app.settings_search(rana, " ") == app.settings_search(rana, "no such thing") == []


def test_what_a_person_may_not_open_is_neither_shown_nor_counted(hub, server):
    app, rana, sam = App(hub), M(hub, "rana"), M(hub, "sam")
    count = lambda who, q: re.search(r'role="status">(.*?)</p>', call(server, "GET", f"/settings/search?part=1&q={q}", token(hub, who))[1]).group(1)
    # a module that nobody has put in has no record: its page is the policy owners'
    name = next(x.name for x in app.settings_held(rana, "/modules") if x.href.startswith("/modules/"))
    of = lambda who, q: [f.href for f in app.settings_search(who, q) if f.href.startswith("/modules/")]
    assert of(rana, name) and not of(sam, name)
    # the audit's pages are its policy owners', and a group's page is of those who read the groups
    assert [f.href for f in app.settings_search(rana, "access report")] == ["/access"] and count("rana", "access%20report") == "1 result"
    assert app.settings_search(sam, "access report") == [] and count("sam", "access%20report") == "Nothing found"
    agent = M(hub, "billing-agent")
    assert "/records/UserGroup/workshop-scheduler" in [f.href for f in app.settings_search(sam, "scheduler")]
    assert app.settings_search(agent, "scheduler") == []


def test_no_result_says_a_settings_value_and_what_was_typed_is_only_words(hub, server):
    hub.set_organization(M(hub, "rana"), {"phone": "902 555 0100", "address": "1 Harbour St"})
    rana = token(hub, "rana")
    app = App(hub)
    for q in ("902", "harbour st", "555 0100"):
        assert app.settings_search(M(hub, "rana"), q) == [], q
    for part in ("", "part=1&"):
        got = call(server, "GET", f"/settings/search?{part}q=phone", rana)[1]
        assert 'href="/settings/organization#setting-phone"' in got and "902 555 0100" not in got
        got = call(server, "GET", f"/settings/search?{part}q=%3Cb%3Ezebra", rana)[1]
        assert "<b>zebra" not in got and "Nothing" in got
    # the rest of what is found is a link away: the box shows the first ones, the page all
    few = call(server, "GET", "/settings/search?part=1&q=a", rana)[1]
    every = call(server, "GET", "/settings/search?q=a", rana)[1]
    n = len(app.settings_search(M(hub, "rana"), "a"))
    assert few.count("<li>") == 8 and f'href="/settings/search?q=a">All {n} results' in few and f">{n} results<" in every
    assert every.split('<main id="main"')[1].count("<li>") == min(n, 100)


def test_the_organizations_settings_are_called_the_same_in_the_form_the_facts_and_the_search(hub, server):
    own, read = (call(server, "GET", "/settings/organization", token(hub, who))[1] for who in ("rana", "sam"))
    facts = dict(re.findall(r'<tr id="setting-([\w-]+)"><th scope="row">(.*?)</th>', read))
    app = App(hub)
    mine = app._organization_settings(M(hub, "sam"))
    assert {k: html.unescape(v) for k, v in facts.items()} == {k: s.label for k, s in mine.items()}
    form = Labels(own.split('<main id="main"', 1)[1]).found
    for s in app._organization_settings(M(hub, "rana")).values():
        assert s.key == "export" or s.label in form or all(w in form for w in s.also or ["?"]), s.key
    assert set(app._organization_settings(M(hub, "rana"))) == {s.key for s in settings_fields.ORGANIZATION} - {"ask_to_join", "blank_kinds", "file_editor"}   # (nothing here makes blanks, and one editor at most)


# ---------------------------------------------------------------------------------------------------- in Chrome
FIND = """const wait = (fn) => new Promise((go) => { const look = () => { const x = fn(); x ? go(x) : setTimeout(look, 20); }; look(); });
  const box = document.querySelector(".set-search input"), menu = document.querySelector(".set-found");
  const press = (key) => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
  const type = async (words, first) => { box.focus(); box.value = words; box.dispatchEvent(new Event("input", { bubbles: true }));
    await wait(() => { const a = menu.querySelector("a .set-t"); return a && a.textContent === first; }); };
  const over = () => !!menu.offsetParent;"""
ON = """(() => { const f = document.activeElement, b = f.getBoundingClientRect(), at = document.elementFromPoint(b.left + 5, b.top + b.height / 2);
  return [location.pathname + location.hash, f.id, b.top > 80 && b.bottom < innerHeight && f.contains(at)]; })()"""


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [1440, 390])
def test_time_zone_is_found_and_opened_by_keyboard_alone(hub, width):
    with tab(hub, HOME, width, 700) as (run, go):
        got = run("(async () => {" + FIND + """
          await type("time zone", "Time zone");
          const out = [menu.querySelector("[role=status]").textContent, over(), document.documentElement.scrollWidth <= innerWidth];
          press("Escape"); out.push(box.value, menu.hidden, over());
          await type("time zone", "Time zone"); press("ArrowDown"); out.push(document.activeElement.getAttribute("href"));
          press("ArrowUp"); out.push(document.activeElement === box); press("ArrowDown");
          return out; })()""")
        # (the setting, then its page, which says it holds the time zone)
        assert got == ["2 results", True, True, "", True, False, "/settings/organization#setting-timezone", True]
        assert go(None, ON, by="document.activeElement.click()") == ["/settings/organization#setting-timezone", "setting-timezone", True]


@pytest.mark.integration   # a browser
def test_the_results_go_when_somebody_turns_to_something_else_and_come_back_with_the_box(hub):
    with tab(hub, HOME, 1440, 700) as (run, go):
        got = run("(async () => {" + FIND + """
          await type("time zone", "Time zone"); const out = [over()];
          document.querySelector(".rec-add summary, .rec-add button").focus(); out.push(over(), box.value);
          box.focus(); await wait(over); out.push(over());
          document.querySelector("h1").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })); out.push(over());
          return out; })()""")
        assert got == [True, False, "time zone", True, False]


@pytest.mark.integration   # a browser
def test_an_address_of_a_setting_from_before_opens_at_it(everything, monkeypatch):
    import test_settings_column
    monkeypatch.setattr(test_settings_column, "App", lambda h, dev: everything)
    with tab(everything.hub, "/", 1440, 700) as (run, go):
        run("location.href = '/settings#setting-timezone'; 0")
        until, at = time.monotonic() + 20, None
        while at != ["/settings/organization#setting-timezone", "setting-timezone"] and time.monotonic() < until:   # (two pages, one after the other)
            with contextlib.suppress(AssertionError, RuntimeError):   # asked of a page that is just going
                at = run("[location.pathname + location.hash, (document.activeElement || {}).id]")
        assert at == ["/settings/organization#setting-timezone", "setting-timezone"]


@pytest.mark.integration   # a browser
def test_a_setting_in_a_fold_is_opened_and_a_row_takes_the_keyboard_for_who_only_reads_it(everything, monkeypatch):
    import test_settings_column
    monkeypatch.setattr(test_settings_column, "App", lambda h, dev: everything)
    with tab(everything.hub, "/settings/connections#setting-connect_clients", 1440, 700) as (run, go):
        assert run(ON)[1:] == ["setting-connect_clients", True]
        # (this browser opens a fold it goes into by itself; not every one does: the page's script alone, here)
        run("document.activeElement.closest('details').open = false; document.activeElement.blur(); dispatchEvent(new Event('hashchange'))")
        assert run(ON)[1:] == ["setting-connect_clients", True]
    with tab(everything.hub, "/settings/organization#setting-timezone", 1440, 700, who="sam") as (run, go):
        assert run(ON)[1:] == ["setting-timezone", True] and run("document.activeElement.tagName") == "TR"


@pytest.mark.integration   # a browser
def test_what_takes_no_keyboard_itself_opens_with_it_on_what_does(everything, monkeypatch):
    """A group of boxes: its first one. A list to choose from: the box its script made of it. One that is off: its row. The browser goes
    to the address itself too, and lets go of the keyboard there: what is waited for is that the field has it for good."""
    import test_settings_column
    monkeypatch.setattr(test_settings_column, "App", lambda h, dev: everything)
    holds = lambda what: ("new Promise((go) => { let n = 0; const look = () => { const f = document.activeElement, ok = !!(" + what +
                          "); ok || ++n > 1000 ? go(ok) : setTimeout(look, 20); }; look(); })")
    with tab(everything.hub, "/workflows", 1440, 700) as (run, go):
        assert go("/settings/organization#setting-shortcuts", holds("f.type === 'checkbox' && f.closest('#setting-shortcuts')"))
        assert run("(() => { const b = document.activeElement.closest('label').getBoundingClientRect(); return b.top > 80 && b.bottom < innerHeight; })()")
        assert go("/settings/frames#setting-frame-house-words", holds("f.labels && f.labels[0].textContent === 'Frames given'")) and run(ON)[2]
        # no hosted model can be reached here: there is none to choose, and the row says why
        assert go("/settings/data-location#setting-model_spec", holds("f.matches('.field') && f.querySelector('#setting-model_spec:disabled')"))
        assert run(ON)[2]
        # and with one given already: in the search, not on the button that takes it off
        everything.hub.db.set_setting(everything.hub.AGENT_FRAMES, [{"name": "house-words", "version": "1"}])
        assert go("/settings/frames#setting-frame-house-words", holds("f.labels && f.labels[0].textContent === 'Frames given'"))
        assert run("document.activeElement.closest('.pick').querySelector('.pick-chips button').ariaLabel").startswith("Take off house-words")


@pytest.mark.integration   # a browser
def test_enter_opens_the_page_of_all_the_results_with_a_box_of_its_own(hub):
    seen = """(() => { const on = (s) => { const x = document.querySelector(s); return !!(x && x.offsetParent); };
      return [on(".set-search"), on(".set-page-search")]; })()"""
    with tab(hub, HOME, 1440, 700) as (run, go):
        assert run(seen) == [True, False]
        assert go(None, seen, by="document.querySelector('.set-search input').value = 'referral'; document.querySelector('.set-search').requestSubmit()") \
            == [False, True]
        assert run("[location.pathname + location.search, document.querySelector('.set-page-search input[name=q]').value]") == ["/settings/search?q=referral", "referral"]
