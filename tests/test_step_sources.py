"""A workflow step may name the organization's own documents for the agent doing it (``"sources"``, ``nova/sources.py``).
The agent is given two tools, ``sources_search`` and ``sources_read``, whether or not it reads the web; what they find is only
what the person the step is for (and the agent) may read now, and, for ``@in_use``, only records in force (a released
controlled document, never a draft, one in review or a superseded one). Each call is ``agent.sources`` on the item, naming what
was asked and which documents it came from and never a passage.

Two organizations here: the shipped openteams overlay (its SBIR analyst, a web agent that may only ``fetch``, drafts from the
controlled documents in force: there is no company page and no setting that names one), and a small desk of invented documents whose agent has no internet access.
Every document is a small invented one made in the test; the model is a stand-in."""

import json
import re
import shutil
import tempfile
from pathlib import Path

import pytest

import dms_groups
from conftest import item_for, quiet, snapshot_hub
from nova import sources, web_access, workflows as wfmod
from nova.agents.runner import CONTEXT_CHARS, SOURCE_TOOLS, fit_context, run_all_local
from nova.hub import Denied, Hub, Invalid
from test_openteams_sbir import AGENT, accept, assign_topics, firm, kept, opened, proposed, ref_of, release, released_submission_template, run_of, write_doc  # noqa: F401 - the fixture
import dms_groups
from test_web_work import Client, _ctx, _runner, call
from nova.agents.runner import _Sent

DOC = "type:Document@in_use"

PAST = ("# Past proposal: sensor fusion\n\nWe built a sensor fusion toolkit for a federal laboratory under a Phase I award. "
        "Past performance on this capability: the toolkit merges lidar and radar tracks and is open source.\n\n## Results\n\nThe Phase I toolkit ran at the "
        "laboratory for two years. Lessons learned: budget a test range early.")
GUIDE = ("# Proposal guidance\n\nEvery application states its technical objectives first. Cite past performance by document "
         "number. A budget narrative follows the work plan.")
DRAFT_TEXT = "# Unreleased idea\n\nThe zeppelin telemetry proposal is only a draft and is not approved yet."
OLD_TEXT = "# Old template\n\nThe obsolete grant template mentions the marmalade review committee."


# ------------------------------------------------------------------------------------------------------------ helpers
def supersede(h, ref, by, controller):
    h.update_record(h.member(by), ref, {"status": "retiring", "obsolete_reason": "replaced by the new template"})
    run = run_of(h, ref, "dms-document", status="running")
    i = item_for(h, run, "retire")
    h.engine.claim(h.member(controller), i)
    h.engine.decide(h.member(controller), i, "supersede")
    assert h.records.read(*ref.split("/", 1))["status"] == "superseded"


def library(h, author="priya", controller="ethan"):
    """Three documents of the company, as people made them: a past proposal and the guidance (released), a draft that is
    still being written, one in review, and an old template that was released and then superseded."""
    refs = {"past": write_doc(h, author, "Past proposal: sensor fusion", PAST),
            "guide": write_doc(h, author, "Proposal guidance", GUIDE),
            "draft": write_doc(h, author, "Unreleased idea", DRAFT_TEXT),
            "review": write_doc(h, author, "Template in review", "# Template\n\nThe tumbleweed template is in review."),
            "old": write_doc(h, author, "Old template", OLD_TEXT)}
    for k in ("past", "guide", "old"):
        release(h, refs[k], author, controller)
    supersede(h, refs["old"], author, controller)
    h.update_record(h.member(author), refs["review"], {"status": "review"})
    return refs


def analyst_profile(h):
    """The analyst agent with the skills the overlay gives it (the review and the fill)."""
    h.db.members.set(AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["openteams-sbir-review", "openteams-sbir-fill"]}})


def submission_of(h, sme):
    """The submission whose SME is ``sme``: its ref."""
    return ref_of("SbirPackage", next(p for p in h.records.search("SbirPackage", limit=None) if p["sme"] == sme))


def analyst_item(h, step="review"):
    run = run_of(h, opened(h), "openteams-sbir-batch", status="running")
    return run, item_for(h, run, step)


def claimed(h, item_id):
    h.engine.claim(h.member(AGENT), item_id)
    return item_id


def keys_of(h, refs):
    return {h.key_of(r) for r in refs.values()}


def ask(h, item_id, query, name="sources_search", **more):
    return h.engine.sources(h.member(AGENT), item_id, name, {"query": query, **more} if name == "sources_search" else more)


def events(h, mid=AGENT):
    return [e for e in h.db.events.find({"actor": mid}, sort="seq") if e["action"] == "agent.sources"]


# ------------------------------------------------------------------------------------------------------ the syntax
def test_a_source_may_be_limited_to_the_records_in_force_in_text_or_object_form_and_a_type_without_one_is_refused():
    assert sources.parse_source(DOC) == {"kind": "type", "type": "Document", "in_use": True}
    assert sources.parse_source({"kind": "type", "type": "Document", "in_use": True}) == sources.parse_source(DOC)
    assert sources.parse_source("tree:Page/ab12@in_use") == {"kind": "tree", "ref": "Page/ab12", "in_use": True}
    assert sources.parse_source("type:Document") == {"kind": "type", "type": "Document"}  # unchanged: every record
    assert sources.source_id(sources.parse_source(DOC)) == DOC
    with pytest.raises(sources.SourceError, match="in_use is true or false"):
        sources.parse_source({"kind": "type", "type": "Document", "in_use": "yes"})
    wf = wfmod.parse(_flow(f'"sources": ["{DOC}", "{DOC}"], "sources_for": "{{{{record.keeper}}}}"'))
    assert wf.step("look").sources == [{"kind": "type", "type": "Document", "in_use": True}]  # said twice, kept once
    assert wf.step("look").sources_for == "{{record.keeper}}"
    for bad, says in ((f'"sources": []', "sources is the list"), ('"sources": ["type:lower"]', "names a record type"),
                      ('"sources": ["nothing:X"]', "a source is one of"), ('"sources_for": "{{x}}"', "sources_for is the member")):
        with pytest.raises(wfmod.DefinitionError, match=says):
            wfmod.parse(_flow(bad))
    with pytest.raises(wfmod.DefinitionError, match="plain skill task an agent does"):
        wfmod.parse(_flow(f'"sources": ["{DOC}"]', kind="gate"))


def _flow(extra, kind="task"):
    return json.dumps({"id": "look", "title": "Look", "summary": "x", "record": "Thing", "start": {"to": "open"},
                       "state": [{"id": "open", "label": "Open", "work": [{"id": "look", "title": "Look", "kind": kind,
                                                                           "skill": "s",
                                                                           **json.loads("{" + extra + "}")}]},
                                 {"id": "closed", "label": "Closed"}],
                       "edge": [{"id": "done", "from": "open", "to": "closed"}]})


def test_a_workflow_that_asks_for_records_in_force_of_a_type_with_no_such_state_is_refused_when_loaded(firm):
    h = firm
    src = json.dumps({"id": "x-look", "title": "Look", "summary": "x", "start": {"to": "open"}, "record": "Agency",
                      "state": [{"id": "open", "label": "Open", "work": [{
                          "id": "look", "title": "Look", "kind": "task", "skill": "openteams-sbir-review",
                          "sources": ["type:Agency@in_use", "type:Nothing"],
                          "fields": [{"name": "s", "type": "text"}]}]}, {"id": "closed", "label": "Closed"}],
                      "edge": [{"id": "done", "from": "open", "to": "closed"}]})
    with pytest.raises(wfmod.DefinitionError) as err:
        h.check_workflow(src)
    said = " ".join(err.value.problems)
    assert "type:Agency@in_use asks for the records in force" in said and "type:Nothing names no record type" in said


# ------------------------------------------------------------------------------------------- the overlay's analyst
def test_the_analyst_s_drafting_steps_name_the_controlled_documents_in_force_and_it_still_has_no_web_search(firm):
    h = firm
    spec = [{"kind": "type", "type": "Document", "in_use": True}]
    batch, submission = h.workflow("openteams-sbir-batch")[0], h.workflow("openteams-sbir-submission")[0]
    for wf, ids, who in ((batch, ("review", "redo"), "{{record.keeper}}"), (submission, ("fill",), "{{record.sme}}")):
        for sid in ids:
            assert wf.step(sid).role == "sbir-analyst" and wf.step(sid).sources == spec and wf.step(sid).sources_for == who
    others = [s for wf in (batch, submission) for s in wf.steps if s.role != "sbir-analyst"]
    assert others and not any(s.sources for s in others)    # the people's steps name none
    assert "dms" in [m.id for m in h.pack.modules]
    # the analyst keeps fetch only: no web search, in any step, whatever the steps name
    analyst = h.member(AGENT)
    assert web_access.only_of(h.pack, AGENT) == ["fetch"]
    assert {t["kind"] for t in web_access.internet_tools(h, analyst)} <= {"fetch"}
    for wf in (batch, submission):
        assert all(web_access.step_tools(h, analyst, s) == [] for s in wf.steps if s.role == "sbir-analyst")
    assert h.may_read(analyst, "Document") and h.may_read(analyst, "SbirBatch")   # documents, as a grant: the batches are company documents too (owner's decision 2026-12-10)


def test_every_analyst_drafting_step_is_given_the_two_tools_for_the_person_it_is_for_and_none_of_them_reads_the_web(firm):
    """The company's own words reach the analyst only through the step's sources, as the person the step is for may read them,
    and never through a web tool: no step of the overlay lists an internet tool, the analyst has no search, and the steps people take
    name no sources (nothing of the documents is offered to anyone who is not the agent)."""
    h = firm
    analyst_profile(h)
    released_submission_template(h)
    ref = kept(h)                                 # a batch kept, two topics assigned, the batch accepted: the submissions made, not yet filled
    assign_topics(h, ref, {"DEMO-C01-01": "ethan", "DEMO-N02-01": "chloe"})
    accept(h, ref)
    analyst = h.member(AGENT)
    by_step = {}
    for wid, steps in (("openteams-sbir-batch", ("review", "redo")), ("openteams-sbir-submission", ("fill",))):
        for sid in steps:
            by_step[(wid, sid)] = h.workflow(wid)[0].step(sid)
    for wid, wf in (("openteams-sbir-batch", h.workflow("openteams-sbir-batch")[0]), ("openteams-sbir-submission", h.workflow("openteams-sbir-submission")[0])):
        for st in wf.steps:
            assert not st.internet, (wid, st.id)           # no step lists search or fetch: nothing goes to the web
            assert bool(st.sources) == (st.role == "sbir-analyst"), (wid, st.id)
    assert all(st.sources == [{"kind": "type", "type": "Document", "in_use": True}] for st in by_step.values())
    # a live item of each kind of drafting step: the submission's fill, and the batch's review (made again by a redraft)
    run = run_of(h, submission_of(h, "ethan"), "openteams-sbir-submission")
    draft = item_for(h, run, "fill")
    h.engine.claim(analyst, draft)
    view = h.engine.context(analyst, draft)
    assert [t["name"] for t in view["sources"]["tools"]] == ["sources_search", "sources_read"] and view["sources"]["of"] == [DOC]
    assert "internet" not in view
    assert "provider:openteams-sbir-pages" not in view["context"]
    assert {"provider:dms-next-to-fill", "provider:openteams-sbir-kept-review", "provider:openteams-sbir-topic"} <= set(view["context"])
    assert h.engine.sources_person(h.db.runs.get(run["id"]), h.workflow("openteams-sbir-submission")[0].step("fill"))["id"] == "ethan"
    # the overlay's setting no longer names pages, and the company's words are no provider's: a provider gives topics or the kept review
    assert "company_pages" not in h._lib.config.settings(h) and set(h.pack.providers) >= {"openteams-sbir-batch", "openteams-sbir-topic", "openteams-sbir-kept-review"}
    assert "openteams-sbir-pages" not in h.pack.providers


def test_a_fresh_demo_has_no_documents_and_the_analyst_says_so_and_cites_nothing(firm):
    h = firm
    assert not [d for d in h.records.search("Document", limit=None) if d.get("status") == "released"]   # none in force (the firm's one document is a draft)
    run, item = analyst_item(h)
    run_all_local(h, log=quiet)
    answer = h.db.items.get(item)["output"]
    assert "[[DOC" not in json.dumps(answer) and all("| weak |" in ln for ln in answer["assessments"])
    assert "No controlled document in force was found" in answer["gaps"] and "None in force was found" in answer["body"]
    ev = [e["data"] for e in events(h)]
    assert ev and all(e["status"] == "empty" for e in ev if e["tool"] == "sources_search")   # it searched, and the documents held nothing


def test_the_stand_in_analyst_reads_only_the_documents_in_force_for_the_person_it_fills_a_submission_for(firm):
    h = firm
    analyst_profile(h)
    refs = library(h)
    released_submission_template(h)
    proposed(h)
    searches = [e["data"] for e in events(h) if e["data"]["tool"] == "sources_search" and e["data"]["step"] == "fill"]
    assert searches and {e["person"] for e in searches} == {"ethan", "chloe"}      # as the SME each submission is for
    seen = {r for e in searches for r in e["refs"]}
    assert {refs["past"], refs["guide"]} <= seen                                    # what is in force is found
    assert not seen & {refs[k] for k in ("draft", "review", "old")}                  # never a draft, one in review or a superseded one
    assert all(r.startswith("Document/") or r.startswith("SbirBatch/") for r in seen)   # the kept batch is the other record in force
    assert not [e for e in h.db.events.find({"actor": AGENT}) if e["action"] == "agent.internet"]


def test_the_demo_gives_the_dms_roles_to_the_lead_and_a_senior_engineer_and_not_to_the_policy_owners(firm):
    h = firm
    for who in ("priya", "ethan"):
        assert {"document-author", "document-controller"} <= set(h.member(who)["roles"])
    for who in ("sophie", "daniel"):
        assert not {"document-author", "document-controller"} & set(h.member(who)["roles"])


# --------------------------------------------------------------------------------------------------- the tools
def test_a_step_with_sources_gives_its_agent_the_two_tools_and_a_person_none_and_a_step_without_gives_nothing(firm):
    h = firm
    run, item = analyst_item(h)
    view = h.engine.context(h.member(AGENT), item)
    assert [t["name"] for t in view["sources"]["tools"]] == ["sources_search", "sources_read"]
    assert view["sources"]["of"] == [DOC] and view["sources"]["read"] == [] and view["sources"]["most"] == sources.MAX_STEP_CALLS
    assert "internet" not in view          # the step names no internet tool: it reads no web, and offers none
    assert set(SOURCE_TOOLS) == {"sources_search", "sources_read"}
    # a person's view of the same step names the sources and holds no tool
    step = h.workflow("openteams-sbir-batch")[0].step("review")
    person = h.engine._step_view(h.member("priya"), h.db.items.get(item), h.db.runs.get(run["id"]),
                                 h.workflow("openteams-sbir-batch")[0], step)
    assert person["sources"]["tools"] == [] and "read" not in person["sources"]
    # a step that names none has no "sources" at all, and a runner given none makes no call
    wf = h.workflow("openteams-sbir-batch")[0]
    assert not wf.step("look").sources
    ctx = _ctx()
    ctx["internet"]["tools"] = []
    runner, client, gateway, sent = _runner([])
    assert runner._research({"id": "bot"}, "i1", ctx, sent) == [] and gateway.seen == []


def test_a_web_agent_may_call_the_sources_route_and_write_the_event_for_a_step_it_holds():
    assert Hub.WEB_ROUTES.fullmatch("/api/items/i1/sources") and "agent.sources" in web_access.WORK_ACTIONS
    assert sources.TALK == "agent.sources"


def test_an_agent_without_web_access_is_given_the_two_tools_in_the_same_loop_and_no_internet_tool():
    docs = [{"name": n, "description": "d", "schema": {}} for n in ("sources_search", "sources_read")]
    ctx = _ctx()
    del ctx["internet"]            # a plain agent's step names no internet tool and the hub offers it none
    ctx["sources"] = {"tools": docs, "of": [DOC], "named": "Documents", "calls": 0, "most": 60}   # the hub says what kind of record they are
    client = Client()
    client.sources = lambda iid, name, args: client.made.append((name, args)) or {"body": f"[framed] {name}", "error": False}
    runner, client, gateway, sent = _runner([{"text": "", "calls": [call("sources_search", query="past proposals")]},
                                             {"text": "", "calls": [call("sources_read", ref="Document/x#body", part=0)]},
                                             {"text": "", "calls": []}], client)
    got = runner._research({"id": "bot", "name": "Bot"}, "i1", ctx, sent)
    assert [r["tool"] for r in got] == ["sources_search", "sources_read"] and not any(r["error"] for r in got)
    assert client.made == [("sources_search", {"query": "past proposals"}), ("sources_read", {"ref": "Document/x#body", "part": 0})]
    assert {t for _, _, tools in gateway.seen for t in tools} == {"sources_search", "sources_read"}   # no search, no fetch
    assert "Search the organization's own Documents" in gateway.seen[0][0] and "web" not in gateway.seen[0][0].replace("sources", "")
    # beside a web agent's tools they share the loop, each call going where it belongs
    ctx = _ctx()
    ctx["sources"] = {"tools": docs, "of": [DOC], "calls": 0, "most": 60}
    internet = []
    client = Client()
    client.sources = lambda iid, name, args: {"body": "[framed doc]", "error": False}
    client.internet = lambda iid, name, args: internet.append(name) or {"body": "[framed page]", "error": False}
    runner, client, gateway, sent = _runner([{"text": "", "calls": [call("sources_search", query="a"), call("search", query="b")]},
                                             {"text": "", "calls": []}], client)
    got = runner._research({"id": "bot", "name": "Bot"}, "i1", ctx, sent)
    assert [r["tool"] for r in got] == ["sources_search", "search"] and internet == ["search"]
    assert gateway.seen[0][2] == ["search", "fetch", "sources_search", "sources_read"]


# -------------------------------------------------------------------------------------------- what is found
def test_only_the_documents_in_force_are_found_never_a_draft_one_in_review_or_a_superseded_one(firm):
    h = firm
    refs = library(h)
    keys = {k: h.key_of(r) for k, r in refs.items()}
    assert keys["past"].startswith("DOC-") and len(set(keys.values())) == 5
    _, item = analyst_item(h)
    claimed(h, item)
    got = ask(h, item, "sensor fusion toolkit past proposal lidar")
    assert not got["error"] and keys["past"] in got["body"] and "[[%s]]" % keys["past"] in got["body"]
    assert got["body"].startswith("[DOCUMENT TEXT from the sources you were given") and "Phase I toolkit" in got["body"]
    for q, hidden in (("zeppelin telemetry proposal draft", "draft"), ("tumbleweed template review", "review"),
                      ("marmalade review committee obsolete grant template", "old")):
        said = ask(h, item, q)["body"]
        assert "No passage in these documents matches" in said and keys[hidden] not in said, (q, said)
    # the guidance is found too; nothing of a released document is hidden
    assert keys["guide"] in ask(h, item, "technical objectives budget narrative guidance")["body"]
    # the documents kept for the visit are the two shown, by key and title, never a passage
    kept = h.engine.context(h.member(AGENT), item)["sources"]["read"]
    assert {d["key"] for d in kept} == {keys["past"], keys["guide"]} and all(set(d) == {"doc", "ref", "key", "number", "title"} for d in kept)
    # what a revision in progress does: a released document being revised leaves the sources until it is released again
    h.update_record(h.member("priya"), refs["past"], {"status": "draft", "revision_reason": "Revised"})
    assert "No passage" in ask(h, item, "sensor fusion toolkit past proposal lidar")["body"]


def test_a_person_who_may_not_read_a_document_is_shown_none_of_it_and_nor_is_an_agent_who_may_not(firm):
    h = firm
    run, item = analyst_item(h)
    claimed(h, item)
    # a class the lead reads and a member who holds nothing of it, and the analyst, do not: the month's batch page
    ref = f"SbirBatch/{h.records.search('SbirBatch', limit=1)[0]['id']}"
    from nova import office_write
    words = h.add_file(h.member("priya"), "SbirBatch", office_write.docx("Review", [("p", "The quokka migration review is kept here, with the cosmos notes.")]), "review.docx",
                       "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    h.update_record(h.member("priya"), ref, {"file": words})
    key = f"{ref}#file:{words['blob'][:16]}"   # the batch's words are its Word file
    spec = sources.parse_source("type:SbirBatch")
    priya, jacob, analyst = h.member("priya"), h.member("jacob"), h.member(AGENT)
    h._create_member(priya, {"id": "other-agent", "kind": "agent", "name": "Other agent", "sponsor": "priya", "roles": ["document-author"],
                             "profile": {"model": "standin", "max_risk": "low", "skills": []}})
    other = h.member("other-agent")
    assert h.may_read(priya, "SbirBatch") and h.may_read(jacob, "SbirBatch")          # everyone reads documents, but the SBIR space is private
    got = sources.search_specs(h, priya, [spec], "quokka migration cosmos")
    assert got["hits"] and got["hits"][0]["ref"] == ref and "quokka" in got["hits"][0]["text"]
    assert sources.search_specs(h, jacob, [spec], "quokka migration cosmos") == {"hits": [], "documents": 0, "late": 0}   # no SBIR role: no reach
    # an agent that has no reach into the space is shown nothing either, whoever it works for
    assert sources.search_specs(h, priya, [spec], "quokka migration cosmos", also=other)["hits"] == []
    assert sources.read_specs(h, priya, [spec], key, 0) is not None
    assert sources.read_specs(h, jacob, [spec], key, 0) is None
    assert sources.read_specs(h, priya, [spec], key, 0, also=other) is None
    # the analyst reaches the space (owner's decision 2026-12-10): it is shown what the person it works for may read there
    assert sources.search_specs(h, priya, [spec], "quokka migration cosmos", also=analyst)["hits"]
    # in a step: the person it is for is the one the step names (else who started the run), and with none nothing is read
    wf = h.workflow("openteams-sbir-batch")[0]
    step = wf.step("review")
    old = step.sources_for
    try:
        step.sources_for = "{{record.title}}"    # names nobody who is a person
        none = ask(h, item, "capability statement past performance")
        assert none["error"] and none["refused"] and "no person this step's documents can be read for" in none["body"]
        assert events(h)[-1]["data"]["status"] == "refused"
    finally:
        step.sources_for = old


def test_the_track_names_what_was_searched_and_read_and_holds_no_passage(firm):
    h = firm
    refs = library(h)
    run, item = analyst_item(h)
    claimed(h, item)
    before = len(events(h))
    found = ask(h, item, "sensor fusion toolkit lidar")
    assert "Phase I toolkit" in found["body"]
    doc = next(d for d in h.engine.context(h.member(AGENT), item)["sources"]["read"])
    read = h.engine.sources(h.member(AGENT), item, "sources_read", {"ref": doc["doc"], "part": 0})
    assert not read["error"] and "Document: [[%s]]" % doc["key"] in read["body"]
    ask(h, item, "the quokka migration of the cosmos")      # found nothing
    ev = events(h)[before:]
    assert [e["data"]["tool"] for e in ev] == ["sources_search", "sources_read", "sources_search"]
    s, r, n = (e["data"] for e in ev)
    assert s["query"] == "sensor fusion toolkit lidar" and s["found"] >= 1 and s["refs"] == [refs["past"]] and s["status"] == "ok"
    assert s["person"] == "priya" and s["item"] == item and s["step"] == "review" and s["agent"] == AGENT
    assert r["ref"] == doc["doc"] and r["refs"] == [refs["past"]] and r["found"] is True
    assert n["status"] == "empty" and n["found"] == 0 and n["refs"] == []
    # the event is on the run, under the item, and not a word of any passage is in any of them
    assert all(e["subject"] == f"item:{item}" and e["run_id"] == run["id"] for e in ev)
    blob = json.dumps([e["data"] for e in ev])
    for words in ("Phase I toolkit", "lidar and radar", "Lessons learned", "budget a test range"):
        assert words not in blob
    # the hub counts the calls of the visit, atomically, and says when they are spent
    got = h.engine.context(h.member(AGENT), item)["sources"]
    assert got["calls"] == 3
    h.db.items.update({"_id": item}, {"$set": {"sources_seen.calls": sources.MAX_STEP_CALLS}})
    spent = ask(h, item, "sensor fusion")
    assert spent["error"] and spent["spent"] and "which is all it has" in spent["body"]
    assert events(h)[-1]["data"]["status"] == "refused"


def test_only_the_agent_holding_a_step_that_names_sources_reads_them(firm):
    h = firm
    library(h)
    _, item = analyst_item(h)
    with pytest.raises(Denied, match="only the agent working on the step"):
        h.engine.sources(h.member(AGENT), item, "sources_search", {"query": "x"})     # not claimed yet
    claimed(h, item)
    with pytest.raises(Denied):
        h.engine.sources(h.member("priya"), item, "sources_search", {"query": "x"})   # a person is none of it
    odd = h.engine.sources(h.member(AGENT), item, "web_search", {"query": "x"})
    assert odd["error"] and odd["refused"] and "is not a tool this step gives you" in odd["body"]
    bad = h.engine.sources(h.member(AGENT), item, "sources_search", {})
    assert bad["error"] and "arguments have problems" in bad["body"]


# ------------------------------------------------------------------------- the draft cites what it was shown
def test_the_analyst_s_draft_may_cite_a_document_it_was_shown_and_no_other(firm):
    h = firm
    refs = library(h)
    run, item = analyst_item(h)
    claimed(h, item)
    shown = h.key_of(refs["past"])
    other = h.key_of(refs["draft"])
    ask(h, item, "sensor fusion toolkit lidar")
    body = f"Past proposal [[{shown}]] shows the toolkit."
    ctx = h.engine.context(h.member(AGENT), item)
    from nova.pack import taken
    guard = h.pack.guards["openteams-sbir-review"]
    values = {"title": "Ten topics", "body": body, "assessments": [], "gaps": ""}
    said = guard(values, {**ctx, "by": {"id": AGENT, "kind": "agent"}}, **taken(guard, hub=h))
    assert not [p for p in said if "cites [[" in p]
    said = guard({**values, "body": f"{body} And [[{other}]]."}, {**ctx, "by": {"id": AGENT, "kind": "agent"}}, **taken(guard, hub=h))
    assert any(f"cites [[{other}]]" in p and "controlled documents" in p for p in said)


# ----------------------------------------------------------------- a whole walk: the stand-in analyst, a demo's way
def test_the_stand_in_analyst_searches_the_documents_in_a_walk_and_its_draft_cites_them_and_nothing_else(firm):
    h = firm
    refs = library(h)
    run, item = analyst_item(h)
    run_all_local(h, log=quiet)                     # the analyst takes the item, searches, drafts and hands it in
    row = h.db.items.get(item)
    assert row["step_id"] == "look" and row["status"] == "open"      # the lead's turn: the draft waits for a person
    answer = row["output"]
    ev = [e["data"] for e in events(h)]
    assert ev and ev[0]["tool"] == "sources_search" and ev[0]["person"] == "priya" and ev[0]["step"] == "review"
    cited = set(re.findall(r"\[\[(DOC-\d+)\]\]", answer["body"]))
    assert cited and cited <= {h.key_of(refs["past"]), h.key_of(refs["guide"])}      # what it found, in force, and no other
    assert not {h.key_of(refs["draft"]), h.key_of(refs["old"]), h.key_of(refs["review"])} & set(re.findall(r"DOC-\d+", json.dumps(answer)))
    assert not [e for e in h.db.events.find({"actor": AGENT}) if e["action"] == "agent.internet"]   # no web call at all


def opened_batch_ref(h):
    b = sorted(h.records.search("SbirBatch", limit=None), key=lambda x: x["period"])[-1]
    return f"SbirBatch/{b['id']}"


# ------------------------------------------------------------------------------ an agent with no internet access
DESK = None


def _desk_dir() -> str:
    """A small organization, written to a temporary directory once per process: two people who write and approve
    controlled documents, a lead, and an agent that has no internet access and a step that names the documents in force."""
    global DESK
    if DESK:
        return DESK
    import atexit
    root = Path(tempfile.mkdtemp(prefix="nova-desk-"))
    atexit.register(shutil.rmtree, root, True)
    d = root / "overlays" / "docdesk"
    (d / "skills").mkdir(parents=True)
    (d / "workflows").mkdir()
    (d / "types").mkdir()
    (d / "types" / "Question.json").write_text(json.dumps({
        "id": "Question", "key": "QUE", "label": "Question", "plural": "Questions", "scheme": "desk", "title": "{title}",
        "workflow": {"id": "docdesk-digest", "when": "record.stage == 'reading'"},
        "field": [{"name": "title", "type": "string", "required": True}, {"name": "stage", "type": "choice",
                  "choices": ["reading", "check", "done"], "required": True}],
        "lifecycle": {"field": "stage", "initial": "reading", "abandoned": {"reading": "reading", "check": "check"}}}))
    docs = dms_groups.access()["schemes"]["documents"]   # document control's lists, and the digester agent reads them too
    pack = {"base": "base", "requires": ["dms>=11"],
            "organization": {"requires_core": "1.19", "id": "docdesk", "name": "Doc Desk", "escalation_role": "desk-lead",
                             "timezone": "America/Toronto"},
            "schemes": [{"id": "desk", "name": "Desk questions", "description": "The desk's questions.", "record_types": ["Question"]}],
            "groups": [{"id": "desk-lead", "name": "Desk lead", "description": "Starts the digest."},
                       {"id": "digester", "name": "Digester", "description": "An agent that reads the controlled documents."},
                       *dms_groups.GROUPS],
            "access": dms_groups.access(
                schemes={"desk": {"view": ["desk-lead", "digester"], "create": ["desk-lead"], "edit": ["desk-lead"],
                                  "delete": ["desk-lead"], "move": ["desk-lead"]},
                         "documents": {**docs, "view": [*docs["view"], "digester"]}},
                workflows={"docdesk-digest": {"start": ["desk-lead"],
                                              "exits": {"read-done": ["digester"], "checked": ["desk-lead"]}}},
                organization={"policy_owner": ["desk-lead"], "member_admin": ["desk-lead"]}),
            "members": [{"id": "lena", "name": "Lena Ross", "groups": ["desk-lead", "document-author", "document-controller"]},
                        {"id": "omar", "name": "Omar Haddad", "groups": ["desk-lead", "document-author", "document-controller"]},
                        {"id": "nina", "name": "Nina Park", "groups": []},
                        {"id": "bot", "kind": "agent", "name": "Digest agent", "sponsor": "lena", "groups": ["digester"],
                         "profile": {"model": "standin", "max_risk": "low", "skills": ["digest"]}}]}
    (d / "pack.json").write_text(json.dumps(pack, indent=1))
    (d / "skills" / "digest.json").write_text(json.dumps({
        "id": "digest", "title": "Digest", "instructions": "Say what the documents say about the question.",
        "output": [{"name": "summary", "type": "text", "required": True}]}))
    (d / "workflows" / "docdesk-digest.json").write_text(json.dumps({
        "id": "docdesk-digest", "title": "Digest the documents", "summary": "An agent reads the documents in force for a person.",
        "record": "Question", "start": {"to": "reading"},
        "state": [{"id": "reading", "label": "Reading", "tone": "active", "work": [{
                       "id": "read", "title": "Read the documents", "kind": "task", "skill": "digest",
                       "risk": "low", "sources": [DOC]}]},
                  {"id": "check", "label": "To check", "tone": "attention", "work": [{
                       "id": "look", "title": "Look at the digest", "kind": "task", "persons_only": True,
                       "context": ["read"], "fields": [{"name": "ok", "type": "text", "required": False}]}]},
                  {"id": "done", "label": "Done", "tone": "done"}],
        "edge": [{"id": "read-done", "from": "reading", "to": "check"}, {"id": "checked", "from": "check", "to": "done"}]}))
    DESK = str(d)
    return DESK


@pytest.fixture
def desk(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv(web_access.ENV, raising=False)
    web_access.forget_tools()
    def build(h):
        try:
            h.install(_desk_dir())
        except Invalid as exc:
            raise AssertionError(f"{exc}: {exc.problems}") from None
    return snapshot_hub("step-sources:desk", _desk_dir(), build)


def test_an_agent_with_no_internet_access_reads_the_documents_in_force_for_the_person_who_started_the_run(desk, monkeypatch):
    h = desk
    bot = h.member("bot")
    assert not h.is_web_agent(bot) and web_access.internet_tools(h, bot) == []
    refs = library(h, "lena", "omar")
    q = h.create_record(h.member("lena"), "Question", {"title": "What have we done in sensors?", "stage": "reading"})
    run = run_of(h, f"Question/{q['id']}", "docdesk-digest", status="running")
    item = item_for(h, run, "read")
    h.engine.claim(bot, item)
    view = h.engine.context(bot, item)
    assert [t["name"] for t in view["sources"]["tools"]] == ["sources_search", "sources_read"] and "internet" not in view
    got = h.engine.sources(bot, item, "sources_search", {"query": "sensor fusion toolkit lidar"})
    assert not got["error"] and "Phase I toolkit" in got["body"] and h.key_of(refs["past"]) in got["body"]
    assert "zeppelin" not in h.engine.sources(bot, item, "sources_search", {"query": "zeppelin telemetry"})["body"]
    (first, *_) = events(h, "bot")
    assert first["data"]["person"] == "lena" and first["data"]["refs"] == [refs["past"]]
    # it has no internet tool: a call by the name of one is refused, and the hub's own internet door is shut to it
    with pytest.raises(Denied, match="only an agent with internet access"):
        h.engine.internet(bot, item, "web_search", {"query": "x"})
    assert h.engine.sources(bot, item, "web_search", {"query": "x"})["refused"]


def test_an_agent_with_no_internet_access_walks_the_step_with_the_two_tools_and_its_answer_goes_to_a_person(desk):
    from nova.models import ModelGateway
    h = desk
    refs = library(h, "lena", "omar")
    seen = []

    def research(ctx):
        seen.append(ctx["tools"])
        if not [r for r in ctx.get("rounds") or [] if r.get("role") == "results"]:
            return {"calls": [{"name": "sources_search", "args": {"query": "sensor fusion lidar past proposal"}}]}
        return {"text": "enough"}

    def digest(ctx):
        got = (ctx["context"].get("sources:results") or [{}])[0]
        return {"answer": {"summary": f"From {sorted(set(re.findall(r'DOC-[0-9]+', got.get('text', ''))))}: the toolkit."},
                "reason": "from the documents"}
    gateway = ModelGateway(h, standins={"digest": digest, "research:digest": research}, scripted=True)
    q = h.create_record(h.member("lena"), "Question", {"title": "What have we done in sensors?", "stage": "reading"})
    run = run_of(h, f"Question/{q['id']}", "docdesk-digest", status="running")
    item = item_for(h, run, "read")
    assert run_all_local(h, gateway=gateway, log=quiet) >= 1
    assert seen and set(seen[0]) == {"sources_search", "sources_read"}            # these two, and no internet tool
    row = h.db.items.get(item)
    assert row["step_id"] == "look" and row["status"] == "open" and h.key_of(refs["past"]) in row["output"]["summary"]
    assert [e["data"]["tool"] for e in events(h, "bot")] == ["sources_search"]
    assert not [e for e in h.db.events.find({"actor": "bot"}) if e["action"] == "agent.internet"]


def test_sources_survive_a_round_trip_through_bpmn():
    from nova import bpmn
    wf = wfmod.parse(_flow(f'"sources": ["{DOC}", "tree:Page/ab12"], "sources_for": "{{{{record.keeper}}}}"'))
    back = wfmod.parse(bpmn.import_bpmn(bpmn.export_bpmn(wf)).source)
    assert back.step("look").sources == wf.step("look").sources and back.step("look").sources_for == "{{record.keeper}}"


# ----------------------------------------------------------------------------------------- forms are not knowledge
FORM = "# Blank proposal form\n\nThe zanzibar form has a place for each fact. Fill in the capability here."


def titles_of(h, specs):
    return {d["label"] if d["kind"] == "file" else d["title"] for d in sources.resolve(h, specs)}   # a document's words are its file: it is named by its record


def test_a_type_source_leaves_out_a_document_marked_as_a_template_and_what_a_template_package_holds(firm):
    h = firm
    refs = library(h)
    form = write_doc(h, "priya", "Blank proposal form", FORM)
    h.update_record(h.member("priya"), form, {"template": True})
    pack = released_submission_template(h)                       # a released template package holding one skeleton document
    assert titles_of(h, [{"kind": "tree", "ref": pack}]) >= {"Technical volume"}            # it is there to be read by name
    for spec in ({"kind": "type", "type": "Document"}, {"kind": "type", "type": "Document", "in_use": True}):
        got = titles_of(h, [spec])
        assert "Blank proposal form" not in got and "Technical volume" not in got
        assert {"Past proposal: sensor fusion", "Proposal guidance"} <= got                  # the company's own words stay
    release(h, form, "priya", "ethan")                                                      # in force, and still a form
    assert "Blank proposal form" not in titles_of(h, [{"kind": "type", "type": "Document", "in_use": True}])
    assert h.record_type("SbirBatch").pattern_field == "template"                            # a kind under it keeps the rule
    assert h.key_of(refs["past"])


def test_a_source_that_names_a_template_still_reads_it(firm):
    h = firm
    form = write_doc(h, "priya", "Blank proposal form", FORM)
    h.update_record(h.member("priya"), form, {"template": True})
    release(h, form, "priya", "ethan")
    pack = released_submission_template(h)
    assert "Blank proposal form" in titles_of(h, [sources.parse_source(f"record:{form}")])
    assert "Blank proposal form" in titles_of(h, [sources.parse_source(f"record:{form}@in_use")])
    assert "Technical volume" in titles_of(h, [sources.parse_source(f"tree:{pack}")])
    assert "Blank proposal form" in titles_of(h, [sources.parse_source(f"record:{form}"), sources.parse_source(DOC)])


def test_a_pattern_field_must_be_a_yes_no_field_of_the_type():
    from nova import schema
    base = {"id": "Form", "label": "Form", "scheme": "documents", "field": [{"name": "title", "type": "string"}, {"name": "blank", "type": "boolean"}]}
    assert schema.parse(json.dumps({**base, "pattern_field": "blank"})).pattern_field == "blank"
    for bad, says in (("title", "is string"), ("nothing", "there is no field")):
        with pytest.raises(schema.DefinitionError, match=says):
            schema.parse(json.dumps({**base, "pattern_field": bad}))


# ------------------------------------------------------------------------------- what the search stage is shown of it
GIVEN = "What the step is given:\n"


def shown_to_search(context):
    """The step's context as the search stage's first message holds it (parsed), and the whole message."""
    ctx = _ctx()
    del ctx["internet"]
    ctx["sources"] = {"tools": [{"name": n, "description": "d", "schema": {}} for n in SOURCE_TOOLS], "of": [DOC],
                      "named": "Documents", "calls": 0, "most": 60}
    ctx["context"] = context
    runner, client, gateway, sent = _runner([{"text": "", "calls": []}])
    runner._research({"id": "bot", "name": "Bot"}, "i1", ctx, sent)
    body = gateway.seen[0][1][0]["body"]
    given = body.split(GIVEN, 1)[1].rsplit("\n\nFind what it needs", 1)[0]
    return json.loads(given), given, body


def words(prefix, n):
    return " ".join(f"{prefix}{i}" for i in range(n))


def test_the_search_stage_is_shown_every_entry_of_what_the_step_reads_not_only_the_first_12000_characters():
    form = {"fields": words("field", 200)}
    digest = words("digest", 1500)                    # past the old cut by itself
    topic = {"title": "Radar tracking", "text": words("topic", 300)}
    context = {"form": form, "digest": digest, "topic": topic}
    assert len(json.dumps(context)) > 12000 and len(json.dumps(context)) < CONTEXT_CHARS
    got, _, _ = shown_to_search(context)
    assert list(got) == ["form", "digest", "topic"]
    assert "field199" in got["form"]["fields"] and "digest1499" in got["digest"] and "topic299" in got["topic"]["text"]
    assert got == context


def test_a_value_that_is_cut_says_how_much_was_kept_and_a_short_entry_and_a_list_of_tags_are_whole():
    tags = ["radar", "lidar", "fusion"] * 20
    context = {"chunk": {"form": words("fieldword", 5000), "tags": tags, "id": "c1"}, "note": "Short note.",
               "topic": {"text": words("topicword", 5000), "tags": ["a", "b"]}, "count": 3}
    assert len(json.dumps(context)) > 2 * CONTEXT_CHARS
    got, given, _ = shown_to_search(context)
    assert list(got) == ["chunk", "note", "topic", "count"]                    # every entry, in its order
    assert got["note"] == "Short note." and got["count"] == 3                    # short ones whole
    assert got["chunk"]["tags"] == tags and got["chunk"]["id"] == "c1" and got["topic"]["tags"] == ["a", "b"]
    for entry, key, prefix in (("chunk", "form", "fieldword"), ("topic", "text", "topicword")):
        original = context[entry][key]
        kept, _, note = got[entry][key].partition(" (cut: the first ")
        assert note == f"{len(kept)} of {len(original)} characters)" and original.startswith(kept)
        assert 8000 < len(kept) < len(original) and f"{prefix}0" in kept       # an even share, cut inside the text
    assert len(given) <= CONTEXT_CHARS
    again, again_given, _ = shown_to_search(context)                            # the same input gives the same
    assert again_given == given and fit_context(context, CONTEXT_CHARS) == got


def test_a_short_entry_leaves_its_room_to_the_longer_ones_and_one_that_fits_is_sent_as_it_is():
    context = {"small": words("small", 100), "big": words("big", 9000), "bigger": words("bigger", 9000)}
    cut = fit_context(context, 20000)
    assert cut["small"] == context["small"] and len(json.dumps(cut, ensure_ascii=False)) <= 20000
    assert all("(cut: the first" in cut[k] for k in ("big", "bigger"))
    assert fit_context(context, len(json.dumps(context, ensure_ascii=False))) == context   # fits exactly: unchanged
    context = {"input": {"q": "a question", "n": 4, "ok": True}, "words": "é and \u2603 are kept as they are"}
    got, given, body = shown_to_search(context)
    assert got == context and given == json.dumps(context, default=str, ensure_ascii=False)
    assert fit_context(context, CONTEXT_CHARS) is context


# ------------------------------------------------------------------------- a step's prompt is fitted to the model's window
from nova import models  # noqa: E402
from nova.agents.runner import ANSWER_EXTRA, AgentRunner, _wide, fit_results, said_once  # noqa: E402


def hit(ref, n, text, title="Guide"):
    """One passage as ``sources.step_search`` writes it into a result."""
    return (f"Document: [[DOC-{ref}]] {title}\n(cite it as written above; for sources_read: ref {ref}, passage {n} of 9)\n"
            + text)


def search_result(*hits, query="q"):
    return {"tool": "sources_search", "args": {"query": query}, "error": False,
            "text": sources.framed("\n\n---\n\n".join(hits))}


def window(monkeypatch, tokens):
    monkeypatch.setenv("OLLAMA_NUM_CTX", str(tokens))


def prompt_ctx(context, per_visit=()):
    return {"run": {"title": "Fill", "record": "Thing/1"}, "step": {"id": "fill", "title": "Fill", "kind": "task", "risk": "low",
            "instructions": "Fill every field."}, "skill": {"instructions": "Use the documents."},
            "fields": [{"name": "a", "type": "text", "required": True}], "schema": {"type": "object", "properties": {}},
            "context": context, "per_visit": list(per_visit)}


ME = {"id": "bot", "name": "Bot", "organization": "Org"}


def fitter():
    return AgentRunner(Client(), models.ModelGateway(None, scripted=True), log=lambda *a: None)


def test_a_passage_that_two_results_hold_is_given_once_in_the_later_one_and_a_read_of_the_same_part_too():
    one = search_result(hit("DOC-1", 3, "alpha " * 40), hit("DOC-2", 1, "beta " * 40), query="first")
    two = search_result(hit("DOC-1", 3, "alpha " * 40), hit("DOC-4", 7, "gamma " * 40), query="second")
    read = {"tool": "sources_read", "args": {"ref": "DOC-2", "part": 1}, "text": "beta " * 40, "error": False}
    again = {**read, "text": "beta " * 40 + "more"}
    failed = {**read, "text": "refused", "error": True}
    got, once = said_once([one, two, read, again, failed])
    assert once == 2
    assert got[1] == two and got[4] == failed                                 # the later and a failed one are as they were
    assert got[0]["text"].count("alpha") == 0 and got[0]["text"].count("beta") == 40  # the first: DOC-1's passage 3 is in the later result
    assert "this passage is given once, in a later result" in got[0]["text"] and got[0]["text"].rstrip().endswith(
        "[END OF DOCUMENT TEXT]") and got[0]["text"].startswith("[DOCUMENT TEXT")
    assert got[2]["text"] == "(this passage is given once, in a later read)" and got[3] == again
    assert said_once([one, two, read, again, failed]) == (got, once)           # the same input, the same output
    assert said_once([two]) == ([two], 0)


def test_results_are_cut_newest_first_each_keeping_its_frame_and_the_oldest_are_left_out_when_too_little_remains():
    rs = [search_result(hit(f"DOC-{i}", 1, f"w{i} " * 1000), query=f"q{i}") for i in range(5)]
    assert fit_results(rs, _wide(rs) + 10) == (rs, 0, 0)                        # fits: as they are
    room = _wide(rs[4]) + _wide(rs[3]) // 2
    kept, dropped, cut = fit_results(rs, room)
    assert [r["args"]["query"] for r in kept] == ["q3", "q4"] and dropped == 3 and cut == 1
    assert kept[1] == rs[4] and "(cut: the first" in kept[0]["text"] and kept[0]["text"].endswith("[END OF DOCUMENT TEXT]")
    assert rs[3]["text"].startswith(kept[0]["text"].split("\n(cut:")[0]) and _wide(kept) <= room
    assert fit_results(rs, room) == (kept, dropped, cut)                       # deterministic
    assert fit_results(rs, 100) == ([], 5, 0)                                  # less than is worth keeping: none


def test_a_prompt_that_fits_is_sent_as_it_is_and_one_with_too_many_results_is_cut_in_the_stated_order(monkeypatch):
    window(monkeypatch, 4096)                                                   # a prompt of (4096 - 1024) * 3 characters
    runner, room = fitter(), models.ModelGateway(None, scripted=True).prompt_room("standin")
    assert room == 9216
    few = prompt_ctx({"form": "short", "sources:results": [search_result(hit("DOC-1", 1, "a " * 100))]})
    assert runner._fit_prompt(ME, few, []) is few                               # fits: nothing is touched, nothing said
    rs = [search_result(hit("DOC-1", 3, "same " * 300), query="a"), search_result(hit("DOC-2", 1, "old " * 700), query="b"),
          search_result(hit("DOC-1", 3, "same " * 300), hit("DOC-3", 2, "new " * 600), query="c")]
    ctx = prompt_ctx({"form": {"title": "Radar", "text": "t " * 300}, "sources:results": rs})
    got = runner._fit_prompt(ME, ctx, [])
    size = len(models.build_prompt(ME, got, 'Org')[0]) + len(models.build_prompt(ME, got, 'Org')[1])
    assert size > len(models.build_prompt(ME, ctx, 'Org')[1]) - 6000 and size <= room
    context = got["context"]
    assert context["form"] == ctx["context"]["form"]                            # the context is cut last, and it fit
    assert got["step"] == ctx["step"] and got["fields"] == ctx["fields"] and got["skill"] == ctx["skill"]   # never cut
    kept = context["sources:results"]
    assert kept[-1] == rs[2]                                                    # the newest whole
    assert kept[0]["text"].count("same") == 0                                   # a passage given twice: once, in the later
    assert any("(cut: the first" in r["text"] for r in kept) or len(kept) < 3
    note = context[models.LEFT_OUT]
    assert note.startswith("Left out so this fits the model's window:") and "said once" in note
    assert list(context)[-2:] == ["sources:results", models.LEFT_OUT]           # after what stays the same
    assert runner._fit_prompt(ME, ctx, []) == got                               # deterministic


def test_a_context_that_alone_passes_the_room_is_cut_by_its_shares_with_a_note_and_a_short_one_is_not(monkeypatch):
    window(monkeypatch, 4096)
    runner, room = fitter(), 9216
    big = {"chunk": {"form": words("f", 2500)}, "topic": {"text": words("t", 2500)}, "note": "Short note.", "tags": ["a", "b"]}
    rs = [search_result(hit("DOC-1", 1, "result " * 100))]
    ctx = prompt_ctx({**big, "sources:results": rs})
    got = runner._fit_prompt(ME, ctx, [])
    context = got["context"]
    assert "sources:results" not in context and "1 search result left out" in context[models.LEFT_OUT]   # results go first
    assert "2 entries of what the step is given cut short" in context[models.LEFT_OUT]
    assert context["note"] == "Short note." and context["tags"] == ["a", "b"]  # short ones whole
    for entry, key in (("chunk", "form"), ("topic", "text")):
        assert context[entry][key].startswith(big[entry][key][:500]) and "(cut: the first" in context[entry][key]
    system, prompt = models.build_prompt(ME, got, 'Org')
    assert len(system) + len(prompt) <= room < len(models.build_prompt(ME, ctx, 'Org')[1])
    assert runner._fit_prompt(ME, ctx, []) == got                               # the same inputs, the same cut
    small = prompt_ctx({"chunk": {"form": "short"}, "note": "Short note."})
    assert runner._fit_prompt(ME, small, []) is small                           # a short context is untouched


def test_what_is_fitted_comes_after_the_part_of_the_prompt_that_stays_the_same_between_visits(monkeypatch):
    window(monkeypatch, 4096)
    runner = fitter()
    held = {"topic": {"text": words("t", 1200)}}

    def visit(piece, query):
        rs = [search_result(hit("DOC-1", n, f"{query} " * 400), query=f"{query}{n}") for n in range(1, 6)]
        ctx = prompt_ctx({**held, "chunk": {"form": piece}, "sources:results": rs}, per_visit=["chunk"])
        fit = runner._fit_prompt(ME, ctx, [])
        return models.build_prompt(ME, fit, 'Org')[1], fit
    one, fit_one = visit("FIRST", "alpha")
    two, fit_two = visit("SECOND", "beta")
    assert models.LEFT_OUT in fit_one["context"] and one.held > 0 and one.held == two.held
    assert one[:one.held] == two[:two.held] and "FIRST" not in one[:one.held]  # the same bytes, so a cache reads them back
    assert one.index(models.LEFT_OUT) > one.held and one.index("sources:results") > one.held


def test_the_search_stops_when_the_next_round_would_pass_the_room_the_window_leaves_for_what_it_brings_back(monkeypatch):
    window(monkeypatch, 4096)

    class Docs(Client):
        def sources(self, iid, name, args):
            self.made.append((name, args))
            return {"body": sources.framed(hit("DOC-1", len(self.made), "page " * 400)), "error": False}

    def research(ctx):
        return {"calls": [{"name": "sources_search", "args": {"query": f"q{len(ctx['rounds'])}"}}]}
    client = Docs()
    runner = AgentRunner(client, models.ModelGateway(None, standins={"chat": research}, scripted=True), log=lambda *a: None)
    ctx = {**_ctx(), "fields": [], "step": {"id": "write", "title": "Write", "kind": "task", "risk": "low", "skill": "writer"}}
    del ctx["internet"]
    ctx["sources"] = {"tools": [{"name": n, "description": "d", "schema": {}} for n in SOURCE_TOOLS], "of": [DOC],
                      "named": "Documents", "calls": 0, "most": 60}
    ctx["context"] = {"input": {"q": "x"}}
    sent = _Sent(runner, ME, "i1")
    got = runner._research(ME, "i1", ctx, sent)
    room = runner._room_for_results(ME, ctx, "standin", 0)
    assert 0 < len(got) < 10 and len(got) == len(client.made)                   # it stopped, long before the 100 calls
    assert sum(_wide(r) + 12 for r in got) <= room + _wide(got[-1])              # what it holds is within the room, give or take the last
    assert sum(_wide(r) + 12 for r in got) + _wide(got[-1]) > room               # and one more result like it would not fit
    assert runner._room_for_results(ME, ctx, "standin", 0) < models.ModelGateway(None, scripted=True).prompt_room("standin")
    ctx["context"] = {"input": {"q": words("x", 5000)}}                         # no room at all for results: it does not search
    client.made.clear()
    assert runner._research(ME, "i1", ctx, sent) == [] and client.made == []
    assert runner._room_for_results(ME, ctx, "standin", 0) <= ANSWER_EXTRA
    ctx["context"] = {"input": {"q": "x"}}                                      # the search's own first message takes room too
    assert runner._room_for_results(ME, ctx, "standin", 0) > 0 > runner._room_for_results(ME, ctx, "standin", 20000)


class Here:
    """A model on the premises: it searches the documents as scripted, then answers; what it was sent is kept."""
    external, takes = False, frozenset()

    def __init__(self, queries):
        self.queries, self.asked, self.prompts = list(queries), 0, []

    def chat(self, model, system, rs, tools, ctx, thinking=None, level=None):
        self.asked += 1
        call = [{"id": f"c{self.asked}", "name": "sources_search", "args": {"query": self.queries.pop(0)}}] if self.queries else []
        return {"text": "", "calls": call, "usage": {}}

    def __call__(self, model, system, prompt, schema, ctx, **kw):
        self.prompts.append((system, prompt))
        return {"answer": {"summary": "From the documents."}, "escalate": False, "reason": "ok", "served_by": model, "usage": {}}


def big_library(h):
    """Two released documents of many passages each, so a search brings back about as much as a result may hold."""
    refs = {}
    for name, word in (("Sensor handbook", "lidar"), ("Radar handbook", "radar")):
        text = f"# {name}\n\n" + "\n\n".join(f"## Section {i}\n\nThe {word} section {i} says: " + f"{word} tracking merges tracks. " * 25
                                             for i in range(12))
        refs[name] = write_doc(h, "lena", name, text)
        release(h, refs[name], "lena", "omar")
    return refs


def digest_run(h, monkeypatch, tokens, queries):
    """The desk's digest step, answered by a model on the premises with a window of ``tokens``: ``(model, item)``."""
    window(monkeypatch, tokens)
    big_library(h)
    h.db.members.set("bot", {"profile": {"model": "ollama/stub", "max_risk": "low", "skills": ["digest"]}})
    q = h.create_record(h.member("lena"), "Question", {"title": "What do we know of tracking?", "stage": "reading"})
    item = item_for(h, run_of(h, f"Question/{q['id']}", "docdesk-digest", status="running"), "read")
    model = Here(queries)
    gateway = models.ModelGateway(h)
    gateway.backends["ollama"] = model
    assert run_all_local(h, gateway=gateway, log=quiet) >= 1
    return model, item


def test_a_step_with_more_results_than_the_window_holds_still_answers_and_its_prompt_says_what_was_left_out(desk, monkeypatch):
    h = desk
    model, item = digest_run(h, monkeypatch, 3072, ["lidar tracking", "lidar tracking merges", "radar tracking"])
    system, prompt = model.prompts[-1]
    room = models.ModelGateway(None).prompt_room("ollama/stub")
    assert room == (3072 - 768) * 3 and len(system) + len(prompt) <= room       # it fits, so nothing was refused
    assert model.asked == 1 and model.queries == ["lidar tracking merges", "radar tracking"]   # it stopped asking: the room was spent
    assert "sources:results" in prompt and "Left out so this fits the model's window" in prompt
    assert prompt.index("sources:results") < prompt.index(models.LEFT_OUT)
    row = h.db.items.get(item)
    assert row["step_id"] == "look" and row["output"]["summary"] == "From the documents."   # answered, not sent to a person
    sizes = [e["data"]["sizes"] for e in h.db.events.find({"action": "item.model_used"}, sort="seq")
             if e["data"].get("what") == "answer" and e["data"]["sizes"].get("results")]
    assert sizes and sizes[-1]["total"] == len(system) + len(prompt) and sizes[-1]["room"] == room
    assert all(e["data"]["local"] and e["data"]["provider"] is None
               for e in h.db.events.find({"action": "item.model_used"}))        # every call here is told, with no residency


def test_a_prompt_that_fits_a_large_window_is_sent_whole_and_says_nothing_was_left_out(desk, monkeypatch):
    model, item = digest_run(desk, monkeypatch, 32768, ["lidar tracking", "lidar tracking"])
    system, prompt = model.prompts[-1]
    assert models.LEFT_OUT not in prompt and prompt.count("section 3 says") >= 1 and model.asked == 3
    assert prompt.count("[DOCUMENT TEXT") == 2                                  # the two searches, whole, as before


def test_the_track_keeps_the_sizes_of_a_prompt_by_name_and_number_only(desk):
    h = desk
    bot = h.member("bot")
    q = h.create_record(h.member("lena"), "Question", {"title": "Q?", "stage": "reading"})
    item = item_for(h, run_of(h, f"Question/{q['id']}", "docdesk-digest", status="running"), "read")
    h.engine.claim(bot, item)
    h.engine.model_used(bot, item, {"spec": "ollama/stub", "what": "answer", "outcome": "answered", "local": True,
                                    "sizes": {"system": 10, "total": 99, "room": 500.5, "bogus": 7, "results": "many",
                                              "context": {"form": 40, "x" * 300: 2, "bad": "words"}}})
    data = h.db.events.find_one({"action": "item.model_used"})["data"]
    assert data["local"] is True and data["listed"] is False and data["provider"] is None
    assert data["sizes"] == {"system": 10, "total": 99, "room": 0, "results": 0,
                             "context": {"form": 40, "x" * 100: 2, "bad": 0}}   # numbers only, a key kept short, nothing else
    h.engine.model_used(bot, item, {"spec": "ollama/stub", "what": "answer", "outcome": "answered"})
    assert "sizes" not in h.db.events.find_one({"action": "item.model_used"}, sort=[("seq", -1)])["data"]
