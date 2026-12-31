"""What an action asks of Nova while it runs (#770, nova/asks.py): only what its definition and its step name, only what whoever set it going may
read, and what it read goes nowhere it could not have gone by hand. The records are those of tests/test_reach_core.py: clients that list their
people (Acme and Bolt are limited to them, Cove is open), and an audit under each."""
import dataclasses
import json

import pytest

from conftest import M, off_the_list, set_access
from nova import acting, actions, asks, limits, sandbox, schema
from nova import workflows as wfmod
from nova.hub import Invalid
from test_agent_reads import DOSSIER, in_part
from test_own_actions import a_problem, approved, in_force, problems
from test_reach_core import _world

CLOCK = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
CODE = """def run(input, nova):
    p = input['params']
    if p.get('ref'):
        one = nova.records.one(p['ref'])
        said = one['fields']['title'] if one else 'nothing'
    else:
        said = ', '.join(r['fields']['title'] for r in nova.records.find('Audit', {'title': ['Audit of acme', 'Audit of cove']}, sort='title'))
    print(said)
    if p.get('stop'):
        raise ValueError(said)
    return {'output': {'said': said}} if not p.get('quiet') else {}
"""


def looking(**over):
    doc = {"id": "look", "title": "Look at audits", "record": "Audit", "reads": ["title"], "asks": {"Audit": ["title"]},
           "params": [{"name": n, "type": "string"} for n in ("ref", "stop", "quiet")], "output": [{"name": "said", "type": "string"}], "code": CODE}
    return json.dumps({**doc, **over})


def flow(params=None, wid="look-at", **step):
    step = {"reads": ["Audit"], **step}
    return json.dumps({"id": wid, "title": "Look", "record": "Audit", "trigger": {}, "start": {"to": "done", "do": [
        {"id": "look", "title": "Look", "action": "own.look", "on_fail": "failed", "params": params or {}, **{k: v for k, v in step.items() if v is not None}}]},
        "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]})


@pytest.fixture
def world(hub):
    refs = _world(hub)
    approved(hub, looking())
    return hub, refs


def looked(hub, refs, who, params=None, on="audit_cove"):
    """The step of a run that ``who`` (a member's id, or None: the clock) set going on Cove's audit, in a workflow of its own."""
    wid = f"look-at-{len(hub.db.workflow_versions.distinct('workflow_id'))}"
    in_force(hub, flow(params, wid))
    set_access(hub, wid, start=M(hub, "liam")["roles"])
    run = hub.engine.start(M(hub, who) if who else CLOCK, wid, record=refs[on], via_automation=not who)
    run = hub.engine.run(run["id"])
    return run, run["steps"]["look"]


def asker(hub, refs, cause, reads=("Audit",), source=None, on="audit_cove"):
    """What answers an action in a step that names ``reads``, set going by the event ``cause``; and its block, which remembers what it was given."""
    block = actions.OwnBlock(actions.parse(source or looking()), 1)
    block.follows = hub.reach(None).follows(refs[on])
    step = wfmod.Step(id="look", title="Look", kind="automation", action="own.look", reads=list(reads))
    return asks.Asks(hub, block, step, refs[on], CLOCK, cause), block


def act(hub, who, **data):
    """An event of this member's doing (``None``: the clock's), then one of Nova's own that follows from it."""
    seq = hub.track.append(M(hub, who) if who else CLOCK, "test.clicked", "", data=data)
    return hub.track.append(CLOCK, "test.followed", "", cause=seq)


def titles(found):
    return [r["fields"]["title"] for r in found]


# ------------------------------------------------------------------------------------------------ whose reading it is
def test_from_a_click_it_is_given_what_that_person_may_read_and_a_closed_record_is_as_one_that_is_not_there(world):
    hub, refs = world
    run, st = looked(hub, refs, "liam")
    assert st["state"] == "done" and run["ctx"]["look"]["said"] == "Audit of cove", st
    for ref, said in ((refs["audit_acme"], "nothing"), ("Audit/nobody-1", "nothing"), (refs["audit_cove"], "Audit of cove")):
        run, st = looked(hub, refs, "liam", {"ref": ref})
        assert (st["state"], run["ctx"]["look"]["said"]) == ("done", said), (ref, st)


@pytest.mark.parametrize("who, sees", [("service-admin-agent", ["Audit of cove"]), ("liam", ["Audit of bolt", "Audit of cove"]),
                                       ("amara", ["Audit of acme", "Audit of cove"]), (None, ["Audit of acme", "Audit of bolt", "Audit of cove"])])
def test_each_question_is_asked_for_whoever_set_it_going(world, who, sees):
    hub, refs = world
    ask, _ = asker(hub, refs, act(hub, who))
    assert titles(ask("records.find", {"type": "Audit", "sort": "title"})) == sees
    assert (ask("records.one", {"ref": refs["audit_bolt"]}) is not None) == ("Audit of bolt" in sees)
    noted = [e["actor"] for e in hub.db.events.find({"action": "record.viewed", "subject": refs["audit_bolt"]})]
    assert noted == ([who] if who and "Audit of bolt" in sees else [])   # as a page they opened is


def test_a_model_acting_for_a_person_gets_no_more_than_the_model_may_read(world, monkeypatch):
    hub, refs = world
    with acting.acting_for(hub, M(hub, "amara"), "assistant"):
        cause = act(hub, "amara")
    held = []
    monkeypatch.setattr(asks, "given_as", lambda hub, rt, ref, rec, fields: held.append(acting.is_model(M(hub, "amara"))) or {"ref": ref})
    asker(hub, refs, cause)[0]("records.one", {"ref": refs["audit_acme"]})
    asker(hub, refs, act(hub, "amara"))[0]("records.one", {"ref": refs["audit_acme"]})
    assert held == [True, False]


def test_what_a_person_set_going_is_followed_from_one_run_into_the_next(world):
    hub, refs = world
    first = act(hub, "jo")
    again = hub.track.append(CLOCK, "run.started", "", cause=first)
    assert asks.set_going_by(hub, again)["actor"] == "jo" and asks.set_going_by(hub, None) is None
    hub.db.events.set(first, {"actor": "amara"})
    with pytest.raises(asks.Unknown, match="can't tell who set this going"):
        asks.set_going_by(hub, again)


def test_a_type_they_may_not_read_is_refused_in_the_words_of_a_page(world, monkeypatch):
    hub, refs = world
    off_the_list(hub, monkeypatch, {"Audit"}, "jo")
    ask, _ = asker(hub, refs, act(hub, "jo"))
    for what, given in (("records.find", {"type": "Audit"}), ("records.one", {"ref": refs["audit_cove"]})):
        with pytest.raises(sandbox.Refused, match="Jo .* may not read audits"):
            ask(what, given)


# ------------------------------------------------------------------------------------------------ what is named
def test_it_is_given_nothing_its_definition_or_its_step_does_not_name(world):
    hub, refs = world
    ask, _ = asker(hub, refs, None)
    with pytest.raises(sandbox.Refused, match=r"it asks for memos, which its definition does not name \(asks\)"):
        ask("records.one", {"ref": refs["memo"]})
    with pytest.raises(sandbox.Refused, match="it asks for 'Nothing', which its definition"):
        ask("records.find", {"type": "Nothing"})
    with pytest.raises(sandbox.Refused, match="it looks through audits by notes, which its definition does not name"):
        ask("records.find", {"type": "Audit", "where": {"notes": "x"}})
    with pytest.raises(sandbox.Refused, match="by notes, which its definition does not name"):
        ask("records.find", {"type": "Audit", "sort": "-notes"})
    got = ask("records.one", {"ref": refs["audit_acme"]})
    assert got["fields"] == {"title": "Audit of acme"} and got["key"] == hub.key_of(refs["audit_acme"]) and got["type"] == "Audit"
    ask, _ = asker(hub, refs, None, reads=["Memo"])
    with pytest.raises(sandbox.Refused, match=r"it asks for audits, which the step that calls it does not name \(reads\)"):
        ask("records.one", {"ref": refs["audit_acme"]})


def test_it_looks_as_a_lists_filter_does(world):
    hub, refs = world
    ask, _ = asker(hub, refs, None)
    find = lambda **given: titles(ask("records.find", {"type": "Audit", "sort": "title", **given}))  # noqa: E731
    assert find(where={"title": "Audit of bolt"}) == ["Audit of bolt"]
    assert find(where={"title": ["Audit of bolt", "Audit of cove"]}) == ["Audit of bolt", "Audit of cove"]
    assert find(where={"title": None}) == [] and find(limit=1, sort="-title") == ["Audit of cove"]
    for given, says in (({"limit": 0}, "from 1 to 200"), ({"limit": 201}, "from 1 to 200"), ({"where": "title"}, "is written as")):
        with pytest.raises(sandbox.Refused, match=says):
            find(**given)


def test_a_field_the_person_may_not_read_is_empty_and_is_not_looked_by(hub):
    from test_own_action_withheld import a_visit
    ref = a_visit(hub)
    source = json.dumps({"id": "look", "title": "Look", "record": "Visit", "asks": {"Visit": ["reason_text", "priority"]}, "code": CODE})
    refs = {"visit": ref}
    said = schema.first(hub.records.read(*ref.split("/", 1)), hub.record_type("Visit").field("reason_text")["path"])
    assert said
    for who, reason in ((None, said), ("jo", None)):
        ask, _ = asker(hub, refs, act(hub, who), ["Visit"], source, on="visit")
        assert ask("records.one", {"ref": ref})["fields"]["reason_text"] == reason, who
    with pytest.raises(sandbox.Refused, match="You may not read"):
        ask("records.find", {"type": "Visit", "where": {"reason_text": said}})


def test_the_definition_names_types_and_fields_that_are_there_and_the_code_asks_for_no_others(hub):
    _world(hub)
    a_problem(problems(hub, looking(asks={"Nothing": []})), "asks: there is no record type 'Nothing'")
    a_problem(problems(hub, looking(asks={"Audit": ["nope"]})), "asks: Audit has no field 'nope'")
    a_problem(problems(hub, looking(asks={"Engagement": ["title"]})), "asks: Engagement is a base type")
    a_problem(problems(hub, looking(asks={"WorkflowDefinition": []})), "asks: no action reads definitions")
    a_problem(problems(hub, looking(asks=["Audit"])), "asks: record types, each with a list of its fields")
    a_problem(problems(hub, looking(code="def run(input):\n    return {}\n")), "write `def run(input, nova):`")
    ask = "def run(input, nova):\n    nova.records.find('Audit', {'notes': 'x'})\n    nova.records.one('Memo/x')\n    return {}\n"
    found = problems(hub, looking(code=ask))
    a_problem(found, "code: line 2: it looks through Audit by notes, which is not in asks")
    a_problem(found, "code: line 3: it asks for Memo, which is not in asks")


def test_a_value_it_asks_for_goes_only_to_who_may_read_it(hub):
    plain = "def run(input, nova):\n    return {}\n"
    doc = {"record": "Task", "reads": [], "params": [], "code": plain}
    a_problem(problems(hub, looking(**doc, asks={"Visit": ["reason_text"]}, output=[], writes={"set": ["priority"]})),
              "asks for visits (scheme workshop-visits) and would set priority (scheme workshop-service)")
    hub.check_action(looking(**doc, asks={"Visit": ["reason_text"]}, output=[]))


# ------------------------------------------------------------------------------------------------ the words of a file
def test_the_words_of_a_file_are_for_who_may_read_the_file(hub, monkeypatch):
    refs, amara = _world(hub), M(hub, "amara")
    hub.approve(amara, "type", "Dossier", hub.propose("type", M(hub, "rana"), DOSSIER, "dossiers")["version"])
    att = hub.add_file(amara, "Dossier", "Sand, paint and brooms".encode(), "list.txt", "text/plain")
    refs["with"] = f"Dossier/{hub.create_record(amara, 'Dossier', {'title': 'Costs', 'file': att})['id']}"
    refs["bare"] = f"Dossier/{hub.create_record(amara, 'Dossier', {'title': 'Nothing yet'})['id']}"
    source = json.dumps({"id": "look", "title": "Look", "record": "Audit", "asks": {"Dossier": ["file"]}, "code": CODE})
    assert hub.check_action(source.replace(json.dumps(CODE), json.dumps("def run(input, nova):\n    return {}\n"))).asks == {"Dossier": ["file"]}
    for who in (None, "amara", "service-admin-agent"):
        ask, block = asker(hub, refs, act(hub, who), ["Dossier"], source)
        assert ask("text", {"ref": refs["with"], "field": "file"}) == "Sand, paint and brooms", who
        assert block.given == [refs["with"]]
        assert ask("text", {"ref": refs["bare"], "field": "file"}) is None and ask("text", {"ref": "Dossier/none-1", "field": "file"}) is None
        assert ask("records.one", {"ref": refs["with"]})["fields"] == {"file": {"name": "list.txt", "contentType": "text/plain", "size": 22}}
    with pytest.raises(sandbox.Refused, match="it asks for the file in 'title' of a dossier, which its definition does not name"):
        ask("text", {"ref": refs["with"], "field": "title"})
    in_part(hub, monkeypatch, "Dossier", {})
    with pytest.raises(sandbox.Refused, match="only in part"):      # as when that agent asks for it itself
        ask("text", {"ref": refs["with"], "field": "file"})
    off_the_list(hub, monkeypatch, {"Dossier"}, "amara")
    with pytest.raises(sandbox.Refused, match="Amara .* may not read dossiers"):
        asker(hub, refs, act(hub, "amara"), ["Dossier"], source)[0]("text", {"ref": refs["with"], "field": "file"})
    found = problems(hub, looking(asks={"Dossier": []}, code="def run(input, nova):\n    nova.text('Dossier/x', 'file')\n    return {}\n"))
    a_problem(found, "code: line 2: it asks for the file in file of Dossier, which is not in asks")


# ------------------------------------------------------------------------------------------------ the step
def test_a_workflow_names_in_its_step_each_type_the_action_asks_for(world):
    hub, _ = world
    with pytest.raises(Invalid) as exc:
        hub.propose_workflow(M(hub, "jo"), flow(reads=None), "x")
    a_problem(exc.value.problems, "step look: own.look asks for audits while it runs: name Audit in the step's reads")
    with pytest.raises(Invalid) as exc:
        hub.propose_workflow(M(hub, "jo"), flow(reads=["Audit", "Nothing"]), "x")
    a_problem(exc.value.problems, "reads: there is no record type 'Nothing'")
    with pytest.raises(Invalid) as exc:
        hub.propose_workflow(M(hub, "jo"), flow(reads="Audit"), "x")
    a_problem(exc.value.problems, "reads is the list of the record types its action may ask Nova for")


# ------------------------------------------------------------------------------------------------ where it goes
def test_what_it_read_of_a_limited_record_is_not_written_where_others_see_it(world):
    hub, refs = world
    run, st = looked(hub, refs, None)
    assert st["state"] == "failed" and "was given what another record says, which is limited to some people" in st["error"], st
    assert "acme" not in json.dumps([e["data"] for e in hub.track.list(run_id=run["id"], limit=50)]), "nor in what it printed"
    run, st = looked(hub, refs, None, {"stop": "yes"})
    assert st["state"] == "failed" and st["error"] == actions.NOT_SAID
    assert "acme" not in json.dumps([e["data"] for e in hub.track.list(run_id=run["id"], limit=50)])
    assert looked(hub, refs, None, {"quiet": "yes"})[1]["state"] == "done"   # it may read, and write nothing of it
    run, st = looked(hub, refs, None, {"ref": refs["audit_cove"], "stop": "yes"})
    assert "Audit of cove" in st["error"]                                    # what everybody may read is said
    ask, block = asker(hub, refs, None)
    ask("records.one", {"ref": refs["audit_acme"]})
    assert block.given_limits == limits.holding(hub, refs["audit_acme"]) != set()   # those that held when it was given it, whatever holds when it writes


def test_what_is_kept_from_somebody_is_kept_from_there_too(world, monkeypatch):
    hub, refs = world
    ask, block = asker(hub, refs, None)
    monkeypatch.setattr(hub.restrictions, "restricted", lambda rec: True)
    assert ask.kept()
    ask("records.one", {"ref": refs["audit_cove"]})
    assert ask.kept()                       # its own record: what it says is there already
    ask("records.one", {"ref": refs["audit_acme"]})
    ask.limits = set()
    assert not ask.kept() and ask.apart
    block.asks, run = ask, {"record": refs["audit_cove"]}
    with pytest.raises(actions.KeptApart, match="was given a record that"):
        hub.engine._own_writes_kept(run, block, set(), False)
    with pytest.raises(actions.KeptApart, match="was given a record that"):
        hub.engine._own_apart_made(block, [{"type": "Plain", "data": {"title": "x"}}])


def test_a_worker_answers_it_too_as_the_person_whose_click_queued_it(world):
    hub, refs = world
    hub.jobs_async = True
    run, st = looked(hub, refs, "liam")
    assert st["state"] == "queued"
    hub.engine.run_jobs()
    assert hub.engine.run(run["id"])["ctx"]["look"]["said"] == "Audit of cove"


# ------------------------------------------------------------------------------------------------ the pipe
ECHO = "def run(input, nova):\n    return {'got': [nova.records.one(str(n)) for n in range(input['n'])]}\n"


def test_each_thing_it_asks_is_answered_over_the_pipe_and_a_refusal_is_words_it_may_go_on_from():
    from decimal import Decimal
    asked = []

    def answer(what, given):
        asked.append((what, given["ref"]))
        if given["ref"] == "1":
            raise sandbox.Refused("not that one")
        return {"n": Decimal("1.50")}
    careful = "def run(input, nova):\n    try:\n        nova.records.one('1')\n    except Exception as exc:\n        return {'said': str(exc)}\n"
    assert sandbox.run_code(careful, {}, answer=answer)["output"] == {"said": "not that one"}
    assert sandbox.run_code(ECHO, {"n": 1}, answer=answer)["output"] == {"got": [{"n": Decimal("1.50")}]}
    with pytest.raises(sandbox.SandboxError, match="the block stopped: not that one"):
        sandbox.run_code(ECHO, {"n": 3}, answer=answer)
    assert [ref for _, ref in asked] == ["1", "0", "0", "1"]


def test_an_answer_that_is_too_long_is_refused_and_not_sent():
    with pytest.raises(sandbox.SandboxError, match="too much to be given at once"):
        sandbox.run_code(ECHO, {"n": 1}, answer=lambda what, given: "x" * (sandbox.MAX_IO + 1))


def test_the_time_nova_takes_to_answer_is_not_the_codes_and_has_an_end_of_its_own(monkeypatch):
    ticks = iter(range(0, 10_000, 20))
    monkeypatch.setattr(sandbox, "_ticks", lambda: next(ticks))      # each look at the clock is 20 seconds after the one before
    with pytest.raises(sandbox.SandboxError, match="asked for more than Nova answers in 30 seconds"):
        sandbox.run_code(ECHO, {"n": 5}, answer=lambda what, given: None, timeout=1000)


def test_what_goes_wrong_on_novas_side_stops_the_code_and_is_told_as_it_is():
    def answer(what, given):
        raise LookupError("the database is away")
    with pytest.raises(LookupError, match="the database is away"):
        sandbox.run_code(ECHO, {"n": 1}, answer=answer)


def test_one_run_asks_no_more_than_its_share_and_for_nothing_nova_has_no_answer_to(world):
    hub, refs = world
    ask, _ = asker(hub, refs, None)
    with pytest.raises(sandbox.Refused, match="Nova does nothing called records.delete for an action"):
        ask("records.delete", {"ref": refs["plain"]})
    ask.asked = asks.MAX_ASKS
    with pytest.raises(sandbox.Refused, match=f"more than {asks.MAX_ASKS} things"):
        ask("records.one", {"ref": refs["audit_cove"]})


def test_a_block_asks_for_nothing():
    with pytest.raises(sandbox.SandboxError):
        sandbox.run_code(ECHO, {"n": 0})
    a = dataclasses.replace(actions.parse(looking()), code="def run(input):\n    return {}\n")
    assert actions.run_sandboxed(a.code, {}, answer=lambda *a: None)["output"] == {}   # nor code that doesn't take nova


# ------------------------------------------------------------------------------------------------ where it is said
def test_the_editor_the_approval_and_the_workflow_say_what_it_may_ask_for(world):
    from nova.web.server import App
    hub, _ = world
    app = App(hub, dev=True)

    def get(path):
        code, _, body = app.handle("GET", path, {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin"}, b"")
        assert code == 200, path
        return body.decode() if isinstance(body, bytes) else body
    ev = next(e for e in hub.track.list(limit=5000) if e["action"] == "action.approved")
    said = "audits: title"
    assert ev["data"]["asks"] == {"Audit": ["title"]} and f"what it may ask Nova for while it runs: {said}" in json.dumps(ev)
    assert f"While it runs it may ask Nova for {said}." in get("/actions/look")
    assert "{&quot;Audit&quot;: [&quot;title&quot;]}</textarea>" in get("/actions/look/edit")
    form = {**app._values_of(hub.action("look")[1]), "title": "Look again"}
    assert json.loads(app._source_of(form))["asks"] == {"Audit": ["title"]}      # what the form holds is kept, and a form without it adds nothing
    assert "asks" not in json.loads(app._source_of({**form, "id": "new", "base": "", "asks": "{}"}))
    assert next(a for a in app._action_catalog() if a["id"] == "own.look")["asks"] == [["Audit", "audits"]]
    in_force(hub, flow())
    details = json.dumps(app.flow_details(hub.workflow("look-at")[0]), default=str)
    assert "While it runs, it may ask Nova for audits" in details
    new = hub.check_action(looking(asks={"Audit": ["title", "notes"]}))
    assert "What it may ask Nova for while it runs changes. Until now: audits: title." in hub.action_impact_of(hub.action("look")[0], new)


# ------------------------------------------------------------------------------------------------ who holds a group
WHO = "def run(input, nova):\n    return {}\n"


def asking_who(groups, code=WHO):
    return looking(groups=groups, code=code)


def test_it_names_who_is_in_a_group_its_definition_names_and_nothing_else_of_them(world, monkeypatch):
    hub, refs = world
    group = M(hub, "liam")["roles"][0]
    holders = {m["id"] for m in hub.active_holders(group) if m["kind"] in ("person", "agent")}
    source = asking_who([group])
    got = asker(hub, refs, None, source=source)[0]("group", {"id": group})
    assert {m["id"] for m in got} == holders and all(set(m) == {"id", "name", "kind"} for m in got)
    off_the_list(hub, monkeypatch, {"Person", "Agent"}, "jo")
    seen = asker(hub, refs, act(hub, "jo"), source=source)[0]("group", {"id": group})
    assert {m["id"] for m in seen} <= {"jo"}


def test_a_group_it_names_is_there_and_its_approver_reads_which(world):
    hub, _ = world
    group = M(hub, "liam")["roles"][0]
    a_problem(problems(hub, asking_who(["nobody-such"])), "there is no group 'nobody-such'")
    a_problem(problems(hub, asking_who([group], "def run(input, nova):\n    nova.group('other')\n    return {}\n")), "which is not in groups")
    a = actions.parse(asking_who([group]))
    signs, said = hub._signs("action", {"version": 1, "action_id": "look", "source": a.source}, a)
    assert "the names of who is in" in signs and said["groups"] == [group]


def test_it_asks_only_after_a_group_its_definition_names(world):
    hub, refs = world
    with pytest.raises(sandbox.Refused, match="which its definition does not name"):
        asker(hub, refs, None, source=asking_who([M(hub, "liam")["roles"][0]]))[0]("group", {"id": "another"})


def test_asked_for_the_whole_list_it_is_told_when_the_list_was_cut(world):
    hub, refs = world
    ask, _ = asker(hub, refs, act(hub, "liam"))
    want = {"type": "Audit", "where": {"title": ["Audit of bolt", "Audit of cove"]}, "sort": "title"}
    assert titles(ask("records.find", {**want, "limit": 2, "whole": True})) == ["Audit of bolt", "Audit of cove"]
    assert ask("records.find", {**want, "limit": 1, "whole": True}) is None
    assert titles(ask("records.find", {**want, "limit": 1})) == ["Audit of bolt"]   # not asked: cut, as before


def test_a_search_by_the_workflow_itself_filters_by_a_reference_as_by_any_field(world):
    hub, refs = world
    source = looking(asks={"Audit": ["title", "client"]})
    by_client = {"type": "Audit", "where": {"client": refs["acme"]}, "sort": "title"}
    ask, _ = asker(hub, refs, act(hub, None), source=source)
    assert titles(ask("records.find", by_client)) == ["Audit of acme"]
    with pytest.raises(sandbox.Refused, match="no client has the address"):   # one that is not there is still said
        ask("records.find", {**by_client, "where": {"client": "Client/nobody-1"}})
    ask, _ = asker(hub, refs, act(hub, "liam"), source=source)   # who may not open the client is told no more than before
    with pytest.raises(sandbox.Refused, match="no client has the address"):
        ask("records.find", by_client)
