"""What a form gives its pickers (#774): each choice with one line on what it is, the address that finds a record for a field, and
the value it gives, which the form reads back as that record. How a picker is drawn is in tests/test_picker.py, what a person does
with it in tests/test_picker_in_browser.py."""

import html
import json
import re
import urllib.parse

import pytest

from conftest import M
from nova import schema
from nova.web import records_pages
from test_rules import _type
from test_web import call, server, token  # noqa: F401 - server is a fixture

CRATE = {"id": "Crate", "label": "Crate", "key": "CRT", "scheme": "workshop-visits", "title": "{title}", "field": [{"name": "title", "required": True}]}
SECRET = {"id": "Ledger", "label": "Ledger", "key": "LDG", "scheme": "workshop-service", "title": "{title}", "field": [{"name": "title", "required": True}]}
TRIP = {"id": "Trip", "label": "Trip", "key": "TRP", "scheme": "workshop-visits", "title": "{title}", "field": [
    {"name": "title", "required": True}, {"name": "crate", "type": "reference", "target": ["Crate"]}, {"name": "about", "type": "reference", "target": ["*"]},
    {"name": "driver", "type": "member", "agents": True}, {"name": "for_group", "type": "choice", "choices_from": "groups", "label": "For"},
    {"name": "stops", "type": "table", "column": [{"name": "crate", "type": "reference", "target": ["Crate"]}, {"name": "met_by", "type": "reference", "target": ["Person"]},
                                                  {"name": "group", "type": "choice", "choices_from": "groups"}]}]}


@pytest.fixture
def trips(hub):
    for t in (CRATE, SECRET, TRIP):
        _type(hub, json.dumps(t), t["id"])
    amara = M(hub, "amara")
    hub.at = {name: f"{t}/{hub.create_record(amara, t, {'title': name})['id']}" for t, name in (
        ("Crate", "Blue crate"), ("Crate", "Blue lid"), ("Ledger", "Blue ledger"))}
    return hub


def _found(hub, base, who, **asked) -> list[dict]:
    return json.loads(call(base, "GET", "/api/choices?" + urllib.parse.urlencode(asked), token(hub, who))[1])["records"]


def _control(page: str, name: str) -> str:
    """The control of the field ``name``, with its choices."""
    return re.search(rf'<select name="{re.escape(name)}".*?</select>|<input name="{re.escape(name)}"[^>]*>(?:<datalist.*?</datalist>)?', page, re.S).group(0)


def test_the_address_finds_records_of_the_types_asked_for_by_name_and_by_key(trips, server):  # noqa: F811
    ask = lambda **asked: sorted((r["words"], r["about"]) for r in _found(trips, server, "amara", **asked))  # noqa: E731
    assert ask(of="Crate", q="blue") == [("CRT-1 Blue crate", ""), ("CRT-2 Blue lid", "")]
    assert ask(of="Crate", q="CRT-2") == [("CRT-2 Blue lid", "")] and ask(of="Crate", q="LDG-1") == []
    assert ask(q="blue") == [("Blue crate (CRT-1)", "Crate"), ("Blue ledger (LDG-1)", "Ledger"), ("Blue lid (CRT-2)", "Crate")]
    assert ask(q="b") == [] == ask(of="Nothing", q="blue")


def test_it_gives_only_what_its_reader_may_open(trips, server):  # noqa: F811
    assert not trips.may_read(M(trips, "jo"), "Ledger") and trips.may_read(M(trips, "jo"), "Crate")
    for asked in ({"q": "blue"}, {"q": "LDG-1"}, {"of": "Ledger", "q": "blue"}, {"of": "Ledger,Crate", "q": "blue"}):
        assert "edger" not in json.dumps(_found(trips, server, "jo", **asked)) and "LDG" not in json.dumps(_found(trips, server, "jo", **asked)), asked
    assert _found(trips, server, "jo", of="Ledger,Crate", q="blue") == _found(trips, server, "jo", of="Crate", q="blue") != []


def test_a_person_or_a_definition_is_found_only_where_its_type_is_asked_for(trips, server):  # noqa: F811
    assert "TypeDefinition" not in json.dumps(_found(trips, server, "amara", q="Crate")) and [
        r for r in _found(trips, server, "amara", of="TypeDefinition", q="Crate")]


def test_what_was_found_is_what_the_form_saves(trips, server):  # noqa: F811
    tk = token(trips, "amara")
    crate = next(r["target"] for r in _found(trips, server, "amara", of="Crate", q="lid"))
    any_ = next(r["target"] for r in _found(trips, server, "amara", q="ledger"))
    status, said = call(server, "POST", "/records/Trip", tk, form={"title": "North", "crate": crate, "about": any_, "stops": "rows", "stops.0.crate": crate})
    assert status == 303, said
    trip = next(r for r in trips.search_records(M(trips, "amara"), "Trip"))
    named = [schema.ref_of(x) for x in (trip["crate"], trip["about"], trip["stops"][0]["crate"])]
    assert named == [trips.at["Blue lid"], trips.at["Blue ledger"], trips.at["Blue lid"]]


def test_a_field_with_more_records_than_a_list_holds_is_searched_for_among_all(trips, server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(records_pages, "PICK", 1)
    page = call(server, "GET", "/records/Trip/new", token(trips, "amara"))[1]
    crate = _control(page, "crate")
    assert 'data-find="/api/choices?of=Crate"' in crate and crate.count("<option") == 1 and 'data-find="/api/choices"' in _control(page, "about")


def test_a_cell_says_what_its_record_is_called_and_finds_others(trips, server):  # noqa: F811
    amara = M(trips, "amara")
    trip = trips.create_record(amara, "Trip", {"title": "North", "stops": [{"crate": {"reference": trips.at["Blue lid"]}}]})
    page = call(server, "GET", f"/records/Trip/{trip['id']}?edit=1", token(trips, "amara"))[1]
    cell = _control(page, "stops.0.crate")
    assert f'value="{trips.at["Blue lid"]}"' in cell and ">CRT-2 Blue lid</option>" in cell and 'data-find="/api/choices?of=Crate"' in cell
    who = _control(page, "stops.0.met_by")
    assert who.startswith("<select") and f'<option value="Person/{amara["id"]}"' in who   # people are few: by name


def test_a_choice_has_a_line_on_what_it_is(trips, server):  # noqa: F811
    trips.db.members.set("rana", {"title": "Yard manager"})
    page = html.unescape(call(server, "GET", "/records/Trip/new", token(trips, "amara"))[1])
    group = next(g for g in trips.roles() if g["description"])
    for name in ("for_group", "stops.0.group"):
        assert re.search(rf'<option value="{group["id"]}" data-line="[^"]+">{re.escape(group["name"])}</option>', _control(page, name)), name
    driver = _control(page, "driver")
    agent = trips.members("agent")[0]
    assert f'<option value="{agent["id"]}" data-line="An agent">' in driver


def test_a_person_s_title_is_said_as_the_reader_reads_it_in_the_people_s_records(trips, server, monkeypatch):  # noqa: F811
    me = M(trips, "amara")
    monkeypatch.setattr(trips, "search_records", lambda member, rtype=None, **k: [{"id": "rana", "title": "Yard manager"}] if rtype == "Person" else [])
    from nova.web.server import App
    app = App(trips, dev=False)
    app._local.me = me
    lines = lambda: {c.value: c.line for c in app.people_to_choose([{"id": "rana", "name": "Rana", "title": "Yard manager"}, {"id": "jo", "name": "Jo", "title": "Clerk"}])}  # noqa: E731
    assert lines() == {"rana": "Yard manager", "jo": ""}   # the account's own copy is not said
    monkeypatch.setattr(app, "_may_read", lambda *a: False)
    assert lines() == {"rana": "", "jo": ""}
