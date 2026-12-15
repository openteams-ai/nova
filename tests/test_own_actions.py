"""Own actions (#28): the ``action`` kind under change control. A person proposes, a different policy owner approves, and
what is signed names the version, the code and the writes it declares; ``nova verify`` fails a changed sealed action."""
import json
import types

import pytest
from conftest import M

from nova import actions, schema
from nova.hub import Denied, Invalid
from nova.workflows import DefinitionError

CODE = "def run(input):\n    return {'set': {}, 'comment': None}\n"


def action(**over):
    doc = {"id": "tidy-note", "title": "Tidy a follow-up's note", "record": "Task",
           "params": [{"name": "by", "type": "member", "required": True}],
           "reads": ["what"], "writes": {"set": ["priority"], "comment": True}, "code": CODE}
    doc.update(over)
    return json.dumps({k: v for k, v in doc.items() if v is not None})


def problems(hub, source):
    with pytest.raises(Invalid) as e:
        hub.check_action(source)
    return e.value.problems


def a_problem(found, word):
    assert any(word in p for p in found), found


# ------------------------------------------------------------------------------------------------ what is read
def test_an_action_text_is_read_and_each_mistake_is_said():
    a = actions.parse(action())
    assert (a.id, a.key, a.record, a.reads, a.set, a.comment) == ("tidy-note", "own.tidy-note", "Task", ["what"],
                                                                 ["priority"], True)
    assert a.declared_writes() == {"set": ["priority"], "create": [], "comment": True}
    assert actions.parse(action(code=CODE.splitlines())).code == CODE.rstrip("\n")   # lines, as the plan's example writes them
    for over, word in (({"id": "Tidy Note"}, "id:"), ({"id": "own.x"}, "id:"), ({"title": ""}, "title:"),
                       ({"record": None}, "record:"), ({"writes": {"delete": True}}, "writes.delete"),
                       ({"writes": {"comment": "yes"}}, "writes.comment"), ({"writes": ["note_text"]}, "writes:"),
                       ({"reads": "what"}, "reads:"), ({"params": [{"name": "x", "type": "nonsense"}]}, "params:"),
                       ({"code": "import os\ndef run(input):\n    return {}\n"}, "import os"),
                       ({"code": "x = 1\n"}, "def run")):
        with pytest.raises(DefinitionError) as e:
            actions.parse(action(**over))
        a_problem(e.value.problems, word)


def test_the_codes_words_name_an_action_not_a_block():
    found = actions.check_code("def run(input):\n    return {'x': eval('1')}\n", "action")
    assert found == ["code: line 2: `eval` is not allowed in an action"]


# ----------------------------------------------------------------------------------- what is checked on the record
def test_the_record_type_and_its_fields_are_checked(hub):
    assert hub.check_action(action()).id == "tidy-note"
    a_problem(problems(hub, action(record="Nothing")), "no record type 'Nothing'")
    a_problem(problems(hub, action(reads=["nope"])), "has no field 'nope'")
    a_problem(problems(hub, action(writes={"set": ["nope"]})), "writes.set: Follow-up has no field 'nope'")
    a_problem(problems(hub, action(writes={"create": ["Nothing"]})), "no record type 'Nothing'")
    a_problem(problems(hub, action(params=[], writes={"comment": True})), "named by of type member")
    a_problem(problems(hub, action(params=[{"name": "by", "type": "string"}], writes={"comment": True})), "type member")
    a_problem(problems(hub, action(params=[{"name": "by", "type": "member"}, {"name": "by", "type": "member"}])),
              "given twice")


def test_a_base_type_has_no_records_for_an_action_to_work_on_or_create(hub, monkeypatch):
    real = hub.record_type
    base = types.SimpleNamespace(abstract=True, label="Base", scheme="s", lifecycle=None, fields=[], number=None,
                                 field=lambda n: None)
    monkeypatch.setattr(hub, "record_type", lambda n: base if n in ("Base", "Made") else real(n))
    a_problem(problems(hub, action(record="Base", reads=[], writes={})), "Base is a base type")
    a_problem(problems(hub, action(writes={"create": ["Made"]})), "base type with no records")


NOTE = {"id": "Note", "scheme": "workshop-service", "label": "Note",
        "field": [{"name": "title", "type": "string"}, {"name": "body", "type": "markdown"},
                  {"name": "status", "type": "choice", "choices": ["open", "closed"]},
                  {"name": "number", "type": "string"}, {"name": "file", "type": "attachment"},
                  {"name": "closed_by", "type": "member"}, {"name": "code", "type": "string", "key_code": True,
                                                            "required": True},
                  {"name": "lines", "type": "list", "path": "lines.*.text"}],
        "lifecycle": {"field": "status", "initial": "open", "states": ["open", "closed"],
                      "transition": [{"from": ["open"], "to": "closed", "stamp": ["closed_by"]}]},
        "number": {"field": "number", "pattern": "N-{seq:04}"}}


def test_the_fields_only_the_hub_writes_are_not_read_or_set(hub, monkeypatch):
    note = schema.parse(json.dumps(NOTE))
    assert set(actions.unsettable(note)) == {"status", "closed_by", "number", "file", "code"}
    real = hub.record_type
    monkeypatch.setattr(hub, "record_type", lambda n: note if n == "Note" else real(n))
    a_problem(problems(hub, action(record="Note", reads=[], writes={"set": ["lines"]}, params=[])), "inside a list")
    ok = action(record="Note", reads=["title"], writes={"set": ["body"]}, params=[])
    assert hub.check_action(ok).record == "Note"
    for name, why in (("status", "lifecycle"), ("closed_by", "stamps"), ("number", "number"), ("file", "a file"),
                      ("code", "key")):
        a_problem(problems(hub, action(record="Note", reads=[], writes={"set": [name]}, params=[])), why)
        a_problem(problems(hub, action(record="Note", reads=[name], writes={}, params=[])), why)


# ------------------------------------------------------------------------------------- access schemes: how data flows
def test_a_value_kept_in_its_own_scheme_goes_nowhere_else_and_other_flows_are_listed(hub):
    # a visit is in one scheme; its reason and fault are in the service scheme, which some readers of a visit do not see
    keep = action(record="Visit", params=[], reads=["reason_text"], writes={"set": ["priority"]})
    a_problem(problems(hub, keep), "reads reason_text (scheme workshop-service) and would set priority")
    a_problem(problems(hub, action(record="Visit", params=[{"name": "by", "type": "member"}], reads=["reason_text"],
                                   writes={"comment": True})), "would comment")
    same = hub.check_action(action(record="Visit", params=[], reads=["reason_text"], writes={"set": ["urgency_reason"]}))
    assert actions.class_flows(hub, same) == {"refused": [], "listed": []}
    out = actions.class_flows(hub, actions.parse(action(record="Visit", params=[], reads=["priority"],
                                                        writes={"set": ["urgency_reason"]})))
    assert out["refused"] == [] and any("reads priority" in x and "set urgency_reason" in x for x in out["listed"])
    hub.check_action(action(record="Visit", params=[], reads=["priority"], writes={"set": ["urgency_reason"]}))


def test_the_declared_output_and_a_created_record_count_as_writes_in_their_own_scheme(hub):
    # output is read by later steps and the run's page: in the record's scheme, so a kept value may not go to it
    kept = action(record="Visit", params=[], reads=["reason_text"], writes={}, output=[{"name": "copied"}])
    a_problem(problems(hub, kept), "reads reason_text (scheme workshop-service) and would output (scheme workshop-visits)")
    hub.check_action(action(record="Visit", params=[], reads=["reason_text"], writes={}))     # reads, writes nothing
    # a record of another scheme made from a value of the record's own scheme: refused, as the plan says
    a_problem(problems(hub, action(params=[], reads=["what"], writes={"create": ["Customer"]})),
              "reads what (scheme workshop-service) and would create Customer (scheme workshop-demographics)")
    hub.check_action(action(params=[], reads=["what"], writes={"create": ["Task"]}))          # the same scheme: fine
    # a value kept apart from its record, put in a record made in the value's own scheme: everyone in that scheme reads
    # it, people who may not read visits among them
    a_problem(problems(hub, action(record="Visit", params=[], reads=["reason_text"], writes={"create": ["Task"]})),
              "reads reason_text (scheme workshop-service) and would create Follow-up (scheme workshop-service)")


# --------------------------------------------------------------------------------------------- change control
def test_only_a_person_proposes_an_action(hub):
    with pytest.raises(Denied, match="written by a person"):
        hub.propose_action(M(hub, "service-admin-agent"), action())
    with pytest.raises(Invalid):
        hub.propose_action(M(hub, "jo"), action(record="Nothing"))
    out = hub.propose_action(M(hub, "jo"), action(), "tidy it")
    assert out == {"action_id": "tidy-note", "version": 1}
    row = hub.db.action_versions.get("tidy-note@1")
    assert row["status"] == "proposed" and row["author"] == "jo"
    with pytest.raises(Exception):   # nothing is in force until it is approved
        hub.action("tidy-note")
    assert [x["action"].id for x in hub.actions()] == ["tidy-note"]


def test_a_different_policy_owner_approves_and_signs_the_code_and_the_writes(hub):
    v = hub.propose_action(M(hub, "rana"), action(), "mine")["version"]
    with pytest.raises(Denied, match="proposed a change"):
        hub.approve_action(M(hub, "rana"), "tidy-note", v)               # the author
    with pytest.raises(Denied):
        hub.approve_action(M(hub, "jo"), "tidy-note", v)                 # not a policy owner
    with pytest.raises(Denied):
        hub.approve_action(M(hub, "billing-agent"), "tidy-note", v)      # never an agent
    hub.approve_action(M(hub, "amara"), "tidy-note", v)
    a, row = hub.action("tidy-note")
    assert row["status"] == "active" and row["approved_by"] == "amara"
    ev = [e for e in hub.track.list(limit=5000) if e["action"] == "action.approved"][0]
    assert ev["data"]["code_sha256"] == a.code_sha256 and ev["data"]["writes"] == a.declared_writes()
    said = ev["signature"] and ev["data"]["signed"]["meaning"] if "signed" in (ev["data"] or {}) else None
    meaning = (ev.get("signed") or ev["data"].get("signed") or {}).get("meaning", "")
    assert f"version {v} of the Tidy a follow-up's note action" in meaning
    assert a.code_sha256 in meaning and "sets priority; comments on the record" in meaning
    assert said is None or said == meaning


def test_the_authors_sponsor_and_whoever_issued_them_a_credential_do_not_approve_it(hub):
    v = hub.propose_action(M(hub, "jo"), action())["version"]
    hub.db.members.set("jo", {"sponsor": "amara"})
    with pytest.raises(Denied, match="sponsor"):
        hub.approve_action(M(hub, "amara"), "tidy-note", v)
    hub.db.members.set("jo", {"sponsor": None})
    hub.db.tokens.insert({"_id": "h1", "token_hash": "h1", "member": "jo", "label": "x", "created_at": "2026-12-15T00:00:00",
                          "revoked": 0, "issued_by": "amara", "scope": "api"})
    with pytest.raises(Denied, match="issued a credential"):
        hub.approve_action(M(hub, "amara"), "tidy-note", v)
    hub.approve_action(M(hub, "rana"), "tidy-note", v)                   # a policy owner who did neither
    assert hub.action("tidy-note")[1]["version"] == v


def test_a_newer_version_replaces_the_one_in_force_and_a_proposal_may_be_withdrawn(hub):
    v1 = hub.propose_action(M(hub, "jo"), action())["version"]
    hub.approve_action(M(hub, "rana"), "tidy-note", v1)
    v2 = hub.propose_action(M(hub, "jo"), action(code="def run(input):\n    return {'set': {'priority': 'x'}}\n"))["version"]
    assert (v1, v2) == (1, 2) and hub.action("tidy-note")[1]["version"] == 1
    hub.approve_action(M(hub, "rana"), "tidy-note", v2)
    assert hub.action("tidy-note")[1]["version"] == 2
    assert hub.db.action_versions.get("tidy-note@1")["status"] == "retired"
    assert hub.action("tidy-note", 1)[0].code == CODE                   # an earlier version is still readable
    v3 = hub.propose_action(M(hub, "jo"), action(title="Other"))["version"]
    with pytest.raises(Denied):
        hub.withdraw_action(M(hub, "sam"), "tidy-note", v3)              # neither its author nor a policy owner
    hub.withdraw_action(M(hub, "jo"), "tidy-note", v3, "no")
    assert hub.db.action_versions.get(f"tidy-note@{v3}")["status"] == "withdrawn"


def test_an_action_changed_outside_change_control_fails_verify_and_does_not_load(hub):
    hub.approve_action(M(hub, "rana"), "tidy-note", hub.propose_action(M(hub, "jo"), action())["version"])
    assert hub.verify()["ok"]
    row = hub.db.action_versions.get("tidy-note@1")
    hub.db.action_versions.set(row["_id"], {"source": row["source"].replace("priority", "what")})
    hub._sealed_ok.clear()
    v = hub.verify()
    assert not v["ok"] and any("tidy-note" in p for p in v["problems"])
    with pytest.raises(Invalid, match="not as it was approved"):
        hub.action("tidy-note")


def test_what_is_signed_is_composed_by_nova_with_the_listed_flows_and_recorded_on_the_event(hub):
    src = action(record="Visit", params=[], reads=["priority"], writes={"set": ["urgency_reason"]})
    v = hub.propose_action(M(hub, "jo"), src)["version"]
    hub.approve_action(M(hub, "rana"), "tidy-note", v, "ok")                  # a given meaning is added, never replaces
    ev = [e for e in hub.track.list(limit=5000) if e["action"] == "action.approved"][0]
    meaning = (ev.get("signed") or ev["data"].get("signed") or {}).get("meaning", "")
    assert meaning.startswith(f"I approve version {v} of the Tidy a follow-up's note action") and "sha256" in meaning
    assert "sets urgency_reason" in meaning and "flows between access schemes" in meaning and meaning.endswith("My note: ok")
    assert len(ev["data"]["flows"]) == 1 and "reads priority" in ev["data"]["flows"][0]
    assert ev["data"]["flows"][0] in meaning


def test_the_action_is_checked_again_when_it_is_approved(hub, monkeypatch):
    v = hub.propose_action(M(hub, "jo"), action())["version"]
    real = hub.record_type("Task")

    class Changed:                       # the type changed since: it has no field priority any more
        def __getattr__(self, name):
            return getattr(real, name)

        def field(self, name):
            return None if name == "priority" else real.field(name)
    was = hub.record_type
    monkeypatch.setattr(hub, "record_type", lambda n: Changed() if n == "Task" else was(n))
    with pytest.raises(Invalid, match="no longer validates"):
        hub.approve_action(M(hub, "rana"), "tidy-note", v)


def test_an_inactive_member_proposes_nothing(hub):
    hub.db.members.set("jo", {"status": "inactive"})
    with pytest.raises(Denied, match="inactive"):
        hub.propose_action(M(hub, "jo"), action())


def test_a_proposal_waits_on_a_page_of_its_own_kind(hub):
    hub.propose_action(M(hub, "jo"), action())
    waiting = [w for w in hub.waiting_approvals(M(hub, "rana")) if "Tidy" in w["what"]]
    assert [w["href"] for w in waiting] == ["/actions/tidy-note"]
