"""The reviewer agent (#477): a filled submission scored by the agency's own criteria before its SME reads it. What it is given to score by
(and what it is never given), what it may answer, what is kept of it, and that a submission goes on whatever is missing.

The firm, its people, the invented web and the stand-in models are those of ``test_openteams_sbir_dossier``. The steps are walked in a small
workflow of the test's own, over the same record, with the states the submission's workflow is to have. Everything is invented."""
import json
from datetime import timedelta

import pytest

from conftest import item_for, quiet, set_access, snapshot_onto
from nova import web_access
from nova.agents.runner import run_all_local
from nova.fields import ONCE
from nova.hub import Denied, Invalid
from nova.models import build_prompt
from test_openteams_sbir import NOON, firm, package_docs, read, run_of, settings_with, web  # noqa: F401
from test_openteams_sbir_dossier import started, team  # noqa: F401
from test_openteams_sbir_submission import fill_loop
from test_web import call, token

FLOW, REVIEWER = "try-scoring", "sbir-reviewer"
DOCUMENTS, NEXT = "provider:openteams-sbir-scoring-documents", "provider:openteams-sbir-scoring-next"
CLAIM = "We ran the workflow engine for a client for six years. The rate is $95 an hour, and it starts in March."
CRITERIA = [{"phase": "I", "order": 1, "name": "Technical merit", "asks": "Is the approach sound, and is it new?"},
            {"phase": "I", "order": 2, "name": "The team", "asks": "Can the people named do the work?"}]


def _work(sid, title, context, fields, **more):
    return {"id": sid, "title": title, "kind": "task", "assign_to": "{{record.sme}}", "skill": "openteams-sbir-reviewer", "risk": "low", "context": context,
            "due": "2h", "escalate_to": "sbir-sme", "people_role": "sbir-sme", "fields": [{"name": n, "label": n.title(), "type": t} for n, t in fields], "instructions": ["Do the one thing shown."], **more}


def _save(sid, scored):
    said = {"score": "{{%s.score}}", "passages": "{{%s.passages}}"} if scored else {}
    params = {**said, "why": "{{%s.why}}", "suggestions": "{{%s.suggestions}}", "agent": "{{%s.by_name}}", "by_kind": "{{%s.by_kind}}", "outside": "{{%s.outside}}"}
    return [{"id": f"save-{sid}", "title": "Save it on the submission", "action": "openteams.sbir-save-score", "unread": True,
             "params": {k: v % sid for k, v in params.items()}, "on_fail": "reading"}]


def _robot(sid, action, **params):
    return [{"id": sid, "title": "See what comes next", "kind": "automation", "action": action, "params": params}]


SCORED = [("score", "number"), ("why", "text"), ("passages", "list"), ("suggestions", "list")]
CHECKED = [("why", "text"), ("suggestions", "list")]
WORKFLOW = {
    "id": FLOW, "title": "Try the scoring", "record": "SbirPackage", "start": {"to": "starting", "label": "Score it"},
    "state": [
        {"id": "starting", "label": "Starting", "work": _robot("begin", "openteams.sbir-start-scoring")},
        {"id": "scoring", "label": "Being scored", "work": [_work("score", "Score one criterion", [DOCUMENTS, NEXT], SCORED)]},
        {"id": "checking", "label": "Being checked", "work": [_work("check", "Make one check", [NEXT, "provider:openteams-sbir-dossier"], CHECKED,
                                                                 sources=["type:Document@in_use"], sources_for="{{record.sme}}")]},
        {"id": "next-criterion", "label": "What is left", "work": _robot("more", "openteams.sbir-scoring-next")},
        {"id": "next-check", "label": "What is left to check", "work": _robot("more-checks", "openteams.sbir-scoring-next")},
        {"id": "reading", "label": "With the SME", "work": [{"id": "read", "title": "Read it", "kind": "task", "persons_only": True, "assign_to": "{{record.sme}}",
                                                              "context": ["score", "check", "rescore"], "instructions": ["Read it."]}]},
        {"id": "starting-again", "label": "Starting again", "work": _robot("begin-again", "openteams.sbir-start-scoring", after_changes=True)},
        {"id": "rescoring", "label": "Scored again", "work": [_work("rescore", "Score one criterion again", [DOCUMENTS, NEXT], SCORED)]},
        {"id": "next-again", "label": "What is left of it", "work": _robot("more-again", "openteams.sbir-scoring-next")},
        {"id": "over", "label": "Over"}],
    "edge": [
        {"id": "a1", "label": "Score", "from": "starting", "to": "scoring", "when": "begin.next == 'score'"},
        {"id": "a2", "label": "Check", "from": "starting", "to": "checking", "when": "begin.next == 'check'"},
        {"id": "a3", "label": "Not scored", "from": "starting", "to": "reading"},
        {"id": "scored", "label": "Scored", "from": "scoring", "to": "next-criterion", "do": _save("score", True)},
        {"id": "b1", "label": "The next criterion", "from": "next-criterion", "to": "scoring", "when": "more.next == 'score'"},
        {"id": "b2", "label": "The first check", "from": "next-criterion", "to": "checking", "when": "more.next == 'check'"},
        {"id": "b3", "label": "To the SME", "from": "next-criterion", "to": "reading"},
        {"id": "checked", "label": "Checked", "from": "checking", "to": "next-check", "do": _save("check", False)},
        {"id": "b4", "label": "The next check", "from": "next-check", "to": "checking", "when": "more-checks.next == 'check'"},
        {"id": "b5", "label": "Checked, to the SME", "from": "next-check", "to": "reading"},
        {"id": "done", "label": "Done", "from": "reading", "to": "over"},
        {"id": "again", "label": "Again", "from": "reading", "to": "starting-again"},
        {"id": "c1", "label": "Score", "from": "starting-again", "to": "rescoring", "when": "begin-again.next == 'score'"},
        {"id": "c2", "label": "Nothing to score", "from": "starting-again", "to": "reading"},
        {"id": "rescored", "label": "Scored", "from": "rescoring", "to": "next-again", "do": _save("rescore", True)},
        {"id": "d1", "label": "The next criterion", "from": "next-again", "to": "rescoring", "when": "more-again.next == 'score'"},
        {"id": "d2", "label": "To the SME", "from": "next-again", "to": "reading"}]}


def profile(h, ref, criteria, **more):
    """An approved profile of the submission's solicitation, as the lead leaves one."""
    number = read(h, ref).get("solicitation_number")
    if not number:
        h.records.update("SbirPackage", ref.split("/", 1)[1], {**read(h, ref), "solicitation_number": "DEMO-2027-01"})
        number = "DEMO-2027-01"
    made = {"solicitation_number": number, "title": "An invented solicitation", "status": "in-force", "criteria": criteria,
            "sections": [{"phase": "I", "order": 1, "heading": "Work plan", "guidance": "Say what each month delivers."}], **more}
    have = h.records.search("SbirSolicitation", limit=None)
    if have:
        return h.records.update("SbirSolicitation", have[0]["id"], {**have[0], **made})
    att = h.add_file(h.member("priya"), "SbirSolicitation", b"Solicitation text.", "solicitation.txt", "text/plain")
    rec = h.create_record(h.member("priya"), "SbirSolicitation", {"solicitation_number": number, "keeper": "priya", "file": att})
    return h.records.update("SbirSolicitation", rec["id"], {**h.records.read("SbirSolicitation", rec["id"]), **made})


def put_in_force(h, workflow):
    try:
        row = h.propose_workflow(h.member("sophie"), json.dumps(workflow))
        h.approve_workflow(h.member("daniel"), FLOW, row["version"])
    except Invalid as exc:
        raise AssertionError(exc.problems) from None


def dms(h):
    return next(m.module for m in h.pack.modules if m.id == "dms").lib


def engine_project(h):
    """The key of the company document the planted statement cites: it says twelve months."""
    return next(h.key_of(f"Document/{d['id']}") for d in h.records.search("Document", limit=None) if d["title"].startswith("Past performance: Scientific"))


def _build(h):
    ref = started(h, fielded=True)
    cover_sheet = package_docs(h, ref)["Cover sheet"]   # the planted statement, written as the analyst's before it fills the rest: the workbook it fills says a rate of 85
    dms(h).package_fields.fill_document(h, h.member("ethan"), cover_sheet, read(h, cover_sheet), {"abstract": CLAIM}, source={"abstract": [engine_project(h)]}, by="SBIR analyst agent")
    fill_loop(h, ref)
    profile(h, ref, CRITERIA)
    h._create_member(h.member("sophie"), {"id": REVIEWER, "kind": "agent", "name": "SBIR reviewer agent", "sponsor": "sophie", "roles": [REVIEWER],
                                           "profile": {"model": "standin", "max_risk": "low", "skills": ["openteams-sbir-reviewer"]}})
    space = next(s for s in h.records.search("DocumentSpace", limit=None) if s["name"] == "SBIR Documents")   # the fixture's own list of groups has no reviewer
    h.records.update("DocumentSpace", space["id"], {**space, "reach_roles": [*space["reach_roles"], REVIEWER]})
    plain = {**WORKFLOW, "edge": [{k: v for k, v in e.items() if k != "do"} for e in WORKFLOW["edge"]],   # in force first with nothing saved, so its exits can be given to the agent
             "state": [{**st, **({"work": [{k: v for k, v in w.items() if k not in ("escalate_to", "people_role")} for w in st["work"]]} if "work" in st else {})} for st in WORKFLOW["state"]]}
    put_in_force(h, plain)
    set_access(h, FLOW, start=["sbir-lead"], exits={**{e: [REVIEWER] for e in ("scored", "checked", "rescored")}, "done": ["sbir-sme"], "again": ["sbir-sme"]},
               by="sophie", approved_by="daniel")
    put_in_force(h, WORKFLOW)
    return ref


@pytest.fixture
def filled(team, monkeypatch):  # noqa: F811
    """A submission researched and filled by the analyst agent, its solicitation's criteria approved, the reviewer agent (another agent) and the trial workflow in."""
    ref = snapshot_onto(team, "openteams:sbir-scores", _build)
    team.engine._now = NOON
    team.ref = ref
    return team


def S(h):
    return h._lib.scores


def lib(h):
    return dms(h).scores


def held(h):
    return lib(h).assessment_of(read(h, h.ref))


def begin(h):
    return h.engine.start(h.member("priya"), FLOW, record=h.ref)


def walk(h, rounds=30):
    """Let the reviewer work until the SME has the submission. Bounded."""
    for _ in range(rounds):
        run = run_of(h, h.ref, FLOW)
        if h.db.items.find_one({"run_id": run["id"], "step_id": "read", "status": {"$in": ["open", "claimed"]}}):
            return run
        run_all_local(h, log=quiet)
    ended = [(e["action"], str(e.get("data"))[:300]) for e in h.db.events.find({}, sort=[("seq", -1)])[:8]]
    raise AssertionError(f"the SME never got it: {ended}")


def again(h):
    run = run_of(h, h.ref, FLOW)
    h.engine.complete(h.member("ethan"), item_for(h, run, "read"), {"outcome": "again"})
    return walk(h)


def watch(h, monkeypatch, change=None):
    """Every context the reviewer is given, in order, with the prompt a model would be sent; ``change(ctx, answer)`` changes its answers."""
    seen = []
    for name in ("openteams-sbir-reviewer", "research:openteams-sbir-reviewer"):
        inner = h.pack.standins[name]

        def put(ctx, inner=inner, name=name):
            seen.append((name, ctx, str(build_prompt(h.member(REVIEWER), ctx)) if not name.startswith("research:") else ""))
            out = inner(ctx)
            return {**out, "answer": change(ctx, out["answer"])} if change and "answer" in out else out
        monkeypatch.setitem(h.pack.standins, name, put)
    return seen


def cover(h):
    return h.key_of(package_docs(h, h.ref)["Cover sheet"])


def at(h, sid):
    """The context the hub's own guard is given for the reviewer's answer to the thing that is next."""
    return {"run": {"record": h.ref}, "by": {"id": REVIEWER, "kind": "agent"}, "step": sid}


# ------------------------------------------------------------------------------------------------ the whole path
def test_each_criterion_is_scored_and_each_check_made_before_the_sme_has_it(filled, monkeypatch):
    h = filled
    seen = watch(h, monkeypatch)
    begin(h)
    walk(h)
    (one,) = held(h)["rounds"]
    assert [(c["name"], c["score"], c["weight"]) for c in one["criteria"]] == [("Technical merit", 3, 3), ("The team", 3, 2)] and one["closed"]
    assert "this organization's own" in one["said"] and one["by"] == "SBIR reviewer agent" and lib(h).total(one) == ("3.0", 2)
    assert all(c["passages"] for c in one["criteria"]) and [c["done"] for c in one["checks"]] == [True] * 3
    assert [c["id"] for c in one["checks"]] == ["claims-1", "agree", "rules"]
    assert held(h)["suggestions"] and all(s["document"] in package_docs(h, h.ref).values() for s in held(h)["suggestions"])
    work = [c["context"][NEXT] for name, c, _ in seen if name == "openteams-sbir-reviewer"]
    assert [w.get("criterion") or w["check"] for w in work] == ["Technical merit", "The team", "What the submission says of the company",
                                                                 S(h).TITLES["agree"], S(h).TITLES["rules"]]
    assert read(h, h.ref)["status"] == "drafting"                                               # it moved nothing


# ------------------------------------------------------------------------------------------------ the score is blind
def test_the_score_is_given_nothing_but_the_documents_the_topic_the_solicitation_and_one_criterion(filled, monkeypatch):
    h = filled
    secrets = {"research": "RESEARCH-ONLY words of the notes", "company": "COMPANY-ONLY words of a past project", "fill": "FILL-ONLY gaps the analyst named"}
    monkeypatch.setitem(h.pack.providers, "openteams-sbir-dossier", lambda *a: {"found": True, "text": secrets["research"]})
    pkg = read(h, h.ref)
    h.records.update("SbirPackage", h.ref.split("/", 1)[1], {**pkg, "dossier_note": secrets["research"], "reason": secrets["company"]})
    at_ = package_docs(h, h.ref)["Cover sheet"]
    dms(h).package_fields.fill_document(h, h.member("ethan"), at_, read(h, at_), {}, by="SBIR analyst agent", notes=[{"keys": ["abstract"], "text": secrets["fill"]}])
    WHY = "FIRST-SCORE-ONLY words of the reviewer"
    seen = watch(h, monkeypatch, lambda ctx, a: {**a, "why": WHY})
    begin(h)
    walk(h)
    assert any(r["why"] == WHY for r in held(h)["rounds"][0]["criteria"])
    lib(h).set_done(h, h.engine.automation_actor(run_of(h, h.ref, FLOW)), h.ref, {1: (True, "DONE-ONLY words")})
    again(h)
    assert len(held(h)["rounds"]) == 2
    scoring = [(c, p) for name, c, p in seen if DOCUMENTS in c["context"]]
    assert len(scoring) == 4                                                                    # two criteria, twice
    names = {"Technical merit", "The team"}
    for ctx, prompt in scoring:
        assert set(ctx["context"]) == {DOCUMENTS, NEXT} and not ctx.get("tools")
        assert set(ctx["context"][DOCUMENTS]) == {"documents", "topic", "solicitation", "levels", "not_shown"} and set(ctx["context"][NEXT]) == {"found", "criterion", "asks"}
        for word in (*secrets.values(), WHY, "DONE-ONLY", *(names - {ctx["context"][NEXT]["criterion"]})):
            assert word not in prompt, word
        assert "Technical abstract" in prompt and "DEMO-C01-01" in prompt and "Say what each month delivers." in prompt and "weight" not in str(ctx["context"][NEXT])
        for title in ("Capability statement", "Past performance"):
            assert title not in prompt
    first, second = scoring[:2], scoring[2:]
    assert [c["context"] for c, _ in first] == [c["context"] for c, _ in second]                  # the second time it is given just what it was the first
    checks = [p for name, c, p in seen if name == "openteams-sbir-reviewer" and DOCUMENTS not in c["context"]]
    assert checks and all(secrets["research"] in p for p in checks)                             # the checks do have the research: the marker is a real one


def test_the_step_that_scores_has_no_tool_and_the_one_that_checks_reads_the_companys_documents(filled, monkeypatch):
    h = filled
    seen = watch(h, monkeypatch)
    begin(h)
    walk(h)
    reading = [c for name, c, _ in seen if name.startswith("research:")]
    assert reading and all("sources_search" in c["tools"] and not {t for t in c["tools"] if t.startswith("web_")} for c in reading)
    assert all(NEXT in c["context"] and DOCUMENTS not in c["context"] for c in reading)
    assert h.is_web_agent(h.member(REVIEWER))                                            # the isolation holds for it, and no step gives it a web tool


# ------------------------------------------------------------------------------------------------ what it may answer
def test_a_score_that_is_none_is_refused_and_a_quote_or_place_that_is_not_there_once(filled):
    h = filled
    begin(h)
    k, guard = cover(h), h.pack.guards["openteams-sbir-reviewer"]
    text = next(x for d in lib(h).read_package(h, h.ref) if d["key"] == k for x in S(h)._lines_of({"words": lib(h).words_of(d)}))
    good = {"score": 3, "why": "No numbers.", "passages": [f"{k} | | {text}"], "suggestions": [f"{k} | abstract | better | some | agent | Add a number."]}
    assert guard(good, at(h, "score"), h) == []
    assert guard({**good, "score": 7}, at(h, "score"), h) == [lib(h).score_problem(7)] and lib(h).score_problem(7)            # refused each time, not once
    for bad, said in (({"passages": [f"{k} | | We have won forty awards already"]}, "is not in"), ({"suggestions": [f"{k} | The Budget | better | some | agent | x y z"]}, "no heading or field"),
                      ({"why": " "}, "what keeps the score"), ({"passages": []}, "quote at least one")):
        got = guard({**good, **bad}, at(h, "score"), h)
        assert len(got) == 1 and got[0].startswith(ONCE) and said in got[0], bad
    person = {**at(h, "score"), "by": {"id": "ethan", "kind": "person"}}
    assert guard({}, person, h) == [] and guard({"score": 9}, person, h) == []


def test_what_is_still_wrong_when_it_is_saved_is_left_out_and_counted(filled, monkeypatch):
    h = filled
    k = cover(h)
    watch(h, monkeypatch, lambda ctx, a: {**a, "passages": [*a.get("passages", []), f"{k} | | We have won forty awards already"],
                                            "suggestions": [f"{k} | The Budget | wrong | level | agent | Say so."]} if ctx["context"][NEXT].get("criterion") else a)
    begin(h)
    walk(h)
    (one,) = held(h)["rounds"]
    assert [(c["score"], len(c["passages"]), c["dropped"]) for c in one["criteria"]] == [(3, 1, 2)] * 2 and held(h)["suggestions"] == []


# ------------------------------------------------------------------------------------------------ what the checks are made on
def test_a_wrong_claim_a_mismatch_and_a_broken_limit_are_each_in_front_of_the_check_that_looks_for_them(filled, monkeypatch):
    """The planted faults reach the reviewer in the check made for them, and what it says of each is kept as wrong, first, at its place. (That a real model
    sees them is not a test's to say: this one's answers are written here.)"""
    h = filled
    docs, company = package_docs(h, h.ref), engine_project(h)
    monkeypatch.setattr(dms(h).package_fields, "limit_problems", lambda hub, rec: (["Cover sheet: 3 pages, and the limit is 2"], []))
    k, w = cover(h), h.key_of(docs["Cost workbook"])

    def find(ctx, a):
        now = ctx["context"][NEXT]
        out = []
        if f"[{k}, field abstract, written from {company}]\n{CLAIM}" in (now.get("statements") or ""):
            out.append(f"{k} | abstract | wrong | level | agent | {company} says twelve months, not six years.")
        if now.get("what", "").startswith("Compare the documents with each other") and "$95" in str(now["documents"]) and w in str(now["documents"]):
            out.append(f"{k} | abstract | wrong | some | agent | The workbook ({w}) gives another rate.")
        if "Cover sheet: 3 pages, and the limit is 2" in (now.get("counted") or []):
            out.append(f"{k} | abstract | wrong | some | person | It is a page over the limit.")
        return {**a, "suggestions": out} if now.get("check") else a
    watch(h, monkeypatch, find)
    begin(h)
    walk(h)
    got = [s for s in held(h)["suggestions"] if s["wrong"]]
    assert [s["change"].split()[-1] for s in got] == ["years.", "rate.", "limit."] and held(h)["suggestions"][:3] == got and all(s["field"] == "abstract" for s in got)
    assert [s["who"] for s in got] == ["agent", "agent", "person"]


def test_statements_are_the_agents_own_in_pieces_with_the_ones_that_cite_a_document_first(filled, monkeypatch):
    h = filled
    docs = package_docs(h, h.ref)
    (piece,), left = S(h).statements(h, h.ref)
    assert (piece[0]["field"], piece[0]["words"], piece[0]["cites"]) == ("abstract", CLAIM, engine_project(h)) and left == 0
    assert {r["field"]: r["cites"] for r in piece[1:]} == {"rate": "no document", "start": "no document", "pi_name": "no document"}   # not what Nova copied (the topic, the agency)
    ref = docs["Cover sheet"]
    monkeypatch.setattr(dms(h).package_fields, "still_filled", lambda hub, r, d: {f"f{n}": {"by": "SBIR analyst agent", "from": "DOC-7" if n == 11 else ""} for n in range(12)} if r == ref else {})
    monkeypatch.setattr(lib(h), "agent_fields", lambda hub, r, d: {f"f{n}": "x" * 2500 for n in range(12)} if r == ref else {})
    pieces, left = S(h).statements(h, h.ref)
    assert pieces[0][0]["field"] == "f11" and [len(p) for p in pieces] == [3, 3, 3, 3] and left == 0
    monkeypatch.setattr(S(h), "MAX_PIECES", 2)
    assert S(h).statements(h, h.ref)[1] == 6
    begin(h)
    walk(h)
    assert "What 6 more fields say was not checked against the company's documents." in held(h)["rounds"][0]["cut"]


def test_documents_left_blank_have_a_check_of_their_own(filled, monkeypatch):
    h = filled
    inner = dms(h).package_fields.package_documents
    monkeypatch.setattr(dms(h).package_fields, "package_documents", lambda hub, r: [
        (x, {**d, "left_blank": "intentionally left blank", "blank_because": "No partner takes part.", "needed_when": "When a partner takes part."} if d["title"] == "Cost workbook" else d)
        for x, d in inner(hub, r)])
    assert [c["id"] for c in S(h).checks_for(h, h.ref)] == ["claims-1", "agree", "rules", "blanks"]
    monkeypatch.setattr(lib(h), "next_of", lambda rec: {"check": {"id": "blanks", "title": "t"}, "at": 4, "of": 4})
    got = S(h).provide_next(h.engine, begin_run(h), None, None)
    assert got["left_blank"][0]["because"] == "No partner takes part." and got["left_blank"][0]["needed_when"] == "When a partner takes part." and "solicitation" in got


def begin_run(h):
    begin(h)
    return run_of(h, h.ref, FLOW)


# ------------------------------------------------------------------------------------------------ what fits
def test_what_does_not_fit_the_models_window_is_cut_and_said_on_the_page(filled, monkeypatch):
    h = filled
    step, run = h.workflow(FLOW)[0].step("score"), begin_run(h)
    whole = S(h).provide_documents(h.engine, run, step, h.member(REVIEWER))
    assert whole["not_shown"] == [] and "(cut:" not in str(whole["documents"])
    rest = len(json.dumps({k: whole[k] for k in ("topic", "solicitation", "levels")}, indent=1))
    monkeypatch.setattr(h._lib.solicitation, "_room", lambda *a: rest + S(h).KEPT_FREE + 1500)
    got = S(h).provide_documents(h.engine, run, step, h.member(REVIEWER))
    assert len(json.dumps(got["documents"], indent=1)) <= 1500 + 200 and got["not_shown"] and all("were read." in w for w in got["not_shown"])
    walk(h)
    assert set(got["not_shown"]) <= set(held(h)["rounds"][0]["cut"])


def test_what_the_solicitation_asks_is_cut_past_its_cap_and_said(filled, monkeypatch):
    h = filled
    monkeypatch.setattr(S(h), "RULES_CAP", 60)
    text, cut = S(h).rules_of(h, read(h, h.ref))
    assert "(cut:" in text and "Only the first part" in cut
    assert S(h).provide_documents(h.engine, begin_run(h), None, None)["not_shown"] == [cut]


# ------------------------------------------------------------------------------------------------ it goes on whatever is missing
def note(h):
    return held(h)["note"]


def test_with_no_reviewer_agent_it_goes_straight_to_the_sme_and_says_so(filled):
    h = filled
    h.db.members.set(REVIEWER, {"status": "inactive"})
    begin(h)
    run = walk(h, rounds=1)
    assert "score" not in run["steps"] or run["steps"]["score"]["state"] == "skipped"
    assert note(h).startswith("No score was made: no agent here can do it") and held(h)["rounds"] == []


def test_the_analyst_that_filled_it_does_not_score_it(filled):
    h = filled
    step = h.workflow(FLOW)[0].step("score")
    assert [a["id"] for a in h.engine.agents_that_could(step)] == [REVIEWER]                    # not the analyst agent, whose documents these are


@pytest.mark.parametrize("given", [{}, {"score": 9}])
def test_a_reviewer_that_gives_up_hands_the_step_to_the_sme(filled, monkeypatch, given):
    h = filled
    monkeypatch.setitem(h.pack.standins, "openteams-sbir-reviewer", lambda ctx: {"answer": {}, "escalate": True, "reason": "It is shown no documents."})
    begin(h)
    run_all_local(h, log=quiet)
    iid = item_for(h, run_of(h, h.ref, FLOW), "score")
    assert h.db.items.get(iid)["assignee"] == "ethan"
    h.engine.complete(h.member("ethan"), iid, given)
    walk(h, rounds=1)
    assert note(h).startswith("The reviewer agent did not finish its scoring, and Ethan") and lib(h).open_round(read(h, h.ref)) is None


def test_with_no_criteria_there_are_suggestions_and_no_score(filled):
    h = filled
    profile(h, h.ref, [])
    begin(h)
    walk(h)
    (one,) = held(h)["rounds"]
    assert one["criteria"] == [] and all(c["done"] for c in one["checks"]) and lib(h).total(one) == ("", 0)
    assert note(h) == "There is no score, only suggestions: the solicitation has no approved profile that names its criteria."


def test_settings_that_cannot_be_read_are_a_reason_and_not_a_failure(filled):
    h = filled
    settings_with(h, criteria_weights="heavy")
    begin(h)
    walk(h)
    assert held(h)["rounds"][0]["criteria"] == [] and "criteria_weights is a list of whole numbers" in note(h)


def test_a_person_who_takes_a_late_agents_step_sends_it_on_with_what_there_is(filled):
    h = filled
    begin(h)
    run = run_of(h, h.ref, FLOW)
    iid, sme = item_for(h, run, "score"), h.member("ethan")
    with pytest.raises(Denied):
        h.engine.take_over(sme, iid, "I go on.")                                                # not late yet: it is the agent's
    h.engine._now = NOON + timedelta(hours=30)
    h.engine.tick(h.engine._now)
    notice = h.db.items.find_one({"kind": "notice", "escalates": iid, "assignee": {"$in": ["ethan", None]}})
    h.engine.take_over(sme, notice["_id"], "I go on.")
    h.engine.complete(sme, iid, {})
    walk(h, rounds=1)
    assert "did not finish its scoring" in note(h) and "Not finished: Technical merit, The team" in held(h)["rounds"][0]["note"]
    assert lib(h).open_round(read(h, h.ref)) is None


def test_a_submission_that_has_a_score_is_not_scored_again_by_itself(filled):
    h = filled
    begin(h)
    walk(h)
    act, run = h.pack.actions["openteams.sbir-start-scoring"], run_of(h, h.ref, FLOW)
    who = h.engine.automation_actor(run)
    assert act(h.engine, run, None, {}, who) == {"next": "", "summary": "It has its score already."}
    assert act(h.engine, run, None, {"after_changes": True}, who)["next"] == "" and len(held(h)["rounds"]) == 1    # nothing was changed
    assert act(h.engine, run, None, {"again": True}, who)["next"] == "score" and [r["title"] for r in held(h)["rounds"]] == ["First score", "Score 2"]


def test_the_second_score_stands_beside_the_first_and_what_went_down_is_said(filled, monkeypatch):
    h = filled
    marks = iter([4, 4, 5, 2])
    watch(h, monkeypatch, lambda ctx, a: {**a, "score": next(marks)} if ctx["context"][NEXT].get("criterion") else a)
    begin(h)
    walk(h)
    lib(h).set_done(h, h.engine.automation_actor(run_of(h, h.ref, FLOW)), h.ref, {1: (True, "Added the number.")})
    again(h)
    first, second = held(h)["rounds"]
    assert [[c["score"] for c in r["criteria"]] for r in (first, second)] == [[4, 4], [5, 2]] and second["title"] == "After the changes" and second["checks"] == []
    assert lib(h).went_down(held(h)) == ["The team went down, from 4 to 2."]


def test_open_suggestions_are_left_in_the_documents_in_the_reviewers_name(filled):
    h = filled
    begin(h)
    run = walk(h)
    act = h.pack.actions["openteams.sbir-leave-suggestions"]
    got = act(h.engine, run, None, {}, h.engine.automation_actor(run))
    assert got["placed"] == len(held(h)["suggestions"]) >= 1 and act(h.engine, run, None, {}, h.engine.automation_actor(run))["placed"] == 0


def test_the_submissions_page_shows_its_sme_the_score_and_the_suggestions_as_an_estimate(filled, web):  # noqa: F811
    h = filled
    begin(h)
    walk(h)
    status, html = call(web, "GET", f"/records/{h.ref}", token(h, "ethan"))[:2]
    assert status == 200 and "An agent&#x27;s estimate, not a prediction" in html and "3.0 of 5" in html and "Technical merit" in html and "<h2>Suggestions</h2>" in html
    assert "the weights are this organization&#x27;s own" in html


# ------------------------------------------------------------------------------------------------ the rules it is under
def test_its_words_reach_the_submission_only_by_the_one_unread_write(filled):
    h = filled
    wf = h.workflow(FLOW)[0]
    assert web_access.work_problems(wf, h.web_roles(), h.pack) == []
    broken = json.loads(json.dumps(WORKFLOW))
    next(e for e in broken["edge"] if e["id"] == "scored")["do"][0].pop("unread")
    with pytest.raises(Invalid):
        h.propose_workflow(h.member("sophie"), json.dumps(broken))
    assert {"openteams-sbir-scoring-documents", "openteams-sbir-scoring-next"} <= set(h.pack.outside)
    assert REVIEWER in h.pack.internet["agents"] and REVIEWER not in h.pack.internet["comments"] and REVIEWER not in h.pack.internet["only"]


def test_a_hub_that_had_its_space_before_gets_the_reviewers_reach_by_the_overlays_upgrade(filled):
    h = filled
    space = next(s for s in h.records.search("DocumentSpace", limit=None) if s["name"] == "SBIR Documents")
    h.records.update("DocumentSpace", space["id"], {**space, "reach_roles": [r for r in space["reach_roles"] if r != REVIEWER]})
    h.db.set_setting("pack_upgrades_done", [u for u in h.db.get_setting("pack_upgrades_done") or [] if u != "openteams-3-sbir-reviewer-reach"])
    h.run_pack_upgrades()
    assert REVIEWER in h.records.read("DocumentSpace", space["id"])["reach_roles"]
