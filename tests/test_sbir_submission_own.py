"""The submission's workflow as an organization's own (#770, ``modules/sbir/own/sbir-submission.json``): the forward road from an accepted
topic to its release, with the round of scoring and changes, on the same invented submission and bid workbook as the module's."""
import io
import json
import re
import zipfile

from builders.sbir import _as_the_module_shows
from builders.sbir_own import APPROVER, PROFILE_AGENTS, SUBMISSION
from conftest import quiet, say_access
from nova import acting, schema
from nova.agents.runner import run_all_local
from test_dms_templates import fake  # noqa: F401 - fake is a fixture
from test_sbir import company_documents, firm, firm_of, package_docs, read, refused, run_of, web  # noqa: F401 - firm is a fixture
from test_sbir_agency_templates import A, B, agency, batch_of, navy  # noqa: F401
from test_sbir_dossier import team, words_of as research_of  # noqa: F401 - team is a fixture
from test_sbir_rw_fill import facts_workbook
from test_sbir_scores import REVIEWER, _build, dms
from test_sbir_setup_own import ALONE, NASA, OWN, accept_only, mine, own_action
from test_sbir_template_missing import agency_template
from test_sbir_submission import WF, accepted, comments_on, decide, fill_loop, signed_meanings, stage, to_review

NUMBER = "DEMO-C01-01"
STATEMENTS = "What the submission says of the company"
NOTES = ("An agent wrote it after reading words", "Drafted by SBIR analyst agent", "Researched by SBIR analyst agent")
NO_RESEARCH = "No deep research was made: web search is not set up."


def notices(h, ref):
    """Who was told by the steps that tell, in the words each reads."""
    rows = h.db.items.find({"run_id": run_of(h, ref, WF)["id"], "kind": "notice"})
    return sorted((i["assignee"], i["step_id"], h.engine.item_told(h.member(i["assignee"]), i)["title"]) for i in rows if i["step_id"].endswith("told"))


def own_in_force(h):
    boss = h.member(APPROVER)
    for name in SUBMISSION:
        own_action(h, name)
    source = (OWN / f"{WF}.json").read_text(encoding="utf-8")
    try:
        got = h.propose_workflow(boss, source)
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, WF, got["version"], alone=ALONE)


def made(monkeypatch, how, h=None):
    h = h or firm_of(monkeypatch)
    say_access(h, "sbir", {"view": ["everyone", *PROFILE_AGENTS]}, by="priya", approver=APPROVER)   # (REBUILD.md says the choice)
    if how == "own":
        group = next(g for p in h.pack.all_parts() for g in (getattr(p, "settings", None) or []) if g["key"] == "sbir")
        monkeypatch.setitem(group, "fields", [*group["fields"], {"name": "research_areas", "label": "Research areas", "kind": "long", "help": ""}])
        monkeypatch.delitem(h.pack.agent_reads, "sbir.bid-workbook")
        own_in_force(h)   # (own/facts-agent is approved before there is a workbook for an agent to open)
        standins = {k: _as_the_module_shows(fn) for k, fn in h.pack.standins.items()}
        monkeypatch.setattr(h.models, "_standins", standins)
    return h


def shown_to_the_fill(h, monkeypatch):
    """What the analyst is shown at each part of the fill, as text."""
    standins = h.models._standins or h.pack.standins
    seen, inner = [], standins["sbir-fill"]
    monkeypatch.setitem(standins, "sbir-fill", lambda ctx: seen.append(json.dumps(ctx["context"], default=str)) or inner(ctx))
    return seen


def only_rows_that_may_be_cited(seen):
    told = " ".join(seen)
    assert "Dock survey" in told and not [x for x in ("Gap project", "Unverified project", "Blank project") if x in told]


def walk(h):
    ref = accepted(h, (NUMBER,), fielded=True)[NUMBER]
    fill_loop(h, ref)
    return ref


def asked(h, ref):
    """Every piece of work a person or an agent was given, in the order it was done: the step, whose, who did it. The one task of the
    run keeps it."""
    run = run_of(h, ref, WF)
    rows = h.db.items.find({"run_id": run["id"], "kind": {"$ne": "notice"}}, sort=[("n", 1)])
    return [[*((x["step"], x["kind"], x.get("assignee") or "", x.get("by") or "") for x in row.get("history") or [] if x["kind"] != "automation"),
             ("now", row["step_id"], row.get("assignee") or "", row["status"])] for row in rows]


def happened(h, ref):
    """What was done to the submission and its documents, in order: by a person, an agent or Nova."""
    kinds = ("record.created", "record.updated", "record.transitioned", "comment.added", "signature.added", "record.signed")
    names = {ref: "submission", **{did: title for title, did in package_docs(h, ref).items()}}
    rows = h.db.events.find({"subject": {"$in": list(names)}, "action": {"$in": list(kinds)}}, sort=[("seq", 1)])
    return [(names[e["subject"]], e["action"], e["actor_kind"]) for e in rows]


def words(data):
    """What a Word or Excel file says, part by part."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = sorted(n for n in z.namelist() if n.startswith(("word/document", "word/comments", "xl/worksheets/", "xl/sharedStrings", "xl/comments"))
                       and n.endswith(".xml"))
        return {n: re.sub(r"<[^>]+>", " ", z.read(n).decode("utf-8")).split() for n in parts}


def left(h, ref):
    """A submission as the road leaves it: where it is, what it says, and its documents' fields."""
    p = read(h, ref)
    docs = {}
    for title, did in package_docs(h, ref).items():
        rec = read(h, did)
        docs[title] = (rec.get("status"), bool((rec.get("meta") or {}).get("unread")),
                       words(h.db.get_file(rec["file"]["blob"])[0]))
    return {"stage": stage(h, ref), "status": p.get("status"), "manager": p.get("manager"), "returned_because": p.get("returned_because") or "",
            "documents": docs}


def said_read(h, ref):
    """The one thing more an organization's own road asks of a person: what ``dms.fill-document`` wrote says nobody has read it, until a
    person says they have (stricter than the module; REBUILD.md)."""
    sme = h.member(read(h, ref)["sme"])
    docs = [d for d in package_docs(h, ref).values() if (read(h, d).get("meta") or {}).get("unread")]
    assert docs
    for doc in docs:
        with acting.at_a_page(sme):
            h.mark_read(sme, doc)


def to_release(h, ref, how):
    if how == "own":
        said_read(h, ref)
    to_review(h, ref, manager="daniel")
    decide(h, "daniel", ref, WF, "manage", "approve", assign={"control": "priya"}, comment="Fine for the agency.")
    decide(h, "priya", ref, WF, "control", "approve-release", comment="Released.")
    run_all_local(h, log=quiet)


def test_an_accepted_topic_is_researched_filled_and_released_as_the_module_releases_it(monkeypatch, fake):
    fake()
    got = {}
    for how in ("module", "own"):
        with monkeypatch.context() as m:
            h = made(m, how)
            company_documents(h)   # (first: they are loaded only while no document is released)
            facts_workbook(h)
            seen = shown_to_the_fill(h, m)
            ref = walk(h)
            assert stage(h, ref) == "drafting"
            drafted = asked(h, ref)
            only_rows_that_may_be_cited(seen)
            to_release(h, ref, how)
            released = (stage(h, ref), asked(h, ref)[0][-1])
            may_not(h, "ethan", ref, "submit", "submitted", confirmation="CONF-DEMO-1")
            decide(h, "priya", ref, WF, "submit", "submitted", confirmation="CONF-DEMO-1")
            submitted_ = after_release(h, ref)
            may_not(h, "daniel", ref, "answer", "reject", result_on="2027-02-10", result_note="An invented reason.")
            decide(h, "priya", ref, WF, "answer", "reject", result_on="2027-02-10", result_note="An invented reason.")
            got[how] = {"released": released, "submitted": submitted_, "answered": after_release(h, ref),"to the SME": drafted, "in all": asked(h, ref), "left": left(h, ref), "signed": signed_meanings(h, ref), "history": happened(h, ref), "said": [(c.get("by"), c.get("body")) for c in comments_on(h, ref)]}
    module, own = got["module"], got["own"]
    assert own["released"] == module["released"] == ("released", ("now", "submit", "priya", "open"))
    assert own["submitted"] == module["submitted"] and own["answered"] == module["answered"]
    assert own["answered"]["stage"] == "not-selected" and own["answered"]["status"] == "released"
    assert own["in all"] == module["in all"] and own["to the SME"] == module["to the SME"]
    assert own["signed"] == module["signed"] and own["left"] == module["left"]
    assert own["left"]["stage"] == "not-selected" and [s[0] for s in own["signed"]] == ["daniel", "priya"]
    # the same writes and moves in the same order; the comments differ as REBUILD.md says
    writes = lambda x: [e for e in x["history"] if e[1] != "comment.added"]  # noqa: E731
    assert writes(own) == writes(module)
    assert [body for _, body in own["said"] if body != NO_RESEARCH] == [body for _, body in module["said"]]
    assert {by for by, _ in own["said"]} == {"priya"}   # written as the lead's, where the module's are Nova's


def after_release(h, ref):
    """What the submission says once it is released: where it is, what was written of the agency, and who was told."""
    p = read(h, ref)
    return {"stage": stage(h, ref), "status": p.get("status"), "told": notices(h, ref),
            **{k: p.get(k) for k in ("confirmation", "submitted_on", "result", "result_on", "result_note", "withdrawn_reason")}}


def suggesting_a_change(h, ref, monkeypatch):
    """The stand-in reviewer, whose first score names words the analyst wrote: something for the analyst agent to change."""
    standins = h.models._standins or h.pack.standins   # (the organization's own has them under the module's names: made)
    key, inner = h.key_of(package_docs(h, ref)["Cover sheet"]), standins["sbir-reviewer"]

    def reviewer(ctx):
        out = inner(ctx)
        if "score" in out["answer"]:
            out["answer"]["suggestions"] = [f"{key} | abstract | better | some | agent | Name a second lead."]
        return out
    monkeypatch.setitem(standins, "sbir-reviewer", reviewer)


def test_with_web_research_and_a_reviewer_it_is_researched_scored_changed_and_scored_again_as_the_module_does_it(monkeypatch, fake):
    fake()
    got = {}
    for how in ("module", "own"):
        with monkeypatch.context() as m:
            h = made(m, how, team.__wrapped__(firm.__wrapped__(m), m))
            company_documents(h)   # (first: they are loaded only while no document is released)
            facts_workbook(h)
            seen = shown_to_the_fill(h, m)
            ref = _build(h)
            suggesting_a_change(h, ref, m)
            fill_loop(h, ref)
            only_rows_that_may_be_cited(seen)
            run = run_of(h, ref, WF)
            card = dms(h).scores.assessment_of(read(h, ref))
            before = stage(h, ref)
            first = asked(h, ref)
            decide(h, h.member(read(h, ref)["sme"])["id"], ref, WF, "finish", "score-again")
            run_all_local(h, log=quiet)
            again = (stage(h, ref), len(dms(h).scores.assessment_of(read(h, ref))["rounds"]))
            to_release(h, ref, how)
            decide(h, "priya", ref, WF, "submit", "submitted", confirmation="CONF-DEMO-2")
            decide(h, "priya", ref, WF, "answer", "accept", result_on="2027-02-10", result_note="")
            got[how] = {"stage": before, "again": again, "selected": after_release(h, ref), "ran": sorted(k for k in ("dossier", "score", "verify", "improve", "rescore") if run["steps"][k]["state"] == "done"),
                        "research": sorted(line for line in research_of(h, ref).splitlines() if line),
                        "rounds": [([(c["name"], c.get("score")) for c in r.get("criteria") or []], [c.get("title") for c in r.get("checks") or []])
                                   for r in card["rounds"]],
                        "suggestions": [(x.get("n"), x.get("state"), x.get("who")) for x in card["suggestions"]],
                        "asked": first}
    module, own = got["module"], got["own"]
    assert module["again"] == ("drafting", 3) and module["selected"]["stage"] == "selected"
    assert [x[2].endswith("Selected for award") for x in module["selected"]["told"]] == [True] * 3
    assert module["ran"] == ["dossier", "improve", "rescore", "score", "verify"] and len(module["rounds"]) == 2
    # What the module checks of the company's statements, document control's score does not (REBUILD.md): one check and its work fewer.
    for rounds in module["rounds"]:
        if STATEMENTS in rounds[1]:
            rounds[1].remove(STATEMENTS)
    check = ("verify", "task", "", REVIEWER)
    module["asked"][0].remove(check)
    module["asked"].remove([check, ("now", "verify", "", "done")])
    # the note under the research's title is document control's, and says who wrote it in other words
    for side in (module, own):
        side["research"] = [x for x in side["research"] if not x.startswith(NOTES)]
    assert own == module


def choose(h, ref, how, outcome, **answer):
    """The lead's answer in Template missing or while a template is made. The words of one that does not go through: the module
    refuses the click, an organization's own action leaves the lead's work open again."""
    step = "pick" if stage(h, ref) == "template-missing" else "await-template"
    if how == "module" and outcome.endswith("!"):
        return " ".join(refused(lambda: decide(h, "priya", ref, WF, step, outcome[:-1], **answer)))
    decide(h, "priya", ref, WF, step, outcome.rstrip("!"), **answer)
    return run_of(h, ref, WF)["steps"][step].get("again", "") if outcome.endswith("!") else ""


def lead_work(h, ref):
    run = run_of(h, ref, WF)
    return sorted((x["step_id"], x.get("assignee"), x["status"]) for x in h.db.items.find({"run_id": run["id"], "kind": {"$ne": "notice"}}))


def test_a_submission_with_no_template_waits_and_goes_on_or_is_withdrawn_as_the_module_s_does(monkeypatch):
    got = {}
    for how in ("module", "own"):
        with monkeypatch.context() as m:
            h = made(m, how)
            navy.__wrapped__(h)
            batch = batch_of(h, {A: NASA, B: NASA})
            accept_only(h, batch)
            one, two = (f"SbirPackage/{mine(h, n)['id']}" for n in (A, B))
            seen = [(stage(h, one), lead_work(h, one))]
            why = choose(h, one, how, "check-again!")
            assert "Release an SBIR template for its agency and phase" in why and stage(h, one) == "template-missing"
            choose(h, one, how, "new-template")
            seen.append((stage(h, one), lead_work(h, one)))
            early = choose(h, one, how, "template-released!")
            assert "Release an SBIR template" in early
            choose(h, one, how, "another-way")
            choose(h, two, how, "withdraw-missing", reason="Not ours to answer.")
            seen.append((stage(h, two), read(h, two).get("status"), read(h, two).get("withdrawn_reason"), notices(h, two)))
            seen.append((stage(h, one), lead_work(h, one)))
            got[how] = seen
    assert got["own"] == got["module"]
    assert [x[0] for x in got["own"]] == ["template-missing", "template-coming", "withdrawn", "template-missing"]


def test_a_submission_whose_template_is_released_is_made_and_filled_as_the_module_s_is(monkeypatch):
    got = {}
    for how in ("module", "own"):
        with monkeypatch.context() as m:
            h = made(m, how)
            navy.__wrapped__(h)
            batch = batch_of(h, {A: NASA})
            accept_only(h, batch)
            ref = f"SbirPackage/{mine(h, A)['id']}"
            nasa = next(f"Agency/{a['id']}" for a in h.records.search("Agency", limit=None) if a.get("identifier") == "NASA")
            agency_template(h, nasa, "I", "NASA Phase I")
            choose(h, ref, how, "check-again")
            made_from = read(h, schema.ref_of(read(h, ref)["made_from"]))["title"]
            got[how] = (stage(h, ref), made_from, sorted(package_docs(h, ref)), lead_work(h, ref)[:1])
    assert got["own"] == got["module"] and got["own"][:2] == ("filling", "NASA Phase I")


WHY = "The topic no longer fits our plan."
EVERYONE = ("ethan", "priya", "daniel", "sophie", "chloe")


def may_not(h, who, ref, step, outcome, **answer):
    """That ``who`` is refused, in the words they are given."""
    return refused(lambda: decide(h, who, ref, WF, step, outcome, **answer), Exception)[0]


def as_it_stands(h, ref):
    p = read(h, ref)
    docs = [read(h, d) for d in package_docs(h, ref).values()]
    run = run_of(h, ref, WF)
    return {"stage": stage(h, ref), "status": p.get("status"), "manager": p.get("manager"), "returned": p.get("returned_because") or "",
            "withdrawn": (p.get("withdrawn_reason"), p.get("withdrawn_because")), "documents": sorted((d["title"], d.get("status")) for d in docs),
            "open": sorted((x["step_id"], x.get("assignee")) for x in h.db.items.find({"run_id": run["id"], "kind": {"$ne": "notice"},
                           "status": {"$in": ["open", "claimed", "held", "waiting"]}})),
            "told": notices(h, ref), "signed": signed_meanings(h, ref),
            "people": sorted((c.get("by"), c.get("body")) for c in comments_on(h, ref) if str(c.get("body")).startswith(("Sent back", "Returned")))}


def who_may_move(h, ref):
    return {who: sorted(str(m.get("to")) for m in h.transition_screen(h.member(who), ref)["may"]) for who in EVERYONE}


def test_it_is_sent_back_returned_withdrawn_pulled_back_and_its_review_cancelled_as_the_module_s_is(monkeypatch, fake):
    fake()
    got = {}
    for how in ("module", "own"):
        with monkeypatch.context() as m:
            h = made(m, how)
            ref = walk(h)
            if how == "own":
                said_read(h, ref)
            seen = []

            def note():
                seen.append(as_it_stands(h, ref))

            def withdrawn(who, step, outcome):
                refused_to = [may_not(h, x, ref, step, outcome, reason=WHY) is not None for x in ("sophie", "chloe")]
                decide(h, who, ref, WF, step, outcome, reason=WHY)
                note()
                seen.append(who_may_move(h, ref))
                return refused_to

            def pulled_back():
                refused(lambda: h.move_record(h.member("ethan"), ref, "drafting", assign={f"{WF}/finish": "ethan"}), Exception)   # it says why
                h.move_record(h.member("ethan"), ref, "drafting", comment="The topic was opened again", assign={f"{WF}/finish": "ethan"}, assign_required=True)
                note()

            # with no reviewer agent, Score again is refused: the module refuses the click, an own action leaves the work open again
            if how == "module":
                why = may_not(h, "ethan", ref, "finish", "score-again")
            else:
                decide(h, "ethan", ref, WF, "finish", "score-again")
                why = run_of(h, ref, WF)["steps"]["finish"]["again"]
            assert "review" in why.lower() or "score" in why.lower(), why
            note()
            withdrawn("ethan", "finish", "withdraw")
            pulled_back()
            to_review(h, ref, manager="daniel")
            note()
            may_not(h, "ethan", ref, "manage", "send-back", comment="Mine to send back?")
            decide(h, "daniel", ref, WF, "manage", "send-back", comment="Shorten the summary.")
            note()
            to_review(h, ref, manager="daniel")
            decide(h, "daniel", ref, WF, "manage", "approve", assign={"control": "priya"}, comment="Fine.")
            may_not(h, "daniel", ref, "control", "approve-release", comment="My own.")
            decide(h, "priya", ref, WF, "control", "return", comment="The budget page is wrong.")
            note()
            to_review(h, ref, manager="daniel")
            withdrawn("daniel", "manage", "withdraw-review")
            pulled_back()
            to_review(h, ref, manager="daniel")
            decide(h, "daniel", ref, WF, "manage", "approve", assign={"control": "priya"}, comment="Fine.")
            withdrawn("priya", "control", "withdraw-control")
            pulled_back()
            to_review(h, ref, manager="daniel")
            refused(lambda: h.engine.cancel(h.member("chloe"), run_of(h, ref, WF)["id"], "Not mine to cancel."), Exception)
            h.engine.cancel(h.member(APPROVER), run_of(h, ref, WF)["id"], "Started by mistake.")
            seen.append((stage(h, ref), read(h, ref).get("status")))
            got[how] = seen
    for one, two in zip(got["module"], got["own"], strict=True):
        assert two == one
    assert got["own"][-1] == ("drafting", "drafting")


def test_it_is_withdrawn_after_the_release_and_while_with_the_agency_as_the_module_s_is(monkeypatch, fake):
    fake()
    got = {}
    for how in ("module", "own"):
        with monkeypatch.context() as m:
            h = made(m, how)
            subs = accepted(h, (NUMBER, "DEMO-N02-01"), fielded=True)
            seen = []
            for number, stop in ((NUMBER, "submit"), ("DEMO-N02-01", "answer")):
                ref = subs[number]
                fill_loop(h, ref)
                to_release(h, ref, how)
                if stop == "answer":
                    decide(h, "priya", ref, WF, "submit", "submitted", confirmation="CONF-DEMO-3")
                outcome = "withdraw-submitted" if stop == "submit" else "withdraw-agency"
                may_not(h, "sophie", ref, stop, outcome, reason=WHY)
                decide(h, "priya", ref, WF, stop, outcome, reason=WHY)
                seen.append((after_release(h, ref), who_may_move(h, ref), [read(h, d).get("status") for d in package_docs(h, ref).values()], run_of(h, ref, WF)["status"]))
            got[how] = seen
    assert got["own"] == got["module"]
    assert [x[0]["stage"] for x in got["own"]] == ["withdrawn-after", "withdrawn-after"] and {x[-1] for x in got["own"]} == {"completed"}
