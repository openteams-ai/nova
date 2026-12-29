"""The SBIR analyst agent on the web (#464): the three steps that let it search and read there, the one that does not, a server with no web
access, and the addresses it gives, which must be the agencies' own or those of pages it opened. The web is a table of invented pages; nothing
leaves this machine."""

import json
from datetime import timedelta

import pytest

from conftest import item_for
from dmslib import filecomments
from nova import internet, mcp_client, public_data, web_access
from nova.hub import Denied
from test_dms_templates import fake  # noqa: F401 - a Collabora that reads and fills
from test_sbir import AGENT, MODULE, WF, company_documents, decide, firm, opened, package_docs, read, run_of, settings_with, stop, words_of  # noqa: F401
from test_sbir_research import AWARDS, BATCH, PAPER, Web, agents, rated
from test_sbir_submission import accepted

STEPS = {"review": BATCH, "redo": BATCH, "fill": WF}


@pytest.fixture
def team(firm, monkeypatch):   # noqa: F811
    """The firm with its analyst (no researcher), an invented web and the public server's tools as it lists them."""
    monkeypatch.setenv("NOVA_SEARCH_URL", "http://127.0.0.1:9")
    web_access.forget_tools()
    monkeypatch.setattr(mcp_client, "list_tools", lambda server, **kw: [{"name": n, "description": n, "input_schema": {}} for n in public_data.TOOLS])
    firm.web = Web()
    monkeypatch.setattr(internet, "search", firm.web.search)
    monkeypatch.setattr(internet, "fetch", firm.web.fetch)
    return firm


def tools_of(h, workflow, step):
    wf, _ = h.workflow(workflow)
    return {t["name"] for t in web_access.step_tools(h, h.member(AGENT), wf.step(step))}


def web_reader(h, monkeypatch, change):
    """The stand-in analyst made to search and to open the first page found, for each topic, its parts passed through ``change``."""
    part, parts = h._lib.drafts._research_part, h._lib.drafts._scripted_parts

    def reads(ctx):
        done = {r.get("tool") for r in ctx.get("results") or []}
        if "web_search" in (ctx.get("tools") or []) and "web_search" not in done:
            return {"calls": [{"name": "web_search", "args": {"query": "reproducible workflows"}}]}
        if "web_search" in done and "web_fetch" not in done:
            return {"calls": [{"name": "web_fetch", "args": {"url": AWARDS}}]}
        return part(ctx)
    monkeypatch.setattr(h._lib.drafts, "_research_part", reads)
    monkeypatch.setattr(h._lib.drafts, "_scripted_parts", lambda topic, docs: change(parts(topic, docs)))


def reviewed_batch(h):
    company_documents(h)
    ref = opened(h)
    agents(h)
    return ref


# ---------------------------------------------------------------------------------------------- where it has the web
def test_the_analyst_has_the_web_in_its_two_reviews_and_its_fill_and_not_in_the_solicitation_step(team):
    every = {"web_search", "web_fetch", *(f"mcp_public_data_{n}" for n in public_data.TOOLS)}
    assert {s: tools_of(team, wf, s) for s, wf in STEPS.items()} == {s: every for s in STEPS}
    assert tools_of(team, "sbir-solicitation", "draft") == set()
    batch, sub = (team.workflow(w)[0] for w in (BATCH, WF))
    for sid in ("review", "redo"):
        parts = batch.step(sid).in_parts
        assert batch.step(sid).internet_optional and (parts["calls"], parts["web_chars"], parts["prompts"]) == (24, 60000, 3)
    assert sub.step("fill").internet_optional and not batch.step("research").internet_optional
    everyone = [t for m in team.pack.modules for wid in m.workflow_sources if wid.startswith("sbir-") for t in team.workflow(wid)[0].steps if t.internet]
    assert sorted(t.id for t in everyone) == ["dossier", "fill", "redo", "research", "review"]


def test_with_the_server_s_web_off_the_analyst_reviews_as_before(team, monkeypatch):
    monkeypatch.delenv(web_access.ENV)
    web_reader(team, monkeypatch, lambda parts: parts)
    ref = reviewed_batch(team)
    assert stop(team, ref) == "to-keep" and not team.web.asked and "Ranking" in words_of(team, ref)
    assert {s: tools_of(team, wf, s) for s, wf in STEPS.items()} == {s: set() for s in STEPS}


def test_its_skills_say_what_the_web_is_for_and_what_never_goes_into_a_search():
    for sid in ("sbir-review", "sbir-fill"):
        text = " ".join(json.loads((MODULE / "skills" / f"{sid}.json").read_text())["instructions"])
        assert "you have no web search" not in text
        for words in ("public words alone", "never the company's name, a person, a customer, a price or a rate", "words copied from a company document",
                      "evidence of what the company has done" if sid.endswith("fill") else "the only evidence of what the company has done",
                      "!science", "www.dodsbirsttr.mil", "comes back as failed", "With no web tools"):
            assert words in text, (sid, words)


# ---------------------------------------------------------------------------------------------- the review's addresses
def test_a_page_the_analyst_opened_stays_in_the_review_and_in_the_topics_rows_and_any_other_is_taken_out(team, monkeypatch):
    web_reader(team, monkeypatch, lambda parts: {**parts, "angle": f"{parts['angle']} Others hold awards ({AWARDS}).",
                                                 "missing": f"See https://made-up.example/a_b and [this](https://made-up.example/c) and {PAPER}.",
                                                 "matches": parts["matches"] + f" Also {AWARDS}."})
    asked, inner = [], team._lib.drafts.review_standin
    monkeypatch.setattr(team._lib.drafts, "review_standin", lambda ctx: asked.append(1) or inner(ctx))
    ref = reviewed_batch(team)
    assert stop(team, ref) == "to-keep" and len(asked) == 2                                          # told once, then taken as it is
    (e,) = team.db.events.find({"action": "item.answer_refused", "actor": AGENT})
    said = json.dumps(e["data"])
    assert "https://made-up.example/a_b, which the topics did not give and you did not open" in said and "matches is for the company's documents alone" in said
    text = words_of(team, ref)
    assert AWARDS in text and "made-up.example" not in text and PAPER not in text and "a source could not be confirmed" in text
    decide(team, "priya", ref, BATCH, "look", "keep")
    row = next(r for r in read(team, ref)["topics"] if r["topic_number"] == rated(team, ref)[0])
    assert AWARDS in row["angle"] and AWARDS not in row["matches"] and "[[" not in row["matches"]
    assert "made-up.example" not in json.dumps(read(team, ref)["topics"]) and "DOC-" in row["matches"]


def test_the_review_s_own_text_is_refused_an_address_it_did_not_open_and_may_name_one_it_did(team):
    company_documents(team)
    ref = opened(team)
    agent, iid = team.member(AGENT), item_for(team, run_of(team, ref, BATCH), "review")
    team.engine.claim(agent, iid)
    ctx = {"step": {"id": "review", "in_parts": {}}, "run": {"id": run_of(team, ref, BATCH)["id"], "record": ref}, "by": {"kind": "agent"}, "context": {}}

    def about(body):
        return [p for p in team.pack.guards["sbir-review"]({"title": "T", "body": body, "gaps": ""}, ctx, hub=team) if "https://" in p]
    assert about(f"See {AWARDS}.")                                                                  # not opened yet
    assert not team.engine.internet(agent, iid, "web_search", {"query": "reproducible workflows"})["error"]
    assert about(f"See {AWARDS}.")                                                                  # a search result is not a page it opened
    assert not team.engine.internet(agent, iid, "web_fetch", {"url": AWARDS})["error"]
    assert not about(f"See {AWARDS}.") and "nor a page you opened" in about(f"See {PAPER}.")[0]


# ---------------------------------------------------------------------------------------------- a submission's notes
def straight_to_the_fill(h):
    """No research areas: a submission made now goes past its deep research (test_sbir_dossier.py), to the fill."""
    settings_with(h, research_areas=[])


def comments_in(h, doc):
    held = read(h, doc)["file"]
    return filecomments.comments_in(h.db.get_file(held["blob"])[0], held["name"].rsplit(".", 1)[-1].lower())


def test_a_note_in_a_submission_may_name_a_page_the_analyst_opened_and_no_other_and_a_value_none(team, fake):   # noqa: F811
    straight_to_the_fill(team)
    ref = accepted(team, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    agent, iid = team.member(AGENT), item_for(team, run_of(team, ref, WF), "fill")
    team.engine.claim(agent, iid)
    view = team.engine.context(agent, iid)
    tags = view["context"]["provider:dms-next-to-fill"]["tags"]
    assert tags and view["lines_for"] == {"fields": tags}    # a local model gets a box for each, so that it leaves none out (#419)
    lines = [f"{t} | 2027-02-01" for t in tags]

    def answer(note, fields=None):
        return team.engine.complete(agent, iid, {"fields": fields or lines, "notes": [f"{tags[0]} | check | {note}"], "gaps": ""})

    def refused(*args):
        with pytest.raises(Exception) as got:
            answer(*args)
        return " ".join(got.value.problems)
    only = "a note may name only the address of a page you opened"
    assert only in refused(f"The figure is from {AWARDS}.")
    team.engine.internet(agent, iid, "web_search", {"query": "reproducible workflows"})
    team.engine.internet(agent, iid, "web_fetch", {"url": AWARDS})
    for words in (f"From {PAPER}.", f"From {AWARDS} and https://made-up.example/x.", f"From {AWARDS}?q=secret.", "From www.made-up.example."):
        assert only in refused(words), words
    assert "leave out web addresses" in refused("Fine.", [f"{tags[0]} | See {AWARDS}", *lines[1:]])
    answer(f"The figure is from {AWARDS}, read today.")
    # a line of its own in the file's comment: a cell left empty has its mark first in the same note (docs/dms.md)
    said = [line for d in package_docs(team, ref).values() for c in comments_in(team, d) for line in c["text"].split("\n")]
    assert [line for line in said if "http" in line] == [f"Please check: The figure is from {AWARDS}, read today."], said


def test_a_note_may_name_a_page_the_topic_s_research_brief_names(team):
    known = team._lib.fill._pages_named({"context": {"provider:sbir-kept-review": {"research": f"The need. The page ({AWARDS})."}}}, team)

    def problems(words):
        return team._lib.fill._note_problems([f"a | check | {words}"], ["a"], [], False, known)
    assert not problems(f"From {AWARDS}.") and problems(f"From {PAPER}.")


# ---------------------------------------------------------------------------------------------- work the agent never took
@pytest.mark.parametrize("step", list(STEPS))
def test_work_of_the_analyst_past_due_is_taken_over_and_finished_by_the_group_it_escalates_to_and_not_before(team, fake, step):   # noqa: F811
    if step == "fill":
        straight_to_the_fill(team)
        ref, who, stage = accepted(team, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"], "daniel", ()
    else:
        ref, who, stage = reviewed_batch(team) if step == "redo" else opened(team), "priya", ("to-keep", "to-keep-again")
        if step == "redo":
            decide(team, "priya", ref, BATCH, "look", "redraft", changes="Shorter.")
    person, iid = team.member(who), item_for(team, run_of(team, ref, STEPS[step]), step)
    with pytest.raises(Denied, match="is for agents only"):
        team.engine.claim(person, iid)
    team.engine.tick(team.engine.now() + timedelta(hours=3))
    team.engine.claim(person, iid)
    if step == "fill":
        tags = team.engine.context(person, iid)["context"]["provider:dms-next-to-fill"]["tags"]
        answer = {"fields": [f"{t} | 2027-02-01" for t in tags], "notes": [], "gaps": ""}
    else:
        answer = {"title": "By hand", "body": "Read by a person.", "assessments": [f"{r['topic_number']} | weak | no | By hand." for r in read(team, ref)["topics"]]}
    team.engine.complete(person, iid, answer)
    done = [e["data"]["step"] for e in team.db.events.find({"action": "item.completed", "actor": who, "run_id": run_of(team, ref, STEPS[step])["id"]})]
    assert done[-1] == step
    assert not stage or stop(team, ref) == stage[step == "redo"]
