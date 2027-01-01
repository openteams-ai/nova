"""The left panel (#754): the spaces, each opening where it stands to its views and records in the order its structure prescribes (``nova/panel.py``,
``nova/web/panel.py``). Here: what is listed and for whom, what is read for it, what is kept of what a person folds, and the page's own lines."""
import json
import re
import urllib.parse

import pytest

import panel_yard as py
from conftest import M, private
from nova import panel as panels
from nova.panel import Here
from nova.setup_space import SETUP_REF
from nova.web.server import App
from test_module_added_pages import _at

VIEWS = ["List", "Board", "Calendar"]
HARBOUR = ["Harbour project", {"Views": [*VIEWS, "Due this month"], "Contents": ["Contracts+", "Reports+", "Notes", "Tasks+"]}]


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return py.a_hub(tmp_path_factory, monkeypatch)


@pytest.fixture
def y(hub):
    return py.yard(hub)


def listed(hub, who: str, here: Here | None = None) -> list:
    """The panel without Setup, whose lines are the kinds of what the organization keeps there."""
    return [x for x in py.panel(hub, who, here) if (x if isinstance(x, str) else x[0]).rstrip("+") != "Setup"]


def under(hub, who: str, node: str):
    """What is fetched for one line, as words; None: there is no such line."""
    got = hub.panel_part(M(hub, who), node)
    return got and py.drawn(hub, [got])[0]


def ask(hub, who: str, path: str, method: str = "GET", body: bytes = b"") -> tuple[int, str]:
    code, _, said = App(hub, dev=False).handle(method, path, {**_at(hub, who), **({"content-type": "application/json"} if body else {})}, body)
    return code, said.decode()


def side(hub, who: str, path: str) -> str:
    """The panel of a page."""
    code, page = ask(hub, who, path)
    assert code == 200, page[:300]
    return re.search(r'<div class="otree[^>]*data-tree="panel".*?</div>(?=<div class="sec|</nav|<p|<details)', page, re.S).group(0)


def current(html: str) -> list[str]:
    """The names of the lines the panel marks as the page's own."""
    return re.findall(r'aria-current=page[^>]*>(?:<svg.*?</svg>)?.*?class="ot-title">([^<]*)', html, re.S)


# ------------------------------------------------------------------------------------------------ what is listed
def test_the_spaces_are_listed_by_name_and_folded(hub, y):
    assert listed(hub, "una") == ["Empty shelf+", "Harbour project+", "Office manual+"]
    assert py.panel(hub, "una")[0] == "Setup+"   # first, whatever its name


def test_a_space_opens_to_its_views_then_what_it_holds(hub, y):
    assert listed(hub, "una", Here(ref=y["Harbour project"])) == ["Empty shelf+", HARBOUR, "Office manual+"]


def test_a_kind_with_nothing_in_it_has_no_line(hub, y):
    assert under(hub, "una", y["Empty shelf"]) == ["Empty shelf", {"Views": VIEWS}]
    assert under(hub, "una", y["Office manual"]) == ["Office manual", {"Views": VIEWS, "Contents": ["Handbook"]}]   # and there is no task there


def test_the_panel_is_open_to_the_record_of_the_page_and_marks_it(hub, y):
    here = Here(ref=y["Hire a boat"])
    assert listed(hub, "una", here)[1][1]["Contents"] == ["Contracts+", "Reports+", "Notes", ["Tasks", {"": [["Dredge", {"": ["Hire a boat"]}], "Paint"]}]]
    assert hub.panel(M(hub, "una"), here).current == y["Hire a boat"]
    here = Here(ref=y["Lease"])
    assert listed(hub, "una", here)[1][1]["Contents"][0] == ["Contracts", {"": ["Older+", "Lease"]}]
    assert hub.panel(M(hub, "una"), here).current == y["Lease"]


@pytest.mark.parametrize("here, line", [
    (lambda y: Here(ref=y["Harbour project"]), "{Harbour project}"),
    (lambda y: Here(ref=y["Harbour project"], view=y["due"]), "{Harbour project}#view:due-this-month"),
    (lambda y: Here(ref=y["Harbour project"], view="gone"), "{Harbour project}"),          # a view that is not there: the space
    (lambda y: Here(type="Task", space=y["Harbour project"]), "{Harbour project}#Task"),   # the list of its tasks
    (lambda y: Here(type="Workflow"), "Setup/setup#Workflow"),
    (lambda y: Here(type="Task"), ""),                                                     # every task there is: no line of the panel
    (lambda y: Here(), "")])
def test_the_line_a_page_is_on(hub, y, here, line):
    if line.endswith("#Workflow"):
        here = lambda y: Here(type=next(t for t in hub.types_found_in_setup() if t.startswith("Workflow")))   # noqa: E731
        line = f"{SETUP_REF}#{here(y).type}"
    assert hub.panel(M(hub, "una"), here(y)).current == line.format(**y)


def test_setup_opens_to_the_kinds_of_what_it_holds_also_those_there_is_none_of(hub, y):
    [(name, parts)] = [x for x in py.panel(hub, "una", Here(ref=SETUP_REF)) if not isinstance(x, str)]
    kinds = [k for rows in parts.values() for k in rows]
    assert name == "Setup" and {"Workflows", "Record types", "Record specifications", "Views"} <= set(kinds)
    assert not [k for k in kinds if k.endswith("+")]   # each is the way to its list


def test_a_new_organization_shows_setup_open_until_it_is_folded(hub):
    assert [x[0] for x in py.panel(hub, "una")] == ["Setup"]
    hub.panel_fold(M(hub, "una"), shut=[SETUP_REF])
    assert py.panel(hub, "una") == ["Setup+"]
    assert [x[0] for x in py.panel(hub, "finn")] == ["Setup"]   # each has their own


def test_records_that_no_space_holds_are_none_of_a_space_s_or_of_nova_s_own(hub, y):
    names = hub.types_in_no_space()
    assert not names & {*hub.space_types(), *hub.kept_in_any_space(), *hub.types_ruled_by_setup(), *hub.fixed_types(), "Drawing", hub.view_type()}
    assert not [t for t in names if hub.record_type(t).is_a("Member")] and names <= set(hub.types_found_in_setup())


# ------------------------------------------------------------------------------------------------ how much
def test_past_the_first_of_a_place_the_panel_says_there_is_more(hub, y, monkeypatch):
    monkeypatch.setattr(panels, "ROWS", 2)
    for n in range(4):
        py.document(hub, f"Paper {n}", y["Reports"])
    got = hub.panel_part(M(hub, "una"), y["Reports"])
    assert py.drawn(hub, [got]) == [["Reports", {"": ["Paper 0", "Paper 1"]}]] and got.more
    last = py.document(hub, "Zinc list", y["Reports"])
    deep = hub.panel(M(hub, "una"), Here(ref=last))   # the page's own record is listed however far down it is
    assert deep.current == last
    assert ["Reports", {"": ["Paper 0", "Paper 1", "Zinc list"]}] in py.drawn(hub, deep.spaces)[2][1]["Contents"]


def test_more_spaces_than_are_listed(hub, y, monkeypatch):
    monkeypatch.setattr(panels, "SPACES", 2)
    got = hub.panel(M(hub, "una"))
    assert py.drawn(hub, got.spaces)[1:] == ["Empty shelf+", "Harbour project+"] and got.more
    assert "All spaces" in side(hub, "una", "/")
    assert [x if isinstance(x, str) else x[0] for x in listed(hub, "una", Here(ref=y["Handbook"]))] == ["Empty shelf+", "Harbour project+", "Office manual"]   # and the one the page is in


class _Counted:
    """A collection of the database that says how often it is asked."""

    def __init__(self, real, name: str, said: dict):
        self.real, self.name, self.said = real, name, said

    def __getattr__(self, way: str):
        got = getattr(self.real, way)
        if way in ("find", "find_one", "aggregate", "distinct", "count_documents"):
            self.said[f"{self.name}.{way}"] = self.said.get(f"{self.name}.{way}", 0) + 1
        return got


def _asked(hub, who: str, path: str, whole: bool = False) -> dict[str, int]:
    """How often the database is asked for the panel of a page, or for the ``whole`` page, by collection and way."""
    app, me, said, at = App(hub, dev=False), M(hub, who), {}, _at(hub, who)
    with pytest.MonkeyPatch.context() as mp:
        for name in hub.db.collections():
            mp.setattr(hub.db[name], "c", _Counted(hub.db[name].c, name, said))
        if whole:
            html = app.handle("GET", path, at, b"")[2].decode()
        else:
            with hub.definitions_read_once(), hub.db.reads_once():
                hub.read_as(me)
                html = app.panel_html({"path": path, "query": {}, "me": me}, me)
    assert "Harbour project" in html
    return said


def _copies(hub, ref: str, n: int, start: int = 0) -> None:
    """``n`` more rows like the one of ``ref``, each under its own name, counted from ``start``."""
    row = hub.db.records.get(ref)
    kind = ref.partition("/")[0]
    hub.db.records.insert_many([{**json.loads(json.dumps(row, default=str)), "_id": f"{kind}/copy-{i}", "id": f"copy-{i}", "key": f"COPY-{i}", "kn": i, "assignee": None, "reporter": None,
                                 "data": {**row["data"], "id": f"copy-{i}", ("name" if "name" in row["data"] else "title"): f"Copy {i:03}"}} for i in range(start, start + n)])


@pytest.mark.parametrize("many", [
    lambda hub, y, n, start=0: _copies(hub, y["Empty shelf"], n or 500, start),
    lambda hub, y, n, start=0: _copies(hub, y["Notes"], n or 300, start)], ids=["spaces", "records"])
@pytest.mark.parametrize("page, whole", [("/", False), ("/records/{Hire a boat}", False), ("/records/{Hire a boat}", True), ("/records/{Contracts}", True)])
def test_a_page_asks_the_database_as_often_however_much_there_is(hub, y, monkeypatch, many, page, whole):
    monkeypatch.setattr("nova.restrictions._TTL", 3600.0)   # (read again every other second, else)
    for n in ("Annex", "Boathouse"):
        py.space(hub, n)
    hub.panel_fold(M(hub, "una"), [y["Harbour project"]])
    path = page.format(**y)
    # one more before counting: what another part of the page had already read of the one there was, the panel reads for all it alone names,
    # in one question however many those are, so it is counted with one of them as with hundreds
    many(hub, y, 1)
    _asked(hub, "una", path, whole)
    few = _asked(hub, "una", path, whole)
    many(hub, y, 0, 1)
    _asked(hub, "una", path, whole)
    assert _asked(hub, "una", path, whole) == few


def test_a_page_asks_the_database_as_often_however_much_is_pinned(hub, y, monkeypatch):
    monkeypatch.setattr("nova.restrictions._TTL", 3600.0)
    una, places = M(hub, "una"), [py.space(hub, f"Dock {n}") for n in range(12)]
    own, everyone = ([f"{at}#view:{py.view(hub, f'{name} {n}', p)}" for n, (at, p) in enumerate(of)] for name, of in (
        ("Tides", [(p, p) for p in places[:4]]), ("Yard", [(SETUP_REF, None)] * 5)))
    tabs = [f"{p}#view:base-space-board-{p.partition('/')[2]}" for p in places[4:8]]
    for p in places:   # and each limited to somebody, which is asked of each
        private(hub, p, people=["una"])
    few, more = [*places[8:10], *own[:2], *tabs[:2], *everyone[:2]], [*places[10:], *own[2:], *tabs[2:], *everyone[2:]]
    for pin in few:
        hub.panel_pin(una, pin)
    _asked(hub, "una", "/")
    once = _asked(hub, "una", "/")
    for pin in more:
        hub.panel_pin(una, pin)
    assert len(hub.panel(una).pins) == len(few) + len(more) == 17
    _asked(hub, "una", "/")
    assert _asked(hub, "una", "/") == once


# ------------------------------------------------------------------------------------------------ who sees what
def test_a_space_somebody_is_kept_out_of_is_not_there_for_them(hub, y):
    before = listed(hub, "bo")
    private(hub, y["Harbour project"], people=["una"])
    assert before == ["Empty shelf+", "Harbour project+", "Office manual+"]
    assert listed(hub, "bo") == ["Empty shelf+", "Office manual+"] and "Harbour project+" in listed(hub, "una")
    # nor by asking for it, for a line in it, or for what is kept in it
    for node in (y["Harbour project"], f"{y['Harbour project']}#Task", y["Contracts"], y["Dredge"]):
        assert under(hub, "bo", node) is None and under(hub, "una", node), node
        assert ask(hub, "bo", f"/panel/in?node={urllib.parse.quote(node, safe='')}")[0] == 404
    never = ask(hub, "bo", "/panel/in?node=Space/no-such")
    there = ask(hub, "bo", f"/panel/in?node={y['Harbour project']}")
    assert (never[0], re.sub(r"\d", "", never[1])) == (there[0], re.sub(r"\d", "", there[1]))   # told as one that never was
    assert hub.panel(M(hub, "bo"), Here(ref=y["Dredge"])).current == "" and listed(hub, "bo", Here(ref=y["Dredge"])) == ["Empty shelf+", "Office manual+"]


def test_the_page_of_a_record_somebody_may_not_open_has_the_panel_of_any_page_that_is_not_there(hub, y):
    private(hub, y["Hire a boat"], people=["una"])
    page = lambda ref: App(hub).panel_html({"path": f"/records/{ref}", "query": {}}, M(hub, "bo"))   # noqa: E731
    assert page(y["Hire a boat"]) == page("Task/no-such") and "Due this month" not in page(y["Hire a boat"]) and "Due this month" in page(y["Dredge"])
    assert hub.panel(M(hub, "bo"), Here(ref=y["Hire a boat"])) == hub.panel(M(hub, "bo"), Here(ref="Task/no-such"))
    assert App(hub).panel_here({"path": f"/records/{y['Hire a boat']}"}, M(hub, "bo")) == Here()   # nor is what it may be a part of asked for
    hub.write_limit({"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}, y["Hire a boat"], "see", [], [])
    # a view of a space somebody is kept out of says no more
    private(hub, y["Harbour project"], people=["una"])
    view = f"{hub.view_type()}/{y['due']}"
    assert hub.panel(M(hub, "una"), Here(ref=view)).current == f"{y['Harbour project']}#view:{y['due']}"
    assert hub.panel(M(hub, "bo"), Here(ref=view)) == hub.panel(M(hub, "bo"), Here(ref="Task/no-such"))


def test_a_place_somebody_is_kept_out_of_leaves_no_gap(hub, y, monkeypatch):
    monkeypatch.setattr(panels, "ROWS", 2)
    private(hub, y["Contracts"], people=["una"])
    got = hub.panel_part(M(hub, "bo"), y["Harbour project"])
    names = py.drawn(hub, [got])[0][1]["Contents"]
    assert names == ["Reports+", "Notes", "Tasks+"] and not got.more   # two of the outline and no word of a third
    assert hub.panel_part(M(hub, "una"), y["Harbour project"]).more
    assert under(hub, "bo", y["Lease"]) is None
    hub.panel_fold(M(hub, "bo"), [y["Contracts"], y["Harbour project"]])   # what somebody had open before they were kept out
    assert "Contracts" not in json.dumps(listed(hub, "bo"))


def test_a_task_opens_only_for_who_may_read_something_under_it(hub, y):
    private(hub, y["Hire a boat"], people=["una"])
    tasks = f"{y['Harbour project']}#Task"
    assert under(hub, "una", tasks) == ["Tasks", {"": ["Dredge+", "Paint"]}]
    assert under(hub, "bo", tasks) == ["Tasks", {"": ["Dredge", "Paint"]}]


def test_a_member_in_no_group_an_agent_and_a_service_have_what_their_lists_have(hub, y):
    hub.add_member(M(hub, "una"), {"id": "ned", "name": "Ned Alderwood", "kind": "person", "roles": []})
    lines = {"ned": 4, "mel": 4, "yard-agent": 1, "dock-portal": 0}
    for who, n in lines.items():
        me = M(hub, who)
        spaces = [f"{r['resourceType']}/{r['id']}" for r in hub.search_records(me, "Space")] if hub.may_read(me, "Space") else []
        got = hub.panel(me, Here(ref=y["Harbour project"]))
        assert {n.id for n in got.spaces if n.id != SETUP_REF} == {s for s in spaces if s != SETUP_REF}, who
        seen = {n.id for n in hub._panel_every(got.spaces) if n.what == "record"}
        for t in ("Document", "DocumentFolder", "Task"):
            may = {f"{r['resourceType']}/{r['id']}" for r in hub.search_records(me, t)} if hub.may_read(me, t) else set()
            assert {r for r in seen if r.startswith(t + "/")} <= may, (who, t)
        rows = next((x[1] for x in listed(hub, who, Here(ref=y["Harbour project"])) if not isinstance(x, str)), {}).get("Contents", [])
        assert rows == (["Contracts+", "Reports+", "Notes", "Tasks+"][-n:] if n else []), who


def test_a_type_somebody_may_not_read_has_no_line(hub, y, monkeypatch):
    from conftest import off_the_list
    off_the_list(hub, monkeypatch, ["Task"], "bo")
    assert under(hub, "bo", y["Harbour project"])[1]["Contents"] == ["Contracts+", "Reports+", "Notes"]
    assert under(hub, "bo", f"{y['Harbour project']}#Task") is None
    assert under(hub, "una", y["Harbour project"])[1]["Contents"][-1] == "Tasks+"


# ------------------------------------------------------------------------------------------------ what a person folds
def test_what_a_person_opens_and_folds_is_kept_for_them_alone(hub, y):
    una = M(hub, "una")
    hub.panel_fold(una, [y["Harbour project"], y["Contracts"]])
    assert listed(hub, "una")[1][1]["Contents"][0] == ["Contracts", {"": ["Older+", "Lease"]}]
    assert listed(hub, "finn") == ["Empty shelf+", "Harbour project+", "Office manual+"]
    hub.panel_fold(una, shut=[y["Harbour project"]])
    assert listed(hub, "una")[1] == "Harbour project+"
    assert listed(hub, "una", Here(ref=y["Harbour project"]))[1] == "Harbour project+"   # its own page does not open it again
    assert listed(hub, "una", Here(ref=y["Notes"]))[1][0] == "Harbour project"           # a record in it does: it is there to be seen


def test_only_so_much_is_kept_open(hub, monkeypatch):
    una = M(hub, "una")
    monkeypatch.setattr(panels, "OPEN_SPACES", 2)
    hub.panel_fold(una, ["Space/a", "Space/a#Task", "Space/b", "Space/c", "DocumentFolder/x"])
    assert hub.panel_kept(una)["open"] == ["Space/a#Task", "Space/b", "Space/c", "DocumentFolder/x"]   # the space opened first is folded again
    hub.panel_fold(una, [f"DocumentFolder/f{i}" for i in range(200)])
    assert len(hub.panel_kept(una)["open"]) == panels.OPEN
    hub.panel_fold(una, ["not a line", "x" * 500, 7, None])
    kept = hub.panel_kept(una)["open"]
    assert len(kept) == panels.OPEN and "not a line" not in kept


def test_what_is_no_line_is_refused_or_left_out(hub, y):
    asks = lambda **says: ask(hub, "una", "/api/panel", "POST", json.dumps(says).encode())[0]   # noqa: E731
    assert asks(open=[{"a": 1}, ["b"], 3, y["Contracts"]], shut=[None]) == 200 and hub.panel_kept(M(hub, "una")) == {"open": [y["Contracts"]], "shut": [], "pins": []}
    assert asks(open="Setup/setup") == 422
    inside = lambda node: ask(hub, "una", f"/panel/in?node={urllib.parse.quote(node, safe='')}")[0]   # noqa: E731
    assert [inside(n) for n in (f"{y['Harbour project']}#Task", y["Dredge"], f"{y['Dredge']}#Task", f"{y['Contracts']}#Document")] == [200, 200, 404, 404]


def test_a_record_whose_place_is_kept_as_its_text_is_there_as_any_other(hub, y):
    """As a form gives it: ``owned_by`` is the reference's text, and not ``{"reference": …}``."""
    una = M(hub, "una")
    made = {t: py.ref(hub.create_record(una, "Document", {"title": t, "owned_by": place})) for t, place in (("Ledger", y["Harbour project"]), ("Minutes", y["Reports"]))}
    assert hub.records.read(*made["Ledger"].split("/"))["owned_by"] == y["Harbour project"]
    assert py.panel(hub, "una", Here(ref=made["Minutes"]))[2] == ["Harbour project", {
        "Views": [*VIEWS, "Due this month"], "Contents": ["Contracts+", ["Reports", {"": ["Minutes"]}], "Ledger", "Notes", "Tasks+"]}]
    hub.db.records.update({"_id": y["Lease"]}, {"$set": {"data.owned_by": y["Contracts"]}})
    hub.db.records.update({"_id": y["Older"]}, {"$set": {"data.owned_by": y["Contracts"]}})
    assert next(n for n in hub.panel_part(una, y["Contracts"]).parts[0][1] if n.id == y["Lease"])


def test_the_page_of_a_record_that_is_kept_nowhere_is_not_in_a_space(hub, y):
    hub.db.records.update({"_id": y["Notes"]}, {"$unset": {"data.owned_by": ""}})
    hub.panel_fold(M(hub, "una"), [y["Harbour project"]])   # (what is in a space is read, and the page's own record with it)
    assert hub.panel(M(hub, "una"), Here(ref=y["Notes"])).current == ""   # (documents are a space's: Setup has no line of them)


def test_reading_a_page_keeps_nothing_and_opening_a_line_does(hub, y):
    ask(hub, "una", f"/records/{y['Lease']}")
    ask(hub, "una", f"/panel/in?node={y['Harbour project']}")
    assert hub.db.panels.get("una") is None
    code, said = ask(hub, "una", "/api/panel", "POST", json.dumps({"open": [y["Harbour project"]], "shut": [y["Office manual"]]}).encode())
    assert code == 200, said
    assert hub.panel_kept(M(hub, "una")) == {"open": [y["Harbour project"]], "shut": [y["Office manual"]], "pins": []}
    assert ask(hub, "una", "/api/panel", "POST", b'{"open": "all"}')[0] == 422


# ------------------------------------------------------------------------------------------------ the page
def test_a_page_marks_its_own_line_once(hub, y):
    space = urllib.parse.quote(y["Harbour project"], safe="")
    for path, name in ((f"/records/{y['Hire a boat']}", "Hire a boat"), (f"/records/{y['Harbour project']}", "Harbour project"),
                       (f"/records/{y['Harbour project']}?tab=view-{y['due']}", "Due this month"), (f"/records/Task?in={space}", "Tasks"),
                       (f"/records/Document/new?owned_by={y['Contracts']}", "Contracts")):
        assert current(side(hub, "una", path)) == [name], path
    assert current(side(hub, "una", "/")) == []


def test_a_closed_line_says_where_to_go_without_the_script_and_an_open_one_is_drawn(hub, y):
    html = side(hub, "una", f"/records/{y['Lease']}")
    assert f'<a href="/records/{y["Reports"]}">Open its page</a>' in html
    opened = re.findall(r'<details data-id="([^"]+)" open data-now>', html)
    assert opened == [y["Harbour project"], y["Contracts"]]   # for this page: the script says so, and the next page has them open
    hub.panel_fold(M(hub, "una"), opened)
    html = side(hub, "una", f"/records/{y['Lease']}")
    assert "data-now" not in html and re.findall(r'<details data-id="([^"]+)" open>', html) == opened


def test_what_is_fetched_for_a_line_is_what_the_page_draws_there(hub, y):
    whole = side(hub, "una", f"/records/{y['Lease']}")
    hub.panel_fold(M(hub, "una"), [y["Contracts"]])
    code, part = ask(hub, "una", f"/panel/in?node={y['Contracts']}")
    assert code == 200 and part.startswith('<ul class="ot-list"')
    names = re.findall(r'class="ot-title">([^<]*)', part)
    assert names == ["Older", "Lease"] and all(f'class="ot-title">{n}<' in whole for n in names)


def test_a_line_of_a_kind_leads_to_its_list_in_the_space(hub, y):
    assert f'href="/records/Task?in={urllib.parse.quote(y["Harbour project"], safe="")}"' in side(hub, "una", f"/records/{y['Harbour project']}")


def test_a_space_offers_what_may_be_made_in_it_to_who_may_make_it(hub, y, monkeypatch):
    html = side(hub, "una", f"/records/{y['Harbour project']}")
    offered = re.search(r'aria-label="Add to Harbour project">.*?</ul>', html, re.S).group(0)
    assert "New task" in offered and "New document folder" in offered
    assert 'href="/start?in=setup"' in html
    agent = App(hub).panel_html({"path": f"/records/{y['Harbour project']}", "query": {}}, M(hub, "yard-agent"))   # which makes nothing there
    assert "/start?in=setup" not in agent and "Harbour project" in agent
    assert 'aria-label="New space"' in html
    assert "Add to Harbour project" not in side(hub, "mel", f"/records/{y['Harbour project']}") or hub.may_write(M(hub, "mel"), "Task")
    monkeypatch.setattr(App, "setup_makes", lambda self, me: [])
    assert "/start?in=setup" not in side(hub, "una", "/")
