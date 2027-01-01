"""An organization's own action writes an agent's answer before anybody has read it (#770, ``nova/agent_writes.py``): only where the step says
``"unread": true``, only into a draft, and the record says so until a person has read it."""
import json
from functools import partial
from types import SimpleNamespace

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT, drafted, rec, step
from conftest import M, off_the_list, set_access
from nova import acting, agent_writes, mcp_comments, state_moves, web_access
from nova.hub import Conflict, Denied, Invalid
from nova.web.server import App
from test_internet_isolation import internet_on  # noqa: F401 (a fixture)
from test_own_actions import a_problem, approved

drafting = partial(world.drafting, web=True)


@pytest.fixture
def made(hub, monkeypatch, internet_on):
    """The agent reads words from outside, so what it writes is a draft."""
    monkeypatch.setattr(hub.pack, "internet", world.OUTSIDE, raising=False)
    # (the states of this little workflow are not what these tests are about: that an agent's draft moves no record is test_web_work.py's)
    monkeypatch.setattr(web_access, "states_for", lambda *a: frozenset())
    refs = world.build(hub)
    approved(hub, world.keep())
    return hub, refs


def kept(hub, refs, wid="drafting", ref="sheet", check=None, done=None, **over):
    world.in_force(hub, drafting(step(**{"unread": True, **over}), wid, check, done))
    return drafted(hub, wid, refs[ref])


def refused(hub, source):
    with pytest.raises(Invalid) as e:
        hub.propose_workflow(M(hub, "jo"), source, "x")
    return e.value.problems


def mark(hub, refs):
    return agent_writes.mark_of(rec(hub, refs["sheet"]))


# ------------------------------------------------------------------------------------------------ 1: said on the step, or refused as before
def test_an_own_action_writes_unread_only_where_its_step_says_so(made):
    hub, _ = made
    a_problem(refused(hub, drafting(step())), "runs keep before a person has decided on what the agent wrote")
    hub.propose_workflow(M(hub, "jo"), drafting(step(unread=True)), "x")


def test_unread_stays_for_work_on_outside_words(made, monkeypatch):
    hub, _ = made
    monkeypatch.setattr(hub.pack, "internet", {})
    a_problem(refused(hub, world.drafting(step(unread=True))), "unread = true belongs only on the one edge")


def test_nothing_reads_what_an_unread_action_answered(made):
    hub, _ = made
    a_problem(refused(hub, drafting(step(unread=True), check={"context": ["write", "keep"]})), "so nothing reads what it answered")


# ------------------------------------------------------------------------------------------------ 2: only into a draft
@pytest.mark.parametrize("state, words", [("released", "is in force"), ("held", "is locked"), ("filed", "is finished")])
def test_it_writes_only_into_a_draft_as_the_record_stands_when_it_writes(made, state, words):
    hub, refs = made
    world.in_force(hub, drafting(step(unread=True)))
    run = hub.engine.start(M(hub, "rana"), "drafting", record=refs["sheet"])
    hub.move_record(M(hub, "amara"), refs["sheet"], state)
    for it in hub.db.items.find({"run_id": run["id"], "step_id": "write"}):
        if it["status"] == "open":
            hub.engine.complete(M(hub, AGENT), it["_id"], {"body": "Order the brooms"})
    st = hub.engine.run(run["id"])["steps"]["keep"]
    assert st["state"] == "failed" and f"written only into a draft, and the sheet it would be written into {words}" in st["error"], st
    assert not rec(hub, refs["sheet"]).get("summary") and mark(hub, refs) is None


def test_a_record_it_makes_is_marked_and_must_be_a_draft(made):
    hub, refs = made
    code = "def run(input):\n    return {'create': [{'type': 'Batch', 'data': {'title': input['params']['body']}}]}\n"
    approved(hub, world.keep(writes={"create": ["Batch"]}, code=code))
    _, st = kept(hub, refs)
    assert st["state"] == "done", st
    new = next(r for r in hub.search_records(M(hub, "amara"), "Batch") if r["title"] == "Order the brooms")
    assert agent_writes.mark_of(new)["words"] is True


# ------------------------------------------------------------------------------------------------ 3: the mark
def test_the_record_then_says_who_wrote_it_at_which_step_and_when(made):
    hub, refs = made
    run, st = kept(hub, refs)
    assert st["state"] == "done", st
    found = mark(hub, refs)
    assert found["by"] == M(hub, AGENT)["name"] and found["step"] == "Keep it" and found["run"] == run["id"] and found["at"] and found["n"] == 1
    hub.update_record(M(hub, "amara"), refs["sheet"], {**rec(hub, refs["sheet"]), "title": "Another"})
    assert mark(hub, refs) == found                                                   # an edit keeps it
    hub.update_record(M(hub, "amara"), refs["sheet"], {**rec(hub, refs["sheet"]), "meta": {}, "title": "Third"})
    assert mark(hub, refs) == found                                                   # and no write's data takes it off
    drafted(hub, "drafting", refs["sheet"], "Order sand")
    assert mark(hub, refs)["n"] == 2                                                  # written again


def test_no_write_s_data_puts_the_mark_on(made):
    hub, refs = made
    new = hub.create_record(M(hub, "amara"), "Sheet", {"title": "x", "owned_by": {"reference": refs["mine"]}, "meta": {"unread": {"by": "me"}}})
    assert agent_writes.mark_of(rec(hub, f"Sheet/{new['id']}")) is None


def test_its_page_and_lists_say_it_to_who_may_read_the_record(made, monkeypatch):
    hub, refs = made
    kept(hub, refs)
    app, ref, amara = App(hub), refs["sheet"], M(hub, "amara")
    note = app.unread_note(amara, rec(hub, ref), ref)
    assert "Written by an agent, not read yet" in note and "I have read it" in note and "Keep it" in note
    assert "Not read yet" in app.unread_label(amara, ref, rec(hub, ref))
    off_the_list(hub, monkeypatch, {"Sheet"}, "amara", act="edit")
    assert "I have read it" not in app.unread_note(amara, rec(hub, ref), ref)
    monkeypatch.setattr(hub, "in_force_rows", lambda rows: {ref: {}})                 # read as the revision in force
    monkeypatch.setattr(hub, "sees_draft", lambda member, at: False)
    assert app.unread_note(amara, rec(hub, ref), ref) == "" == app.unread_label(amara, ref, rec(hub, ref))


# ------------------------------------------------------------------------------------------------ 4: who takes it off
@pytest.mark.usefixtures("at_a_page")
def test_a_person_who_may_edit_it_says_they_have_read_it(made):
    hub, refs = made
    kept(hub, refs)
    ref = refs["sheet"]
    with pytest.raises(Conflict, match="wrote on it again"):
        hub.mark_read(M(hub, "amara"), ref, 7)
    hub.mark_read(M(hub, "amara"), ref, 1)
    assert mark(hub, refs) is None
    assert [e["actor"] for e in hub.db.events.find({"action": "record.read", "subject": ref})] == ["amara"]


@pytest.mark.usefixtures("at_a_page")
def test_an_agent_a_chat_and_who_may_not_edit_it_never_take_it_off(made, monkeypatch):
    hub, refs = made
    kept(hub, refs)
    ref = refs["sheet"]
    with pytest.raises(Denied, match="only a person"):
        hub.mark_read(M(hub, AGENT), ref)
    with acting.acting_for(hub, M(hub, "amara"), "assistant") as mine:
        with pytest.raises(Denied, match="only a person"):
            hub.mark_read(mine, ref)
    off_the_list(hub, monkeypatch, {"Sheet"}, "amara", act="edit")
    with pytest.raises(Denied, match="may not write"):
        hub.mark_read(M(hub, "amara"), ref)
    assert mark(hub, refs)


def test_it_is_said_at_a_page_only(made):
    hub, refs = made
    kept(hub, refs)
    ref, app = refs["sheet"], App(hub, dev=True)
    sent = {"host": "127.0.0.1:8204", "content-type": "application/x-www-form-urlencoded"}
    key = hub.issue_token(M(hub, "amara"), "amara", "test")
    code, _, page = app.handle("POST", f"/records/{ref}/read", {**sent, "authorization": f"Bearer {key}"}, b"n=1")
    assert code == 403 and "Only a person says they have read it" in page.decode() and mark(hub, refs)
    with pytest.raises(Denied, match="only a person"):
        hub.mark_read(M(hub, "amara"), ref, 1)
    signed_in = {**sent, "cookie": "nova_as=amara", "origin": "http://127.0.0.1:8204"}
    assert app.handle("POST", f"/records/{ref}/read", signed_in, b"n=1")[0] == 303 and mark(hub, refs) is None


@pytest.mark.usefixtures("at_a_page")
def test_finishing_work_that_showed_the_record_takes_it_off(made):
    hub, refs = made
    run, _ = kept(hub, refs, check={"context": ["write", "record:workshop-service"]})
    hub.engine.complete(M(hub, "amara"), world.item(hub, run, "check")["_id"], {})
    assert mark(hub, refs) is None


@pytest.mark.parametrize("case", ["not shown", "a comment too", "written since"])
def test_finishing_work_that_did_not_show_what_was_written_does_not(made, monkeypatch, case):
    hub, refs = made
    over = {}
    if case == "a comment too":
        code = "def run(input):\n    return {'set': {'summary': input['params']['body']}, 'comment': 'see this'}\n"
        approved(hub, world.keep(writes={"set": ["summary"], "comment": True},
                                 params=[{"name": "body", "type": "string"}, {"name": "by", "type": "member"}], code=code))
        over = {"params": {"body": "{{write.body}}", "by": "amara"}}
    run, st = kept(hub, refs, check={"context": ["write"] if case == "not shown" else ["write", "record:workshop-service"]}, **over)
    assert st["state"] == "done", st
    if case == "written since":
        monkeypatch.setattr(agent_writes, "utcnow", lambda: "2099-01-01T00:00:00")
        agent_writes.mark(hub, refs["sheet"], by="x", step="y", run="z", fields=["summary"], words=False)
    hub.engine.complete(M(hub, "amara"), world.item(hub, run, "check")["_id"], {})
    assert mark(hub, refs)


# ------------------------------------------------------------------------------------------------ 5: into force
@pytest.mark.usefixtures("at_a_page")
def test_only_a_person_s_own_move_puts_it_into_force(made):
    hub, refs = made
    run, _ = kept(hub, refs)
    ref = refs["sheet"]
    released = {**rec(hub, ref), "status": "released"}
    with pytest.raises(Invalid, match="nobody has read it yet: only a person puts it into"):
        hub.update_record(hub.engine.automation_actor(run), ref, released)
    with pytest.raises(Invalid, match="nobody has read it yet"):
        hub.update_record(M(hub, "amara"), ref, released, run_id=run["id"])
    hub.move_record(M(hub, "amara"), ref, "released")
    assert rec(hub, ref)["status"] == "released" and mark(hub, refs) is None


def test_a_person_is_told_before_they_move_it_into_force(made):
    hub, refs = made
    kept(hub, refs)
    ref, app = refs["sheet"], App(hub)
    rt = hub.type_for(hub.record_type("Sheet"), rec(hub, ref))
    into, aside = rt.transition("draft", "released"), rt.transition("draft", "filed")
    assert hub.move_asks(M(hub, "amara"), rt, ref, rec(hub, ref), into) and not hub.move_asks(M(hub, "amara"), rt, ref, rec(hub, ref), aside)
    assert "Putting it into force says you have read it" in app.move_confirm(rt, into, rec(hub, ref))


@pytest.mark.usefixtures("at_a_page")
def test_finishing_work_that_puts_it_into_force_is_told_first_and_counts(made):
    hub, refs = made
    run, _ = kept(hub, refs, done={"id": "released", "label": "Released"})
    check = world.item(hub, run, "check")
    at = hub.engine.run(run["id"])
    assert any("Written by an agent, not read yet" in x for x in hub.engine.warnings(M(hub, "amara"), at, hub.engine.step_of(check)[2]))
    hub.engine.complete(M(hub, "amara"), check["_id"], {})
    assert mark(hub, refs) is None


def test_the_workflow_itself_does_not_put_it_into_force(made, monkeypatch):
    hub, refs = made
    run, _ = kept(hub, refs, done={"id": "released", "label": "Released"})
    monkeypatch.setattr(agent_writes, "finished", lambda *a: None)                     # as if nobody had been told
    hub.engine.complete(M(hub, "amara"), world.item(hub, run, "check")["_id"], {})
    said = [str(s.get("error")) for s in hub.engine.run(run["id"])["steps"].values() if s["state"] == "failed"]
    assert said and "nobody has read it yet" in said[0] and mark(hub, refs)


def test_a_change_of_states_does_not_put_it_into_force(made, monkeypatch):
    hub, refs = made
    kept(hub, refs)
    monkeypatch.setattr(state_moves, "refuse_unmapped", lambda *a: None)
    group = SimpleNamespace(refs=[refs["sheet"]], new="w", wid="x", state="draft", then=hub.record_type("Sheet"))
    with pytest.raises(Invalid, match="1 of these records would be put into force"):
        state_moves.move(hub, M(hub, "amara"), [group], {"k": "released"}, lambda g: "k", {"workflow": "w", "version": 2})


def test_with_a_token_the_work_is_done_and_the_mark_stays(made):
    hub, refs = made
    run, _ = kept(hub, refs, check={"context": ["write", "record:workshop-service"]})
    hub.engine.complete(M(hub, "amara"), world.item(hub, run, "check")["_id"], {})   # (no page: as the API and a job call it)
    assert hub.engine.run(run["id"])["steps"]["check"]["state"] == "done" and mark(hub, refs)


def test_with_a_token_other_moves_are_made_and_none_into_force(made):
    hub, refs = made
    kept(hub, refs)
    ref, amara = refs["sheet"], M(hub, "amara")
    with pytest.raises(Invalid, match="nobody has read it yet: only a person puts it into"):
        hub.move_record(amara, ref, "released")
    with pytest.raises(Invalid, match="nobody has read it yet"):   # nor by a plain write of the state, as an import's
        hub.update_record(amara, ref, {**rec(hub, ref), "status": "released"})
    hub.update_record(amara, ref, {**rec(hub, ref), "title": "Another"})
    hub.move_record(amara, ref, "held")
    assert rec(hub, ref)["status"] == "held" and mark(hub, refs)
    with acting.at_a_page(amara):
        hub.move_record(amara, ref, "draft")
        hub.move_record(amara, ref, "released")
    assert rec(hub, ref)["status"] == "released" and mark(hub, refs) is None


def test_with_a_token_work_that_leads_into_force_is_not_finished(made):
    hub, refs = made
    run, _ = kept(hub, refs, done={"id": "released", "label": "Released"})
    check = world.item(hub, run, "check")["_id"]
    with pytest.raises(Invalid, match="nobody has read it yet: only a person puts it into"):
        hub.engine.complete(M(hub, "amara"), check, {})
    assert world.item(hub, run, "check")["_id"] == check and rec(hub, refs["sheet"])["status"] == "draft" and mark(hub, refs)
    with acting.at_a_page(M(hub, "amara")):
        hub.engine.complete(M(hub, "amara"), check, {})
    assert rec(hub, refs["sheet"])["status"] == "released" and mark(hub, refs) is None


# ------------------------------------------------------------------------------------------------ 6: the approver
def test_the_approver_reads_which_answer_goes_into_which_field(made):
    hub, _ = made
    version = hub.propose_workflow(M(hub, "jo"), drafting(step(unread=True)), "x")["version"]
    wf = hub.check_workflow(drafting(step(unread=True)))
    line = ("workflow drafting: Keep it (Keep the draft) writes the answer of the agent doing “Write” into the summary of sheets "
            "before anybody has read it")
    assert line in agent_writes.told(hub, wf)
    said = [e["data"].get("unread") for e in hub.track.list(limit=200) if e["action"] == "workflow.proposed"]
    assert any(line in (x or []) for x in said) and version > 0


# ------------------------------------------------------------------------------------- copied on by another automation
def copying(hub, do, wid="copying") -> None:
    """A workflow on a sheet whose start runs ``do``."""
    world.in_force(hub, json.dumps({"id": wid, "title": "Copying", "record": "Sheet", "trigger": {},
        "start": {"to": "look", "do": [{"id": "copy", "title": "Copy it", **do}]}, "state": [
            {"id": "look", "label": "Look", "work": [{"id": "look", "title": "Look", "kind": "task", "persons_only": True,
                                                      "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}]}]},
            {"id": "end", "label": "End", "terminal": True}], "edge": [{"id": "over", "from": "look", "to": "end"}]}))


def copied(hub, ref, wid="copying"):
    set_access(hub, wid, start=M(hub, "amara")["roles"], exits={"over": M(hub, "amara")["roles"]})
    run = hub.engine.start(M(hub, "amara"), wid, record=ref)
    return hub.engine.run(run["id"])["steps"]["copy"]


def marked(hub, ref, fields=("summary",), words=False):
    agent_writes.mark(hub, ref, by="An agent", step="Write", run="r", fields=list(fields), words=words)


def test_an_automation_that_copies_it_within_a_record_keeps_the_mark_up(made):
    hub, refs = made
    marked(hub, refs["sheet"])
    copying(hub, {"action": "record.update", "params": {"set": {"title": "{{record.summary}}"}}})
    assert copied(hub, refs["sheet"])["state"] == "done"
    found = mark(hub, refs)
    assert found["step"] == "Copy it" and found["by"] == "An agent" and set(found["fields"]) == {"summary", "title"}


def test_an_automation_that_copies_it_into_a_new_record_marks_that_one(made):
    hub, refs = made
    marked(hub, refs["sheet"])
    copying(hub, {"action": "record.create", "params": {"type": "Batch", "data": {"title": "Copy", "note": "{{record.summary}}"}}})
    assert copied(hub, refs["sheet"])["state"] == "done"
    new = next(r for r in hub.search_records(M(hub, "amara"), "Batch") if r["title"] == "Copy")
    assert agent_writes.mark_of(new)["words"] is True


def test_an_automation_that_copies_none_of_it_marks_nothing(made):
    hub, refs = made
    marked(hub, refs["sheet"])
    copying(hub, {"action": "record.create", "params": {"type": "Batch", "data": {"title": "Copy", "note": "{{record.title}}"}}})
    assert copied(hub, refs["sheet"])["state"] == "done"
    new = next(r for r in hub.search_records(M(hub, "amara"), "Batch") if r["title"] == "Copy")
    assert agent_writes.mark_of(new) is None


def test_it_is_copied_only_into_a_draft(made):
    hub, refs = made
    marked(hub, refs["sheet"])
    hub.move_record(M(hub, "amara"), refs["sheet"], "held")
    agent_writes.mark(hub, refs["sheet"], by="An agent", step="Write", run="r", fields=["summary"], words=False)
    copying(hub, {"action": "record.update", "params": {"set": {"title": "{{record.summary}}"}}})
    st = copied(hub, refs["sheet"])
    assert st["state"] == "failed" and "is locked" in st["error"] and rec(hub, refs["sheet"])["title"] == "Sheet", st


@pytest.mark.parametrize("reads, params", [(["summary"], {}), ([], {"body": "{{record.summary}}"})])
def test_an_own_action_that_copies_it_marks_what_it_writes(made, reads, params):
    hub, refs = made
    marked(hub, refs["sheet"])
    code = "def run(input):\n    return {'create': [{'type': 'Batch', 'data': {'title': 'Copy'}}]}\n"
    approved(hub, world.keep(reads=reads, writes={"create": ["Batch"]}, code=code))
    copying(hub, {"action": "own.keep", "params": params})
    st = copied(hub, refs["sheet"])
    assert st["state"] == "done", st
    new = next(r for r in hub.search_records(M(hub, "amara"), "Batch") if r["title"] == "Copy")
    assert agent_writes.mark_of(new)["by"] == "An agent"


def test_a_record_turned_into_another_type_keeps_the_mark(made):
    hub, refs = made
    tray = {"id": "Tray", "scheme": "workshop-service", "label": "Tray", "field": [{"name": "title", "type": "string"}]}
    hub.approve(M(hub, "amara"), "type", "Tray", hub.propose("type", M(hub, "rana"), json.dumps(tray), "Tray")["version"])
    marked(hub, refs["other"])
    new = hub.convert_record(M(hub, "amara"), refs["other"], "Tray", {"title": "other"})
    assert agent_writes.mark_of(rec(hub, f"Tray/{new['id']}"))["by"] == "An agent"


# ------------------------------------------------------------------------------------------------ 6: a signed decision
def deciding(hub, refs, **over):
    """The drafting workflow with a signed decision where the check is, and a way back that is not signed; an agent has drafted."""
    doc = json.loads(drafting(step(**{"unread": True, **over}), check={"kind": "gate", "meaning": "I approve it", "unsigned": ["again"], "fields": []}))
    doc["edge"].append({"id": "again", "from": "check", "to": "writing"})
    world.in_force(hub, json.dumps(doc))
    set_access(hub, "drafting", start=M(hub, "amara")["roles"],
               exits={"to-check": M(hub, AGENT)["roles"], "finish": M(hub, "amara")["roles"], "again": M(hub, "amara")["roles"]})
    run, st = drafted(hub, "drafting", refs["sheet"])
    assert st["state"] == "done", st
    return run


def decide(hub, run, outcome="finish", who=None, page=True):
    member = who or M(hub, "amara")
    with acting.at_a_page(member if page else None):
        return hub.engine.decide(member, world.item(hub, run, "check")["_id"], outcome)


def test_a_signed_decision_on_a_page_takes_it_off(made):
    hub, refs = made
    run = deciding(hub, refs)
    ref, version = refs["sheet"], hub.record_version(refs["sheet"])
    changes = hub.db.events.count({"action": "record.updated", "subject": ref})
    decide(hub, run)
    assert mark(hub, refs) is None
    # the signature of that same decision covers the record as it now stands, and the mark's going is no version and no change
    signed, now = hub.db.events.find_one({"action": "gate.decided", "run_id": run["id"]})["data"]["signed"], rec(hub, ref)
    extra = hub._signed_extra(now)
    assert signed["version"] == version == hub.record_version(ref) and signed["record_sha256"] == hub._record_digest(now)
    assert all(signed[k] == v for k, v in extra.items())
    assert [(g["current"], g["valid"], g["version"]) for g in hub.signatures(M(hub, "amara"), ref)] == [(True, True, version)]
    assert hub.db.events.count({"action": "record.updated", "subject": ref}) == changes
    assert [e["data"]["how"] for e in hub.db.events.find({"action": "record.read", "subject": refs["sheet"]})] == ["signed the decision"]


def test_a_comment_under_the_mark_goes_with_it(made):
    hub, refs = made
    code = "def run(input):\n    return {'set': {'summary': input['params']['body']}, 'comment': 'see this'}\n"
    approved(hub, world.keep(writes={"set": ["summary"], "comment": True}, params=[{"name": "body", "type": "string"}, {"name": "by", "type": "member"}], code=code))
    run = deciding(hub, refs, params={"body": "{{write.body}}", "by": "amara"})
    assert mark(hub, refs)["words"]
    decide(hub, run)
    assert mark(hub, refs) is None


@pytest.mark.parametrize("case", ["not from a page", "sent back", "changed since", "written since", "a field not theirs to see"])
def test_a_decision_that_does_not_cover_what_was_written_leaves_it(made, monkeypatch, case):
    hub, refs = made
    run = deciding(hub, refs)
    ref = refs["sheet"]
    if case == "changed since":
        hub.update_record(M(hub, "amara"), ref, {**rec(hub, ref), "summary": "Order brushes"})
    if case == "written since":
        agent_writes.mark(hub, ref, by="x", step="y", run=run["id"], fields=["summary"], words=False)
    if case == "a field not theirs to see":
        monkeypatch.setattr(agent_writes, "_sees", lambda *a: False)
    decide(hub, run, "again" if case == "sent back" else "finish", page=case != "not from a page")
    assert mark(hub, refs)


def test_a_change_of_another_field_does_not_keep_it(made):
    hub, refs = made
    run = deciding(hub, refs)
    ref = refs["sheet"]
    hub.update_record(M(hub, "amara"), ref, {**rec(hub, ref), "title": "Another"})
    decide(hub, run)
    assert mark(hub, refs) is None


def test_an_agent_is_given_no_decision_and_takes_nothing_off(made):
    hub, refs = made
    run = deciding(hub, refs)
    with pytest.raises((Invalid, Denied)):
        decide(hub, run, who=M(hub, AGENT))
    with acting.acting_for(hub, M(hub, "amara"), "assistant") as mine, pytest.raises((Invalid, Denied)):
        decide(hub, run, who=mine)
    assert mark(hub, refs)


def test_each_decision_speaks_for_what_was_there_when_its_work_began(made):
    hub, refs = made
    run = deciding(hub, refs)
    decide(hub, run, "again")   # (unsigned: it stays)
    assert mark(hub, refs)["n"] == 1
    hub.engine.complete(M(hub, AGENT), world.item(hub, run, "write")["_id"], {"body": "Order sand"})
    assert mark(hub, refs)["n"] == 2
    decide(hub, run)
    assert mark(hub, refs) is None


@pytest.mark.parametrize("where", ["its own record", "another by name"])
def test_a_comment_written_unread_says_it_was_written_after_reading_outside_words(made, where):
    hub, refs = made
    if where == "its own record":
        code = "def run(input):\n    return {'comment': input['params']['body']}\n"
        approved(hub, world.keep(writes={"comment": True}, params=[{"name": "body", "type": "string"}, {"name": "by", "type": "member"}], code=code))
        over = {"params": {"body": "{{write.body}}", "by": "amara"}}
    else:
        code = "def run(input):\n    return {'comments': [{'ref': input['record']['ref'], 'body': input['params']['body']}]}\n"
        approved(hub, world.keep(writes={"comments": ["Sheet"]}, params=[{"name": "body", "type": "string"}], code=code))
        over = {"writes": ["Sheet"]}
    run, st = kept(hub, refs, **over)
    assert st["state"] == "done", st
    (said,) = [c for c in hub.db.live_comments.find({"ref": refs["sheet"]}) if c["body"] == "Order the brooms"]
    assert said["outside"] and not said.get("fetched")
    with acting.acting_for(hub, M(hub, "amara"), "assistant") as mine:
        assert mcp_comments.read(hub, mine, refs["sheet"])["comments"][-1]["words"] != "Order the brooms"


def test_no_file_is_made_of_words_nobody_has_read(made):
    hub, refs = made
    code = "def run(input):\n    return {'set': {'extract': {'name': 'a.txt', 'text': input['params']['body']}}}\n"
    approved(hub, world.keep(writes={"set": ["extract"]}, code=code))
    _, st = kept(hub, refs)
    assert st["state"] == "failed" and "writes a file" in st["error"] and "nobody has read" in st["error"], st
    assert not rec(hub, refs["sheet"]).get("extract")
