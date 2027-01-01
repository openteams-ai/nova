"""An organization's own action that only gives a list (#770, nova/list_actions.py): it changes nothing, it runs as the person looking, and a row
that names a record they may not open is not there."""
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from conftest import M, off_the_list
from nova import actions, context_actions, gates, list_actions
from nova.hub import Invalid
from nova.web.server import App, make_handler
from test_context_action import SLIP, made  # noqa: F401  (the slip, its audits and who may read which)
from test_own_actions import a_problem, approved
from test_web import call, token

# the slip borrowed from test_context_action gives its wage a list of its own, as a type from before #782 could: what Nova goes on reading
pytestmark = pytest.mark.usefixtures("field_lists_of_old")

CODE = """def run(input, nova):
    found = nova.records.find('Audit', sort='title')
    rows = [{'what': r['fields']['title'], 'where': r['ref'], 'tone': 'attention'} for r in found]
    mine = input['record']
    if mine:
        rows.append({'what': str(mine['fields']['note']) + ' / ' + str(mine['fields']['wage']), 'where': None})
    return {'rows': rows}
"""
ROWS = """def run(input, nova):
    return {'rows': [{'what': r['fields']['title'], 'where': r['ref']} for r in nova.records.find('Audit', sort='title')]}
"""
COLUMNS = [{"name": "what", "type": "string", "label": "What"}, {"name": "where", "type": "reference", "label": "Where"}]


def listing(**over):
    doc = {"id": "open", "title": "What is open", "record": "Slip", "gives": "list", "reads": ["note", "wage"], "asks": {"Audit": ["title"]},
           "output": COLUMNS, "code": CODE}
    return json.dumps({**doc, **over})


@pytest.fixture
def listed(made):  # noqa: F811
    hub, refs = made
    approved(hub, listing())
    return hub, refs


def rows(hub, who, ref):
    return [r["cells"][0] for r in list_actions.worked_out(hub, M(hub, who), "own.open", ref)["rows"]]


def naming(hub, *refs):
    """The action, made to name ``refs`` whoever looks, as one that had their addresses written in it would."""
    code = f"def run(input, nova):\n    return {{'rows': [{{'what': 'words about ' + r, 'where': r}} for r in {list(refs)!r}]}}\n"
    approved(hub, listing(reads=[], asks={}, code=code))


def test_each_person_is_given_what_they_may_read(listed):
    hub, refs = listed
    assert rows(hub, "amara", refs["slip"])[:-1] == ["Audit of acme", "Audit of cove"]
    assert rows(hub, "liam", refs["slip"])[:-1] == ["Audit of bolt", "Audit of cove"]
    got = list_actions.worked_out(hub, M(hub, "amara"), "own.open", refs["slip"])
    assert got["rows"][0]["cells"][1]["ref"] == refs["audit_acme"] and got["rows"][0]["tone"] == "attention"
    assert [c["label"] for c in got["columns"]] == ["What", "Where"]


def test_a_field_closed_to_the_person_is_not_given(listed, monkeypatch):
    hub, refs = listed
    allowed = hub.allowed
    monkeypatch.setattr(hub, "allowed", lambda m, act, obj: False if m["id"] == "amara" and obj == ("scheme", "workshop-visits") else allowed(m, act, obj))
    assert rows(hub, "amara", refs["slip"])[-1] == "Fix the gate / None"


def test_a_row_about_a_record_the_person_may_not_open_is_not_there(listed):
    hub, refs = listed
    naming(hub, refs["audit_bolt"], refs["audit_cove"], "Audit/nothing")
    assert rows(hub, "amara", refs["slip"]) == [f"words about {refs['audit_cove']}"]


def test_a_list_of_a_type_the_person_may_not_read_says_which_list_to_be_put_on(listed, monkeypatch):
    hub, refs = listed
    off_the_list(hub, monkeypatch, ["Audit"], "liam")
    with pytest.raises(list_actions.Failed, match="may not read audits. A policy owner puts .* on the View list of Audit"):
        rows(hub, "liam", refs["slip"])


def test_only_a_person_is_given_a_list(listed):
    hub, refs = listed
    for who in ({"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}, {**M(hub, "amara"), "kind": "agent"}):
        with pytest.raises(list_actions.Failed):
            list_actions.worked_out(hub, who, "own.open", refs["slip"])


def test_a_person_who_may_not_read_the_record_of_the_page_is_given_nothing_of_it(listed, monkeypatch):
    hub, refs = listed
    approved(hub, listing(record="Audit", reads=["title"], asks={}, code="def run(input, nova):\n    return {'rows': [{'what': str(input['record'])}]}\n"))
    allowed = hub.read_record
    from nova.hub import Denied

    def closed(member, ref, *a, **k):
        if (member["id"], ref) == ("amara", refs["audit_acme"]):
            raise Denied("no")
        return allowed(member, ref, *a, **k)
    monkeypatch.setattr(hub, "read_record", closed)
    assert rows(hub, "amara", refs["audit_acme"]) == ["None"]


@pytest.mark.parametrize("over, words", [
    ({"writes": {"set": ["note"]}, "code": "def run(input, nova):\n    return {}\n"}, "take out writes"),
    ({"writes": {"comment": True}, "params": [{"name": "by", "type": "member"}], "code": "def run(input, nova):\n    return {}\n"}, "take out writes"),
    ({"fetches": [{"id": "x", "address": "https://example.org/list", "why": "the list"}]}, "take out fetches"),
    ({"goes_on": True}, "take out goes_on"),
    ({"params": [{"name": "who", "type": "string", "required": True}]}, "who is required"),
    ({"output": []}, "the columns of the list"),
    ({"output": [{"name": "who", "type": "member"}]}, "a column of a list is one of"),
    ({"output": [{"name": "tone", "type": "string"}]}, "no column has that name"),
    ({"gives": "table"}, 'gives: "list"'),
])
def test_an_action_that_does_more_than_give_a_list_is_refused(made, over, words):  # noqa: F811
    hub, _ = made
    with pytest.raises(Invalid) as e:
        approved(hub, listing(**over))
    a_problem(e.value.problems, words)


def test_its_approver_reads_that_it_changes_nothing_and_it_is_no_gate_and_shows_no_step(listed):
    a = actions.parse(listing())
    assert a.writes_in_words() == "gives a list; changes nothing"
    assert "gives a list" in gates.unfit(a) and "gives a list" in context_actions.unfit(a)


@pytest.mark.parametrize("answer", ["{'rows': 'x'}", "{'rows': [{'other': 1}]}", "{'rows': [{'what': 'a', 'tone': 'red'}]}", "{'rows': [{'what': ['a']}]}",
                                    "{'rows': [{'where': 'https://example.org'}]}", "{'rows': [{}] * 201}", "{'rows': [], 'html': '<b>'}", "{}"])
def test_an_answer_out_of_form_is_not_shown(listed, answer):
    hub, refs = listed
    approved(hub, listing(reads=[], asks={}, code=f"def run(input, nova):\n    return {answer}\n"))
    with pytest.raises(list_actions.Failed, match="couldn't be worked out"):
        list_actions.worked_out(hub, M(hub, "amara"), "own.open", refs["slip"])


def test_one_that_takes_too_long_is_not_shown(listed, monkeypatch):
    hub, refs = listed
    monkeypatch.setattr(list_actions, "WITHIN", -1.0)   # every question is asked too late, and a code that goes on anyway gives half a list
    approved(hub, listing(reads=[], code="def run(input, nova):\n    try:\n        nova.records.find('Audit')\n    except Exception:\n        pass\n    return {'rows': []}\n"))
    with pytest.raises(list_actions.Failed, match="too long"):
        list_actions.worked_out(hub, M(hub, "amara"), "own.open", refs["slip"])
    monkeypatch.setattr(list_actions, "TIMEOUT", 0.2)
    approved(hub, listing(reads=[], asks={}, code="def run(input, nova):\n    while True:\n        pass\n"))
    with pytest.raises(list_actions.Failed, match="too long"):
        list_actions.worked_out(hub, M(hub, "amara"), "own.open", refs["slip"])


# ------------------------------------------------------------------------------------------------ where it is shown
def screen(**widget):
    return json.dumps({"id": "slip-page", "title": "Slip", "for": "Slip", "shows": True,
                       "tab": [{"label": "Slip", "fields": ["title", {"widget": "list", "action": "own.open", "title": "Open audits", **widget}]}]})


def view_of(**over):
    return json.dumps({"id": "open", "title": "Open", "widget": [{"kind": "list", "action": "own.open", "title": "Open audits"}], **over})


@pytest.fixture
def placed(listed):
    hub, refs = listed
    approved(hub, listing(reads=[], code=ROWS))
    hub.approve(M(hub, "amara"), "screen", "slip-page", hub.propose("screen", M(hub, "rana"), screen(), "x")["version"])
    hub.approve(M(hub, "amara"), "type", "Slip", hub.propose("type", M(hub, "rana"), json.dumps({**SLIP, "screens": {"view": "slip-page"}}), "x")["version"])
    hub.save_view(M(hub, "amara"), view_of())
    return hub, refs


@pytest.fixture
def web(placed):
    hub, refs = placed
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield Web(hub, f"http://127.0.0.1:{httpd.server_port}"), refs
    httpd.shutdown()
    httpd.server_close()


class Web:
    def __init__(self, hub, base):
        self.hub, self.base = hub, base


def get(app, hub, address, who="amara"):
    return call(app.base, "GET", address, token(hub, who))


def test_the_page_is_drawn_first_and_the_rows_are_asked_for_after(web, monkeypatch):
    app, refs = web
    hub = app.hub
    ran = []
    real = list_actions.worked_out
    monkeypatch.setattr(list_actions, "worked_out", lambda *a: ran.append(a) or real(*a))
    address = f"/listed/screen/slip-page/own.open?of={refs['slip'].replace('/', '%2F')}"
    status, page = get(app, hub, f"/records/{refs['slip']}")
    assert status == 200 and "Open audits" in page and "data-listed" in page and "Audit of acme" not in page and not ran
    status, rows_ = get(app, hub, address + "&part=first")
    assert status == 200 and "Audit of acme" in rows_ and "Audit of bolt" not in rows_ and "<h1" not in rows_
    assert "Audit of bolt" in get(app, hub, address + "&part=first", "liam")[1] and "Audit of acme" not in get(app, hub, address + "&part=first", "liam")[1]
    status, all_of_it = get(app, hub, address)
    assert status == 200 and "data-listed" in all_of_it and "part=all" in all_of_it


def test_one_that_fails_leaves_a_sentence_and_the_page_standing(web, monkeypatch):
    app, refs = web
    hub = app.hub
    monkeypatch.setattr(list_actions, "TIMEOUT", 0.2)
    approved(hub, listing(reads=[], asks={}, code="def run(input, nova):\n    while True:\n        pass\n"))
    assert get(app, hub, f"/records/{refs['slip']}")[0] == 200
    status, out = get(app, hub, f"/listed/screen/slip-page/own.open?of={refs['slip']}&part=all")
    assert status == 200 and "took too long" in out


def test_a_card_shows_the_first_rows_and_the_way_to_all_of_them(web):
    app, refs = web
    hub = app.hub
    approved(hub, listing(reads=[], asks={}, code="def run(input, nova):\n    return {'rows': [{'what': 'row %d' % n} for n in range(30)]}\n"))
    address = f"/listed/screen/slip-page/own.open?of={refs['slip']}"
    first, every = get(app, hub, address + "&part=first")[1], get(app, hub, address + "&part=all")[1]
    assert "row 19" in first and "row 20" not in first and "All of it" in first
    assert "row 29" in every and "All of it" not in every


def test_only_a_list_a_definition_places_somewhere_is_worked_out_there(web):
    app, refs = web
    hub = app.hub
    approved(hub, listing(id="other", reads=[], code=ROWS))
    assert get(app, hub, f"/listed/screen/slip-page/own.other?of={refs['slip']}&part=all")[0] == 404
    assert get(app, hub, f"/listed/screen/slip-page/own.open?of={refs['audit_cove']}&part=all")[0] == 404
    assert get(app, hub, "/listed/view/open/own.other?part=all")[0] == 404


def test_a_view_shows_it_with_no_record(web):
    app, refs = web
    hub = app.hub
    status, page = get(app, hub, "/views/open")
    assert status == 200 and "data-listed" in page and "Audit of acme" not in page
    status, out = get(app, hub, "/listed/view/open/own.open?part=all")
    assert status == 200 and "Audit of acme" in out and "Audit of bolt" not in out


@pytest.mark.parametrize("widget, words", [({"type": "Audit"}, "nothing of what it shows"), ({"action": "own.none"}, "there is no action")])
def test_a_screen_that_names_no_list_is_refused(listed, widget, words):
    hub, _ = listed
    with pytest.raises(Invalid) as e:
        hub.approve(M(hub, "amara"), "screen", "slip-page", hub.propose("screen", M(hub, "rana"), screen(**widget), "x")["version"])
    a_problem([str(e.value), *e.value.problems], words)


def test_a_view_of_one_record_and_an_action_that_reads_one_are_refused_on_a_view(listed):
    from nova import views
    hub, _ = listed
    with pytest.raises(Exception) as e:
        views.parse(view_of(of="Client"), hub)
    a_problem(e.value.problems, "a view of no record")
    with pytest.raises(Exception) as e:
        views.parse(view_of(), hub)
    a_problem(e.value.problems, "reads fields of a Slip")


@pytest.mark.integration   # a browser
def test_in_a_browser_the_card_fills_in_after_the_page_and_a_slow_one_leaves_it_standing(placed, monkeypatch):
    from test_type_form_in_browser import opened
    hub, refs = placed
    with opened(hub) as page:
        page.go(f"/records/{refs['slip']}", "amara")
        page.until('document.querySelector("[data-listed]")?.textContent.includes("Audit of acme")')
        monkeypatch.setattr(list_actions, "TIMEOUT", 0.2)
        approved(hub, listing(reads=[], asks={}, code="def run(input, nova):\n    while True:\n        pass\n"))
        page.go(f"/records/{refs['slip']}")
        page.until('document.querySelector("[data-listed]")?.textContent.includes("took too long")')
        assert page.run('document.querySelector("h1").textContent.includes("Slip")')
        assert page.run("document.documentElement.scrollWidth <= window.innerWidth")


# ------------------------------------------------------------------------------------------------ with no row
NONE = "def run(input, nova):\n    return {'rows': []}\n"


def card_of(app, hub, refs, who="amara"):
    return get(app, hub, f"/listed/screen/slip-page/own.open?of={refs['slip']}&part=first", who)[1]


def placed_again(hub, **widget):
    hub.approve(M(hub, "amara"), "screen", "slip-page", hub.propose("screen", M(hub, "rana"), screen(**widget), "again")["version"])


def test_a_widget_that_says_hide_is_not_there_with_no_row_and_says_its_words_otherwise(web):
    app, refs = web
    hub = app.hub
    approved(hub, listing(reads=[], code=NONE))
    assert "Nothing yet." in card_of(app, hub, refs)
    placed_again(hub, empty="No audit is open.")
    assert "No audit is open." in card_of(app, hub, refs)
    placed_again(hub, empty="hide")
    assert "data-hide" in card_of(app, hub, refs) and "Nothing yet." not in card_of(app, hub, refs)


def test_a_card_that_says_hide_still_says_it_left_rows_out_or_failed(web):
    app, refs = web
    hub = app.hub
    placed_again(hub, empty="hide")
    approved(hub, listing(reads=[], code=f"def run(input, nova):\n    return {{'rows': [{{'what': 'x', 'where': '{refs['audit_bolt']}'}}]}}\n"))
    said = card_of(app, hub, refs)
    assert "Some records may not be shown." in said and "data-hide" not in said
    approved(hub, listing(reads=[], code="def run(input, nova):\n    raise ValueError()\n"))
    said = card_of(app, hub, refs)
    assert "be worked out" in said and "data-hide" not in said


@pytest.mark.integration   # a browser
def test_in_a_browser_a_card_that_says_hide_goes_when_it_has_no_row(placed):
    from test_type_form_in_browser import opened
    hub, refs = placed
    placed_again(hub, empty="hide")
    approved(hub, listing(reads=[], code=NONE))
    with opened(hub) as page:
        page.go(f"/records/{refs['slip']}", "amara")
        page.until('!document.querySelector("[data-listed]") && !document.querySelector("main").textContent.includes("Open audits")')


# ------------------------------------------------------------------------------------------------ picked in the editors
def test_an_editor_offers_only_the_lists_that_can_be_shown_there(listed):
    hub, _ = listed
    approved(hub, listing(reads=[], code=ROWS))
    approved(hub, listing(id="of-slip", title="Of a slip"))   # reads the slip's note
    assert [a["id"] for a in list_actions.offered(hub, None)] == ["own.open"]
    assert [a["id"] for a in list_actions.offered(hub, "Audit")] == ["own.open"]
    assert [a["id"] for a in list_actions.offered(hub, "Slip")] == ["own.of-slip", "own.open"]


# what a select of the popup is set to, as a person picking it does
PICK = """
const pick = (id, v) => { const s = document.getElementById(id); s.value = v; s.dispatchEvent(new Event("change")); };
const has = (id) => !!document.getElementById(id);
"""


@pytest.mark.integration   # a browser
def test_in_the_editors_what_a_list_lists_is_picked_and_what_was_set_comes_back(placed):
    from test_canvas_popup_in_browser import script, settled
    from test_type_form_in_browser import opened
    hub, _ = placed
    hub.save_view(M(hub, "amara"), json.dumps({"id": "due", "title": "Due", "widget": [
        {"kind": "list", "title": "Audits", "type": "Audit", "where": "record.title != 'x'", "limit": 5}]}))
    with opened(hub) as tab:
        tab.go("/define/views/due/edit", "amara")
        settled(tab)
        got = script(tab, PICK + """
          const before = await text();
          const value = (id) => document.getElementById(id)?.value ?? null;
          cards()[0].click();
          pick("dz-w-lists", "action");
          const shown = [has("dz-w-action"), has("dz-limit")];
          primary();
          document.getElementById("dz-undo").click();      // one Done is one Undo
          cards()[0].click();
          const undone = [value("dz-w-lists"), value("dz-limit")];
          primary();
          document.getElementById("dz-redo").click();
          cards()[0].click();
          pick("dz-w-lists", "records");                   // back, after a Done: as it was set
          const back = value("dz-limit");
          primary();
          const after = await text();
          cards()[0].click();
          pick("dz-w-lists", "action");
          primary();
          return JSON.stringify({ before, shown, undone, back, after, given: await text() });""")
        assert got["shown"] == [True, False] and got["undone"] == ["records", "5"] and got["back"] == "5"
        widget = json.loads(got["given"])["widget"][0]
        assert widget["action"] == "own.open" and not {"type", "where", "limit", "$was"} & set(widget)
        assert json.loads(got["after"]) == json.loads(got["before"])
        tab.go("/define/screens/slip-page/edit")
        settled(tab)
        got = script(tab, PICK + """
          cards()[1].click();
          pick("dz-w-lists", "records");
          pick("dz-w-type", "Audit");
          const where = document.getElementById("dz-w-where");
          where.value = "record.title != 'x'"; where.dispatchEvent(new Event("input"));
          pick("dz-w-lists", "action");
          const shown = [has("dz-w-action"), has("dz-w-type"), has("dz-w-where")];
          primary();
          cards()[1].click();
          pick("dz-w-lists", "records");
          const back = [document.getElementById("dz-w-type").value, document.getElementById("dz-w-where").value];
          pick("dz-w-lists", "action");
          primary();
          const given = await text();
          return JSON.stringify({ shown, given, back });""")
        assert got["shown"] == [True, False, False] and got["back"] == ["Audit", "record.title != 'x'"]
        assert "own.open" in got["given"] and "$was" not in got["given"] and "record.title" not in got["given"]


@pytest.mark.integration   # a browser
def test_in_the_view_editor_with_no_list_in_force_it_says_where_to_make_one(listed):
    from test_type_form_in_browser import opened
    hub, _ = listed
    with opened(hub) as tab:
        tab.go("/define/views/new", "amara")
        tab.until('document.getElementById("dz-settings")?.textContent')
        tab.click('#dz-palette [data-kind="list"]')
        tab.until('document.getElementById("dz-w-none")')
        assert tab.run('document.querySelector("#dz-w-none a").getAttribute("href")') == "/actions/new"
        assert tab.run('[...document.getElementById("dz-w-lists").options].every((o) => o.value !== "action")')


def test_a_list_says_the_sentences_under_it_and_nothing_that_is_not_one(listed):
    hub, refs = listed
    says = lambda notes: approved(hub, listing(reads=[], asks={}, code=f"def run(input, nova):\n    return {{'rows': [], 'notes': {notes!r}}}\n"))
    says(["One thing to know.", "  "])
    assert list_actions.worked_out(hub, M(hub, "amara"), "own.open", refs["slip"])["notes"] == ["One thing to know."]
    for wrong in ("not a list", ["x"] * 6, ["x" * 501], [5]):
        says(wrong)
        with pytest.raises(list_actions.Failed):
            list_actions.worked_out(hub, M(hub, "amara"), "own.open", refs["slip"])
