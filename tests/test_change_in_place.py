"""A value changed where a list shows it: a view's table or list of records with ``"edit": true`` draws each value the reader
may change as the link to a form of that one field (``nova/web/in_place.py``), and the save is the record page's own
(``Hub.update_record``): the version it was opened from, the same checks, the same change on the track."""

import html
import re

import pytest

from conftest import M
from nova import views as viewmod
from nova.web.server import App
from test_manual_order import _types, _versions, _writes
from test_rules import _books
from test_web import call, server, token  # noqa: F401 - server is a fixture

CHORE = '''id = "Chore"
title = "{name}"
scheme = "workshop-visits"
[[field]]
name = "name"
label = "Name"
required = true
[[field]]
name = "due"
label = "Due"
type = "date"
[[field]]
name = "lead"
label = "Lead"
type = "member"
[[field]]
name = "size"
label = "Size"
type = "choice"
choices = ["small", "large"]
[[field]]
name = "cost"
label = "Cost"
type = "decimal"
scale = 2
[[field]]
name = "rated"
label = "Rating"
type = "number"
change_by = { fields = ["lead"], roles = ["workshop-technician"] }
[[field]]
name = "fault"
label = "Fault"
scheme = "workshop-service"
[[field]]
name = "tags"
label = "Tags"
type = "list"
[[field]]
name = "place"
rank = true
show = false
[[field]]
name = "status"
label = "Status"
type = "choice"
choices = ["todo", "checked", "closed"]
[lifecycle]
field = "status"
initial = "todo"
locked = ["checked"]
final = ["closed"]
terminal = ["closed"]
[[lifecycle.transition]]
from = ["todo"]
to = "checked"
[[lifecycle.transition]]
from = ["checked"]
to = "closed"
'''
COLUMNS = ["name", "due", "lead", "size", "cost", "rated", "fault", "status"]
TABLE = {"kind": "table", "title": "Chores", "type": "Chore", "columns": COLUMNS, "edit": True}


@pytest.fixture
def chores(hub):
    _types(hub, CHORE)
    return hub


def _chore(hub, **fields) -> str:
    made = hub.create_record(M(hub, "amara"), "Chore", {"name": "Grease the hoist", "due": "2026-03-02", **fields})
    return f"Chore/{made['id']}"


def _drawn(hub, who: str, live: bool = True, **widget) -> str:
    one, wrong = viewmod.widget({**TABLE, **widget}, 0)
    assert not wrong, wrong
    view = viewmod.View(id="chores", title="Chores", widgets=[one])
    assert not hub.check_view(view)
    req = {"me": M(hub, who), "query": {}, "path": "/views/chores"}
    return App(hub, dev=False).view_widgets(req, req["me"], view, live=live)


def _offered(page: str, ref: str) -> list[str]:
    """The fields of the record that the page offers to change."""
    return re.findall(rf'data-ip="{re.escape(ref)}" data-ip-field="(\w+)"', page)


def _read(hub, ref) -> dict:
    return hub.records.read(*ref.split("/"))


def _open(server, hub, who, ref, name):
    return call(server, "GET", f"/records/{ref}/field/{name}?_back=/views/chores", token(hub, who))


def _save(server, hub, who, ref, name, value, version=None):
    form = {"_version": str(hub.record_version(ref)) if version is None else version, "_back": "/views/chores", name: value}
    return call(server, "POST", f"/records/{ref}/field/{name}", token(hub, who), form=form)


def _said(page: str) -> str:
    """The words of the refusal a page shows."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.search(r'role="alert">(.*?)</div>', page, re.S).group(1))).split())


# ------------------------------------------------------------------------------------------------ the switch
def test_a_list_offers_to_change_a_value_only_when_its_view_says_so(chores):
    hub, ref = chores, _chore(chores)
    for kind in ("table", "list"):
        for order in ({}, {"order": "rank"}) if kind == "list" else ({},):
            assert _offered(_drawn(hub, "amara", kind=kind, **order), ref) == ["name", "due", "lead", "size", "cost", "rated", "fault"]
            off = _drawn(hub, "amara", kind=kind, edit=False, **order)
            assert "data-ip" not in off and "2026-03-02" in off
    assert "data-ip" not in _drawn(hub, "amara", live=False)  # the editor's preview changes nothing


def test_the_switch_is_checked_with_the_view(chores):
    def wrong(**kw):
        one, problems = viewmod.widget({**TABLE, **kw}, 0)
        return problems or chores.check_view(viewmod.View(id="t", title="T", widgets=[one]))
    assert wrong() == []
    assert "edit is true or false" in wrong(edit="yes")[0]
    assert "edit is for a table, a list or a tree of records" in wrong(kind="chart", group_by="size")[0]
    assert "edit is for a table, a list or a tree of records" in wrong(source="items", type=None, columns=["title"])[0]
    assert wrong(columns=["status", "tags"]) == []                                           # its status opens its moves
    said = wrong(columns=["tags"])[0]
    assert "none of its columns is a field of Chore that is changed in a list (those are: name, due, lead, size, cost, rated, fault)" in said


def test_the_switch_reads_back_as_it_was_written():
    doc = {"id": "chores", "title": "Chores", "widget": [TABLE, {**TABLE, "edit": False}]}
    text = viewmod.to_text(doc)
    assert text.count('"edit": true') == 1 and '"edit": false' not in text


# ------------------------------------------------------------------------------------------------ who may
def test_a_field_you_may_not_change_has_no_editor_and_the_server_refuses_it(chores, server):
    hub, ref = chores, _chore(chores, rated=3)
    assert "rated" not in _offered(_drawn(hub, "jo"), ref) and "due" in _offered(_drawn(hub, "jo"), ref)
    before = _versions(hub, ref)
    code, page = _open(server, hub, "jo", ref, "rated")
    assert code == 403 and "Rating: only the lead or a technician may change it" in html.unescape(page)
    code, page = _save(server, hub, "jo", ref, "rated", "5")
    assert code == 403 and "Rating: only the lead or a technician may change it" in html.unescape(page)
    assert _read(hub, ref)["rated"] == 3 and _versions(hub, ref) == before


def test_a_field_kept_from_your_groups_has_no_editor_and_the_server_refuses_it(chores, server):
    hub, ref = chores, _chore(chores, fault="worn cable")
    who = next(m["id"] for m in hub.members("person") if hub.may_write(m, "Chore")
               and not hub.allowed(m, "edit", ("scheme", "workshop-service")))
    page = _drawn(hub, who)
    assert "fault" not in _offered(page, ref) and "due" in _offered(page, ref)
    code, page = _save(server, hub, who, ref, "fault", "none")
    assert code == 403 and "may not change Fault" in html.unescape(page)
    assert _read(hub, ref)["fault"] == "worn cable"


def test_who_may_only_read_the_type_is_offered_nothing_and_refused(chores, server):
    hub, ref = chores, _chore(chores)
    who = next(m["id"] for m in hub.members("person") if hub.may_read(m, "Chore") and not hub.may_write(m, "Chore"))
    page = _drawn(hub, who)
    assert "2026-03-02" in page and _offered(page, ref) == []
    code, page = _save(server, hub, who, ref, "due", "2026-04-01")
    assert code == 403 and "may not write" in html.unescape(page) and _read(hub, ref)["due"] == "2026-03-02"


def test_a_record_its_state_locks_has_no_editor_and_the_server_refuses_it(chores, server):
    hub, ref, free = chores, _chore(chores), _chore(chores, name="Sweep")
    hub.move_record(M(hub, "amara"), ref, "checked")
    page = _drawn(hub, "amara")
    assert _offered(page, ref) == [] and "due" in _offered(page, free)
    code, page = _save(server, hub, "amara", ref, "due", "2026-04-01")
    assert code == 403 and _read(hub, ref)["due"] == "2026-03-02"


def test_a_record_dated_in_a_closed_period_has_no_editor_and_the_server_refuses_it(hub, server):
    amara, book, _ = _books(hub)
    shut, free = (f"Txn/{hub.create_record(amara, 'Txn', {'on': on, 'book': book, 'amount': 5})['id']}"
                  for on in ("2026-01-15", "2026-02-03"))
    close = f"Close/{hub.create_record(amara, 'Close', {'through': '2026-01-31', 'book': book})['id']}"
    hub.update_record(amara, close, {"status": "closed"})
    page = _drawn(hub, "amara", type="Txn", columns=["on", "amount"])
    assert _offered(page, shut) == [] and _offered(page, free) == ["on", "amount"]
    code, page = _save(server, hub, "amara", shut, "amount", "6")
    assert code == 403 and "in a closed period" in html.unescape(page) and _read(hub, shut)["amount"] == 5


def test_a_status_is_changed_by_a_move_and_never_here(chores, server):
    hub, ref = chores, _chore(chores)
    assert "status" not in _offered(_drawn(hub, "amara"), ref)
    for code, page in (_open(server, hub, "amara", ref, "status"), _save(server, hub, "amara", ref, "status", "closed")):
        assert code == 422 and "Status is changed by a move, not in a list" in html.unescape(page)
    code, page = _save(server, hub, "amara", ref, "tags", "a")
    assert code == 422 and "Tags is not changed in a list" in html.unescape(page)
    assert _read(hub, ref)["status"] == "todo" and "tags" not in _read(hub, ref)


# ------------------------------------------------------------------------------------------------ the save
def test_a_value_changed_in_a_list_is_the_change_the_record_s_page_makes(chores, server):
    hub, here, there = chores, _chore(chores), _chore(chores)
    code, page = _open(server, hub, "amara", here, "due")
    assert code == 200 and 'type="date"' in page and 'value="2026-03-02"' in page and 'name="lead"' not in page
    seq = hub.db.events.max("seq")
    assert _save(server, hub, "amara", here, "due", "2026-04-01")[0] == 303
    assert call(server, "POST", f"/records/{there}/edit", token(hub, "amara"),
                form={"_version": str(hub.record_version(there)), "due": "2026-04-01"})[0] == 303
    a, b = _writes(hub, seq)
    assert (a["action"], a["actor"], a["subject"]) == ("record.updated", "amara", here)
    same = lambda ev: {k: v for k, v in ev["data"].items() if k not in ("hash", "sha256", "ref", "title")}  # noqa: E731
    assert (b["action"], b["actor"]) == (a["action"], a["actor"]) and same(a).keys() == same(b).keys()
    assert _read(hub, here)["due"] == _read(hub, there)["due"] == "2026-04-01"
    assert _versions(hub, here) == _versions(hub, there) == 2


def test_nothing_but_the_one_field_is_read_from_the_form(chores, server):
    hub, ref = chores, _chore(chores)
    form = {"_version": str(hub.record_version(ref)), "due": "2026-04-01", "name": "Something else", "status": "closed"}
    assert call(server, "POST", f"/records/{ref}/field/due", token(hub, "amara"), form=form)[0] == 303
    got = _read(hub, ref)
    assert (got["due"], got["name"], got["status"]) == ("2026-04-01", "Grease the hoist", "todo")


def test_a_value_that_is_the_same_makes_no_version_and_one_may_be_cleared(chores, server):
    hub, ref = chores, _chore(chores)
    assert _save(server, hub, "amara", ref, "due", "2026-03-02")[0] == 303 and _versions(hub, ref) == 1
    assert _save(server, hub, "amara", ref, "due", "")[0] == 303 and not _read(hub, ref).get("due")


def test_a_stale_version_is_refused_nothing_is_overwritten_and_the_person_is_told_who_was_first(chores, server):
    hub, ref = chores, _chore(chores)
    opened = str(hub.record_version(ref))
    hub.update_record(M(hub, "jo"), ref, {"due": "2026-05-05"})
    code, page = _save(server, hub, "amara", ref, "due", "2026-04-01", version=opened)
    assert code == 409 and _read(hub, ref)["due"] == "2026-05-05" and _versions(hub, ref) == 2
    said = _said(page)
    assert f"{hub.member('jo')['name']} changed this record first, so nothing was saved." in said
    assert "Due is now: 2026-05-05" in said
    assert 'value="2026-04-01"' in page   # what was typed is kept
    # sent again it is of the version it now shows, so it is this person's choice
    now = re.search(r'name="_version" value="(\d+)"', page).group(1)
    assert now == str(hub.record_version(ref))
    assert _save(server, hub, "amara", ref, "due", "2026-04-01", version=now)[0] == 303
    assert _read(hub, ref)["due"] == "2026-04-01"


def test_a_form_that_names_no_version_is_refused(chores, server):
    hub, ref = chores, _chore(chores)
    code, page = _save(server, hub, "amara", ref, "due", "2026-04-01", version="")
    assert code == 422 and "which version" in _said(page) and _read(hub, ref)["due"] == "2026-03-02"


def test_a_refused_value_is_shown_again_with_why(chores, server):
    hub, ref = chores, _chore(chores, cost="4.50")
    code, page = _save(server, hub, "amara", ref, "cost", "about five")
    assert code == 422 and _said(page).startswith("Cost:") and 'value="about five"' in page and 'aria-invalid="true"' in page
    code, page = _save(server, hub, "amara", ref, "name", "")
    assert code == 422 and "Name" in _said(page) and _read(hub, ref)["name"] == "Grease the hoist"


def test_the_form_goes_back_to_the_list_and_never_off_this_site(chores, server):
    hub, ref = chores, _chore(chores)
    page = _open(server, hub, "amara", ref, "due")[1]
    assert 'name="_back" value="/views/chores"' in page and "<h1" in page   # a page of its own, with no script
    page = call(server, "GET", f"/records/{ref}/field/due?_back=//elsewhere.example/x", token(hub, "amara"))[1]
    assert "elsewhere.example" not in re.search(r'<form method="post" action="/records/Chore.*?</form>', page, re.S).group(0)
