"""Own actions (#28): the ``action`` kind under change control. A person proposes, a different policy owner approves, and
what is signed names the version, the code and the writes it declares; ``nova verify`` fails a changed sealed action."""
import json
import types

import pytest
from conftest import M

from nova import actions, schema
from nova.hub import Denied, Invalid, NotFound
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
    a_problem(problems(hub, action(record="Customer", reads=[], params=[], writes={"set": ["phone"]})), "inside a list")
    a_problem(problems(hub, action(writes={"create": ["Nothing"]})), "no record type 'Nothing'")
    a_problem(problems(hub, action(params=[], writes={"comment": True})), "named by of type member")
    a_problem(problems(hub, action(params=[{"name": "by", "type": "string"}], writes={"comment": True})), "type member")
    a_problem(problems(hub, action(params=[{"name": "by", "type": "member"}, {"name": "by", "type": "member"}])),
              "given twice")


def test_a_base_type_has_no_records_for_an_action_to_work_on_or_create(hub, monkeypatch):
    real = hub.record_type
    base = types.SimpleNamespace(id="Base", abstract=True, label="Base", scheme="s", lifecycle=None, fields=[], number=None,
                                 field=lambda n: None, is_a=lambda t: False)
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
        "lifecycle": {"terminal": ["closed"], "field": "status", "initial": "open", "states": ["open", "closed"],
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
        if name != "file":
            a_problem(problems(hub, action(record="Note", reads=[name], writes={}, params=[])), why)
    # a file is read, as its name, kind and size (its bytes by ``nova.file``), and is never set
    assert hub.check_action(action(record="Note", reads=["file"], writes={"set": ["body"]}, params=[])).reads == ["file"]


# ------------------------------------------------------------------------------------- access schemes: how data flows
def test_a_value_kept_in_its_own_scheme_goes_nowhere_else_and_other_flows_are_listed(hub):
    # a visit is in one scheme; its reason and fault are in the service scheme, which some readers of a visit do not see
    keep = action(record="Visit", params=[], reads=["reason_text"], writes={"set": ["priority"]})
    a_problem(problems(hub, keep), "reads reason_text (scheme workshop-service) and would set priority")
    a_problem(problems(hub, action(record="Visit", params=[{"name": "by", "type": "member"}], reads=["reason_text"],
                                   writes={"comment": True})), "would comment")
    same = hub.check_action(action(record="Visit", params=[], reads=["reason_text"], writes={"set": ["urgency_reason"]}))
    assert actions.class_flows(hub, same) == {"refused": [], "listed": [], "carried": []}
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


# ======================================================================================================== running
# Phase B2: a workflow step names own.<id>; the sandbox runs its code; the writes it returns are checked against what it
# declared and applied as the automation, in the step's savepoint. The sandbox here is the real one.
import os
import sys

from nova import sandbox
from nova.actions import ActionRefused

RUN_CODE = """def run(input):
    given = input['record']['fields']['given']
    print('saw ' + given)
    return {'set': {'active': False},
            'create': [{'type': 'Customer', 'data': {'name': [{'given': ['Kid'], 'family': 'Lane'}], 'birthDate': '2001-02-03'}}],
            'comment': 'tidied ' + given + ': ' + input['params']['note'],
            'output': {'seen': given, 'today': input['today']}}
"""


def customer_action(code=RUN_CODE, **over):
    doc = {"id": "tidy", "title": "Tidy a customer", "record": "Customer",
           "params": [{"name": "by", "type": "member", "required": True}, {"name": "note", "type": "string"}],
           "reads": ["given"], "writes": {"set": ["active"], "create": ["Customer"], "comment": True},
           "output": [{"name": "seen", "type": "string"}, {"name": "today", "type": "string"}], "code": code}
    doc.update(over)
    return json.dumps(doc)


def workflow(**over):
    doc = {"id": "own-run", "title": "Run an own action", "record": "Customer", "trigger": {},
           "start": {"to": "done", "do": [{"id": "tidy", "title": "Tidy", "action": "own.tidy", "on_fail": "failed",
                                           "params": {"by": "{{run.started_by}}", "note": "hello"}}]},
           "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]}
    doc.update(over)
    return json.dumps(doc)


def approved(hub, source, author="jo", approver="rana"):
    aid = json.loads(source)["id"]
    return hub.approve_action(M(hub, approver), aid, hub.propose_action(M(hub, author), source)["version"])["version"]


def a_customer(hub):
    from test_rules import _customer
    return _customer(hub)


def live(hub, params=None):
    """The workflow in force, started by jo on a customer; returns the finished run. ``params``: what its step gives the
    action, when that is not what ``customer_action`` takes."""
    from conftest import set_access
    try:
        hub.workflow("own-run")
    except Exception:  # noqa: BLE001
        out = hub.propose_workflow(M(hub, "jo"), workflow() if params is None else own_step(params), "own")
        hub.approve_workflow(M(hub, "rana"), "own-run", out["version"])
        set_access(hub, "own-run", start=["workshop-front-desk"])
    ref = a_customer(hub)
    run = hub.engine.start(M(hub, "jo"), "own-run", record=ref)
    return ref, hub.engine.run(run["id"])


def test_a_workflow_step_may_name_only_an_action_in_force_on_its_record_type(hub):
    def refused(src):
        with pytest.raises(Invalid) as e:
            hub.propose_workflow(M(hub, "jo"), src, "x")
        return e.value.problems
    a_problem(refused(workflow()), "no action 'own.tidy'")                            # not written yet
    hub.propose_action(M(hub, "jo"), customer_action())
    a_problem(refused(workflow()), "no action 'own.tidy'")                            # proposed, not approved
    approved(hub, customer_action(), author="sam")
    assert hub.propose_workflow(M(hub, "jo"), workflow(), "x")["version"] == 1
    a_problem(refused(workflow(record="Task", id="own-task")), "works on Customer, and this workflow is about Task")
    each = json.loads(workflow())
    each["start"]["do"][0]["for_each"] = "{{run.record}}"
    a_problem(refused(json.dumps(each)), "once per item")


def test_a_workflow_s_drawing_says_the_action_by_its_title(hub):
    from nova.web.server import App
    approved(hub, customer_action())
    live(hub)
    said = json.dumps(App(hub, dev=False).flow_details(hub.workflow("own-run")[0]), ensure_ascii=False)
    assert "Runs the organization's own “Tidy a customer” step" in said and "NoneType" not in said and "None singleton" not in said


def test_a_run_sets_a_field_makes_a_record_and_comments_as_the_automation(hub):
    approved(hub, customer_action())
    before = len(hub.records.search("Customer", limit=None))
    ref, run = live(hub)
    assert run["status"] == "completed", run["steps"]
    rec = hub.records.read(*ref.split("/", 1))
    assert rec["active"] is False
    assert len(hub.records.search("Customer", limit=None)) == before + 1
    out = run["ctx"]["tidy"]
    assert out["seen"] == rec["name"][0]["given"][0] and out["today"] == run["ctx"]["run"]["today"]
    from nova.live import live_of
    said = [c["body"] for c in live_of(hub).comments(M(hub, "jo"), ref)]
    assert any(b.startswith("tidied " + out["seen"] + ": hello") for b in said)
    ran = [e for e in hub.track.list(limit=5000) if e["action"] == "action.ran" and e["subject"] == "step:tidy"][0]
    a, row = hub.action("tidy")
    assert ran["data"]["code_sha256"] == a.code_sha256 and ran["data"]["action_version"] == 1
    assert ran["data"]["writes"] == {"set": ["active"], "create": ["Customer"], "comment": True}
    assert "saw " + out["seen"] in ran["data"]["log"]
    me = hub.engine.automation_actor(run)["id"]
    changed = [e for e in hub.track.list(limit=5000) if e.get("run_id") == run["id"] and e["action"].startswith("record.")]
    assert changed and all(e["actor"] == me for e in changed if e["action"] in ("record.updated", "record.created"))


def test_an_undeclared_write_fails_the_step_keeps_nothing_and_goes_to_on_fail(hub):
    code = "def run(input):\n    print('about to')\n    return dict(set={'active': False, 'gender': 'other'}, comment='x')\n"
    approved(hub, customer_action(code))
    before = len(hub.records.search("Customer", limit=None))
    ref, run = live(hub)
    assert run["steps"]["tidy"]["state"] == "failed" and "gender" in run["steps"]["tidy"]["error"]
    rec = hub.records.read(*ref.split("/", 1))
    assert rec.get("active") is not False and rec.get("gender") != "other"
    assert len(hub.records.search("Customer", limit=None)) == before
    failed = [e for e in hub.track.list(limit=5000) if e["action"] == "step.failed" and e["subject"] == "step:tidy"][0]
    a, row = hub.action("tidy")
    assert failed["data"]["action_version"] == 1 and failed["data"]["code_sha256"] == a.code_sha256
    assert "about to" in failed["data"]["log"]
    assert run["status"] == "completed" or run["steps"]["tidy"].get("state") == "failed"
    assert hub.engine.run(run["id"])["record"] == ref


@pytest.mark.parametrize("answer, word", [
    ("{'delete': True}", "wrote delete"), ("dict(create=[dict(type='Task', data={})])", "did not declare"),
    ("dict(set={'active': 'maybe-not-a-bool', 'gender': 'x'})", "did not declare"),
    ("{'comment': 5}", "comment: text"), ("{'create': [{'type': 'Customer', 'data': {}}] * 21}", "at most 20"),
    ("{'comment': 'x' * 4001}", "longer than 4000"), ("{'output': {'seen': 'x', 'extra': 1}, 'set': 1}", "set: a table"),
    ("['not', 'an object']", "run() returned")])
def test_what_an_action_returns_is_checked_against_what_it_declared(hub, answer, word):
    approved(hub, customer_action(f"def run(input):\n    return {answer}\n"))
    ref, run = live(hub)
    assert run["steps"]["tidy"]["state"] == "failed" and word in run["steps"]["tidy"]["error"], run["steps"]["tidy"]


def test_a_run_keeps_the_version_it_started_with_after_a_newer_one_is_approved(hub):
    approved(hub, customer_action(RUN_CODE))
    hub.jobs_async = True                            # as under nova serve: the step is queued, not run in the request
    from conftest import set_access
    out = hub.propose_workflow(M(hub, "jo"), workflow(), "own")
    hub.approve_workflow(M(hub, "rana"), "own-run", out["version"])
    set_access(hub, "own-run", start=["workshop-front-desk"])
    ref = a_customer(hub)
    run = hub.engine.start(M(hub, "jo"), "own-run", record=ref)
    run = hub.engine.run(run["id"])
    assert run["ctx"]["run"]["actions"] == {"own.tidy": 1} and run["steps"]["tidy"]["state"] == "queued"
    v2 = "def run(input):\n    return {'set': {'active': True}, 'output': {'seen': 'v2'}}\n"
    assert approved(hub, customer_action(v2), author="sam", approver="amara") == 2
    assert hub.engine.run_jobs() == 1
    run = hub.engine.run(run["id"])
    assert run["status"] == "completed" and run["ctx"]["tidy"]["seen"] != "v2"
    assert hub.records.read(*ref.split("/", 1))["active"] is False       # version 1's write, not version 2's
    ran = [e for e in hub.track.list(limit=5000) if e["action"] == "action.ran" and e["subject"] == "step:tidy"][0]
    assert ran["data"]["action_version"] == 1


def test_a_failed_step_keeps_the_traceback_and_the_log(hub):
    code = ("def run(input):\n    print('step one')\n    return helper(input)\n\n"
            "def helper(input):\n    return {'set': {}, 'output': {'seen': input['nothing']}}\n")
    approved(hub, customer_action(code))
    ref, run = live(hub)
    st = run["steps"]["tidy"]
    assert st["state"] == "failed" and "nothing" in st["error"]
    assert st["error"].startswith("the action stopped: ")   # not "the block", what the sandbox calls what it runs
    assert "line 3, in run" in st["traceback"] and "line 6, in helper" in st["traceback"] and "KeyError" in st["traceback"]
    assert "step one" in st["log"]
    failed = [e for e in hub.track.list(limit=5000) if e["action"] == "step.failed" and e["subject"] == "step:tidy"][0]
    assert failed["data"]["traceback"] == st["traceback"]


# ------------------------------------------------------------------------------------------- the sandbox's side
def test_the_child_sees_none_of_nova_environment(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "must-not-reach-the-child")
    monkeypatch.setenv("NOVA_ANCHORS", "mongodb://user:pw@host/db")
    spy = ("import json, os\nsaid = json.dumps({'ok': True, 'output': {'env': dict(os.environ)}, 'log': ''})\n"
           "print(len(said), said, sep='\\n', end='')\n")
    monkeypatch.setattr(sandbox, "_CHILD", spy)
    got = sandbox.run_code("def run(input):\n    return {}\n", {})
    assert set(got["output"]["env"]) <= {"LC_CTYPE"}   # what Python itself adds; nothing of Nova's, nothing set here
    assert "must-not-reach-the-child" not in json.dumps(got)


def test_as_a_tapas_app_with_no_boundary_an_action_runs_with_its_limits_and_the_selfcheck_says_so(monkeypatch):
    from nova import selfcheck
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setattr(sandbox, "_boundary", {"prefix": [], "network": True, "user": "the server's user"})
    assert sandbox.boundary_fact()["boundary"] is False
    code = "def run(input):\n    return {'output': {'n': input['x'] + 1}}\n"
    assert actions.run_sandboxed(code, {"x": 1})["output"] == {"output": {"n": 2}}           # runs: no refusal
    monkeypatch.setattr(sandbox, "CPU_SECONDS", 1)
    with pytest.raises(ActionRefused, match="CPU or memory allowance"):                         # and its limits hold
        actions.run_sandboxed("def run(input):\n    while True:\n        pass\n", {})
    detail = selfcheck.sandbox_boundary(types.SimpleNamespace(env={"NOVA_AUTH": "tapas"}))
    assert detail.startswith("boundary no")


def test_with_the_boundary_the_selfcheck_says_yes(monkeypatch):
    from nova import selfcheck
    monkeypatch.setattr(sandbox, "_boundary", {"prefix": ["unshare", "--user", "--net"], "network": False, "user": "x"})
    assert selfcheck.sandbox_boundary(types.SimpleNamespace(env={"NOVA_AUTH": "tapas"})).startswith("boundary yes")
    assert selfcheck.sandbox_boundary(types.SimpleNamespace(env={})) is None   # said for a Tapas app only


def test_only_the_local_runner_stands_behind_the_seam():
    with pytest.raises(ActionRefused, match="no runner 'elsewhere'"):
        actions.run_sandboxed("def run(input):\n    return {}\n", {}, runner="elsewhere")


def test_an_action_a_workflow_in_force_uses_is_not_retired_from_under_it(hub):
    from conftest import set_access
    approved(hub, customer_action())
    assert hub.retire_blockers("action", "tidy") == []
    out = hub.propose_workflow(M(hub, "jo"), workflow(), "own")
    hub.approve_workflow(M(hub, "rana"), "own-run", out["version"])
    assert [w for w, _ in hub.retire_blockers("action", "tidy")] == ["Run an own action"]


def test_an_action_may_comment_only_if_it_declared_it(hub):
    quiet = customer_action("def run(input):\n    return dict(comment='unasked')\n", writes={"set": ["active"]})
    approved(hub, quiet)
    ref, run = live(hub)
    assert run["steps"]["tidy"]["state"] == "failed" and "did not declare" in run["steps"]["tidy"]["error"]
def test_what_is_signed_is_composed_by_nova_with_the_listed_flows_and_recorded_on_the_event(hub):
    src = action(record="Visit", params=[], reads=["priority"], writes={"set": ["urgency_reason"]})
    v = hub.propose_action(M(hub, "jo"), src)["version"]
    hub.approve_action(M(hub, "rana"), "tidy-note", v, "ok")                  # a given meaning is added, never replaces
    ev = [e for e in hub.track.list(limit=5000) if e["action"] == "action.approved"][0]
    meaning = (ev.get("signed") or ev["data"].get("signed") or {}).get("meaning", "")
    assert meaning.startswith(f"I approve version {v} of the Tidy a follow-up's note action") and "sha256" in meaning
    assert "sets urgency_reason" in meaning and "flows to other readers" in meaning and meaning.endswith("My note: ok")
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


# ----------------------------------------------------------------------------------------------- review of #146
MATCH_PROBE = """class C:
    pass
def run(input):
    try:
        1 / 0
    except Exception as e:
        match e:
            case Exception(__traceback__=t):
                return {'x': str(sorted(t.tb_frame.f_globals))}
    return {}
"""


def test_code_cannot_reach_the_childs_frames_through_a_class_pattern():
    a_problem(sandbox.check_code(MATCH_PROBE, "action"), "`__traceback__` is not allowed as a name in a class pattern")
    # and past the static check the child's own hook refuses what the pattern reads
    import pytest as _p
    with _p.MonkeyPatch.context() as m:
        m.setattr(sandbox, "check_code", lambda code, what="block": [])
        with pytest.raises(sandbox.SandboxError):
            sandbox.run_code(MATCH_PROBE, {})


def test_a_child_that_floods_its_output_is_stopped_not_buffered(monkeypatch):
    import time
    flood = ("import os, time\nfor _ in range(64):\n    os.write(1, b'x' * 2**20)\ntime.sleep(60)\n")
    monkeypatch.setattr(sandbox, "_CHILD", flood)          # 64 MiB, then it hangs: only the cap can end this early
    began = time.monotonic()
    with pytest.raises(sandbox.SandboxError, match="output is too large"):
        sandbox.run_code("def run(input):\n    return {}\n", {})
    assert time.monotonic() - began < sandbox.TIMEOUT * 3   # (the suite lengthens the wall clock to 30 s)


MATCH_ARGS_PROBE = """def run(input):
    X = type('X', (Exception,), {'__match_args__': ('__traceback__',)})
    try:
        1 / 0
    except Exception as e:
        match e:
            case X(t):
                return {'x': str(t)}
    return {}
"""


def test_a_class_built_with_type_cannot_name_a_private_attribute_for_a_pattern():
    found = sandbox.check_code(MATCH_ARGS_PROBE, "action")
    a_problem(found, "the text '__match_args__' is not allowed")
    a_problem(found, "`type()` with three arguments builds a class")
    a_problem(sandbox.check_code("def run(input):\n    return {'t': isinstance(1, type)}\n", "action"),
              "`type` may only be called, with one value")


def test_created_data_may_not_set_the_lifecycle_or_what_only_nova_writes(hub):
    made = "{'type': 'PartsOrder', 'data': {'status': 'active', 'part': 'p'}}"
    approved(hub, customer_action(f"def run(input):\n    return {{'create': [{made}]}}\n",
                                  writes={"create": ["PartsOrder"]}, params=[], reads=[], output=[]))
    before = len(hub.records.search("PartsOrder", limit=None))
    ref, run = live(hub, {})
    st = run["steps"]["tidy"]
    assert st["state"] == "failed" and "status" in st["error"] and "lifecycle" in st["error"], st
    assert len(hub.records.search("PartsOrder", limit=None)) == before


def test_a_refusal_from_making_a_record_still_carries_the_version_hash_and_log(hub):
    made = "{'type': 'Customer', 'data': {}}"          # a customer needs a name: the hub refuses it
    approved(hub, customer_action(f"def run(input):\n    print('making')\n    return {{'create': [{made}]}}\n",
                                  writes={"create": ["Customer"]}, params=[], reads=[], output=[]))
    ref, run = live(hub, {})
    failed = [e for e in hub.track.list(limit=5000) if e["action"] == "step.failed" and e["subject"] == "step:tidy"][0]
    assert failed["data"]["action_version"] == 1 and failed["data"]["code_sha256"] and "making" in failed["data"]["log"]


def test_a_person_s_edit_made_while_the_action_ran_is_not_overwritten(hub):
    approved(hub, customer_action("def run(input):\n    return {'set': {'active': False}}\n", output=[]))
    hub.jobs_async = True
    from conftest import set_access
    out = hub.propose_workflow(M(hub, "jo"), workflow(), "own")
    hub.approve_workflow(M(hub, "rana"), "own-run", out["version"])
    set_access(hub, "own-run", start=["workshop-front-desk"])
    ref = a_customer(hub)
    run = hub.engine.start(M(hub, "jo"), "own-run", record=ref)
    hub.engine.run(run["id"])
    job = hub.engine.job_start(run["id"], "tidy")
    rec = hub.records.read(*ref.split("/", 1))
    hub.update_record(M(hub, "jo"), ref, {**rec, "active": True})          # a person edits it while the job runs
    hub.engine.job_finish(job, *hub.engine.job_call(job))
    assert hub.engine.run(run["id"])["steps"]["tidy"]["state"] == "failed"
    assert hub.records.read(*ref.split("/", 1))["active"] is True


def test_a_parameter_named_ref_does_not_stand_in_for_the_record_update_s(hub):
    code = "def run(input):\n    return {'set': {'active': False}}\n"
    approved(hub, customer_action(code, params=[{"name": "by", "type": "member"}, {"name": "ref", "type": "string"}],
                                  output=[]))
    wf = json.loads(workflow())
    wf["start"]["do"][0]["params"] = {"by": "{{run.started_by}}", "ref": "somewhere else"}
    out = hub.propose_workflow(M(hub, "jo"), json.dumps(wf), "own")
    from conftest import set_access
    hub.approve_workflow(M(hub, "rana"), "own-run", out["version"])
    set_access(hub, "own-run", start=["workshop-front-desk"])
    ref = a_customer(hub)
    run = hub.engine.run(hub.engine.start(M(hub, "jo"), "own-run", record=ref)["id"])
    assert run["steps"]["tidy"]["state"] == "done" and hub.records.read(*ref.split("/", 1))["active"] is False


def test_an_action_runs_only_on_the_record_type_it_works_on(hub, monkeypatch):
    from conftest import set_access
    approved(hub, customer_action())
    out = hub.propose_workflow(M(hub, "jo"), workflow(), "own")
    hub.approve_workflow(M(hub, "rana"), "own-run", out["version"])
    set_access(hub, "own-run", start=["workshop-front-desk"])
    real = hub.engine._own_block

    def other(run, step):                       # as if the action had been approved for another type than the run's
        block = real(run, step)
        block.action.record = "Task"
        return block
    monkeypatch.setattr(hub.engine, "_own_block", other)
    run = hub.engine.run(hub.engine.start(M(hub, "jo"), "own-run", record=a_customer(hub))["id"])
    assert run["steps"]["tidy"]["state"] == "failed" and "works on Task, not on Customer" in run["steps"]["tidy"]["error"]


# ------------------------------------------------------------------------- Check says what the code reads and writes undeclared
def _code(*lines):
    return "\n".join(lines) + "\n"


def test_check_says_a_field_the_code_reads_and_did_not_declare_with_its_line(hub):
    code = _code("def run(input):", "    f = input['record']['fields']", "    why = f['priority']",
                 "    other = input['record']['fields'].get('what')", "    return {}")
    found = problems(hub, action(code=code, reads=["what"], writes={}, params=[]))
    assert found == ["code: line 3: it reads priority, which is not in reads (add it to reads)"]
    assert hub.check_action(action(code=code, reads=["what", "priority"], writes={}, params=[])).id == "tidy-note"


def test_check_says_a_set_a_create_and_a_comment_the_code_returns_and_did_not_declare_with_their_lines(hub):
    code = _code("def run(input):", "    return {'set': {'review_by': '2027-01-01', 'priority': 'high'},",
                 "            'create': [{'type': 'Task', 'data': {}}],", "            'comment': 'hello'}")
    found = problems(hub, action(code=code, reads=[], writes={"set": ["priority"]}, params=[]))
    assert sorted(found) == sorted([
        "code: line 2: it sets review_by, which is not in writes.set (add it to writes.set)",
        "code: line 3: it creates Task, which is not in writes.create (add it to writes.create)",
        "code: line 4: it writes a comment, which writes.comment does not allow (set it to true)"])
    ok = action(code=code, reads=[], params=[{"name": "by", "type": "member"}],
                writes={"set": ["priority", "review_by"], "create": ["Task"], "comment": True})
    a_problem(problems(hub, ok), "review_by")   # declared, but not a field of the type: the type's own check speaks
    # no comment, or one that is None, is not a write
    quiet = _code("def run(input):", "    return {'set': {}, 'comment': None}")
    assert hub.check_action(action(code=quiet, reads=[], writes={}, params=[])).id == "tidy-note"


def test_check_reads_only_what_run_returns_as_what_it_writes(hub):
    """A new record's own fields, and a table that is not the answer, may be called ``comment`` or ``set``."""
    fine = _code("def helper():", "    return {'comment': 'not the answer'}", "def run(input):",
                 "    row = {'comment': 'x', 'set': {'nothing': 1}}",
                 "    return {'create': [{'type': 'Task', 'data': {'comment': row['comment'], 'set': {'nothing': 1}}}]}")
    assert hub.check_action(action(code=fine, reads=[], writes={"create": ["Task"]}, params=[])).id == "tidy-note"
    named = _code("def run(input):", "    out = {'set': {'priority': 'high'}}", "    return out")
    found = problems(hub, action(code=named, reads=[], writes={}, params=[]))
    assert found == ["code: line 2: it sets priority, which is not in writes.set (add it to writes.set)"]


# ---------------------------------------------------------- what a workflow step gives an own action (#150): its parameters
def refused_workflow(hub, source):
    with pytest.raises(Invalid) as e:
        hub.propose_workflow(M(hub, "jo"), source, "x")
    return e.value.problems


def own_step(params, record="Customer", **over):
    """A workflow about ``record`` with one own-action step given ``params``."""
    doc = json.loads(workflow(record=record, **over))
    doc["start"]["do"][0]["params"] = params
    return json.dumps(doc)


def test_what_a_step_gives_an_own_action_is_checked_when_the_workflow_is_written(hub):
    approved(hub, customer_action(params=[
        {"name": "by", "type": "member", "required": True}, {"name": "note", "type": "string", "max_length": 5},
        {"name": "times", "type": "number"}, {"name": "how", "type": "choice", "choices": ["soft", "hard"]},
        {"name": "why", "type": "string", "required": True, "default": "routine"}]))
    by = {"by": "{{run.started_by}}"}
    assert refused_workflow(hub, own_step({})) == ["step tidy: own.tidy needs its parameter 'by': By"]   # why has a default
    assert refused_workflow(hub, own_step({**by, "nite": "x"})) == [
        "step tidy: own.tidy has no parameter 'nite' (parameters: by, note, times, how, why)"]
    a_problem(refused_workflow(hub, own_step({**by, "times": "many"})), "Times: 'many' is not a valid number")
    a_problem(refused_workflow(hub, own_step({**by, "how": "gently"})), "gently is not one of the allowed values")
    a_problem(refused_workflow(hub, own_step({**by, "note": "too long"})), "Note is longer than 5 characters")
    a_problem(refused_workflow(hub, own_step({"by": " "})), "By is required")
    # what the run itself takes is not refused here: a number written as text, and what is filled in when the step runs
    ok = own_step({**by, "times": "5", "how": "{{run.start_state}}", "note": "{{run.today}} and more"})
    assert hub.propose_workflow(M(hub, "jo"), ok, "x")["version"] == 1


def test_an_action_that_takes_nothing_is_given_nothing(hub):
    approved(hub, customer_action("def run(input):\n    return {}\n", params=[], reads=[], writes={}, output=[]))
    assert refused_workflow(hub, own_step({"note": "x"})) == ["step tidy: own.tidy has no parameter 'note' (parameters: none)"]


def test_a_name_no_action_has_is_answered_with_the_own_actions_too(hub):
    approved(hub, customer_action())
    doc = json.loads(workflow())
    doc["start"]["do"][0]["action"] = "own.tidi"
    said = [p for p in refused_workflow(hub, json.dumps(doc)) if "there is no action 'own.tidi'" in p]
    assert said and "own.tidy" in said[0] and "record.update" in said[0]


# -- a value passed to an action counts as one it reads: a visit's reason is kept in the service scheme, the visit in another
def visit_action(writes, **over):
    doc = {"id": "tidy", "title": "Tidy a visit", "record": "Visit", "reads": [], "writes": writes,
           "params": [{"name": "by", "type": "member"}, {"name": "note", "type": "text"}],
           "code": "def run(input):\n    return {}\n"}
    return json.dumps({**doc, **over})


def visit_flow(note, by="{{run.started_by}}", context=("record:workshop-service",), **over):
    """A workflow about a visit: a person's step that reads ``context``, then the own action, given ``note``."""
    doc = {"id": "own-visit", "title": "Run an own action on a visit", "record": "Visit", "trigger": {},
           "input": [{"name": "asked", "type": "string"}], "start": {"to": "looking"},
           "state": [{"id": "looking", "label": "Looking", "work": [
               {"id": "look", "title": "Look", "kind": "task", "context": list(context),
                "fields": [{"name": "found", "type": "text"}]}]}, {"id": "done", "label": "Done", "terminal": True}],
           "edge": [{"id": "ok", "from": "looking", "to": "done", "label": "Go on", "do": [
               {"id": "tidy", "title": "Tidy", "action": "own.tidy", "params": {"by": by, "note": note}}]}]}
    doc.update(over)
    return json.dumps(doc)


def flow_problems(hub, source):
    """What the check of a workflow says of its own actions (the parsed workflow, whatever else it lacks)."""
    from nova import workflows
    return hub._own_action_problems(workflows.parse(source))


@pytest.mark.parametrize("given", ["{{record.reason_text}}", "why: {{record.reasonCode}}", "{{record.priority}}",
                                   "{{run.before.reasonCode}}", "{{look.found}}", "{{look}}", "{{input.asked}}"])
def test_a_value_kept_in_a_narrower_scheme_is_not_passed_to_an_action_that_writes_outside_it(hub, given):
    approved(hub, visit_action({"comment": True}))
    path = given[given.index("{{"):]
    assert flow_problems(hub, visit_flow(given)) == [
        f"step tidy: own.tidy: it is given note from {path} (scheme workshop-service) and would comment (scheme "
        f"workshop-visits): a value kept in scheme workshop-service goes only to workshop-service"]


def test_a_value_passed_stays_in_its_scheme_or_goes_into_a_narrower_field(hub):
    approved(hub, visit_action({"set": ["urgency_reason"]}))                         # a field of the service scheme
    for given in ("{{record.reason_text}}", "{{look.found}}", "{{record.setting}}", "plain words"):
        assert flow_problems(hub, visit_flow(given)) == [], given
    # a record made in the value's own scheme is read by all of it, people who may not read the visit among them
    approved(hub, visit_action({"create": ["Task"]}), author="sam")
    a_problem(flow_problems(hub, visit_flow("{{record.reason_text}}")), "and would create Follow-up (scheme workshop-service)")


def test_what_everyone_who_sees_the_run_reads_is_passed_freely(hub):
    approved(hub, visit_action({"comment": True}))
    for by in ("{{look.by}}", "{{run.started_by}}"):     # who did a step is not what they read
        for given in ("{{run.today}}", "{{run.record}}", "{{record.id}}", "{{record.setting}}", "{{look.by_name}}"):
            assert flow_problems(hub, visit_flow(given, by=by)) == [], (by, given)
    # where the step names no scheme, what it gave counts as the record's own
    assert flow_problems(hub, visit_flow("{{look.found}}", context=())) == []


def test_what_comes_from_a_step_that_names_no_scheme_is_the_records_own(hub):
    approved(hub, visit_action({"create": ["Customer"]}))           # a customer is kept in another scheme than the visit
    for given in ("{{look.found}}", "{{input.asked}}"):
        assert flow_problems(hub, visit_flow(given, context=())) == [
            f"step tidy: own.tidy: it is given note from {given} (scheme workshop-visits) and would create Customer (scheme "
            f"workshop-demographics): a value kept in scheme workshop-visits goes only to workshop-visits"], given


def test_an_actions_own_output_named_by_is_not_who_did_the_step(hub):
    """An automation's answer is all its own: a value it calls ``by`` is not the engine's."""
    from nova import visibility, workflows
    wf = workflows.parse(visit_flow("{{tidy.by}}"))
    reads, unknown = visibility.param_reads(wf, wf.step("tidy"), hub.record_type("Visit"))
    assert ("note", "tidy.by", {"workshop-service"}) in reads and unknown == []


def test_an_action_is_given_a_field_not_the_whole_record(hub):
    approved(hub, visit_action({"comment": True}))
    for given in ("{{record}}", "{{record.nothing}}"):
        assert flow_problems(hub, visit_flow(given)) == [
            f"step tidy: own.tidy: {given} names no field of a Visit: name the field the action is to be given"]


def test_a_workflow_that_passes_a_kept_value_is_not_proposed(hub):
    approved(hub, visit_action({"comment": True}))
    a_problem(refused_workflow(hub, visit_flow("{{record.reason_text}}")), "goes only to workshop-service")


# -- a new version of an action is checked against the workflows in force that name it
def in_force(hub, source):
    wid = json.loads(source)["id"]
    hub.approve_workflow(M(hub, "rana"), wid, hub.propose_workflow(M(hub, "jo"), source, "x")["version"])


def test_a_version_that_would_break_a_workflow_in_force_is_not_approved(hub):
    approved(hub, customer_action())
    in_force(hub, workflow())
    params = json.loads(customer_action())["params"]
    needs = customer_action(params=[*params, {"name": "last_day", "type": "date", "required": True}])
    with pytest.raises(Invalid) as e:
        approved(hub, needs)
    assert "would break workflows" in str(e.value)
    assert e.value.problems == ["Run an own action: step tidy: own.tidy needs its parameter 'last_day': Last day"]
    assert hub.action("tidy")[1]["version"] == 1 and hub.action_versions("tidy")[0]["status"] == "proposed"  # nothing kept
    assert not [x for x in hub.track.list(limit=5000) if x["action"] == "action.approved" and x["data"]["version"] == 2]
    # the way to add it: optional first, then the workflow gives it, then required
    optional = customer_action(params=[*params, {"name": "last_day", "type": "date"}])
    assert approved(hub, optional, author="sam") == 3
    doc = json.loads(workflow())
    doc["start"]["do"][0]["params"]["last_day"] = "{{run.today}}"
    in_force(hub, json.dumps(doc))
    assert approved(hub, needs, author="sam") == 4


def test_a_version_that_would_carry_a_kept_value_out_is_not_approved(hub):
    approved(hub, visit_action({"set": ["urgency_reason"]}))
    in_force(hub, visit_flow("{{record.reason_text}}"))
    with pytest.raises(Invalid) as e:
        approved(hub, visit_action({"set": ["urgency_reason"], "comment": True}))
    a_problem(e.value.problems, "would comment (scheme workshop-visits)")
    assert hub.action("tidy")[1]["version"] == 1


def test_what_was_already_wrong_with_a_workflow_is_not_held_against_a_new_version(hub, monkeypatch):
    approved(hub, visit_action({"comment": True}))
    with monkeypatch.context() as m:       # put in force before what a step passes was checked
        m.setattr(actions, "param_flows", lambda *a: [])
        in_force(hub, visit_flow("{{record.reason_text}}"))
    assert approved(hub, visit_action({"comment": True}, summary="In other words")) == 2


# ------------------------------------------------------------------------------------------------ retiring and going back
def two_versions(hub):
    """Version 1 replaced by version 2, both approved by rana; returns the two texts as stored."""
    approved(hub, action())
    approved(hub, action(title="Tidy it another way", code="def run(input):\n    return {'comment': 'two'}\n"))
    return [hub.db.action_versions.get(f"tidy-note@{v}")["source"] for v in (1, 2)]


def test_going_back_proposes_the_earlier_text_as_a_new_version_another_policy_owner_approves(hub):
    first, second = two_versions(hub)
    amara, rana = M(hub, "amara"), M(hub, "rana")
    assert hub.roll_back(amara, "action", "tidy-note", 1) == {"action_id": "tidy-note", "version": 3}
    row = hub.db.action_versions.get("tidy-note@3")
    assert (row["status"], row["author"], row["note"], row["source"]) == ("proposed", "amara", "Back to version 1", first)
    assert hub.action("tidy-note")[1]["version"] == 2                       # nothing changes until it is approved
    with pytest.raises(Denied, match="proposed a change"):
        hub.approve_action(amara, "tidy-note", 3)                           # who proposed it
    with pytest.raises(Denied, match="only the organization's owner"):
        hub.approve_action(amara, "tidy-note", 3, alone="nobody else is here")
    hub.approve_action(rana, "tidy-note", 3)
    a, row = hub.action("tidy-note")
    assert (row["version"], row["approved_by"], a.code) == (3, "rana", CODE)
    assert hub.db.action_versions.get("tidy-note@2")["status"] == "retired" and second != first


def test_the_organizations_owner_alone_approves_going_back_they_proposed_with_a_reason(hub):
    two_versions(hub)
    rana = M(hub, "rana")
    v = hub.roll_back(rana, "action", "tidy-note", 1)["version"]
    with pytest.raises(Denied, match="proposed a change"):
        hub.approve_action(rana, "tidy-note", v)
    hub.approve_action(rana, "tidy-note", v, alone="the only one here")
    assert hub.action("tidy-note")[1]["version"] == v
    ev = [e for e in hub.track.list(limit=5000) if e["action"] == "action.approved"][0]
    assert ev["data"]["alone"] == "owner" and ev["data"]["alone_reason"] == "the only one here"


def test_an_agent_does_not_go_back_to_an_earlier_version(hub):
    two_versions(hub)
    with pytest.raises(Denied, match="written by a person"):
        hub.roll_back(M(hub, "service-admin-agent"), "action", "tidy-note", 1)
    assert [v["version"] for v in hub.action_versions("tidy-note")] == [2, 1]


def without_priority(hub, monkeypatch):
    """The Task type as if its field ``priority``, which the action sets, had been taken out since."""
    real, was = hub.record_type("Task"), hub.record_type

    class Changed:
        def __getattr__(self, name):
            return getattr(real, name)

        def field(self, name):
            return None if name == "priority" else real.field(name)
    monkeypatch.setattr(hub, "record_type", lambda n, *a: Changed() if n == "Task" else was(n, *a))


def test_going_back_to_a_version_that_no_longer_passes_is_refused_with_its_problems(hub, monkeypatch):
    two_versions(hub)
    without_priority(hub, monkeypatch)
    with pytest.raises(Invalid) as refused:
        hub.roll_back(M(hub, "amara"), "action", "tidy-note", 1)
    assert refused.value.problems == ["writes.set: Follow-up has no field 'priority'"]
    assert [v["version"] for v in hub.action_versions("tidy-note")] == [2, 1]


def test_an_action_is_retired_by_two_people_stays_listed_as_no_longer_used_and_can_come_back(hub):
    first, _ = two_versions(hub)
    hub.withdraw_action(M(hub, "jo"), "never-used", hub.propose_action(M(hub, "jo"), action(id="never-used"))["version"])
    amara, rana = M(hub, "amara"), M(hub, "rana")
    hub.retire(amara, "action", "tidy-note", "not wanted")
    with pytest.raises(Denied, match="other than the one who proposed"):
        hub.approve_retirement(amara, "action", "tidy-note")
    assert hub.action("tidy-note")[1]["version"] == 2 and hub.actions(retired=True) == []   # in force until then
    hub.approve_retirement(rana, "action", "tidy-note")
    with pytest.raises(NotFound):
        hub.action("tidy-note")
    assert hub.actions() == [] and hub.own_action_keys() == set()           # offered to no workflow
    gone = hub.actions(retired=True)                                        # and one never approved is not among them
    assert [(a["action"].title, a["row"]["version"], a["proposed"]) for a in gone] == [("Tidy it another way", 2, 0)]
    v = hub.roll_back(amara, "action", "tidy-note", 1)["version"]
    assert hub.actions(retired=True) == [] and [a["proposed"] for a in hub.actions()] == [1]   # listed once, not twice
    hub.approve_action(rana, "tidy-note", v)
    assert hub.action("tidy-note")[1]["source"] == first and hub.own_action_keys() == {"own.tidy-note"}
    assert hub.verify()["ok"]


def test_a_retired_action_whose_text_can_no_longer_be_read_is_still_listed(hub, monkeypatch):
    two_versions(hub)
    hub.retire(M(hub, "amara"), "action", "tidy-note", "not wanted")
    hub.approve_retirement(M(hub, "rana"), "action", "tidy-note")
    monkeypatch.setattr(actions, "check_code", lambda code, what: ["code: line 1: not allowed any more"])   # a later Nova
    assert [(a["action"], a["row"]["action_id"], a["row"]["version"]) for a in hub.actions(retired=True)] == \
        [(None, "tidy-note", 2)]


def test_a_run_started_before_the_action_was_retired_finishes_with_it(hub):
    from conftest import set_access
    approved(hub, customer_action())
    hub.jobs_async = True                            # as under nova serve: the step is queued, not run in the request
    amara, rana = M(hub, "amara"), M(hub, "rana")
    hub.approve_workflow(rana, "own-run", hub.propose_workflow(M(hub, "jo"), workflow(), "own")["version"])
    set_access(hub, "own-run", start=["workshop-front-desk"])
    ref = a_customer(hub)
    run = hub.engine.run(hub.engine.start(M(hub, "jo"), "own-run", record=ref)["id"])
    assert run["steps"]["tidy"]["state"] == "queued"
    with pytest.raises(Invalid, match="active workflows still use it: Run an own action"):
        hub.retire(amara, "action", "tidy", "not wanted")
    bare = hub.propose_workflow(M(hub, "jo"), workflow(start={"to": "done"}), "without the action")
    hub.approve_workflow(rana, "own-run", bare["version"])                  # it is taken out of its workflow first
    hub.retire(amara, "action", "tidy", "not wanted")
    hub.approve_retirement(rana, "action", "tidy")
    assert hub.engine.run_jobs() == 1
    run = hub.engine.run(run["id"])
    assert run["status"] == "completed" and run["steps"]["tidy"]["state"] == "done", run["steps"]
    assert hub.records.read(*ref.split("/", 1))["active"] is False
    ran = [e for e in hub.track.list(limit=5000) if e["action"] == "action.ran" and e["subject"] == "step:tidy"][0]
    assert ran["data"]["action_version"] == 1


def test_a_proposal_to_retire_an_action_waits_in_the_other_policy_owners_list(hub):
    two_versions(hub)
    amara, rana = M(hub, "amara"), M(hub, "rana")
    hub.retire(amara, "action", "tidy-note", "not wanted")
    waiting = [w for w in hub.waiting_approvals(rana) if w["href"] == "/actions/tidy-note"]
    assert [w["what"] for w in waiting] == ["Retiring the Tidy it another way action: not wanted"]
    assert "/actions/tidy-note" not in {w["href"] for w in hub.waiting_approvals(amara)}    # they do not approve their own
    hub.approve_retirement(rana, "action", "tidy-note")
    assert "/actions/tidy-note" not in {w["href"] for w in hub.waiting_approvals(rana)}
