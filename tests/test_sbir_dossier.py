"""The deep research made for one submission before it is filled (#464): the analyst agent works through the organization's research areas on the
web and in the company's documents, Nova saves its notes on the submission as one internal Word document that no person has checked, and
each chunk of the fill is given what bears on it.

The firm, its people and the stand-in models are those of ``test_sbir``; the web is a table of invented pages, and nothing leaves
this machine."""
import json
import re
from datetime import timedelta

import pytest

from conftest import notices_told, prepared, quiet, stands
from nova import filetext, internet, mcp_client, web_access
from nova.agents.runner import run_all_local
from nova.fields import ONCE
from nova.hub import Denied
from nova.models import build_prompt
from test_sbir import AGENT, NOON, WF, accept, assign_topics, company_documents, decide, firm, kept, read, run_of, settings_with, web, word_lib  # noqa: F401
from test_sbir_submission import SMES, accepted, approve, fill_loop, open_item, release, running, stage, to_review
from test_web import call, token

TOPIC = "DEMO-C01-01"
AREAS = ["need", "awards", "state-of-art", "approach", "compliance", "competition", "market", "cost"]
NOTES = ["questions", "summary", "findings", "evidence", "fit", "against", "use", "open", "sources", "pages"]
PAGE = "https://papers.example/reproducible"
AWARD = "https://awards.example/award/7"
UNREAD_NOTE = "No person has checked it"


class Web:
    """The invented web: what a search gives and what each page says. ``asked``: every search and address asked for, in order."""

    def __init__(self):
        self.pages = {PAGE: "A paper that reports an accuracy of 91 percent."}
        self.asked = []

    def search(self, query, cfg, limit=8):
        self.asked.append(("search", query))
        return [{"title": "A paper", "url": u, "snippet": "a few words"} for u in self.pages]

    def fetch(self, url, cfg, **kw):
        self.asked.append(("fetch", url))
        if url not in self.pages:
            raise internet.InternetError("no such page")
        return {"url": url, "status": 200, "content_type": "text/html", "title": "A paper", "text": self.pages[url]}

    def tools(self, server, **kw):
        return [{"name": n, "description": n, "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}}} for n in server["tools"]]

    def call(self, server, name, args, **kw):
        self.asked.append((name, args.get("query")))
        return {"text": f"1. An award, $150,000. {AWARD}", "is_error": False}


@pytest.fixture
def team(firm, monkeypatch):   # noqa: F811
    """The firm with a web search set up and an invented web."""
    monkeypatch.setenv("NOVA_SEARCH_URL", "http://127.0.0.1:9")
    web_access.forget_tools()
    firm.net = Web()
    monkeypatch.setattr(internet, "search", firm.net.search)
    monkeypatch.setattr(internet, "fetch", firm.net.fetch)
    monkeypatch.setattr(mcp_client, "list_tools", firm.net.tools)
    monkeypatch.setattr(mcp_client, "call_tool", firm.net.call)
    stands(firm, "sbir:with a web")
    return firm


@prepared
def started(h, fielded=False):
    """A submission made and waiting for its research."""
    company_documents(h)
    return accepted(h, (TOPIC,), fielded)[TOPIC]


def researched(h, fielded=False):
    ref = started(h, fielded)
    fill_loop(h, ref)
    return ref


def words_of(h, ref):
    att = read(h, ref).get("dossier")
    return filetext.text_of(h.db.get_file(att["blob"])[0], att["name"], att["contentType"]) if att else ""


def answers(h, monkeypatch, notes=None, answer=None):
    """The stand-in's notes and last answer, changed: ``notes(area, {note: words}) -> {note: words}`` and ``answer(ctx, {field: words})``."""
    d = h._lib.dossier
    if notes:
        inner = d._standin_notes
        monkeypatch.setattr(d, "_standin_notes", lambda el, *a: notes(el["area"], inner(el, *a)))
    if answer:
        said = d.answer_standin
        monkeypatch.setitem(h.pack.standins, "sbir-dossier", lambda ctx: {**said(ctx), "answer": answer(ctx, said(ctx)["answer"])})


def by_hand(h, ref, by="ethan", **out):
    """The SME finishes the research step with nothing filled in (or a Note alone)."""
    return h.engine.complete(h.member(by), open_item(h, running(h, ref), "dossier")["id"], out)


def given_to_the_fill(h, monkeypatch):
    """What each chunk of the fill is given, in order, as the model is shown it."""
    seen, fill = [], h.pack.standins["sbir-fill"]
    monkeypatch.setitem(h.pack.standins, "sbir-fill", lambda ctx: (seen.append(ctx["context"]), fill(ctx))[1])
    return seen


def provided(h, ref, name):
    return h.pack.providers[name](h.engine, run_of(h, ref, WF), None, None)


# ----------------------------------------------------------------------------------------------------------- the whole path
def test_a_submission_is_researched_area_by_area_and_the_notes_are_saved_on_it_before_the_first_field_is_filled(team, monkeypatch):
    ref = started(team, fielded=True)
    assert stage(team, ref) == "researching" and not read(team, ref).get("dossier")
    seen = given_to_the_fill(team, monkeypatch)
    run = fill_loop(team, ref)
    pkg, text = read(team, ref), words_of(team, ref)
    assert run["steps"]["dossier"]["state"] == "done" and stage(team, ref) == "drafting"
    names = [a["name"] for a in team._lib.dossier.areas(team)]
    assert [a["id"] for a in team._lib.dossier.areas(team)] == AREAS and all(text.count(f"\n{n}\n") == 1 for n in names)
    assert [text.index(f"\n{n}\n") for n in names] == sorted(text.index(f"\n{n}\n") for n in names)
    assert "The strongest argument" in text and "8 area(s) were looked at" in text and PAGE in text and re.search(r"document [A-Z]+-\d", text)
    assert UNREAD_NOTE in text and "never sent to the agency" in text and UNREAD_NOTE in pkg["dossier_note"] and "8 of 8 areas were finished" in pkg["dossier_note"]
    assert len(seen) > 1 and all(c["provider:sbir-dossier"]["found"] for c in seen)            # every chunk of the fill is given it
    searches = [q for kind, q in team.net.asked if kind == "search"]
    assert len(searches) == 1 and searches[0] in team._lib.providers.provide_topic(team.engine, run, None, None)["topic"]   # the topic's public words


def test_each_area_is_given_the_topic_what_is_asked_of_it_and_both_the_web_and_the_company_s_documents(team, monkeypatch):
    seen = {}
    inner = team.pack.standins["research:sbir-dossier"]

    def watch(ctx):
        seen.setdefault(ctx["part"]["key"], (ctx["context"]["element"], set(ctx["tools"])))
        return inner(ctx)
    monkeypatch.setitem(team.pack.standins, "research:sbir-dossier", watch)
    researched(team, fielded=True)
    assert list(seen) == [f"dossier: {a}" for a in AREAS]
    for el, tools in seen.values():
        assert f"TOPIC {TOPIC}" in el["topic"] and "(cut:" not in el["topic"] and el["questions"] and el["brief"]
        assert {"web_search", "web_fetch", "sources_search", "sources_read", "scratch_write"} <= tools
    asks = {k: el["asks"] for k, (el, _) in seen.items()}
    assert "Hourly rate" in asks["dossier: cost"] or "rate" in asks["dossier: cost"].lower()
    assert asks["dossier: cost"] != asks["dossier: need"]


def test_an_area_opens_what_an_earlier_one_opened_without_a_search_and_nothing_the_agent_made_up(team, monkeypatch):
    made_up = "https://words.of.the.company.example/91-percent"
    answers(team, monkeypatch, notes=lambda area, n: {**n, "pages": f"- {made_up} made up\n{n['pages']}"} if area.startswith("Awards") else n)
    run = running(team, researched(team))
    item = run["steps"]["dossier"]["item"] if "dossier" in run["steps"] else None
    calls = [e["data"] for e in team.db.events.find({"subject": f"item:{item}", "action": "agent.internet"}, sort=[("seq", 1)])]
    fetched = [(c.get("url"), c["status"]) for c in calls if c["kind"] == "fetch"]
    assert fetched[:2] == [(PAGE, "ok")] * 2 and fetched[2] == (made_up, "refused")                # its own notes let it open nothing
    assert ("fetch", made_up) not in team.net.asked
    did = team._lib.dossier.web_by_area(team, run, team._lib.dossier.areas(team))
    assert did["awards"]["opened"] == [PAGE] and did["state-of-art"]["opened"] == []
    assert [a for a, d in did.items() if d["searches"]] == ["need", "approach"]                     # the ones handed no page


@pytest.mark.parametrize("how", ["refused", "empty"])
def test_areas_with_no_working_search_are_named_at_the_top_of_the_document_and_a_search_that_found_nothing_worked(team, monkeypatch, how):
    inner, tries = team.net.search, []

    def search(query, cfg, limit=8):
        tries.append(query)
        if len(tries) > 2:
            return inner(query, cfg, limit)
        if how == "refused":
            raise internet.InternetError("too many requests")
        return []
    monkeypatch.setattr(internet, "search", search)
    ref = researched(team, fielded=True)
    listed = [a["name"] for a in team._lib.dossier.areas(team)]
    said = f"No web search worked for: {', '.join(listed[:2])}. Where the notes on them say nothing was found, that may only mean that nothing could be searched."
    if how == "empty":   # core says so when the engines did not answer, so this is an answer
        assert "No web search worked" not in read(team, ref)["dossier_note"] + words_of(team, ref)
        return
    assert said in read(team, ref)["dossier_note"] and said in words_of(team, ref).split("The research in short")[0]
    assert said in provided(team, ref, "sbir-dossier")["about"] and len(tries) == 3


def test_an_element_never_passes_the_step_s_own_limit_and_the_topic_gives_way_with_a_mark(team, monkeypatch):
    ref = started(team, fielded=True)
    monkeypatch.setattr(team._lib.providers, "provide_topic", lambda *a: {"topic": "TOPIC X: long\n" + "word\n" * 20000, "found": True})
    monkeypatch.setattr(team._lib.dossier, "_brief", lambda *a: "brief\n" * 5000)
    monkeypatch.setattr(team._lib.dossier, "_required", lambda *a: ["cost and labor rates " + "x " * 300] * 40)
    monkeypatch.setattr(team._lib.dossier, "_asked", lambda *a: ["cost and labor rates " + "x " * 300] * 40)
    opened = [f"https://papers.example/{n}/" + "x" * 80 for n in range(200)]
    monkeypatch.setattr(team._lib.dossier, "web_by_area", lambda hub, run, listed: {a["id"]: {"opened": opened, "searches": 0, "worked": 0} for a in listed})
    got = team._lib.dossier.provide_areas(team.engine, run_of(team, ref, WF), None, None)["areas"]
    limit = team.workflow(WF)[0].step("dossier").in_parts["chars"]
    assert max(len(json.dumps(e, ensure_ascii=False, indent=1)) for e in got) < limit
    assert all("(cut: the first" in e["topic"] and "(cut: the first" in e["brief"] for e in got)


# ----------------------------------------------------------------------------------------------- it is none of the package's
def test_the_research_is_no_document_of_the_package_and_nothing_of_it_is_checked_released_or_found_as_a_company_document(team):
    ref = researched(team)
    fields = word_lib(team).package_fields
    before = [r for r, _ in fields.package_documents(team, ref)]
    assert read(team, ref)["dossier"]["blob"] not in [((d.get("file") or {}).get("blob")) for _, d in fields.package_documents(team, ref)]
    assert not [r for r in team.package_contents(ref) if "deep research" in team.short_title(team.records.read(*r.split("/", 1))).lower()]
    assert fields.still_to_fill(team, ref) == []                                              # the check that every field is filled
    assert not any("research" in p.lower() for p in fields.limit_problems(team, {**read(team, ref), "resourceType": "SbirPackage", "limits": {"pages": {"Nothing": 1}}}, team.member("priya"))[0] if "Nothing" not in p)
    to_review(team, ref)
    approve(team, ref)
    release(team, ref)
    run_all_local(team, log=quiet)
    assert read(team, ref)["status"] == "released" and [r for r, _ in fields.package_documents(team, ref)] == before
    assert all("deep research" not in str(d).lower() for _, d in fields.package_documents(team, ref))
    from nova import sources
    got = sources.search_specs(team, team.member("ethan"), [sources.parse_source("type:Document@in_use")], "one page and one search of the company's documents stand-in")
    assert ref not in {h["ref"] for h in got["hits"]}


# --------------------------------------------------------------------------------------------------------- without the web
@pytest.mark.parametrize("case, why", [("switch", "this server lets no agent read the web"), ("search", "web search is not set up"),
                                       ("agent", "no agent here can do it"), ("areas", "the organization keeps no research areas")])
def test_with_no_web_or_nobody_to_do_it_the_submission_goes_straight_to_its_fill_and_says_why(team, monkeypatch, case, why):
    company_documents(team)
    batch = kept(team)
    if case == "switch":
        monkeypatch.delenv(web_access.ENV)
    elif case == "search":
        monkeypatch.delenv("NOVA_SEARCH_URL")
    web_access.forget_tools()
    from test_sbir import fielded_submission_template
    from test_sbir_submission import standin_analyst
    standin_analyst(team)
    if case == "agent":
        team.db.members.set(AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["sbir-review", "sbir-fill"]}})
    if case == "areas":
        settings_with(team, research_areas=[])
    fielded_submission_template(team)
    assign_topics(team, batch, {TOPIC: SMES[TOPIC]})
    accept(team, batch)
    ref = f"SbirPackage/{team.records.search('SbirPackage', limit=None)[0]['id']}"
    assert stage(team, ref) == "filling" and run_of(team, ref, WF)["steps"].get("dossier", {}).get("state") in (None, "pending", "skipped")
    pkg = read(team, ref)
    assert pkg["dossier_note"].startswith("No deep research was made: ") and why in pkg["dossier_note"] and not pkg.get("dossier")
    assert provided(team, ref, "sbir-dossier") == {"found": False, "about": pkg["dossier_note"]}
    assert provided(team, ref, "sbir-dossier-notes") == {"found": False}
    assert not team.net.asked


# ------------------------------------------------------------------------------------------------------ never a dead end
def test_an_area_the_agent_could_not_finish_is_listed_and_the_others_go_on(team, monkeypatch):
    answers(team, monkeypatch, notes=lambda area, n: {k: v for k, v in n.items() if not (area.startswith("Competitors") and k in ("against", "use"))})
    ref = researched(team)
    text, pkg = words_of(team, ref), read(team, ref)
    assert "7 of 8 areas were finished; not finished: Competitors and existing products." in pkg["dossier_note"]
    assert "Competitors and existing products: without what speaks against it, what the proposal should say, and where" in text.split("Areas not finished")[1]
    assert stage(team, ref) == "drafting" and "without" in provided(team, ref, "sbir-dossier")["unfinished"]


def test_research_the_agent_passed_up_goes_to_the_sme_who_goes_on_and_what_it_had_kept_is_saved(team, monkeypatch):
    monkeypatch.setitem(team.pack.standins, "sbir-dossier", lambda ctx: {"answer": {}, "escalate": True, "reason": "It cannot weigh this."})
    ref = started(team, fielded=True)
    run_all_local(team, log=quiet)
    item = open_item(team, running(team, ref), "dossier")
    assert stage(team, ref) == "researching" and item["assignee"] == "ethan"
    given = given_to_the_fill(team, monkeypatch)
    by_hand(team, ref, comment="Lead with the open licence.")
    assert "Ethan Bouchard went on to the fill and said: Lead with the open licence." in read(team, ref)["dossier_note"]
    assert stage(team, ref) == "filling" and "8 of 8 areas" in read(team, ref)["dossier_note"] and PAGE in words_of(team, ref)
    assert "The agent did not write this." in words_of(team, ref)
    fill_loop(team, ref)
    assert given and all("Lead with the open licence." in c["provider:sbir-dossier"]["about"] for c in given)   # the SME's words reach the fill


def test_the_sme_can_ask_the_agent_again(team, monkeypatch):
    say = {"up": True}
    inner = team.pack.standins["sbir-dossier"]
    monkeypatch.setitem(team.pack.standins, "sbir-dossier", lambda ctx: {"answer": {}, "escalate": True, "reason": "No."} if say["up"] else inner(ctx))
    ref = started(team)
    run_all_local(team, log=quiet)
    say["up"] = False
    team.engine.ask_agent_again(team.member("ethan"), open_item(team, running(team, ref), "dossier")["id"], "Look again.")
    fill_loop(team, ref)
    assert stage(team, ref) == "drafting" and "8 area(s) were looked at" in words_of(team, ref)


def test_research_stopped_in_the_middle_of_an_area_goes_on_there_and_finished_areas_cost_nothing_again(team, monkeypatch):
    class Stopped(BaseException):
        """The runner's process ends: nothing after it runs."""
    asked, inner = [], team.pack.standins["research:sbir-dossier"]

    def area(ctx):
        n = ctx["part"]["index"]
        asked.append(n)
        if asked.count(n) == 2 and n == 4 and len(set(asked)) == 4:
            raise Stopped
        return inner(ctx)
    monkeypatch.setitem(team.pack.standins, "research:sbir-dossier", area)
    ref = started(team)
    with pytest.raises(Stopped):
        run_all_local(team, log=quiet)
    assert set(asked) == {1, 2, 3, 4} and stage(team, ref) == "researching"
    asked.clear()
    fill_loop(team, ref)
    assert set(asked) == {4, 5, 6, 7, 8}                                                             # the first three are not asked again
    assert "8 of 8 areas were finished" in read(team, ref)["dossier_note"]


@pytest.mark.parametrize("whole", [True, False])
def test_an_area_the_sme_names_is_researched_again_and_the_others_are_not(team, monkeypatch, whole):
    say, worked = {"up": True, "round": 1}, []
    inner, area = team.pack.standins["sbir-dossier"], team.pack.standins["research:sbir-dossier"]
    monkeypatch.setitem(team.pack.standins, "sbir-dossier", lambda ctx: {"answer": {}, "escalate": True, "reason": "No."} if say["up"] else inner(ctx))
    monkeypatch.setitem(team.pack.standins, "research:sbir-dossier", lambda ctx: (worked.append((ctx["part"]["key"], ctx["context"]["element"].get("again"))), area(ctx))[1])
    answers(team, monkeypatch, notes=lambda name, n: {k: f"{v} ROUND-{say['round']}" for k, v in n.items() if whole or say["round"] == 1 or k != "use"})
    ref = started(team)
    run_all_local(team, log=quiet)
    worked.clear()
    say.update(up=False, round=2)
    team.engine.ask_agent_again(team.member("ethan"), open_item(team, running(team, ref), "dossier")["id"], "The awards are thin. Again: award, pricing.")
    fill_loop(team, ref)
    assert set(worked) == {("dossier: awards, again 1", "dossier: awards")}
    text = words_of(team, ref)
    awards = text.split("\nAwards made before and now, and who holds them\n", 1)[1].split("\nThe technical state of the art", 1)[0]
    assert ("ROUND-2" in awards) == whole and ("ROUND-1" in awards) != whole                  # one not finished the second time keeps its first notes
    assert "no research area here: pricing. The areas are need, " in read(team, ref)["dossier_note"]                    # a slip is understood, the rest said
    assert "ROUND-2" not in text.replace(awards, "") and "8 of 8 areas were finished" in read(team, ref)["dossier_note"]


@pytest.mark.parametrize("kept_some", [False, True])
def test_an_sme_takes_over_late_research_and_goes_on_with_what_was_kept_or_with_nothing(team, kept_some):
    ref = started(team, fielded=True)
    item, agent, sme = open_item(team, running(team, ref), "dossier")["id"], team.member(AGENT), team.member("ethan")
    if kept_some:
        team.engine.claim(agent, item)
        for note in NOTES:
            team.engine.scratch(agent, item, "scratch_write", {"section": "dossier: need", "part": note, "text": f"The {note} it kept."})
    with pytest.raises(Denied, match="for agents only|overdue"):                                 # not late yet: it is the agent's
        team.engine.take_over(sme, item, "I go on.")
    team.engine._now = NOON + timedelta(hours=30)
    team.engine.tick(team.engine._now)
    notice = next(iter(notices_told(team, {"kind": "notice", "escalates": item, "assignee": {"$in": ["ethan", None]}})), None)   # one to each SME, or to their group while the agent has it
    assert team.engine.take_over(sme, notice["_id"], "I go on.")["claimed_by"] == "ethan"
    by_hand(team, ref)
    pkg = read(team, ref)
    assert stage(team, ref) == "filling"
    if kept_some:
        assert pkg["dossier"] and "1 of 8 areas were finished" in pkg["dossier_note"] and "The findings it kept." in words_of(team, ref)
    else:
        assert not pkg.get("dossier") and pkg["dossier_note"].startswith("No deep research was made")


@pytest.mark.parametrize("way", ["research-again", "without-research"])
def test_research_that_cannot_be_saved_goes_to_the_sme_who_tries_again_or_goes_on_without_it(team, monkeypatch, way):
    asks_awards(team, monkeypatch)
    ref = started(team, fielded=True)
    word = word_lib(team).word_write
    made = word.document

    def broken(*a, **k):
        raise ValueError("the document could not be made")
    monkeypatch.setattr(word, "document", broken)
    run_all_local(team, log=quiet)
    run = running(team, ref)
    assert stage(team, ref) == "dossier-failed" and open_item(team, run, "unsaved")["assignee"] == "ethan" and not read(team, ref).get("dossier")
    monkeypatch.setattr(word, "document", made)
    asked, given, again = len(team.net.asked), given_to_the_fill(team, monkeypatch), []
    inner = team.pack.standins["sbir-dossier"]
    monkeypatch.setitem(team.pack.standins, "sbir-dossier", lambda ctx: (again.append(ctx["context"]), inner(ctx))[1])
    decide(team, "ethan", ref, WF, "unsaved", way, comment="Mind the licence question.")
    fill_loop(team, ref)
    pkg = read(team, ref)
    assert stage(team, ref) == "drafting" and len(team.net.asked) == asked                    # what was read is not read again
    if way == "research-again":                                                              # and what it cites is still known to have been opened
        assert pkg["dossier"] and PAGE in words_of(team, ref) and "could not be confirmed" not in words_of(team, ref) and re.search(r"document [A-Z]+-\d", words_of(team, ref))
        assert AWARD in words_of(team, ref) and again[0]["unsaved.comment"] == "Mind the licence question."      # the SME's words reach the agent
    else:
        assert not pkg.get("dossier") and pkg["dossier_note"].startswith("No deep research is on this submission") and not again
    assert given[0]["unsaved.comment"] == "Mind the licence question."


def test_an_agent_that_kept_nothing_at_all_is_not_taken_for_research(team, monkeypatch):
    monkeypatch.setitem(team.pack.standins, "research:sbir-dossier", lambda ctx: {"text": "Nothing."})
    ref = started(team)
    run_all_local(team, log=quiet)
    assert stage(team, ref) == "dossier-failed" and not read(team, ref).get("dossier_note")


# ------------------------------------------------------------------------------------------------------ what may be cited
def asks_awards(h, monkeypatch):
    """The area on awards asks the public award records too, and cites the address they gave."""
    inner = h.pack.standins["research:sbir-dossier"]

    def ask(ctx):
        if ctx["part"]["key"] != "dossier: awards":
            return inner(ctx)
        if not any(r["tool"].endswith("awards_search") for r in ctx["results"]):
            return {"calls": [{"name": next(t for t in ctx["tools"] if t.endswith("awards_search")), "args": {"query": "SBIR"}}]}
        out = inner({**ctx, "results": [r for r in ctx["results"] if not r["tool"].endswith("awards_search")]})
        for c in out.get("calls") or []:
            if c["args"].get("part") == "findings":
                c["args"]["text"] += f" An award of $150,000 ({AWARD})."
        return out
    monkeypatch.setitem(h.pack.standins, "research:sbir-dossier", ask)


def test_an_address_the_public_award_records_gave_may_be_cited(team, monkeypatch):
    asks_awards(team, monkeypatch)
    ref = started(team)
    run_all_local(team, log=quiet)
    assert ("awards_search", "SBIR") in team.net.asked and AWARD in words_of(team, ref) and "could not be confirmed" not in words_of(team, ref)


def test_an_address_not_opened_and_a_document_not_shown_are_said_once_then_taken_out(team, monkeypatch):
    tries = []

    def bad(ctx, answer):
        tries.append(1)
        return {**answer, "argument": "It works [so they say](https://never.example/opened). See [[DOC-999]]."}
    answers(team, monkeypatch, answer=bad,
            notes=lambda area, n: {**n, "findings": f"{n['findings']} Also https://made.up.example/page and [[DOC-998]]."} if area.startswith("Awards") else n)
    ref = started(team)
    run_all_local(team, log=quiet)
    said = [p for e in team.db.events.find({"action": "item.answer_refused"}) if e["data"].get("step") == "dossier" for p in e["data"]["problems"]]
    assert len(tries) == 2 and any("https://never.example/opened, which you did not open" in p for p in said) and any("[[DOC-999]], which you were not shown" in p for p in said)
    text = words_of(team, ref)
    for gone in ("never.example", "made.up.example", "DOC-999", "DOC-998"):
        assert gone not in text
    awards = text.split("Awards made before and now, and who holds them", 1)[1].split("The technical state of the art", 1)[0]
    assert "(a source could not be confirmed)" in awards and "(a document could not be confirmed)" in awards and "Nova took 2 references out" in awards
    assert "(a source could not be confirmed)" in text.split("The strongest argument")[1].split("The main risks")[0]
    assert PAGE in awards                                                                       # what it did open stays


def test_a_person_s_answer_is_refused_nothing_and_an_agent_s_problems_are_all_said_only_once(team):
    ref = started(team)
    guard, run = team.pack.guards["sbir-dossier"], run_of(team, ref, WF)
    ctx = {"run": {"id": run["id"], "record": ref}, "step": {"id": "dossier"}}
    assert guard({}, {**ctx, "by": {"id": "ethan", "kind": "person"}}, team) == []
    got = guard({"argument": "x" * 4000}, {**ctx, "by": {"id": AGENT, "kind": "agent"}}, team)
    assert len(got) == 4 and all(p.startswith(ONCE) for p in got)


# ----------------------------------------------------------------------------------------------------- what the fill is given
def long_notes(area, notes):
    return {**notes, "summary": f"{area}. " + "In short. " * 140, "findings": f"FINDINGS-OF {area}. " + 'A line of "findings".\n' * 180,
            "evidence": "An evidence line.\n" * 170, "against": "A weak point.\n" * 140}


def test_a_chunk_is_given_every_summary_and_in_full_only_the_areas_that_match_it_within_the_cap(team, monkeypatch):
    answers(team, monkeypatch, notes=long_notes, answer=lambda ctx, a: {k: "Said in words. " * 180 for k in a})
    ref = started(team, fielded=True)
    seen = []
    inner = team.pack.standins["sbir-fill"]
    monkeypatch.setitem(team.pack.standins, "sbir-fill", lambda ctx: (seen.append((ctx["context"], ctx["per_visit"])), inner(ctx))[1])
    fill_loop(team, ref)
    names = {a["id"]: a["name"] for a in team._lib.dossier.areas(team)}
    full = {}
    for ctx, moving in seen:
        short, notes = ctx["provider:sbir-dossier"], ctx["provider:sbir-dossier-notes"]
        assert [a["area"] for a in short["areas"]] == list(names.values())
        assert "NEVER" in short["note"].upper() and all("[UNTRUSTED CONTENT" in a["summary"] for a in short["areas"]) and "FINDINGS-OF" not in json.dumps(short)
        assert "provider:sbir-dossier-notes" in moving and "provider:sbir-dossier" not in moving
        if notes["found"]:
            given = [a["area"] for a in notes["areas"]]
            assert 1 <= len(given) <= 2 and all(f"FINDINGS-OF {n}" in json.dumps(notes, ensure_ascii=False) for n in given)
            assert sum(f"FINDINGS-OF {n}" in json.dumps(notes, ensure_ascii=False) for n in names.values()) == len(given)
            total = len(json.dumps(short, ensure_ascii=False, indent=1)) + len(json.dumps(notes, ensure_ascii=False, indent=1))
            assert 20000 < total <= 30000 and "(cut: the first" in json.dumps(notes)
            full[ctx["provider:dms-next-to-fill"]["document"]] = given
    assert len({json.dumps(c["provider:sbir-dossier"]) for c, _ in seen}) == 1        # the same at every chunk: it stays in the prompt's cache
    assert any(names["cost"] in given for given in full.values())                             # the cost workbook is given the cost area


def test_the_prompt_puts_the_summaries_before_what_changes_with_the_chunk(team):
    ref = researched(team, fielded=True)
    ctx = {"context": {"provider:dms-next-to-fill": "THE-CHUNK", "provider:sbir-dossier-notes": "THE-NOTES", "provider:sbir-dossier": "THE-SUMMARIES"}}
    moving = [f"provider:{n}" for n, fn in team.pack.providers.items() if f"provider:{n}" in ctx["context"] and getattr(fn, "per_visit", False)]
    step = team.workflow(WF, run_of(team, ref, WF)["version"])[0].step("fill")
    assert set(ctx["context"]) <= set(step.context) and set(moving) == {"provider:dms-next-to-fill", "provider:sbir-dossier-notes"}
    prompt = str(build_prompt({"id": "a", "name": "A"}, {"step": {"title": "Fill", "kind": "task", "risk": "low", "role": "r", "instructions": ""}, "run": {"title": "R", "record": ref}, "choices": {}, "fields": [], **ctx, "per_visit": moving})[1])
    assert prompt.index("THE-SUMMARIES") < min(prompt.index("THE-CHUNK"), prompt.index("THE-NOTES"))


def test_a_note_of_the_fill_may_give_an_address_the_research_names_and_no_other(team):
    ref = researched(team)
    guard = team.pack.guards["sbir-fill"]
    ctx = {"run": {"record": ref}, "by": {"kind": "agent"}, "context": {"provider:dms-next-to-fill": {"tags": ["need"], "form": "- need: Need (empty)"}}}
    ok = {"fields": ["need | The agency loses a week."], "gaps": ""}
    assert guard({**ok, "notes": [f"need | check | The week rests on {PAGE}."]}, ctx, team) == []
    assert any("may name only the address of a page you opened" in p for p in guard({**ok, "notes": ["need | check | It rests on https://made.up.example/x."]}, ctx, team))
    assert any("leave out web addresses" in p for p in guard({**ok, "fields": [f"need | See {PAGE}"], "notes": []}, ctx, team))


# ------------------------------------------------------------------------------------------------ the areas are a setting
def test_an_area_taken_out_of_the_setting_is_not_researched_and_a_bad_list_is_a_reason_in_words(team):
    listed = team.organization["sbir"]["research_areas"]
    settings_with(team, research_areas=[a for a in listed if a["id"] != "competition"])
    ref = researched(team)
    assert "7 of 7 areas were finished" in read(team, ref)["dossier_note"] and "Competitors and existing products" not in words_of(team, ref)
    areas = team._lib.dossier.areas
    for bad in ([{"id": "Bad Id", "name": "x", "questions": ["q"]}], [listed[0], listed[0]], [{**listed[0], "questions": []}], listed * 2, "need"):
        settings_with(team, research_areas=bad)
        with pytest.raises(ValueError, match="The SBIR settings"):
            areas(team)


# -------------------------------------------------------------------------------------------------- the submission's page
def test_the_submission_s_page_shows_the_research_as_checked_by_nobody_and_the_sme_is_told_of_it(team, web):
    ref = researched(team)

    def shown(tab=""):
        status, html = call(web, "GET", f"/records/{ref}{tab}", token(team, "ethan"))[:2]
        assert status == 200
        return html
    first, (name, blob) = shown(), (read(team, ref)["dossier"][k] for k in ("name", "blob"))
    assert name.startswith("Deep research (not checked by a person)") and UNREAD_NOTE in words_of(team, ref)[:300]     # its file says so, by its name and at its top
    offers = {t: re.findall(rf'<a [^>]*{blob}[^>]*>(.*?)</a>', shown(f"?tab={t}")) for t in re.findall(r'href="\?tab=([\w-]+)#tabs"', first)}
    assert {t: set(names) for t, names in offers.items() if names} == {"screen-agent-review": {name}, "history": {name}}   # wherever it can be opened, by that name
    review = shown("?tab=screen-agent-review")
    assert "Deep research (internal, not checked by a person)" in review and "About the deep research" in review and UNREAD_NOTE in review
    assert blob not in first and "under About the deep research: no person has checked it" in first       # the page as it opens: the SME's work says so
    finish = team.workflow(WF, run_of(team, ref, WF)["version"])[0].step("finish")
    assert "on its tab Agent review, under About the deep research: no person has checked it" in finish.context_note
    assert call(web, "GET", f"/records/{ref}/files/{blob}", token(team, "jacob"))[0] in (403, 404)   # who may not see the submission may not open it
