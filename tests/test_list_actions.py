"""An organization's own action that only gives a list (#770, nova/list_actions.py): it changes nothing, it runs as the person looking, and a row
that names a record they may not open is not there."""
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from conftest import M
from nova import actions, context_actions, gates, list_actions
from nova.hub import Invalid
from nova.web.server import App, make_handler
from test_context_action import SLIP, made  # noqa: F401  (the slip, its audits and who may read which)
from test_own_actions import a_problem, approved
from test_web import call, token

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
