"""The web research between the lead keeping a month's review and assigning its topics (#464): the researcher agent looks up on the web the
topics the review rated strong or possible, Nova adds what it found to the end of the batch's Word document, and each topic's
submission is given its own topic's part as outside evidence.

The researcher reads the open web, so the rule tested first is that nothing of the company's or the analyst's reaches it, by any way
it has of reading Nova. Marked words are planted in the company's documents, the analyst's notes, the review and the lead's own words,
and everything the researcher is given is searched for them. The firm, the people and the stand-in models are those of
``test_sbir``; the web is a table of invented pages, and nothing leaves this machine."""

import itertools
import json
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from conftest import item_for, prepared, private, private_to, quiet, stands
from nova import drawing_agent, filetext, internet, keep, mcp, scratch, web_access
from nova.agents.runner import run_all_local
from nova.hub import Denied, Invalid
from nova.models import ModelGateway
from nova.web.server import App
from builders import sbir_own
from test_sbir import (AGENT, assign_topics, company_documents, decide, drop_downs, edit_file, file_of, firm, history_comments, note_of,  # noqa: F401
                                 opened, read, release, run_of, settings_with, space_page, stop, submission, table_rows, word, words_of, write_doc)

BATCH = "sbir-batch"
BOT = "sbir-researcher"
NOTES = ["questions", "need", "prior_awards", "state_of_art", "customer", "risks", "open", "sources"]
# words that must never reach the researcher, each planted in a place of its own
COMPANY, ANALYST, LEAD, KEYWORD = "zebrawood-company-7731", "zebrawood-analyst-4482", "zebrawood-lead-9035", "zebrawood-keyword-2216"
MARK = "zebrawood"
SECRET = (COMPANY, ANALYST, LEAD, KEYWORD)
AWARDS = "https://awards.example/sbir/list"
PAPER = "https://papers.example/a_b_c/reproducible-(2026)"


class Web:
    """The invented web: what a search gives and what each page says. ``asked``: every search and address asked for, in order."""

    def __init__(self):
        self.pages = {AWARDS: "Awards for work like this. See https://papers.example/linked for more.", PAPER: "A paper."}
        self.hits = [AWARDS, PAPER]
        self.asked, self.really = [], internet.search

    def search(self, query, cfg, limit=8):
        self.asked.append(("search", query))
        return [{"title": f"Result {n}", "url": u, "snippet": "a few words"} for n, u in enumerate(self.hits, 1)]

    def fetch(self, url, cfg, **kw):
        self.asked.append(("fetch", url))
        if url not in self.pages:
            raise internet.InternetError("no such page")
        return {"url": url, "status": 200, "content_type": "text/html", "title": "A page", "text": self.pages[url]}


def add_researcher(h):
    """The organization's researcher, as the first owner's install makes it, on the stand-in model."""
    m = next(m for m in h.pack.members if m["id"] == BOT)
    h._create_member({"id": f"pack:{h.pack.id}", "kind": "installer"}, {**m, "sponsor": "sophie"})
    h.db.members.set(BOT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["sbir-research"]}})
    return h.member(BOT)


@pytest.fixture
def team(firm, monkeypatch):   # noqa: F811
    """The firm with its researcher and an invented web. The space lists the groups the module gives a space it makes."""
    monkeypatch.setenv("NOVA_SEARCH_URL", "http://127.0.0.1:9")
    web_access.forget_tools()
    firm.web = Web()
    monkeypatch.setattr(internet, "search", firm.web.search)
    monkeypatch.setattr(internet, "fetch", firm.web.fetch)
    add_researcher(firm)
    private(firm, space_page(firm), [], firm._lib.config.WORK_ROLES)
    if sbir_own.ON:   # the own way's spaces take the limit of the one a person made (SBIR): it holds what the work's space holds
        private(firm, space_page(firm, "SBIR"), [], firm._lib.config.WORK_ROLES)
    stands(firm, "sbir:with a researcher")
    return firm


def marked(h, monkeypatch):
    """Marked words in everything the researcher may not see: a company document, every note of the analyst's, its review and its
    headline, the lead's request for another draft and the words the organization follows."""
    company_documents(h)
    release(h, write_doc(h, "priya", f"Past work ({COMPANY})", f"We built an open-source python tool for sensor data. {COMPANY}."), "priya", "ethan")
    settings_with(h, keywords=["open-source", "python", "machine learning", "cloud", "scientific", "sensor", "software", KEYWORD])
    drafts = h._lib.drafts
    parts, answer = drafts._scripted_parts, drafts.review_standin
    monkeypatch.setattr(drafts, "_scripted_parts", lambda t, d: {n: x if n in ("fit", "recommend") else f"{x} {ANALYST}" for n, x in parts(t, d).items()})

    def said(ctx):
        out = answer(ctx)
        return {**out, "answer": {n: f"{x} {ANALYST}" for n, x in out["answer"].items()}}
    monkeypatch.setattr(drafts, "review_standin", said)


def agents(h, only=None):
    """Every agent works until there is nothing left for one (or only the ones named)."""
    run_all_local(h, log=quiet, **({"only": only} if only else {}))


@prepared
def drafted(h, again=False):
    """A batch whose review (the second, with ``again``) waits for the lead."""
    company_documents(h)
    ref = opened(h)
    agents(h)
    if again:
        decide(h, "priya", ref, BATCH, "look", "redraft", changes=f"Shorter. {LEAD}")
        agents(h)
    assert not h.web.asked   # (a copy of this step cannot say what was asked while it was made)
    return ref


@prepared
def to_research(h, again=False):
    """A batch whose kept review sent it to its research: the work is open and nobody has it."""
    ref = drafted(h, again)
    decide(h, "priya", ref, BATCH, "look-again" if again else "look", "keep-again" if again else "keep", comment=f"Fine. {LEAD}")
    assert stop(h, ref) == "researching"
    assert not h.web.asked   # (as above)
    return ref


def researched(h):
    ref = to_research(h)
    agents(h)
    assert stop(h, ref) == "under-review"
    return ref


def rated(h, ref):
    """The topics the kept review rated strong or possible, by number."""
    return [r["topic_number"] for r in read(h, ref)["topics"] if r.get("fit") in ("strong", "possible")]


def held(h, ref):
    """The researcher's sections of the work item's scratchpad: ``{section: {part: words}}``."""
    doc = h.db.scratch.get(run_of(h, ref, BATCH)["steps"]["research"]["item"]) or {"sections": {}}
    return {s["name"]: {p["name"]: p["text"] for p in s["parts"].values()} for s in doc["sections"].values() if s["name"].startswith("research: ")}


def blocks_of(h, ref):
    return h._lib.providers._review_blocks(h, read(h, ref))


def research_part(h, ref):
    """The words of the document's Research part, "" when it has none."""
    blocks = blocks_of(h, ref)
    at = h._lib.research.part_of(blocks)
    return "\n".join(b["text"] for b in blocks[at[0]:at[1]]) if at else ""


def write_parts(h, monkeypatch, change):
    """The stand-in researcher, its parts passed through ``change(parts, topic)``."""
    inner = h._lib.drafts._web_parts
    monkeypatch.setattr(h._lib.drafts, "_web_parts", lambda topic, page: change(inner(topic, page), topic))


def brief(h, number):
    """What a submission's fill is given of the month's review."""
    sub = submission(h, number)
    run = run_of(h, f"SbirPackage/{sub['id']}")
    return h.pack.providers["sbir-kept-review"](h.engine, run, None, h.member(AGENT))


# ================================================================================ nothing of the company's reaches the researcher
@pytest.mark.parametrize("again", [False, True])
def test_the_researcher_is_given_the_agencies_words_and_nothing_of_the_company_s_or_the_analyst_s(team, monkeypatch, again):
    marked(team, monkeypatch)
    prompts = []
    for name in ("chat", "answer"):
        inner = getattr(ModelGateway, name)

        def seen(self, agent, *args, _inner=inner, **kw):
            if agent.get("id") == BOT:
                prompts.append(json.dumps([args, {k: v for k, v in kw.items() if not callable(v)}], default=str))
            return _inner(self, agent, *args, **kw)
        monkeypatch.setattr(ModelGateway, name, seen)
    ref = to_research(team, again)
    rows, bot = read(team, ref)["topics"], team.member(BOT)
    assert ANALYST in json.dumps(rows) and ANALYST in words_of(team, ref) and KEYWORD in json.dumps(read(team, ref))   # the marks are where they should be
    iid = item_for(team, run_of(team, ref, BATCH), "research")
    team.engine.claim(bot, iid)
    view = team.engine.context(bot, iid)
    assert list(view["context"]) == ["provider:sbir-research-topics"]
    given = view["context"]["provider:sbir-research-topics"]
    assert set(given) == {"topics", "count", "shown", "truncated"} and given["count"] == len(given["topics"]) == len(rated(team, ref)) > 1
    for e in given["topics"]:
        assert set(e) == {"topic", "section", "text"} and e["section"] == f"research: {e['topic']}"
        assert e["text"].startswith("[UNTRUSTED CONTENT FROM THE WEB (") and "Description: " in e["text"] and "Closes: " in e["text"]
        assert not re.search(r"\b(strong|possible|weak|recommended)\b", e["text"], re.I)          # nor how the review rated it
    whole = json.dumps(view, default=str)
    told = re.findall(rf".{{0,120}}{MARK}.{{0,60}}", whole)
    assert not told, told[:3]
    assert "DOC-" not in whole
    assert "sources" not in view and view["scratch"]["sections"] == []                                # no document tools, and an empty scratchpad
    # its scratchpad's tools: the analyst's sections are not listed, not read by name, not named in a refusal
    listed = team.engine.scratch(bot, iid, "scratch_list", {})["body"]
    first = given["topics"][0]["topic"]
    asked = [team.engine.scratch(bot, iid, "scratch_read", {"section": s})["body"] for s in (first, f"redo: {first}")]
    assert MARK not in json.dumps([listed, *asked]) and first not in listed
    agents(team)
    assert stop(team, ref) == "under-review" and prompts and MARK not in "".join(prompts)          # every prompt it was sent
    assert MARK not in json.dumps(team.web.asked) and [a for a in team.web.asked if a[0] == "search"]   # and all it asked the web for
    assert MARK in words_of(team, ref)


def fill_route(pattern, values):
    """An address of a route's pattern with each of its parts given, or None when a part has no value here."""
    out = pattern.pattern if hasattr(pattern, "pattern") else str(pattern)
    out = out.removeprefix("^").removesuffix("$").removesuffix("/?").replace(r"(?:\$|%24)", "$")
    for name, value in values.items():
        out = re.sub(rf"\(\?P<{name}>(?:[^()]|\([^()]*\))*\)", lambda m: value, out)
    return None if "(?P<" in out else out


def test_no_way_of_reading_nova_gives_the_researcher_the_company_s_or_the_analyst_s_words(team, monkeypatch):
    """The researcher's group reaches the private space, so that it may take its step about a batch there. Reaching is not reading: every
    address of the server that reads, every read tool of every MCP server, search and a file's own address are tried as the
    researcher, before, during and after its work."""
    marked(team, monkeypatch)
    ref = to_research(team, again=True)
    bot, app = team.member(BOT), App(team, dev=False)
    tok = team.issue_token(team.member("sophie"), BOT, "test")
    run = run_of(team, ref, BATCH)
    iid = run["steps"]["research"]["item"]
    doc = next(d for d in team.records.search("Document", limit=None) if COMPANY in d["title"])
    space = f"Space/{space_page(team)['id']}"
    refs = [ref, f"Document/{doc['id']}", space, *(f"DocumentFolder/{f['id']}" for f in team.records.search("DocumentFolder", limit=None))]

    leaks = set()   # (when, the page or tool, the marked word it gave): all of them are told at once, at the end

    def looked(when, picture=""):
        for r in refs:
            rtype, rid = r.split("/", 1)
            assert team.allowed(team.member("priya"), "view", ("type", rtype)), r
            assert not [a for a in ("view", "create", "edit", "delete", "move") if team.allowed(bot, a, ("type", rtype))], (when, r)
            with pytest.raises((Denied, Invalid)):
                team.search_records(bot, rtype, limit=None)
            with pytest.raises((Denied, Invalid)):
                team.read_record(bot, r)
        batch = team.records.read(*ref.split("/", 1))
        blobs = sorted({doc["file"]["blob"], *(v["blob"] for v in batch.values() if isinstance(v, dict) and v.get("blob"))})
        seqs = [str(e["seq"]) for e in team.db.events.find({"run_id": run["id"]}, sort="seq")]
        said, unknown = {}, set()
        for route in app.routes:
            if route[0] != "GET":
                continue
            text = getattr(route[1], "pattern", str(route[1]))
            for r in refs:
                rtype, rid = r.split("/", 1)
                values = {"rtype": rtype, "iid": iid, "wid": BATCH, "ver": "1", "mid": AGENT, "oid": "1", "pid": rid, "bid": "x",
                          "stype": "Space", "sid": space.partition("/")[2] if "<stype>" in text else "organization",   # a space that lists it (#510)
                          "key": team.key_of(r) or rid, "seq": seqs[-1], "name": "file", "field": "file", "version": "1", "vid": "sbir-batches",
                          "aid": "x", "tid": "x", "kinds": "types", "did": rtype, "mod": "dms", "rid": run["id"] if "/runs/" in text else rid,
                          "lid": "find-your-way",   # a lesson (#601)
                          "ref": space,   # which permission specification a space follows (#682)
                          "run": picture or run["id"]}   # a picture somebody asked for in words (#511), by the run of the asking
                # each file, and each dialog that hands a piece of work on (its ways are read from the route: a new one is tried too)
                said_verbs = re.search(r"\(\?P<verb>([\w|-]+)\)", text)
                verbs = [{"verb": v} for v in said_verbs[1].split("|")] if said_verbs else [{}]
                for blob, verb in itertools.product(blobs if "blob" in text else blobs[:1], verbs):
                    path = fill_route(route[1], {**values, "blob": blob, "sha": blob, **verb})   # sha: a Frame by its digest, asked for with a file's
                    if path is None:
                        unknown.add(text)
                        continue
                    for query in ("", f"?q={MARK}&text={MARK}&search={MARK}&blob={blob}&ref={r}&record={r}&run={run['id']}&at={r}"):
                        if path + query in said:
                            continue
                        status, _, body = app.handle("GET", path + query, {"authorization": f"Bearer {tok}"}, b"")
                        raw = body if isinstance(body, bytes) else str(body).encode()
                        words = raw.decode("utf-8", "replace")
                        if raw[:2] == b"PK":
                            words += filetext.text_of(raw, "x.docx", word(team).DOCX) or ""
                        said[path + query] = (status, words)
        told = {p: [x for x in SECRET if x in words] for p, (_, words) in said.items() if any(x in words for x in SECRET)}
        leaks.update((when, p.split("?")[0], x) for p, found in told.items() for x in found)
        assert not unknown, f"say in this test what stands for the parts of {sorted(unknown)}"
        assert sum(status == 200 for status, _ in said.values()) > 5, when                         # the token works: these were answers, not a closed door

    def tools(when):
        for sid in mcp.servers(team):
            sid = sid["id"] if isinstance(sid, dict) else sid
            for t in mcp.tools(team, sid, team.member(BOT)):
                props = (t.get("inputSchema") or t.get("input_schema") or {}).get("properties") or {}
                for value in (MARK, ref, team.key_of(ref), run["id"], iid, f"Document/{doc['id']}", team.key_of(f"Document/{doc['id']}")):
                    try:
                        got = mcp.call_tool(team, sid, team.member(BOT), t["name"], {k: value for k in props if (props[k] or {}).get("type") == "string"})
                    except (Denied, Invalid, ValueError):
                        continue
                    words = json.dumps(got, default=str)
                    leaks.update((when, t["name"], x) for x in SECRET if x in words)
    tools("before it has the work")
    team.engine.claim(bot, iid)
    looked("while it works"), tools("while it works")
    team.engine.release(bot, iid)
    agents(team)
    assert stop(team, ref) == "under-review" and "Research from the web" in words_of(team, ref)
    # a person of the company asks for a picture in words that say what is the company's and the analyst's; the answer waits
    monkeypatch.setattr(drawing_agent, "agent_for", lambda hub: hub.member(AGENT))
    asked = drawing_agent.ask(team, team.member("priya"), space, f"{COMPANY} beside {ANALYST}")
    looked("after its words are in the document", picture=asked), tools("after its words are in the document")
    assert not leaks, "\n".join(" | ".join(x) for x in sorted(leaks))
    # the control: the same marks are there for a person of the SBIR groups
    key = team.issue_token(team.member("priya"), "priya", "test")
    at = lambda picture, t: app.handle("GET", f"/api/pictures/{picture}?at={space}", {"authorization": f"Bearer {t}"}, b"")   # noqa: E731
    (yes, _, waits), (no, _, told), (none, _, nothing) = at(asked, key), at(asked, tok), at("run_none", tok)
    assert yes == 200 and json.loads(waits) == {"waits": True}   # all that this address says, and only to who asked
    assert no == none == 404 and told == nothing                 # the researcher isn't told that anybody asked
    _, _, body = app.handle("GET", f"/api/records/{ref}", {"authorization": f"Bearer {key}"}, b"")
    assert ANALYST in (body.decode() if isinstance(body, bytes) else str(body)) and ANALYST in words_of(team, ref)


def test_the_researcher_s_group_is_in_no_list_that_reads_and_its_step_is_the_only_work_it_may_take(team):
    lists = team.pack.access["schemes"]
    assert not [(sid, a) for sid, one in lists.items() for a, groups in one.items() if BOT in groups]
    assert [e for w in team.pack.access["workflows"].values() for e, groups in (w.get("exits") or {}).items() if BOT in groups] == ["researched"]
    assert BOT not in team.pack.internet["comments"] and set(team.pack.internet["only"][BOT]) == {"search", "fetch", "mcp:public-data"}
    assert "files" not in next(e for e in team.pack.models["hosted"] if BOT in e["agents"])
    templates = team._lib.pages.space_roles(templates=True)
    assert BOT not in templates and team._lib.pages.space_roles(templates=False) == [*templates, BOT, "sbir-reviewer"]
    assert team.roles_of(BOT) == [BOT] or set(team.roles_of(BOT)) == {BOT}


# ================================================================================ which way the batch goes
def test_a_kept_review_sends_its_strong_and_possible_topics_to_the_researcher_and_no_other(team):
    ref = to_research(team)
    rows = {r["topic_number"]: r["fit"] for r in read(team, ref)["topics"]}
    assert "weak" in rows.values() and len(rated(team, ref)) > 1
    agents(team)
    assert set(held(team, ref)) == {f"research: {t}" for t in rated(team, ref)}
    assert all(set(parts) == set(NOTES) for parts in held(team, ref).values())


def test_a_dropped_review_goes_straight_to_assigning_with_no_research(team):
    ref = drafted(team)
    decide(team, "priya", ref, BATCH, "look", "drop")
    assert stop(team, ref) == "under-review" and not run_of(team, ref, BATCH)["steps"].get("research", {}).get("item")
    assert not team.web.asked and not read(team, ref).get("research")
    assert not [c for c in team.db.live_comments.find({"ref": ref})]                                 # and nothing to explain: nobody kept a review


NOT_MADE = {"nothing rated": "the review rated no topic strong or possible", "no agent": "the organization has no active agent in the SBIR researcher group",
            "switch off": "this server lets no agent read the web", "no search": "no web search is set up on this server"}


@pytest.mark.parametrize("why", list(NOT_MADE))
def test_with_nothing_to_research_or_nobody_to_do_it_the_batch_goes_on_and_says_why(team, monkeypatch, why):
    if why == "nothing rated":
        inner = team._lib.drafts._scripted_parts
        monkeypatch.setattr(team._lib.drafts, "_scripted_parts", lambda t, d: {**inner(t, d), "fit": "weak", "recommend": "no"})
    ref = drafted(team)
    if why == "no agent":
        team.set_status(team.member("sophie"), BOT, "disabled")
    if why == "switch off":
        monkeypatch.delenv(web_access.ENV)
    if why == "no search":
        monkeypatch.delenv("NOVA_SEARCH_URL")
    decide(team, "priya", ref, BATCH, "look", "keep")
    assert stop(team, ref) == "under-review" and item_for(team, run_of(team, ref, BATCH), "assign")
    said = [c["body"] for c in team.db.live_comments.find({"ref": ref})]
    assert said == [f"No topic was researched on the web: {NOT_MADE[why]}."]
    assert not research_part(team, ref) and not team.web.asked


def test_with_more_topics_than_it_works_through_the_strong_ones_come_first_in_the_batch_s_order_and_the_rest_are_named(team, monkeypatch):
    monkeypatch.setattr(team._lib.research, "MAX_TOPICS", 2)
    inner, seen = team._lib.drafts._scripted_parts, []

    def later_ones_strong(topic, docs):   # the batch's first topics are only possible, so its order alone would pick them
        seen.append(topic["number"])
        return {**inner(topic, docs), "fit": "possible" if len(set(seen)) <= 3 else "strong"}
    monkeypatch.setattr(team._lib.drafts, "_scripted_parts", later_ones_strong)
    ref = to_research(team)
    rows = read(team, ref)["topics"]
    got, left = team._lib.research.picked(team, read(team, ref))
    strong = [r["topic_number"] for r in rows if r["fit"] == "strong"]
    assert len(strong) >= 2 and [g["topic"] for g in got] == strong[:2] and set(left) == set(rated(team, ref)) - set(strong[:2])
    agents(team)
    part = research_part(team, ref)
    assert "The agent did not get to these topics: " + ", ".join(left) in part


# ================================================================================ into the document
def test_what_it_found_is_added_at_the_end_of_the_document_and_the_review_and_the_topics_table_stay(team):
    ref = to_research(team)
    before, heads, rows, drops = words_of(team, ref), *table_rows(team, ref), drop_downs(team, ref)
    agents(team)
    part = research_part(team, ref)
    assert "SBIR researcher agent wrote this part on 2026-12-01" in part and "No person has checked it" in part
    assert "nothing here says what the company has done" in part
    for number in rated(team, ref):
        section = part.split(f"{number}: ", 1)[1]
        at = [section.index(h) for h in team._lib.research.NOTES.values()]
        assert at == sorted(at) and AWARDS in section[:at[-1]]                                       # each part under its heading, in one order, with its source
    assert "(answered)" in part and "- [x]" not in part
    after = words_of(team, ref)
    assert after.index("Research from the web") > after.index("Ranking") and note_of(team, ref) and "kept by Priya Singh" in note_of(team, ref)
    assert table_rows(team, ref) == (heads, rows) and drop_downs(team, ref) == drops and len(drops) == len(rows)
    kept = lambda text: re.sub(r"\s+", " ", text.split("Research from the web")[0]).strip()   # noqa: E731
    assert kept(after) == kept(before)
    assert keep.kept_of(read(team, ref))["outside"] if hasattr(keep, "kept_of") else read(team, ref)["meta"]["kept"]["outside"]
    assert "What SBIR researcher agent found on the web" in " ".join(history_comments(team, ref))


def test_the_lead_assigns_and_accepts_after_the_research_and_the_released_document_still_holds_it(team):
    ref = researched(team)
    number = rated(team, ref)[0]
    assign_topics(team, ref, {number: "ethan"})
    decide(team, "priya", ref, BATCH, "assign", "accept")
    b = read(team, ref)
    assert b["status"] == "released" and next(r for r in b["topics"] if r["topic_number"] == number)["assignee"] == "ethan"
    assert submission(team, number)["sme"] == "ethan" and "Research from the web" in words_of(team, ref)


def test_a_write_that_fails_leaves_the_batch_with_the_lead_who_is_shown_what_the_agent_said(team, monkeypatch):
    ref = to_research(team)

    def fails(*a, **k):
        raise ValueError("the file could not be written")
    monkeypatch.setattr(team._lib.research, "appended", fails)
    agents(team)
    assert stop(team, ref) == "under-review" and not research_part(team, ref) and not read(team, ref).get("research")
    iid = item_for(team, run_of(team, ref, BATCH), "assign")
    assert team.engine.context(team.member("priya"), iid)["context"]["research"]["overview"]
    number = rated(team, ref)[0]
    assign_topics(team, ref, {number: "ethan"})
    decide(team, "priya", ref, BATCH, "assign", "accept")
    assert read(team, ref)["status"] == "released"


def test_work_the_agent_passes_up_does_not_hold_the_batch_the_lead_goes_on_without_it(team, monkeypatch):
    monkeypatch.setitem(team.pack.standins, "sbir-research", lambda ctx: {"answer": {}, "escalate": True, "reason": "too little was found"})
    ref = to_research(team)
    agents(team)
    assert stop(team, ref) == "researching"
    iid = item_for(team, run_of(team, ref, BATCH), "research")
    team.engine.complete(team.member("priya"), iid, {})                                             # nothing filled in
    assert stop(team, ref) == "under-review" and item_for(team, run_of(team, ref, BATCH), "assign")
    part = research_part(team, ref)
    assert "SBIR researcher agent wrote this part" in part and AWARDS in part                       # what it had kept is there, under its name, not the lead's


def test_research_past_due_that_no_agent_took_goes_to_the_lead_who_goes_on_and_nothing_is_written(team):
    ref = to_research(team)
    was, iid = file_of(team, ref), item_for(team, run_of(team, ref, BATCH), "research")
    with pytest.raises(Denied, match="is for agents only"):                                          # until then it is the agent's
        team.engine.complete(team.member("priya"), iid, {})
    team.engine.tick(team.engine.now() + timedelta(hours=5))
    assert stop(team, ref) == "researching" and team.engine.item(iid)["escalated"]
    team.engine.complete(team.member("priya"), iid, {})
    assert stop(team, ref) == "under-review" and file_of(team, ref) == was and not read(team, ref).get("research")


def test_the_research_reads_only_what_was_written_at_its_own_step_in_its_own_sections(team, monkeypatch):
    ref = researched(team)
    run, batch, first = run_of(team, ref, BATCH), read(team, ref), rated(team, ref)[0]
    held_now = scratch.get(team, run["steps"]["research"]["item"])
    sections = lambda: {s["topic"]: s["parts"] for s in team._lib.research.sections_of(team.engine, run, batch, {})}   # noqa: E731
    assert set(sections()) == set(rated(team, ref)) and set(sections()[first]) == set(NOTES)
    own = next(s for s in held_now["sections"].values() if s["name"] == f"research: {first}")
    next(p for p in own["parts"].values() if p["name"] == "risks").update(step="review", by=AGENT, text=ANALYST)   # the analyst's, by a name of its own choosing
    monkeypatch.setattr(scratch, "get", lambda hub, item: held_now)
    assert set(sections()[first]) == set(NOTES) - {"risks"} and ANALYST not in json.dumps(sections())
    assert any(s["name"] == first for s in held_now["sections"].values()) and len(sections()) == len(rated(team, ref))   # nor is the review's own section taken


def test_a_search_reaches_the_search_service_word_for_word_its_science_mark_included(team, monkeypatch):
    monkeypatch.setattr(internet, "search", team.web.really)
    asked = []

    def get(url, cfg, **kw):
        asked.append(parse_qs(urlsplit(url).query)["q"])
        return url, 200, {}, json.dumps({"results": [{"title": "A paper", "url": PAPER, "content": "words"}]}).encode(), False
    monkeypatch.setattr(internet, "_get", get)
    ref = to_research(team)
    bot, iid = team.member(BOT), item_for(team, run_of(team, ref, BATCH), "research")
    team.engine.claim(bot, iid)
    for query in ("!science reproducible workflows", "reproducible workflows"):
        got = team.engine.internet(bot, iid, "web_search", {"query": query})
        assert not got["error"] and PAPER in got["body"] and asked.pop() == [query] and not asked


# ================================================================================ only pages it opened
def test_an_address_it_did_not_open_never_reaches_the_document_and_the_section_says_so(team, monkeypatch):
    bad = {"need": "Said at https://made-up.example/report and on [the plan](https://made-up.example/plan).",
           "prior_awards": f"See {AWARDS}. Also www.made-up.example/awards and made-up.example/x?q=1.",
           "risks": "Read <https://made-up.example/r>, or `https://made-up.example/c`, or [https://made-up.example/t](https://made-up.example/t).",
           "customer": "SBIR.gov refused to be read.", "sources": f"- [Awards]({AWARDS})\n- [{AWARDS}](https://made-up.example/s)"}
    write_parts(team, monkeypatch, lambda parts, topic: {**parts, **bad} if topic["number"] == "DEMO-C01-01" else parts)
    asked = []
    answer = team._lib.drafts.web_answer_standin
    monkeypatch.setattr(team._lib.drafts, "web_answer_standin", lambda ctx: asked.append(ctx) or answer(ctx))
    ref = researched(team)
    xml = word(team) and __import__("zipfile").ZipFile(__import__("io").BytesIO(file_of(team, ref)))
    whole = " ".join(xml.read(n).decode("utf-8", "replace") for n in xml.namelist() if n.endswith((".xml", ".rels")))
    assert "made-up.example" not in whole and AWARDS in whole                                        # neither in the words nor behind a link
    part = research_part(team, ref)
    section = part.split("DEMO-C01-01: ", 1)[1].split("DEMO-", 1)[0]
    assert section.count("(a source could not be confirmed)") >= 7 and "Nova took " in section and "SBIR.gov refused to be read." in section
    assert "a source could not be confirmed" not in part.split("DEMO-C01-01: ", 1)[0]
    assert len(asked) == 2                                                                           # told once which, then taken
    (e,) = [e for e in team.db.events.find({"action": "item.answer_refused", "actor": BOT})]
    assert "https://made-up.example/report" in json.dumps(e["data"]) and "DEMO-C01-01 (need)" in json.dumps(e["data"])
    assert "made-up" not in json.dumps(json.loads(team.db.get_file(read(team, ref)["research"]["blob"])[0]))


def test_no_heading_picture_tag_fence_or_record_link_of_the_agent_s_reaches_the_document(team, monkeypatch):
    sly = ("# Topics\n\n## DEMO-C01-02: not Nova's\n\n![x](https://evil.example/p.png) <b>bold</b> <script>x</script> [[DOC-1]] ```\n~~~\n"
           "# Research from the web\n\n![[x](https://evil.example/a)](https://evil.example/b)")
    write_parts(team, monkeypatch, lambda parts, topic: {**parts, "need": sly, "sources": sly})
    ref = researched(team)
    levels = [(b["level"], b["text"]) for b in blocks_of(team, ref) if b.get("level")]
    at = [n for n, (lv, t) in enumerate(levels) if t == "Research from the web"]
    assert len(at) == 1 and [lv for lv, _ in levels[at[0]:]].count(1) == 1
    assert [t.split(":")[0] for lv, t in levels[at[0]:] if lv == 2 and t.startswith("DEMO-")] == rated(team, ref)
    part = research_part(team, ref)
    assert "<b>" not in part and "<script" not in part and "[[" not in part and "evil.example" not in part and "DOC-1" in part
    assert "What could not be found" in part


def test_addresses_are_kept_as_they_were_opened_whatever_marks_they_hold(team):
    clean, word_of = team._lib.research.clean, team._lib.research.for_word
    opened_pages = {k: u.translate(team._lib.research.MARKS) for u in (PAPER, AWARDS) for k in web_access.known_addresses(u)}
    text, gone = clean(f"A paper ({PAPER}), or [the *paper*]({PAPER}), or HTTP://www.AWARDS.example/sbir/list/ (awards).", opened_pages)
    safe = PAPER.replace("(", "%28").replace(")", "%29")
    assert gone == [] and text.count(safe) == 2 and AWARDS in text
    data = word(team).document(word_of(text), title="x")
    links = re.findall(r'Target="(http[^"]*)"', __import__("zipfile").ZipFile(__import__("io").BytesIO(data)).read("word/_rels/document.xml.rels").decode())
    assert sorted(set(links)) == sorted({safe, AWARDS})
    for sly in ("https://evil\\.example/x", "evil\\.example/x", "ｅｖｉｌ.example/x", "ht\u200btps://evil.example/x", "mailto:a@evil.example", "ftp://evil.example/x",
                "https://ev<b>il</b>.example/x", "https://awards.example/sbir/list?q=secret", "https://awards.example.evil.example/sbir/list"):
        text, gone = clean(f"See {sly} now.", opened_pages)
        assert gone and "a source could not be confirmed" in text and "evil" not in text and "secret" not in text, sly


# ================================================================================ a submission is given its own topic's
def accepted(h, numbers):
    ref = researched(h)
    assign_topics(h, ref, dict(zip(numbers, ("ethan", "chloe"))))
    decide(h, "priya", ref, BATCH, "assign", "accept")
    return ref


def test_a_submission_is_given_its_own_topic_s_research_as_outside_evidence_and_no_other_topic_s(team, monkeypatch):
    write_parts(team, monkeypatch, lambda parts, topic: {**parts, "need": f"NEED-OF-{topic['number']}", "questions": parts["questions"] + "\n- [x] SELF-ASKED"})
    ref = to_research(team)
    a, b = rated(team, ref)[:2]
    agents(team)
    edit_file(team, ref, "A line of the lead's own.")
    assign_topics(team, ref, {a: "ethan", b: "chloe"})
    decide(team, "priya", ref, BATCH, "assign", "accept")
    for mine, other in ((a, b), (b, a)):
        got = brief(team, mine)
        assert f"NEED-OF-{mine}" in got["research"] and f"NEED-OF-{other}" not in json.dumps(got)
        assert "NEVER evidence of what the company has done" in got["research"] and got["research"].startswith("[UNTRUSTED CONTENT FROM THE WEB (")
        assert AWARDS in got["research"] and "SELF-ASKED" not in got["research"]
        assert mine in got["section"] and "Research from the web" not in got["section"] + got["summary"] and not got.get("whole")


def test_what_the_lead_corrected_or_took_out_of_the_research_is_what_a_submission_is_given(team, monkeypatch):
    write_parts(team, monkeypatch, lambda parts, topic: {**parts, "need": f"NEED-OF-{topic['number']}"})
    ref = researched(team)
    a, b = rated(team, ref)[:2]
    batch, blocks = read(team, ref), blocks_of(team, ref)
    where = {r["topic_number"]: r["solicitation_number"] for r in batch["topics"]}
    of = lambda bl, n: team._lib.research.brief_of(team, batch, bl, n, where.get(n, ""))   # noqa: E731
    assert f"NEED-OF-{a}" in of(blocks, a)
    changed = [{**x, "text": x["text"].replace(f"NEED-OF-{a}", "CORRECTED")} for x in blocks]
    assert "CORRECTED" in of(changed, a) and "NEED-OF" not in of(changed, a)
    start = next(n for n, x in enumerate(blocks) if x["text"].startswith(f"{b}: ") and x["level"] == 2)
    end = next((n for n in range(start + 1, len(blocks)) if blocks[n]["level"] in (1, 2)), len(blocks))
    assert of(blocks[:start] + blocks[end:], b) == "" and f"NEED-OF-{a}" in of(blocks[:start] + blocks[end:], a)   # a section taken out gives nothing
    assert of(team._lib.research.without(blocks), a) == ""
    assert f"NEED-OF-{b}" in of([], b) and f"NEED-OF-{a}" not in of([], b)                           # no document to read: what the batch kept
    assert "DEMO-C01" not in where and of(blocks, "DEMO-C01") == "" and of([], "DEMO-C01") == ""     # the start of a number is not the number


def test_the_whole_review_given_when_a_topic_s_section_is_missing_never_holds_the_research(team, monkeypatch):
    write_parts(team, monkeypatch, lambda parts, topic: {**parts, "need": "NEED-WORDS"})
    ref = researched(team)
    whole = team._lib.providers._review_text(team, read(team, ref))
    assert "Ranking" in whole and "NEED-WORDS" not in whole and "Research from the web" not in whole


# ================================================================================ an organization that upgrades
def test_an_upgrade_lists_the_researcher_s_group_on_the_work_space_only_and_leaves_a_changed_list_alone(firm):   # noqa: F811
    ref = f"Space/{space_page(firm)['id']}"
    up = "sbir-2-researcher-reach"

    def again():
        firm.db.set_setting("pack_upgrades_done", [u for u in firm.db.get_setting("pack_upgrades_done") or [] if u != up])
        firm.run_pack_upgrades()
        return private_to(firm, ref)[1]
    four = ["sbir-analyst", "sbir-lead", "sbir-manager", "sbir-sme"]
    assert private_to(firm, ref) == ([], four)
    assert again() == sorted([*four, BOT]) and again() == sorted([*four, BOT])
    private(firm, ref, [], ["sbir-lead"])   # the agents taken off by hand
    assert again() == ["sbir-lead"]
