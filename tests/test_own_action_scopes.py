"""An own action keeps what it read in a limited scope there (#149): a record it makes from one is in the same scope, and it
never changes who reads the record it works on. The scopes are those of ``test_reach_core``: clients that list their
people (Acme and Bolt are limited to them, Cove is open), an audit under each, memos that are part of an audit."""
import json

import pytest

from conftest import M, set_access
from nova import actions
from nova.hub import Invalid
from test_own_actions import a_problem, approved, in_force, problems
from test_reach_core import _world

CODE = """def run(input):
    kind, to, f = input['params']['kind'], input['params']['to'], input['record']['fields']
    made = {'Audit': {'title': f['title'], 'client': {'reference': to}},
            'Memo': {'text': f['title'], 'audit': {'reference': to}},
            'Plain': {'title': f['title']}, 'Client': {'name': f['title'], 'people': ['liam'], 'private': True}}
    return {'set': {'notes': 'copied'}, 'create': [{'type': kind, 'data': made[kind]}]}
"""


def copying(record="Audit", **over):
    doc = {"id": "tidy", "title": "Copy an audit", "record": record, "reads": ["title"],
           "params": [{"name": "kind", "type": "string", "required": True}, {"name": "to", "type": "string"}],
           "writes": {"set": ["notes"], "create": ["Audit", "Memo", "Plain", "Client"]}, "code": CODE}
    return json.dumps({**doc, **over})


def flow(wid, params):
    return json.dumps({"id": wid, "title": f"Copy {wid}", "record": "Audit", "trigger": {},
                       "start": {"to": "done", "do": [{"id": "tidy", "title": "Copy", "action": "own.tidy",
                                                       "on_fail": "failed", "params": params}]},
                       "state": [{"id": "done", "label": "Done"}, {"id": "failed", "label": "Failed"}]})


def started(hub, wid, ref, **params):
    in_force(hub, flow(wid, params))
    set_access(hub, wid, start=M(hub, "amara")["roles"])
    return hub.engine.start(M(hub, "amara"), wid, record=ref)["id"]


def ran(hub, wid, ref, **params):
    return hub.engine.run(started(hub, wid, ref, **params))["steps"]["tidy"]


def held(hub):
    return {t: hub.db.records.count({"type": t}) for t in ("Audit", "Memo", "Plain", "Client")}


def test_what_an_action_makes_from_a_record_in_a_limited_scope_is_in_that_scope(hub):
    refs = _world(hub)
    approved(hub, copying())
    before, notes = held(hub), hub.records.read(*refs["audit_acme"].split("/", 1)).get("notes")
    away = [("Audit", refs["cove"]), ("Audit", refs["bolt"]), ("Memo", refs["audit_cove"]), ("Plain", ""), ("Client", "")]
    for i, (kind, to) in enumerate(away):  # an open client, another limited one, a part there, no client at all, a new one
        st = ran(hub, f"away-{i}", refs["audit_acme"], kind=kind, to=to)
        assert st["state"] == "failed" and st["error"].endswith(
            f"{'an' if kind == 'Audit' else 'a'} {kind} outside the client of the record it works on, which is limited to its "
            f"members: what it makes must be in the same client"), (kind, st)
        assert refs["bolt"] not in st["error"] and "Acme" not in st["error"]
    assert held(hub) == before                                                                 # and nothing is kept
    assert hub.records.read(*refs["audit_acme"].split("/", 1)).get("notes") == notes
    assert ran(hub, "same-client", refs["audit_acme"], kind="Audit", to=refs["acme"])["state"] == "done"
    assert ran(hub, "same-part", refs["audit_acme"], kind="Memo", to=refs["audit_acme"])["state"] == "done"
    made = hub.db.records.find({"type": {"$in": ["Audit", "Memo"]}, "scope": refs["acme"]})
    assert len(made) == 4                                                    # the audit and its memo, and the two made


def test_from_an_open_scope_an_action_makes_records_anywhere(hub):
    refs = _world(hub)
    approved(hub, copying())
    before = held(hub)
    assert ran(hub, "to-another", refs["audit_cove"], kind="Audit", to=refs["bolt"])["state"] == "done"
    assert ran(hub, "to-none", refs["audit_cove"], kind="Plain", to="")["state"] == "done"
    assert held(hub) == {**before, "Audit": before["Audit"] + 1, "Plain": before["Plain"] + 1}


def test_a_record_moved_while_the_action_ran_keeps_what_was_read_where_it_was(hub):
    refs = _world(hub)
    approved(hub, copying(writes={"set": ["notes"], "create": ["Audit"]}))
    hub.jobs_async = True
    run = started(hub, "moved", refs["audit_acme"], kind="Audit", to=refs["cove"])
    job = hub.engine.job_start(run, "tidy")
    call = hub.engine.job_call(job)
    rec = hub.records.read(*refs["audit_acme"].split("/", 1))
    hub.update_record(M(hub, "amara"), refs["audit_acme"], {**rec, "client": {"reference": refs["cove"]}})  # now in the open one
    before = held(hub)
    hub.engine.job_finish(job, *call)
    st = hub.engine.run(run)["steps"]["tidy"]
    assert st["state"] == "failed" and "limited to its members" in st["error"], st
    assert held(hub) == before


def test_an_action_does_not_set_what_decides_who_reads_a_record(hub, monkeypatch):
    refs = _world(hub)
    quiet = {"reads": [], "params": [], "code": "def run(input):\n    return {}\n"}
    for record, name, why in (("Audit", "client", "whose record this is"), ("Memo", "audit", "where the record is kept"),
                              ("Client", "people", "who is in it"), ("Client", "private", "who is in it")):
        a_problem(problems(hub, copying(record, **quiet, writes={"set": [name]})), f"writes.set: {name} cannot be set")
        a_problem(problems(hub, copying(record, **quiet, writes={"set": [name]})), why)
    hub.check_action(copying("Audit", **quiet, writes={"set": ["notes", "title"]}))
    assert "client" in actions.audience_fields(hub, hub.record_type("Engagement"))   # a type above: its kinds' too
    # a version approved before this was checked is refused when it runs
    move = f"def run(input):\n    return {{'set': {{'client': '{refs['cove']}'}}}}\n"
    with monkeypatch.context() as m:
        m.setattr(actions, "audience_fields", lambda *a: {})
        approved(hub, copying(**{**quiet, "code": move}, writes={"set": ["client"]}))
        in_force(hub, flow("move-it", {}))
    set_access(hub, "move-it", start=M(hub, "amara")["roles"])
    st = hub.engine.run(hub.engine.start(M(hub, "amara"), "move-it", record=refs["audit_acme"])["id"])["steps"]["tidy"]
    assert st["state"] == "failed" and "the action set client, which it may not" in st["error"], st
    assert hub.db.records.get(refs["audit_acme"])["scope"] == refs["acme"]


def test_the_approver_reads_and_signs_that_records_may_be_made_in_another_scope(hub):
    _world(hub)
    said = "it may make a Memo outside the client of the record it works on (not where that client is limited to its members)"
    src = copying(writes={"create": ["Memo"]})
    assert actions.class_flows(hub, hub.check_action(src)) == {"refused": [], "listed": [said]}
    approved(hub, src)
    ev = [e for e in hub.track.list(limit=5000) if e["action"] == "action.approved"][0]
    assert ev["data"]["flows"] == [said]
    assert said in (ev.get("signed") or ev["data"].get("signed") or {}).get("meaning", "")
    plain = copying("Plain", reads=[], params=[], code="def run(input):\n    return {}\n", writes={"create": ["Memo"]})
    assert actions.class_flows(hub, hub.check_action(plain))["listed"] == []           # its records fall under no scope
    with pytest.raises(Invalid):
        hub.check_action(copying(writes={"create": ["Nothing"]}))
