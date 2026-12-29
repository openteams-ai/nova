"""The settings' second column (#588): what the open setting holds, beside its page, with the open one lit, what waits for approval
marked, and only what the person may open; and in headless Chrome, the box that filters it by keyboard, and each column staying
where it was scrolled when another thing is opened."""
import pytest
import html
import json
import re

from conftest import M
from nova.web.server import App
from test_settings_column import OVER, tab
from test_web import call, server, token  # noqa: F401 - server is a fixture

VIEW = {"id": "open-visits", "title": "Open visits", "widget": [{"kind": "table", "title": "Open", "type": "Customer",
                                                                 "columns": ["name"]}]}

GATE = {"id": "has-a-name", "title": "The customer has a name", "about": "record", "types": ["Customer"],
        "must": "record.name != ''", "message": "Give the customer a name first."}


def column(page: str) -> str:
    got = re.search(r'<nav class="subnav set-nav".*?</nav>', page, re.S)
    return got.group(0) if got else ""


def names(col: str) -> list[str]:
    return [html.unescape(t) for t in re.findall(r'<span class="set-t">(.*?)</span>', col)]


def lit(col: str) -> list[str]:
    return [html.unescape(t) for t in re.findall(r'aria-current="page"[^>]*><span class="set-t">(.*?)</span>', col)]


def marked(col: str) -> dict[str, str]:
    return {html.unescape(n): w for n, w in re.findall(
        r'<span class="set-t">([^<]*)</span>(?: <span class="muted small">[^<]*</span>)? <span class="loz moved"[^>]*>(.*?)</span>', col)}


def test_a_setting_that_holds_a_list_shows_it_beside_the_page_with_the_open_one_lit(hub, server):
    rana = token(hub, "rana")
    get = lambda path: call(server, "GET", path, rana)[1]
    for path, one, name in (("/workflows", "/workflows/workshop-referral", "Referral to a specialist"),
                            ("/define/types", "/define/types/Customer", "Customer"), ("/blocks", None, None),
                            ("/define/skills", None, None), ("/modules", None, None)):
        col = column(get(path))
        assert f'data-list="{path}"' in col and names(col) and lit(col) == [], path
        if one is None:   # whichever is there
            one, name = re.search(rf'href="({path}/[^"]+)"[^>]*><span class="set-t">(.*?)</span>', col).groups()
        page = get(one)
        assert names(column(page)) == names(col) and lit(column(page)) == [html.unescape(name)], one
        assert 'class="shell has-subnav"' in page and page.index('id="side"') < page.index('id="subnav"') < page.index('id="main"')
        assert re.search(r'<button[^>]*data-col="nav"[^>]*aria-label="Hide the list of ', page)
    # a page about one of them (its access, its editor) keeps it lit
    for path, name in (("/define/types/Customer/access", "Customer"), ("/workflows/workshop-referral/edit", "Referral to a specialist")):
        assert lit(column(get(path))) == [name], path
    # one that is a single page, the audit's pages and a page of the work have none
    for path in ("/settings", "/settings/data-location", "/define/structure", "/track", "/outbox", "/"):
        page = get(path)
        assert not column(page) and 'class="subnav' not in page, path
    # nor has one that holds nothing yet
    assert hub.actions() == [] and not column(get("/actions"))


def test_the_team_column_is_people_agents_services_then_groups_by_name(hub, server):
    hub.set_status(M(hub, "rana"), "liam", "disabled", reason="away")
    col = column(call(server, "GET", "/team", token(hub, "rana"))[1])
    assert re.findall(r'<div class="sec" id="held-\d">(.*?)</div>', col) == ["People", "Agents", "Services", "Groups"]
    people = names(col.split("Agents</div>")[0])
    assert people == sorted(people) and {"Amara Okafor", "Liam Fraser", "Rana Haddad"} <= set(people)
    assert re.search(r'Liam Fraser</span> <span class="muted small">switched off</span>', col) and col.count("switched off") == 1
    assert 'href="/records/UserGroup/workshop-technician"' in col.split("Groups</div>")[1]


def test_what_waits_for_approval_is_marked_and_a_new_one_not_yet_in_force_is_listed(hub, server):
    rana, sam = M(hub, "rana"), token(hub, "sam")
    see = lambda path: column(call(server, "GET", path, sam)[1])
    assert not marked(see("/workflows")) and not marked(see("/team")) and names(see("/define/views")) == []
    _, active = hub.workflow("workshop-referral")
    for note in ("one", "two"):
        doc = {**json.loads(active["source"]), "summary": f"A referral, {note}"}
        hub.propose_workflow(rana, json.dumps(doc), note)
    new = {**json.loads(active["source"]), "id": "second-referral", "title": "A second referral"}
    hub.propose_workflow(rana, json.dumps(new), "new")
    idle = next(b["block"] for b in hub.blocks() if not hub.block_users(b["block"].id))
    hub.retire(rana, "block", idle.id, "not needed")
    hub.save_view(rana, json.dumps(VIEW), "new")
    assert not see("/define/gates")   # (Nova's own have no page, so they are only on the list of them)
    hub.propose("gate", rana, json.dumps(GATE), "new")
    hub.set_roles(rana, "liam", ["workshop-technician", "workshop-director"])
    col = see("/workflows")
    assert marked(col) == {"Referral to a specialist": "2 waiting", "A second referral": "waiting"}
    assert 'title="2 changes wait for approval"' in col and 'title="A change waits for approval"' in col
    assert lit(see("/workflows/second-referral")) == ["A second referral"]
    assert marked(see("/blocks")) == {idle.title: "waiting"} and not marked(see("/define/views")) and names(see("/define/views")) == ["Open visits"]
    assert marked(see("/define/gates")) == {"The customer has a name": "waiting"}
    assert marked(see("/team")) == {"Liam Fraser": "waiting"}


def test_the_column_lists_only_what_the_person_may_open(hub, server):
    app = App(hub)
    # a policy owner manages modules: nobody else is given their names, on the page or in its column
    assert names(column(call(server, "GET", "/modules", token(hub, "rana"))[1]))
    assert call(server, "GET", "/modules", token(hub, "sam"))[0] == 200 and not column(call(server, "GET", "/modules", token(hub, "sam"))[1])
    assert app.settings_held(M(hub, "sam"), "/modules") == []
    # a group is a record: whoever may not read the groups is not given them, and reads the rest of the team
    agent = M(hub, "billing-agent")
    assert not hub.may_read(agent, "UserGroup") and {x.group for x in app.settings_held(agent, "/team")} == {"People", "Agents", "Services"}
    assert "Groups" in {x.group for x in app.settings_held(M(hub, "sam"), "/team")}
    # everything it lists opens
    for setting in app.SETTINGS_HELD:
        for x in app.settings_held(M(hub, "sam"), setting):
            assert call(server, "GET", x.href, token(hub, "sam"))[0] == 200, x.href


# ---------------------------------------------------------------------------------------------------- in Chrome
KEYS = """const box = document.querySelector(".set-find input"), press = (el, key) => el.dispatchEvent(
    new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true })), on = () => document.activeElement.textContent.trim();
  const type = (words) => { box.focus(); box.value = words; box.dispatchEvent(new Event("input", { bubbles: true })); };
  const shown = () => [...document.querySelectorAll(".set-nav li a")].filter((a) => a.offsetParent).map((a) => a.querySelector(".set-t").textContent);"""


@pytest.mark.integration   # a browser
def test_the_box_filters_the_column_by_keyboard_alone(hub):
    with tab(hub, "/workflows", 1440) as (run, go):
        got = run("(() => {" + KEYS + """
          const all = shown().length, out = { all };
          type("CUST ask"); out.both = shown();                     // every word, in any order and case
          type("custómer"); out.accents = shown().length;
          press(box, "ArrowDown"); out.first = on();
          press(document.activeElement, "ArrowDown"); out.second = on();
          press(document.activeElement, "End"); out.last = on();
          press(document.activeElement, "Home"); press(document.activeElement, "ArrowUp"); out.back = document.activeElement === box;
          type("nothing of this name"); out.none = [shown(), document.querySelector(".set-none").textContent];
          press(box, "Enter"); out.stays = location.pathname;
          press(box, "Escape"); out.whole = [shown().length === all, box.value, document.querySelector(".set-none").textContent];
          return out; })()""")
        assert got == {"all": 9, "both": ["Customer asks to withhold information"], "accents": 4,
                       "first": "Customer asks to withhold information", "second": "Customer follow-up", "last": "New customer intake",
                       "back": True, "none": [[], "No workflows with that in the name"], "stays": "/workflows", "whole": [True, "", ""]}
        # Enter opens the first one found; the box keeps its words there, and not on a page opened from elsewhere
        look = "(() => {" + KEYS + "return [location.pathname, box.value, shown()]; })()"
        enter = "(() => {" + KEYS + "type('referral'); press(box, 'Enter'); })()"
        assert go(None, look, by=enter) == ["/workflows/workshop-referral", "referral", ["Referral to a specialist"]]
        path, words, whole = go("/workflows", look)
        assert (path, words, len(whole)) == ("/workflows", "", 9)


AT = """(() => { const at = (id) => document.getElementById(id), b = (el) => el.getBoundingClientRect();
  const nav = at("subnav"), on = nav && nav.querySelector("a[aria-current]"), box = nav && b(nav.querySelector(".set-find"));
  return { side: at("side").scrollTop, nav: nav && nav.scrollTop, page: scrollY,
           lit: on && [on.textContent, b(on).top >= box.bottom && b(on).bottom <= b(nav).bottom] }; })()"""


@pytest.mark.integration   # a browser
def test_each_column_stays_where_it_was_scrolled_when_another_is_opened(hub):
    click = lambda href: f"document.querySelector('.shell a[href=\"{href}\"]').click()"
    with tab(hub, "/define/types/Customer", 1440, 500) as (run, go):   # (it stands in Setup: the work's own sidebar is beside it)
        assert run("[side, subnav].every((c) => c.scrollHeight > c.clientHeight + 150)")
        run("side.scrollTop = 120; subnav.scrollTop = 150")
        last = run("[...document.querySelectorAll('#subnav a')].filter((a) => a.getBoundingClientRect().bottom < innerHeight).at(-1).getAttribute('href')")
        assert (got := go(None, AT, by=click(last)))["nav"] == 150 and got["side"] == 120 and got["lit"][1]
        assert go("/workflows/workshop-referral", AT)["nav"] == 0   # a list of its own
        assert go(last, AT)["nav"] == 150
        # one opened from elsewhere, further up than the list was left, is brought into sight, clear of the box
        first = run("document.querySelector('#subnav .set-group a').getAttribute('href')")
        got = go(first, AT)
        assert got["lit"][1] and got["nav"] < 150


@pytest.mark.integration   # a browser
def test_the_column_folds_apart_from_the_works_navigator_and_is_a_button_on_a_phone(hub):
    state = """(() => { const n = document.getElementById("subnav"), b = document.querySelector(".pane-toggle[data-col=nav]");
      return [Math.round(n.getBoundingClientRect().width), !!n.querySelector("li a").offsetParent, b.getAttribute("aria-label"),
              Object.keys(localStorage).filter((k) => k.startsWith("nova.cols.")).sort()]; })()"""
    press = "document.querySelector('.pane-toggle[data-col=nav]').click()"
    with tab(hub, "/blocks", 1440) as (run, go):
        assert run(state) == [260, True, "Hide the list of blocks", []]
        run(press)
        assert run(state) == [28, False, "Show the list of blocks", ["nova.cols./.settings.nav.hidden"]]
        assert go("/workflows", state)[:3] == [28, False, "Show the list of workflows"]   # one choice for every setting
    # the workflow editor draws in the room there is: it starts folded, and stays open for whoever opens it there
    with tab(hub, "/workflows/new", 1440) as (run, go):
        assert run(state)[:3] == [28, False, "Show the list of workflows"]
        assert go("/workflows", state)[:2] == [260, True]
        go("/workflows/new", press)
        assert run(state)[:2] == [260, True] and go("/workflows/new", state)[:2] == [260, True]
    with tab(hub, "/workflows/workshop-referral", 390, 700) as (run, go):
        words = "document.querySelector('.pane-toggle[data-col=nav] .pane-name').textContent"
        assert run(state)[1:3] == [False, "Show the list of workflows"] and run(words) == "Workflows"
        run(press)
        assert run(state)[1:3] == [True, "Hide the list of workflows"] and run(OVER) == 0
        assert go(None, AT, by="document.querySelector('#subnav a[href$=parts-reorder]').click()")["lit"][0] == "Parts reorder"
