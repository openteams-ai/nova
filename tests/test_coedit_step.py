"""An agent edits a document when a workflow's edge is taken: the core action ``agent_edit`` (issue #193, phase P3).

A neutral workflow on a draft Word document: a person's move out of the first state takes an edge whose automation gives the
agent the file and what to change. The move is made at once and never held up or undone; the agent reads, writes a plan, and
Nova checks it and makes the tracked change after the move, as the mover's work (every rule of ``Coedit.allow`` asked of the
mover), then tells the record in Nova's own words. Stand-in model, the test Collabora and real Mongo (the fixtures of
``test_coedit.py``)."""

import re

import pytest

from conftest import M, give_workflow_to, item_for, make_doc, quiet
from nova import office_write
from nova.agents.runner import AgentRunner, LocalClient
from nova.models import ModelGateway
from nova.hub import Invalid, member_ref

from test_coedit import AGENT, DOCX, NEW, OLD, PERSON, TEXT, docx_parts, events, replace, stage, versions  # noqa: F401
from test_coedit_mention import plan

FLOW = '''id = "doc-edit-flow"
title = "Edit on request"
record = "Document"
[start]
to = "drafting"
[[state]]
id = "drafting"
label = "Drafting"
[[state.work]]
id = "ask"
title = "Ask for the edit"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "asked"
from = "drafting"
to = "edited"
[[edge.do]]
id = "edit"
title = "Have the agent edit the file"
action = "agent_edit"
params = { agent = "%(agent)s", instructions = "Change the two days to the same day." }
[[state]]
id = "edited"
label = "Edited"
tone = "done"
terminal = true
'''


@pytest.fixture
def ed(stage):
    """The stage of ``test_coedit`` with Collabora set up on the hub and the workflow in force. The stage's own mention is
    closed: only the step's work is the agent's."""
    hub, w, host, ref, row = stage
    hub.editor = w
    hub.db.mentions.set(row["id"], {"answered": True})
    hub.db.items.set(row["item"], {"status": "done"})
    yield hub, w, ref


def install(hub, agent=AGENT):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    try:
        row = hub.propose_workflow(rana, FLOW % {"agent": agent}, "edits")
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    hub.approve_workflow(amara, "doc-edit-flow", row["version"])
    give_workflow_to(hub, "doc-edit-flow", "document-author")


def start(hub, ref, by=PERSON):
    hub.engine.start(M(hub, by), "doc-edit-flow", record=ref)
    return next(r for r in hub.engine.runs(record=ref) if r["workflow_id"] == "doc-edit-flow")


def move(hub, ref, by=PERSON):
    """``by`` does the first state's work: the edge is taken, and the move is made."""
    run = start(hub, ref, by)
    iid = item_for(hub, run, "ask")
    hub.engine.claim(M(hub, by), iid)
    hub.engine.complete(M(hub, by), iid, {"note": "please"})
    return hub.engine.run(run["id"])


def work(hub, plans=(), seen=None):
    """One round of the agent; ``plans`` are what the model sends to edit_file, in turn."""
    seen = [] if seen is None else seen

    def chat(ctx):
        seen.append(ctx)
        assert len(seen) < 8, "the loop does not stop"
        if len(ctx["results"]) < len(plans):
            return {"calls": [{"id": f"e{len(ctx['results'])}", "name": "edit_file", "args": plans[len(ctx["results"])]}]}
        return {"text": "done"}
    gateway = ModelGateway(hub, standins={"chat": chat, "mention": lambda ctx: {"body": "the model's own words"}},
                           scripted=True)
    return AgentRunner(LocalClient(hub, AGENT), gateway, quiet).work_once()


def said(hub, ref):
    """The comments on the record that the workflow's agent or the workflow wrote, oldest first: (who, words). (The stage's
    own comment, which only mentions the agent, is left out.)"""
    cs = list(hub.db.live_comments.find({"ref": ref}, sort=[("seq", 1)]))
    return [(c["by"], c["body"]) for c in cs if not c["body"].startswith("@")] + \
           [(r["by"], r["body"]) for c in cs for r in c["replies"]]


def status(hub, ref):
    return hub.records.read(*ref.split("/", 1))["status"]


@pytest.mark.integration   # a real Collabora
def test_a_move_into_the_state_gives_the_agent_a_tracked_edit_a_version_by_it_and_a_comment(ed):
    hub, w, ref = ed
    install(hub)
    run = move(hub, ref)
    assert run["steps"]["edit"]["state"] == "done"                               # the automation only gave the work
    [mention] = list(hub.db.mentions.find({"step.run": run["id"]}))
    assert (mention["member"], mention["by"], mention["step"]["id"], mention["ref"]) == (AGENT, PERSON, "edit", ref)
    assert mention["file"] == "Visitors.docx" and "same day" in mention["around"]
    assert len(versions(hub, ref)) == 1                                           # nothing is edited by the move itself
    seen = []
    work(hub, [plan(replace())], seen)
    assert seen[0]["tools"] == ["mention_search", "mention_read", "edit_file"]
    body = docx_parts(hub, ref)["word/document.xml"]
    assert len(re.findall(r"<w:del\b", body)) == 1 and len(re.findall(r"<w:ins\b", body)) >= 1   # tracked, not rewritten
    last = versions(hub, ref)[-1]
    assert (last["actor"], last["version"], len(versions(hub, ref))) == (AGENT, 2, 2)
    [(who, words)] = [c for c in said(hub, ref) if c[0] == AGENT]
    assert words.startswith("I made 1 of 1 step as tracked changes and saved them as version 2")
    assert f"Step 1, replace “{OLD}” with “{NEW}”: applied." in words
    assert [e["data"]["mention"] for e in events(hub, "coedit.saved")] == [mention["id"]]
    assert {e["data"]["step"] for e in events(hub, "coedit.step")} == {"edit"}          # the track names the workflow step
    assert hub.db.mentions.get(mention["id"])["answered"] and status(hub, ref) == "draft"


@pytest.mark.integration   # a real Collabora
def test_the_move_is_made_before_the_agent_works_and_a_failed_edit_never_undoes_it(ed):
    hub, w, ref = ed
    install(hub)
    run = move(hub, ref)
    assert run["status"] == "completed" and run["steps"]["asked--to"]["state"] == "done"    # the move stands
    del hub.editor                                                                  # then Collabora is not set up where it works
    work(hub, [plan(replace())])
    hub.editor = w
    assert len(versions(hub, ref)) == 1 and "<w:del" not in docx_parts(hub, ref)["word/document.xml"]
    [(_, words)] = [c for c in said(hub, ref) if c[0] == AGENT]
    assert words == "I did not change the document: documents are not edited here: Collabora is not set up"
    [e] = events(hub, "coedit.refused")
    assert e["actor"] == AGENT and e["data"]["step"] == "edit" and "Collabora" in e["data"]["why"]
    assert hub.engine.run(run["id"])["status"] == "completed"


@pytest.mark.integration   # a real Collabora
def test_an_edit_for_a_document_in_force_is_refused_and_told(ed):
    hub, w, ref = ed
    install(hub)
    installer = {"id": "module:dms", "kind": "automation", "name": "Document control", "status": "active"}
    att = hub.add_file(M(hub, PERSON), "Document", office_write.docx("Visitors", [("p", TEXT)]), "Released.docx", DOCX)
    ref = f"Document/{make_doc(hub, installer, {'title': 'Released', 'status': 'released', 'file': att})['id']}"
    run = move(hub, ref)                                                          # the move is made all the same
    work(hub, [plan(replace())])
    assert len(versions(hub, ref)) == 1 and "<w:del" not in docx_parts(hub, ref)["word/document.xml"]
    [(_, words)] = [c for c in said(hub, ref) if c[0] == AGENT]
    assert words.startswith("I did not change the document:") and "not a draft" in words
    assert [e["data"]["step"] for e in events(hub, "coedit.refused")] == ["edit"]
    assert hub.engine.run(run["id"])["status"] == "completed"


@pytest.mark.integration   # a real Collabora
def test_a_mover_who_may_not_edit_the_draft_cannot_give_the_agent_work(ed):
    hub, w, ref = ed
    install(hub)
    hub.authz.write([("group:document-author", "member", member_ref("jo"))])   # may take the move, may only comment on this draft
    assert hub.edit_by_refusal(M(hub, "jo"), hub.record_type("Document"), ref, hub.records.read(*ref.split("/", 1)))
    run = move(hub, ref, by="jo")
    assert run["status"] == "completed"
    work(hub, [plan(replace())])
    assert len(versions(hub, ref)) == 1
    [(_, words)] = [c for c in said(hub, ref) if c[0] == AGENT]
    assert "Jo Tremblay may not edit this document, so their move cannot ask an agent to" in words
    assert events(hub, "coedit.refused")


@pytest.mark.integration   # a real Collabora
def test_a_web_agent_is_not_asked_and_the_record_says_so(ed):
    hub, w, ref = ed
    install(hub)
    hub.is_web_agent = lambda m: m["id"] == AGENT
    try:
        run = move(hub, ref)
    finally:
        del hub.is_web_agent
    assert run["status"] == "completed" and not list(hub.db.mentions.find({"step.run": run["id"]}))
    [(who, words)] = [c for c in said(hub, ref)]
    assert who != AGENT and "was not asked to change the document" in words and "reads outside words" in words
    [e] = events(hub, "coedit.refused")
    assert e["data"]["step"] == "edit" and "reads outside words" in e["data"]["why"]
    work(hub, [plan(replace())])
    assert len(versions(hub, ref)) == 1


@pytest.mark.integration   # a real Collabora
def test_an_agent_that_is_not_active_or_not_there_is_not_asked(ed):
    hub, w, ref = ed
    install(hub, agent="nobody-here")
    run = move(hub, ref)
    assert run["status"] == "completed"
    [(_, words)] = said(hub, ref)
    assert "there is no member 'nobody-here'" in words
    assert [e["data"]["agent"] for e in events(hub, "coedit.refused")] == ["nobody-here"]


@pytest.mark.integration   # a real Collabora
def test_a_bad_plan_goes_back_once_and_the_second_makes_the_record_say_it_could_not(ed):
    hub, w, ref = ed
    install(hub)
    run = move(hub, ref)
    bad = plan({"op": "delete", "find": "x"})
    seen = []
    work(hub, [bad, bad], seen)
    assert len(seen) == 2 and "the plan has problems" in seen[1]["results"][0]["text"]
    [(_, words)] = [c for c in said(hub, ref) if c[0] == AGENT]
    assert words.startswith("I could not change the document: the plan I made did not fit twice")
    assert len(versions(hub, ref)) == 1 and hub.engine.run(run["id"])["status"] == "completed"


@pytest.mark.integration   # a real Collabora
def test_a_plan_corrected_after_one_bad_try_is_made(ed):
    hub, w, ref = ed
    install(hub)
    move(hub, ref)
    work(hub, [plan({"op": "delete", "find": "x"}), plan(replace())])
    assert versions(hub, ref)[-1]["actor"] == AGENT and "<w:del" in docx_parts(hub, ref)["word/document.xml"]


@pytest.mark.integration   # a real Collabora
def test_an_agent_that_sends_no_plan_leaves_the_document_and_the_record_says_in_novas_words(ed):
    hub, w, ref = ed
    install(hub)
    move(hub, ref)
    work(hub, [])
    [(_, words)] = [c for c in said(hub, ref) if c[0] == AGENT]
    assert words == "I did not change the document: I made no edit plan."       # never the model's own words
    assert len(versions(hub, ref)) == 1


@pytest.mark.integration   # a real Collabora
def test_a_plan_that_never_fit_is_refused_in_words_with_its_reason_not_as_no_plan(ed):
    hub, w, ref = ed
    install(hub)
    move(hub, ref)
    work(hub, [plan({"op": "delete", "find": "x"})])    # one bad plan, and the model sends no other
    [(_, words)] = [c for c in said(hub, ref) if c[0] == AGENT]
    assert words.startswith("I did not change the document: my plan did not fit:") and "no edit plan" not in words
    assert "the plan has problems" not in words and "Send the whole plan" not in words
    assert len(versions(hub, ref)) == 1


def test_why_no_edit_was_made_is_the_last_plans_reason_or_what_stopped_the_reading_never_words_meant_for_the_model():
    from nova.agents.runner import Reads
    from nova.sources import MENTION_CALLS
    why = AgentRunner._no_plan_why
    read = {"tool": "mention_read", "text": "there is no such document among those you may read here", "error": True}
    bad = {"tool": "edit_file", "text": "the plan has problems: step 1: op is 'delete'. Send the whole plan again, corrected.", "error": True}

    def got(*reads, stopped=""):
        out = Reads(reads)
        out.stopped = stopped
        return out
    assert why(got()) == why(got(read)) == "I made no edit plan."
    assert why(got(bad, read)) == why(got(bad)) == "my plan did not fit: step 1: op is 'delete'."
    assert why(got(read, stopped="spent")) == f"I used all {MENTION_CALLS} of my calls and made no edit plan."
    assert why(got(read, read, stopped="refused")) == "a read I asked for was refused, so I made no edit plan."


@pytest.mark.integration   # a real Collabora
def test_a_step_asks_the_agent_once(ed):
    hub, w, ref = ed
    install(hub)
    run = move(hub, ref)
    from nova.engine import CORE_ACTIONS
    step = hub.workflow("doc-edit-flow")[0].step("edit")
    out = CORE_ACTIONS["agent_edit"](hub.engine, hub.engine.run(run["id"]), step,
                                     {"agent": AGENT, "instructions": "again"}, hub.engine.automation_actor(run))
    assert out["queued"] is False and "already" in out["why"]
    assert len(list(hub.db.mentions.find({"step.run": run["id"]}))) == 1


@pytest.mark.integration   # a real Collabora
def test_the_action_is_declared_with_its_parameters_and_refuses_a_workflow_that_leaves_one_out(ed):
    hub, w, ref = ed
    from nova import workflows as wfmod
    bad = (FLOW % {"agent": AGENT}).replace('params = { agent = "scribe-agent", instructions = "Change the two days to the same day." }',
                                           'params = { agent = "scribe-agent" }')
    with pytest.raises(wfmod.DefinitionError) as exc:
        hub.check_workflow(bad)
    assert "instructions" in " ".join(exc.value.problems)


@pytest.mark.integration   # a real Collabora
def test_a_state_no_person_entered_gives_the_agent_no_work(ed):
    hub, w, ref = ed
    install(hub)
    run = move(hub, ref)
    from nova.engine import CORE_ACTIONS
    step = hub.workflow("doc-edit-flow")[0].step("edit")
    mine = {**hub.engine.run(run["id"]), "started_by": AGENT, "steps": {"ask": {"by": AGENT}}, "id": "run-without-people"}
    out = CORE_ACTIONS["agent_edit"](hub.engine, mine, step, {"agent": AGENT, "instructions": "x"},
                                     hub.engine.automation_actor(run))
    assert out["queued"] is False and "no active person's move" in out["why"]
    assert not list(hub.db.mentions.find({"step.run": "run-without-people"}))
