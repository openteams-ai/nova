"""The OpenTeams overlay's analyst and its document sources: its drafting steps, its demo and its stand-in, and the guard that
refuses a draft citing a document it was not shown. The sources themselves are in ``test_step_sources.py``."""

import json
import re

from conftest import item_for, quiet
from nova import web_access
from nova.agents.runner import run_all_local
from test_openteams_sbir import AGENT, accept, assign_topics, firm, kept, opened, proposed, ref_of, released_submission_template, run_of  # noqa: F401 - the fixture
from test_step_sources import DOC, keys, library, places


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


def ask(h, item_id, query):
    return h.engine.sources(h.member(AGENT), item_id, "sources_search", {"query": query})


def events(h):
    return [e for e in h.db.events.find({"actor": AGENT}, sort="seq") if e["action"] == "agent.sources"]


def listed(h, item):
    got = h.engine.sources(h.member(AGENT), item, "sources_list", {})
    return got, [line.split(" | ") for line in got["body"].splitlines() if " | " in line and "Each line:" not in line]


def test_the_analyst_s_drafting_steps_name_the_controlled_documents_in_force_and_the_same_steps_alone_the_web(firm):
    h = firm
    spec = [{"kind": "type", "type": "Document", "in_use": True}]
    batch, submission = h.workflow("openteams-sbir-batch")[0], h.workflow("openteams-sbir-submission")[0]
    for wf, ids, who in ((batch, ("review", "redo"), "{{record.keeper}}"), (submission, ("dossier", "fill", "improve"), "{{record.sme}}")):
        for sid in ids:
            assert wf.step(sid).role == "sbir-analyst" and wf.step(sid).sources == spec and wf.step(sid).sources_for == who
    others = [s for wf in (batch, submission) for s in wf.steps if s.role != "sbir-analyst"]
    assert [s.id for s in others if s.sources] == ["verify"] and submission.step("verify").role == "sbir-reviewer"    # the people's steps name none; the reviewer's check does
    assert "dms" in [m.id for m in h.pack.modules]
    # the web too, in those steps and no other of its own (#464; tests/test_openteams_sbir_analyst_web.py): and it does without where the server has none
    analyst = h.member(AGENT)
    assert set(web_access.only_of(h.pack, AGENT)) == {"search", "fetch", "mcp:public-data"}
    for wf, ids in ((batch, {"review", "redo"}), (submission, {"dossier", "fill"})):
        assert {s.id for s in wf.steps if s.role == "sbir-analyst" and web_access.step_tools(h, analyst, s)} == ids
        assert all(s.internet_optional for s in wf.steps if s.id in ids - {"dossier"})   # without the web a submission goes past its deep research
    assert h.may_read(analyst, "Document") and h.may_read(analyst, "SbirBatch")   # documents, as a grant: the batches are company documents too (owner's decision 2026-12-10)


def test_every_analyst_drafting_step_is_given_the_three_tools_for_the_person_it_is_for_and_no_step_of_a_person_has_any(firm):
    """The company's own words reach the analyst only through the step's sources, as the person the step is for may read them,
    and no step names both the sources and an agent other than the analyst, but for the reviewer's check: the researcher's step, which searches the web, names none, and
    the steps people take name neither sources nor web tools (nothing of the documents is offered to anyone who is not the agent)."""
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
            assert bool(st.internet) == (st.role in ("sbir-analyst", "sbir-researcher") and st.id != "improve"), (wid, st.id)
            assert bool(st.sources) == (st.role == "sbir-analyst" or st.id == "verify"), (wid, st.id)   # the reviewer checks statements against the documents they cite; its scoring has none
    assert all(st.sources == [{"kind": "type", "type": "Document", "in_use": True}] for st in by_step.values())
    # a live item of each kind of drafting step: the submission's fill, and the batch's review (made again by a redraft)
    run = run_of(h, submission_of(h, "ethan"), "openteams-sbir-submission")
    draft = item_for(h, run, "fill")
    h.engine.claim(analyst, draft)
    view = h.engine.context(analyst, draft)
    assert [t["name"] for t in view["sources"]["tools"]] == ["sources_search", "sources_read", "sources_list"] and view["sources"]["of"] == [DOC]
    assert [t["name"] for t in view["internet"]["tools"]] == ["web_fetch"]   # this server has no search set up, and the public server lists nothing here (the fixture)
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
    kept = h.db.scratch.get(item)["sections"].values()           # what it kept for each topic, in its scratchpad
    assert len(kept) == 10 and "[[DOC" not in json.dumps(answer) and all(s["parts"]["fit"]["text"] == "weak" for s in kept)
    assert all("[[" not in p["text"] for s in kept for p in s["parts"].values())
    assert "No controlled document in force was found" in answer["gaps"] and "No controlled document in force was found" in answer["body"]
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
    kept = json.dumps([{p["name"]: p["text"] for p in s["parts"].values()} for s in h.db.scratch.get(item)["sections"].values()])   # what it kept for each topic
    cited = set(re.findall(r"\[\[(DOC-\d+)\]\]", kept))
    assert cited and cited <= {h.key_of(refs["past"]), h.key_of(refs["guide"])}      # what it found, in force, and no other
    assert not {h.key_of(refs["draft"]), h.key_of(refs["old"]), h.key_of(refs["review"])} & set(re.findall(r"DOC-\d+", json.dumps(answer) + kept))
    assert not [e for e in h.db.events.find({"actor": AGENT}) if e["action"] == "agent.internet"]   # no web call at all


def test_a_listed_document_that_was_not_read_cannot_be_cited_until_a_passage_of_it_is_shown(firm):
    h = firm
    refs = places(h, "SBIR Documents")
    ks = keys(h, refs)
    _, item = analyst_item(h)
    claimed(h, item)
    shown = h.key_of(refs["travel"])
    assert listed(h, item)[1] and h.engine.context(h.member(AGENT), item)["sources"]["read"] == []   # listed: nothing read
    from nova.pack import taken
    guard = h.pack.guards["openteams-sbir-review"]
    values = {"title": "Ten topics", "body": f"The travel policy [[{shown}]] says so.", "assessments": [], "gaps": ""}

    def cites():
        ctx = {**h.engine.context(h.member(AGENT), item), "by": {"id": AGENT, "kind": "agent"}}
        return [p for p in guard(values, ctx, **taken(guard, hub=h)) if f"cites [[{shown}]]" in p]
    assert cites()                                                       # not yet: it was only listed
    read = h.engine.sources(h.member(AGENT), item, "sources_read", {"ref": ks["travel"], "part": 0})
    assert not read["error"] and "Flights are booked" in read["body"]
    assert not cites()                                                   # read, so it may be cited
    assert [d["key"] for d in h.engine.context(h.member(AGENT), item)["sources"]["read"]] == [shown]
