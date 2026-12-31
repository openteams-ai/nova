"""The records a record holds, on its page (#610): a list for each kind that has any, one "Add" for whatever can be added, no tab
that says a list again, and "Waiting now", what is to be done on them and who has it."""
import html
import re

import pytest

from chrome_helper import chrome_tab
from conftest import M, follow_up_run, item_for, tree_org, visit_run
from dmstree import doc, folder, ref, space
from nova.web.record_held import RecordHeld, to_add
from nova.web.server import App
from test_agent_work_pages import SPIN, get
from test_record_head import KEYS, UNTIL, ask, menu, site, words  # noqa: F401
from test_record_page import _called_back
from test_under_a_record import FAULT, approve, section as under_section, yard  # noqa: F401
from test_web import _ellen


def add_of(page):
    """What the page's one "Add" offers: {its words: the address of its form}, in order."""
    alone = re.search(r'<a class="btn subtle rec-add" href="([^"]*)" data-modal>([^<]*)</a>', page)
    if alone:
        return {alone.group(2): html.unescape(alone.group(1))}
    several = re.search(r'<details class="menu-pop rec-menu rec-add">.*?</details>', page, re.S)
    return {said or text: html.unescape(href) for href, said, text in
            re.findall(r'<a href="([^"]*)" data-modal(?: aria-label="([^"]*)")?>([^<]*)(?:<span class="from">.*?</span>[^<]*</span>)?</a>', several.group(0))} if several else {}


def main_of(page):
    return page.split('<main id="main"', 1)[1].split("</main>", 1)[0]


def held(page, anchor):
    """One list of the page, or "" where it isn't drawn."""
    m = re.search(rf'<section class="[^"]*held" id="{anchor}".*?</section>', page, re.S)
    return m.group(0) if m else ""


# ---- in plain words
def test_the_one_add_names_a_single_thing_and_lists_several_apart():
    one = RecordHeld.add_control([to_add("note", "/new?a=1")])
    assert add_of(one) == {"Add note": "/new?a=1"} and "<details" not in one
    several = RecordHeld.add_control([to_add("visit", "/v?a=1&b=2", "customer"), to_add("visit", "/v?c=1", "driver"), to_add("note", "/n"),
                                      to_add("a survey", "/link", verb="Link"), to_add("visit", "/v?a=1&b=2", "again")])
    assert add_of(several) == {"Add visit (customer)": "/v?a=1&b=2", "Add visit (driver)": "/v?c=1", "Add note": "/n", "Link a survey": "/link"}
    assert ">Visit (customer)</a>" in several and several.count("<summary") == 1  # seen under "Add", so the word is not said again
    assert RecordHeld.add_control([]) == ""


def test_a_row_says_its_state_once_and_a_mark_that_asks_for_attention_always():
    page = RecordHeld()
    said = '<span class="loz moved">Note being drafted</span>'
    assert page.held_name(None, {}, "Visit Tue Dec 8; in workshop; note being drafted", said) == "Visit Tue Dec 8; in workshop"
    page._flag_of = lambda rt, rec: rec["flag"]
    assert page.held_flag(None, {"flag": '<span class="flag">normal</span>'}, "Humidity 5.9 %, normal") == ""
    assert "normal" in page.held_flag(None, {"flag": '<span class="flag">normal</span>'}, "Humidity 5.9 %")
    assert "abnormal" in page.held_flag(None, {"flag": '<span class="flag flag-abnormal">abnormal</span>'}, "Humidity 6.6 %, ABNORMAL")


# ---- the one "Add"
SERVICE = ["hazard", "problem", "parts order", "installed part", "reading", "report", "follow-up", "calibration", "message", "visit", "referral"]


@pytest.mark.parametrize("who, kinds", [("amara", SERVICE), ("noor", [*SERVICE, "intake form"]),
                                        ("jo", ["message", "visit", "intake form", "coverage", "related person"])])
def test_each_kind_that_can_be_added_is_in_the_one_add_and_its_form_opens(hub, who, kinds):
    of = _ellen(hub)
    for page_of, more in ((f"/records/{of}", []), (App(hub).record_href(of), ["Book a time"])):
        main = main_of(ask(hub, "GET", page_of, who=who)[2])
        adds = add_of(main)
        assert sorted(adds) == sorted([f"Add {k}" for k in kinds] + more), page_of
        assert sum(main.count(x) for x in ('/new?', '/link?rel=')) == len(adds)   # each is said in one place on the page
        for name, href in adds.items():
            code, _, form = ask(hub, "GET", href, who=who)
            assert code == 200 and "data-modal-body" in form and of in html.unescape(form), name


def test_who_can_add_nothing_sees_no_add(hub):
    at = App(hub).record_href(hub.engine.run(visit_run(hub)["id"])["record"])
    assert list(add_of(ask(hub, "GET", at)[2])) == ["Add note"]                 # the technician writes the visit's note
    assert "rec-add" not in main_of(ask(hub, "GET", at, who="jo")[2])            # the front desk doesn't


def test_a_folder_and_a_space_offer_what_goes_in_them(hub):
    tree_org(hub)
    sp = ref(space(hub, "Projects"))
    for at in (sp, ref(folder(hub, "sam", "Drafts", sp))):
        adds = add_of(ask(hub, "GET", f"/records/{at}", who="sam")[2])
        assert set(adds) == {f"Add {k}, from Document control" for k in ("controlled document", "document folder", "document package", "template")}, at
        assert all(href.endswith(f"?owned_by={at}") for href in adds.values())


def test_what_is_added_at_the_end_of_the_list_by_its_title_is_not_in_the_one_add_and_the_rest_is(yard):  # noqa: F811
    hub, ids = yard
    at = ids["Shelf"]
    page = lambda who="una", r=at: ask(hub, "GET", f"/records/{r}", who=who)[2]  # noqa: E731
    by_title = lambda p: re.findall(r'<option value="(\w+)">', under_section(p))  # noqa: E731
    got = page()
    assert by_title(got) == ["Chore", "Fault", "Claim", "YardNote"] and add_of(got) == {}
    # a fault whose title is made of two values takes its form: it is in the one Add, and no longer at the end of the list
    approve(hub, {**FAULT, "title": "{cause} {name}"})
    got = page()
    assert by_title(got) == ["Chore", "Claim", "YardNote"] and add_of(got) == {"Add fault": f"/records/Fault/new?owned_by={at}"}
    assert ask(hub, "GET", add_of(got)["Add fault"], who="una")[0] == 200 and got.count("/records/Fault/new?") == 1
    # what the space it is in does not offer is in neither (#577)
    offers = App.offered_in
    with pytest.MonkeyPatch.context() as m:
        m.setattr(App, "offered_in", lambda self, rt, place, places=None: rt.id not in ("Fault", "Claim") and offers(self, rt, place, places))
        got = page()
        assert by_title(got) == ["Chore", "YardNote"] and add_of(got) == {}


def test_two_ways_to_add_one_kind_say_how_when_one_of_them_is_the_end_of_the_list():
    said = RecordHeld.add_control([to_add("chore", "/c?about=1", "about")], also=["chore"])
    assert add_of(said) == {"Add chore (about)": "/c?about=1"}
    assert add_of(RecordHeld.add_control([to_add("chore", "/c?about=1", "about")], also=["fault"])) == {"Add chore": "/c?about=1"}


def test_a_signature_is_begun_from_the_menu_until_there_is_one(hub):
    tree_org(hub)
    at = ref(folder(hub, "sam", "Drafts", ref(space(hub, "Projects"))))
    page = ask(hub, "GET", f"/records/{at}", who="sam")[2]
    assert menu(page)["Sign this version"] == "?tab=signatures#tabs" and "Signatures" not in page.split('<nav class="tabs"', 1)[1].split("</nav>", 1)[0]
    form = ask(hub, "GET", f"/records/{at}?tab=signatures", who="sam")[2]
    assert f"{at}/sign" in form.split('class="rec-tab"', 1)[1]
    hub.sign_record(M(hub, "sam"), at, "I have read this")
    page = ask(hub, "GET", f"/records/{at}", who="sam")[2]
    assert "Sign this version" not in menu(page) and ">Signatures 1</a>" in page


# ---- the lists
def test_only_what_has_something_in_it_is_drawn_and_no_list_is_a_tab_too(hub):
    of = _ellen(hub)
    page = ask(hub, "GET", f"/records/{of}")[2]
    main = main_of(page)
    lists = re.findall(r'<section class="held" id="((?:part|link)-\w+)"', main)
    assert {"part-Hazard", "part-Reading", "part-Visit"} <= set(lists) and "part-Claim" not in lists
    for name in lists:
        rows, count = held(main, name).count('<td class="c-name"'), int(re.search(r'class="count">(\d+)<', held(main, name)).group(1))
        assert rows == count > 0, name
    rail = page.split('class="subnav owner-rail"', 1)[1].split("</nav>", 1)[0]
    assert re.findall(r'href="#((?:part|link)-\w+)"', rail) == lists             # the column beside it lists the same
    assert "None recorded" not in main and "No visits" not in main
    tabs = main.split('<nav class="tabs"', 1)[1].split("</nav>", 1)[0]
    assert [re.sub(r" \d+$", "", t) for t in re.findall(r">([^<]+)</a>", tabs)] == [
        "Who", "How to reach them", "Emergency contact", "Care", "Linked", "History", "Work"]  # (the first four: its screen's)
    # the address of a tab that was a list again still opens it
    old = main_of(ask(hub, "GET", f"/records/{of}?tab=view-base-reading-in-customer")[2])
    assert re.search(r'aria-current=page>Readings<', old) and "Humidity" in old.split('class="rec-tab"', 1)[1]


def test_records_kept_from_a_reader_are_still_said_to_be(hub):
    of, note = _ellen(hub), "Some records are kept from you and are not shown."
    for at in (f"/records/{of}", App(hub).record_href(of)):
        assert note in ask(hub, "GET", at, who="jo")[2] and note not in ask(hub, "GET", at)[2]   # the front desk reads no hazard


def test_a_file_of_nothing_yet_is_one_line_and_an_empty_folder_too(hub):
    tree_org(hub)
    sp = ref(space(hub, "Projects"))
    content = main_of(ask(hub, "GET", f"/records/{sp}", who="sam")[2]).split('id="content"', 1)[1].split('<nav class="tabs"', 1)[0]
    assert words("<div" + content).split(" How it works ")[0] == "Nothing in it yet."
    doc(hub, "sam", "Field notes", sp)
    main = main_of(ask(hub, "GET", f"/records/{sp}", who="sam")[2])
    listed = under_section(main)
    assert "Nothing in it yet." not in main and "Field notes" in listed and "Contents <span class='count'>1</span>" in listed


# ---- what waits now
def rows_of(part):
    return [[words(c) for c in re.findall(r"<td [^>]*>(.*?)</td>", r, re.S)] for r in re.findall(r"<tr role.*?</tr>", part.split("<tbody", 1)[1], re.S)]


def test_waiting_now_says_what_is_to_be_done_who_has_it_and_when_it_is_due(hub):
    of = _ellen(hub)
    main = main_of(ask(hub, "GET", f"/records/{of}")[2])
    now = held(main, "waiting-now")
    assert main.index('id="waiting-now"') < main.index('id="content"')           # before the lists
    got = rows_of(now)
    assert sorted(r[0].split(" of ")[0] for r in got) == ["Prepare the reorder", "Sort the result"]
    assert all(r[1].startswith("Service assistant agent") and r[2].startswith("Due in") for r in got), got
    # a visit that waits for its day is no work to do now: its row in the list of visits says it is booked
    assert "Booked" in held(main, "part-Visit") and "Visit" not in words(now)
    # the front desk may not see these steps: it is told of one, whose it is and when it is due, and not which
    desk = rows_of(held(ask(hub, "GET", f"/records/{of}", who="jo")[2], "waiting-now"))
    assert len(desk) == len(got) and all(r[0].startswith("A step you may not see") for r in desk) and [r[2] for r in desk] == [r[2] for r in got]
    assert {r[1] for r in desk} == {"Service assistant agent"}
    assert "Ellen MacLeod" not in str(desk)                                       # whose page it is, it says at the top


def test_waiting_now_puts_the_readers_own_first_and_opens_it_where_it_is_done(hub):
    run = next(r for r in hub.engine.runs(limit=1000) if r["workflow_id"] == "workshop-new-customer-intake" and r["status"] == "running")
    of, iid = run["subject"], item_for(hub, run, "review")
    assert of != run["record"]
    def rows(who):  # noqa: E306
        return re.findall(r"<tr role.*?</tr>", held(ask(hub, "GET", f"/records/{of}", who=who)[2], "waiting-now").split("<tbody", 1)[1], re.S)
    first = rows("jo")[0]
    where = html.unescape(re.search(r'<a href="([^"]*)"', first).group(1))
    assert "<b>Your turn</b>" in first and where.endswith(f"#work-{iid}")          # where it is done: at that work, on its record's page
    assert f'id="work-{iid}"' in ask(hub, "GET", where.split("#")[0], who="jo")[2]
    hub.engine.claim(M(hub, "jo"), iid)
    assert "Jo Tremblay" in "".join(rows("amara")) and "Your turn" not in "".join(rows("amara"))


def test_the_readers_own_work_comes_before_what_is_due_sooner(hub):
    of = _ellen(hub)
    rows = lambda: rows_of(held(ask(hub, "GET", f"/records/{of}")[2], "waiting-now"))  # noqa: E731
    last = rows()[-1][0].split(" of ")[0]                                         # neither is the reader's: by when it is due
    step = {"Prepare the reorder": "prepare", "Sort the result": "sort"}[last]
    run = next(r for r in hub.engine.runs(limit=1000) if r["subject"] == of and r["status"] == "running" and step in r["steps"])
    hub.db.items.set(item_for(hub, run, step), {"assignee": "amara"})
    got = rows()
    assert got[0][0].startswith(last) and got[0][1] == "Your turn" and got[1][1] != "Your turn", got


QUEUED = "Queued for the Service admin agent"


def live_url(part):
    """Where a part of the page fetches itself from, or "" where nothing in it will change by itself."""
    m = re.search(r' data-live="([^"]*)"', part.split(">", 1)[0])
    return html.unescape(m.group(1)) if m else ""


@pytest.mark.parametrize("of_page", ["/records/{}", "file"])
def test_waiting_now_marks_what_an_agent_has_and_alone_it_is_what_it_is_on_the_page(hub, of_page):
    of = _ellen(hub)
    at = App(hub).record_href(of) if of_page == "file" else of_page.format(of)
    now = lambda who="amara": held(ask(hub, "GET", at, who=who)[2], "waiting-now")  # noqa: E731
    items = [i for i in hub.db.items.find({"status": "open", "role": "workshop-service-assistant"})
             if hub.engine.run(i["run_id"])["subject"] == of]
    hub.note_worker("service-admin-agent")
    first = now()
    marks = re.findall(r'<td class="c-when"[^>]*>(.*?)</td>', first, re.S)
    assert len(items) == len(marks) == 2 and all(SPIN in m and words(m).startswith("Service assistant agent") and QUEUED in words(m) for m in marks), marks
    assert get(hub, live_url(first))[2] == first
    # a visit that waits for its day says so in the list of visits: that list is on the page, which the address says
    assert "Visit" not in words(first) and "Visit" in words(get(hub, live_url(first).split("?")[0])[2])
    # who may not see the step is not told how far an agent is with it, so nothing of theirs is asked for again
    assert "A step you may not see" in now("jo") and "aw-mark" not in now("jo") and not live_url(now("jo"))
    for i in items:
        hub.db.items.set(i.get("id") or i["_id"], {"status": "done"})
        hub.db.runs.set(i["run_id"], {"status": "completed"})
    assert now() == "" and get(hub, live_url(first))[2] == '<section class="waiting-now" id="waiting-now"></section>'


def test_what_was_started_from_a_record_keeps_itself_current_too(hub):
    at, run = _called_back(hub)
    kid = follow_up_run(hub, run)
    list_ = lambda: held(ask(hub, "GET", App(hub).record_href(at), who="noor")[2], "started-from")  # noqa: E731
    assert list_() and not live_url(list_())                                      # a person's work: no agent will change it
    hub.db.items.set(hub.engine.run(kid["id"])["item"], {"status": "claimed", "claimed_by": "service-admin-agent"})
    hub.note_worker("service-admin-agent")
    assert SPIN in list_() and get(hub, live_url(list_()), "noor")[2] == list_()


def test_a_record_with_nothing_waiting_has_no_such_part(hub):
    at = App(hub).record_href(hub.engine.run(visit_run(hub)["id"])["record"])
    assert "waiting-now" not in main_of(ask(hub, "GET", at)[2])                   # its own work is in the workflow strip


# ---- in a browser
@pytest.mark.integration   # a browser
@pytest.mark.parametrize("wide", [1280, 390])
def test_dates_and_states_line_up_down_the_page_and_nothing_is_wider_than_a_phone(hub, site, wide):  # noqa: F811
    at = _ellen(hub)
    for path in (f"/records/{at}", App(hub).record_href(at)):
        with chrome_tab(f"{site}{path}", cookie=("nova_as", "amara"), window=(wide, 800)) as (_, _, run):
            got = run("""(() => { const lefts = (c) => [...new Set([...document.querySelectorAll('.held:not(.waiting-now) td.' + c)].map((n) => Math.round(n.getBoundingClientRect().left)))];
              const add = document.querySelector('details.rec-add'); add.open = true; const list = add.querySelector('ul').getBoundingClientRect();
              const row = document.querySelector('#part-Visit tbody tr'), box = (c) => row.querySelector('.' + c).getBoundingClientRect();
              return { lists: document.querySelectorAll('.held').length, when: lefts('c-when'), state: lefts('c-state'), page: document.documentElement.scrollWidth, inner: innerWidth,
                menu: [list.left, list.right], top: box('c-name').top, date: box('c-when').top, dated: box('c-when').height }; })()""")
        assert got["lists"] >= 6 and got["page"] <= got["inner"] and 0 <= got["menu"][0] and got["menu"][1] <= got["inner"], got
        if wide > 640:
            assert len(got["when"]) == len(got["state"]) == 1 and got["when"][0] < got["state"][0] and got["date"] == got["top"], got
        else:   # a phone has the title over its date and state, each on one line
            assert got["date"] > got["top"] and got["dated"] <= 24 and len(got["when"]) == 1, got


@pytest.mark.integration   # a browser
def test_add_is_used_with_the_keyboard_and_closes_back_onto_its_button(hub, site):  # noqa: F811
    with chrome_tab(f"{site}/records/{_ellen(hub)}", cookie=("nova_as", "amara"), window=(1280, 800)) as (chrome, tab, run):
        def press(key):
            for kind in ("keyDown", "keyUp"):
                chrome.call("Input.dispatchKeyEvent", {"type": kind, **KEYS[key]}, tab)
        on, is_open = "document.activeElement.textContent.trim()", "document.querySelector('.rec-add').open"
        run("document.querySelector('.rec-add > summary').focus()")
        press("Enter"), press("Tab")
        assert run(f"[{is_open}, {on}]") == [True, "Hazard"]
        press("Escape")
        assert run(f"[{is_open}, {on}]") == [False, "Add"]
        press("Enter"), press("Tab"), press("Enter")                              # and one of its items opens its form
        assert run(UNTIL % "document.querySelector('dialog[open] form')") and run(is_open) is False
        press("Escape")
        assert run(UNTIL % "!document.querySelector('dialog[open]')") and run(on) == "Add"
        run("document.querySelector('.rec-add > summary').click(); document.querySelector('.rec-menu:not(.rec-add) > summary').click()")
        assert run(f"[{is_open}, document.querySelector('.rec-menu:not(.rec-add)').open]") == [False, True]   # one menu at a time


@pytest.mark.integration   # a browser
def test_a_row_that_changes_while_the_page_is_open_is_read_out(hub, site):  # noqa: F811
    of = _ellen(hub)
    hub.note_worker("service-admin-agent")
    with chrome_tab(f"{site}{App(hub).record_href(of)}", cookie=("nova_as", "amara"), window=(1280, 800)) as (_, _, run):
        assert QUEUED in run("document.querySelector('#waiting-now').textContent")
        item = next(i for i in hub.db.items.find({"status": "open", "role": "workshop-service-assistant"})
                    if hub.engine.run(i["run_id"])["subject"] == of)
        hub.engine.claim(M(hub, "service-admin-agent"), item.get("id") or item["_id"])
        assert run(UNTIL % "document.querySelector('#waiting-now').textContent.includes('is working on it')")
        said = run("[...document.querySelectorAll('[role=status]')].map((x) => x.textContent).filter((x) => x.startsWith('Updated: '))")
        assert len(said) == 1 and "is working on it" in said[0] and "Nothing more" not in said[0], said
