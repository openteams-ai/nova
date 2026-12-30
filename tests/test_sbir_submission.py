"""An SBIR submission, from the analyst agent filling its documents to the agency's answer (workflow ``sbir-submission``).

Accepting a month's batch makes a submission (an ``SbirPackage``) for each assigned topic, from the released "SBIR submission template".
The analyst agent fills its fields a chunk of one document at a time (every field it cannot answer is marked {REQUIRES INPUT}); then
the SME finishes the documents and sends them to management, a manager approves the submission for the agency (signed), a document
controller approves the documents for release (signed; the release follows), and the lead submits it to the agency and records the
agency's answer. A send-back or a return is an unsigned comment; a withdrawal asks why, at every stage.

The organization is the one ``test_sbir`` builds. The model is the stand-in (``STANDINS["sbir-fill"]``): nothing leaves
this machine. The helpers here make a submission and walk it: ``made`` (the batch accepted and the analyst's fill loop run to the SME),
``to_review``, ``approve``, ``release``, ``submitted``, ``stage`` and ``comments_on``."""
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import defs
from conftest import item_for, prepared, quiet, snapshot_onto, stands
from dmslib import filecomments
from nova import engine as engmod, remarks, schema, web_access, workflows
from nova.agents.runner import run_all_local
from nova.hub import Denied, member_ref
from nova.web.server import App
from test_sbir import (  # noqa: F401  (the fixtures and helpers shared with the batch tests)
    AGENT, NOON, MODULE, REQUIRES, accept, assign_topics, company_documents, decide, fielded_submission_template, file_of, firm,
    history_comments, kept, opened, package_docs, pref, put_file, read, refused, released_submission_template, reviewed, run_of,
    settings_with, signed_meanings, web, word,
)
from test_web import call, token

WF = "sbir-submission"
MANAGE, CONTROL = f"{WF}/manage", f"{WF}/control"
SMES = {"DEMO-C01-01": "ethan", "DEMO-N02-01": "chloe"}
STAGES = ("drafting", "review", "controller", "released", "with-agency")
WITHDRAW_AT = {"drafting": ("finish", "withdraw", "ethan"), "review": ("manage", "withdraw-review", "daniel"),
               "controller": ("control", "withdraw-control", "priya"), "released": ("submit", "withdraw-submitted", "lead"),
               "with-agency": ("answer", "withdraw-agency", "lead")}
AGENT_ONLY_WORDS = ("your context", "You are not shown", "you can answer", "you cannot", "you were not", "You only draft", "plain markdown")
WHY = "The topic no longer fits our plan."


# ---------------------------------------------------------------------------------------------------------------------- helpers
@prepared
def standin_analyst(h):
    """The analyst agent holds the review and the fill skills (the ``firm`` fixture may still hold the old application skill)."""
    h.db.members.set(AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["sbir-review", "sbir-dossier", "sbir-fill"]}})


def open_item(h, run, step):
    """The task or decision of ``step`` still open in ``run`` (a notice is not work), or None."""
    return h.db.items.find_one({"run_id": run["id"], "step_id": step, "kind": {"$ne": "notice"}, "status": {"$in": ["open", "claimed"]}})


def stage(h, ref):
    """Where the submission's run has it: the workflow state of its open step, else the state it ended in."""
    run = run_of(h, ref, WF)
    wf = h.workflow(WF, run["version"])[0]
    here = [wf.step(k).at_state for k, v in run["steps"].items() if v["state"] in ("active", "waiting", "queued") and k in {s.id for s in wf.steps}]
    return here[0] if here else run["at"] or read(h, ref)["status"]       # an ended run has its end in ``at``, or the package's own status


def running(h, ref):
    return run_of(h, ref, WF, status="running")


def comments_on(h, ref):
    return h.db.live_comments.find({"ref": ref}, sort=[("at", 1), ("seq", 1)])


@prepared
def fill_loop(h, ref, rounds=20):
    """Let the agents work until the run waits in drafting with the SME's finish task open. Bounded: it fails when it never gets there."""
    for _ in range(rounds):
        run = run_of(h, ref, WF)
        if run["status"] == "running" and open_item(h, run, "finish"):
            return run
        run_all_local(h, log=quiet)
    raise AssertionError(f"the run of {ref} is at {stage(h, ref)} after {rounds} rounds: the SME's finish task never opened")


@prepared
def accepted(h, numbers=("DEMO-C01-01", "DEMO-N02-01"), fielded=False):
    """A released template (with fields when ``fielded``), a batch kept, the topics assigned in the table and the batch accepted: each
    topic's submission, made and waiting for the analyst agent. ``{number: the submission's ref}``."""
    standin_analyst(h)
    (fielded_submission_template if fielded else released_submission_template)(h)
    batch = kept(h)
    assign_topics(h, batch, {n: SMES[n] for n in numbers})
    accept(h, batch)
    subs = {p["topic_number"]: f"SbirPackage/{p['id']}" for p in h.records.search("SbirPackage", limit=None)}
    assert set(subs) == set(numbers)
    return subs


@prepared
def made(h, numbers=("DEMO-C01-01", "DEMO-N02-01"), fielded=False):
    """``accepted`` and the analyst's fill loop run to the end: every submission waits in drafting for its SME. ``{number: ref}``."""
    subs = accepted(h, numbers, fielded)
    for ref in subs.values():
        fill_loop(h, ref)
    return subs


def settle(h, ref, rounds=20):
    """After a send-back or a return the record is a drafting one again and a new pass of the workflow walks it from the analyst's
    step. Let the agents work; when the analyst has nothing to fill and gave the step up to the SME, the SME finishes that step with
    no field to write (it fails on to drafting). Bounded."""
    for _ in range(rounds):
        run = running(h, ref)
        if open_item(h, run, "finish"):
            return run
        item = open_item(h, run, "fill")
        if item and item.get("persons_only"):
            h.engine.complete(h.member(item["assignee"]), item["id"], {"fields": [], "gaps": ""})
        else:
            run_all_local(h, log=quiet)
    raise AssertionError(f"{ref} is at {stage(h, ref)}: the SME's finish task never opened")


def fill_by_hand(h, ref, values, by="ethan"):
    """A person writes ``values`` ({tag: words}) into the submission's documents, with Fill in its fields."""
    h.pack.actions["dms.fill-package"](h.engine, {"id": "run-hand", "workflow_id": WF, "record": ref, "started_by": by}, None,
                                       {"package": ref, "said": f"Filled by {by}", "values": values}, h.member(by))


@prepared
def to_review(h, ref, manager="daniel", **answer):
    """The SME sends the submission to management, picking the manager."""
    sme = read(h, ref)["sme"]
    decide(h, sme, ref, WF, "finish", "to-management", assign={MANAGE: manager}, **answer)
    return ref


@prepared
def approve(h, ref, manager="daniel", controller="priya", comment="Fine for the agency."):
    """The manager approves it for the agency (signing), picking the document controller."""
    decide(h, manager, ref, WF, "manage", "approve", assign={CONTROL: controller}, comment=comment)
    return ref


def release(h, ref, controller="priya", comment="Released."):
    """The controller approves the documents for release (signing); the release follows on its own."""
    decide(h, controller, ref, WF, "control", "approve-release", comment=comment)
    run_all_local(h, log=quiet)
    return ref


def submitted(h, ref, confirmation="CONF-DEMO-1"):
    """The lead the submission names submits it to the agency and writes down the confirmation."""
    decide(h, read(h, ref)["lead"], ref, WF, "submit", "submitted", confirmation=confirmation)
    return ref


@prepared
def to_stage(h, ref, where, manager="daniel", controller="priya"):
    """The submission taken on from where it is (drafting, its SME's task open, at first) to ``where`` (one of ``STAGES``)."""
    moves = {"drafting": lambda: to_review(h, ref, manager), "review": lambda: approve(h, ref, manager, controller),
             "controller": lambda: release(h, ref, controller), "released": lambda: submitted(h, ref)}
    while STAGES.index(stage(h, ref)) < STAGES.index(where):
        moves[stage(h, ref)]()
    assert stage(h, ref) == where, (stage(h, ref), where)
    return ref


def withdraw(h, ref, why=WHY):
    """The submission withdrawn where it is: by whoever holds its work there."""
    step, edge, who = WITHDRAW_AT[stage(h, ref)]
    decide(h, read(h, ref)["lead"] if who == "lead" else who, ref, WF, step, edge, reason=why)
    return ref


def open_work_about(h, refs) -> list[dict]:
    """The tasks and decisions still open (not notices, nor the wait of a released document for its next review) of any run about one of ``refs``."""
    runs = [r["id"] for r in h.db.runs.find({"record": {"$in": list(refs)}}, fields=["id"])]
    return [i for i in h.db.items.find({"run_id": {"$in": runs}, "status": {"$in": ["open", "claimed", "held", "waiting"]}})
            if i.get("kind") not in ("notice", "wait")]


def documents_of(h, ref) -> list[str]:
    return [f"Document/{d['id']}" for d in h.records.search("Document", limit=None) if schema.ref_of(d.get("owned_by") or {}) == ref]


def pf(h):
    """Document control's package fields (``package_fields``): what is left to fill, the chunk, the filling."""
    return next(m for m in h.pack.modules if m.id == "dms").module.lib.package_fields


def states_of(h, ref) -> dict:
    """What each field of the submission's documents is now: ``{(document title, tag): "empty" | "guidance" | "marked" | "filled"}``."""
    out = {}
    for doc, rec in pf(h).package_documents(h, ref):
        for f in pf(h).document_fields(h, rec):
            out[(rec["title"], f["key"])] = f["state"]
    return out


def word_field(h, doc_ref, tag):
    """The XML of the content control ``tag`` in a Word document of the submission."""
    from test_dms_templates import document_xml
    xml = document_xml(h.db.get_file(read(h, doc_ref)["file"]["blob"])[0])
    m = re.search(rf'<w:sdt>(?:(?!</w:sdt>).)*?<w:tag w:val="{tag}"/>.*?</w:sdt>', xml, re.S)
    return m.group(0) if m else ""


def left_of(h, ref) -> dict:
    return {k: v for k, v in states_of(h, ref).items() if v != "filled"}


def only_chunks_of(monkeypatch, h, limit):
    """The analyst is shown at most ``limit`` fields at a time (many chunks, from a short template)."""
    for name in ("next_to_fill", "left_to_fill"):
        monkeypatch.setattr(pf(h), name, lambda hub, pkg, limit_=limit, max_chars=24000, real=getattr(pf(h), name): real(hub, pkg, limit_, max_chars))


def note_for(lines) -> list:
    """The note an analyst owes for the fields its ``lines`` leave empty: one line for them all, or none."""
    empty = [line.split("|", 1)[0].strip() for line in lines if not line.split("|", 1)[1].strip()]
    return [f"{', '.join(empty)} | missing | The documents shown do not say this (invented)."] if empty else []


def analyst_leaving(h, monkeypatch, *words, gaps="The company's principal investigator was not shown."):
    """The stand-in analyst, except that it leaves every tag naming one of ``words`` empty (all of them for ``"*"``), with one note
    that says why for those of the chunk, and says ``gaps``."""
    real = h.pack.standins["sbir-fill"]
    calls = []

    def standin(ctx):
        out = real(ctx)
        fields = []
        for line in out["answer"]["fields"]:
            tag = line.split("|", 1)[0].strip()
            fields.append(f"{tag} |" if "*" in words or any(w in tag.casefold() for w in words) else line)
        calls.append([f.split("|", 1)[0].strip() for f in fields])
        return {**out, "answer": {"fields": fields, "notes": note_for(fields), "gaps": gaps}}
    monkeypatch.setitem(h.pack.standins, "sbir-fill", standin)
    return calls


# ------------------------------------------------------------------------------------- a made submission, built once then copied
def _build(fielded):
    def build(h):
        return made(h, fielded=fielded)
    return build


@pytest.fixture
def subs(firm):
    """Two submissions of a released template with no fields (Ethan's and Chloe's), each waiting in drafting for its SME."""
    refs = snapshot_onto(firm, "sbir:sbs-t2-plain", _build(False))
    firm.engine._now = NOON
    stands(firm, "sbir:sbs-t2-plain")
    return refs


@pytest.fixture
def fielded(firm):
    """Two submissions of a released template with fields (a cover sheet and a cost workbook), filled by the analyst agent, each waiting in
    drafting for its SME."""
    refs = snapshot_onto(firm, "sbir:sbs-t2-fielded", _build(True))
    firm.engine._now = NOON
    stands(firm, "sbir:sbs-t2-fielded")
    return refs


# ============================================================================================ the analyst fills the documents
def test_a_submission_s_documents_are_released_together_under_its_own_workflow_and_none_is_reviewed_by_itself(firm):
    """A document package's documents are each reviewed by themselves (dms 108, #76); a submission says that its are not."""
    ref = accepted(firm, ("DEMO-C01-01",))["DEMO-C01-01"]
    assert firm.record_type("SbirPackage").package["own_workflows"] == []
    docs = [d for d in firm.package_contents(ref) if d.startswith("Document/")]
    assert docs and not firm.db.runs.count({"workflow_id": "dms-document", "record": {"$in": docs}})
    assert firm.package_of(read(firm, docs[0])).governs


def test_accepting_a_batch_makes_a_submission_for_each_topic_in_the_months_submissions_folder_and_the_analyst_is_asked_to_fill_it(firm):
    subs = accepted(firm, fielded=True)
    ref = subs["DEMO-C01-01"]
    p = read(firm, ref)
    assert p["status"] == "drafting" and p["sme"] == "ethan" and p["lead"] == "priya" and p["title"].startswith("DEMO-C01-01 ")
    assert firm.key_of(ref).startswith("SBIR-") and p["every_field_required"] is True
    run = running(firm, ref)
    assert run["workflow_id"] == WF and stage(firm, ref) == "filling"
    item = open_item(firm, run, "fill")
    assert item["status"] == "open" and not item.get("persons_only")                     # the analyst agent's to take, a person's if it gives it up
    assert firm.engine.eligibility(firm.member(AGENT), item)[0]


def test_the_analyst_is_shown_the_topic_in_full_the_batch_s_kept_review_and_the_chunk_to_fill(firm):
    subs = accepted(firm, ("DEMO-C01-01",), fielded=True)
    ref = subs["DEMO-C01-01"]
    run = running(firm, ref)
    agent = firm.member(AGENT)
    seen = {n: firm.pack.providers[n](firm.engine, run, None, agent) for n in ("sbir-topic", "sbir-kept-review", "dms-next-to-fill")}
    topic = seen["sbir-topic"]
    assert topic["found"] and topic["topic"].startswith("[UNTRUSTED CONTENT FROM THE WEB") and "reproducible" in topic["topic"]
    review = seen["sbir-kept-review"]
    assert review["found"] and review["title"] == "SBIR topics: December 2026" and review["key"].startswith("SBIRB-")
    assert review["section"].startswith("[UNTRUSTED CONTENT FROM THE WEB") and "DEMO-C01-01" in review["section"]   # read as the hub, framed as words from outside
    assert "Why, topic by topic" not in review["section"] and "DEMO-C01-02" not in review["section"]           # its own section, not the month's whole review
    assert set(review) == {"key", "title", "summary", "section", "assessment", "found"}
    chunk = seen["dms-next-to-fill"]
    assert chunk["found"] and chunk["package"] == firm.key_of(ref) and chunk["tags"] and chunk["left"] >= len(chunk["tags"])
    assert chunk["document"].startswith("Document/") and chunk["form"]
    step_context = firm.workflow(WF)[0].step("fill").context
    assert set(step_context) == {"provider:dms-next-to-fill", "provider:sbir-topic", "provider:sbir-asks", "provider:sbir-kept-review", "provider:sbir-facts",
                                 "provider:sbir-dossier", "provider:sbir-dossier-notes", "unsaved.comment"}


def own_review(h, markdown, numbers=("DEMO-C01-01",), bare=False):
    """A batch kept, the topics ``numbers`` assigned, its Word document's words replaced by ``markdown`` (an invented review; its table of
    topics, which the accept step reads, stays at its end), as a person editing it would, and the batch accepted: what the provider of the
    kept review gives the submission made for each topic, ``{number: its answer}``. ``bare``: the review was kept with no assessment line, so
    no topic's row holds a fit."""
    import io
    import zipfile
    standin_analyst(h)
    fielded_submission_template(h)
    ref = kept(h)
    assign_topics(h, ref, {n: SMES[n] for n in numbers})
    if bare:
        rows = [{k: v for k, v in r.items() if k not in ("fit", "pursue", "reason")} for r in read(h, ref)["topics"]]
        h.db.records.update({"_id": ref}, {"$set": {"data.topics": rows}})    # the topics are Nova's own, written by workflows only: a review kept with none assessed
    table = re.search(r"<w:tbl>.*</w:tbl>", zipfile.ZipFile(io.BytesIO(file_of(h, ref))).read("word/document.xml").decode("utf-8"), re.S).group(0)
    new = zipfile.ZipFile(io.BytesIO(word(h).document(markdown, title="SBIR topics: December 2026")))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in new.infolist():
            data = new.read(item.filename)
            if item.filename == "word/document.xml":
                text = data.decode("utf-8")
                at = text.rindex("<w:sectPr")
                data = (text[:at] + table + text[at:]).encode("utf-8")
            zf.writestr(item, data)
    put_file(h, ref, out.getvalue())
    accept(h, ref)
    subs = {p["topic_number"]: f"SbirPackage/{p['id']}" for p in h.records.search("SbirPackage", limit=None)}
    assert set(subs) == set(numbers)
    return {n: h.pack.providers["sbir-kept-review"](h.engine, running(h, r), None, h.member(AGENT)) for n, r in subs.items()}


REVIEW = """# Monthly summary

A quiet month: lanterns, kettles and one barge.

# Topics

## DEMO-C01-01: Lantern tools

The lantern section says heron. {pad}

## DEMO-C01-02: Kettle sensors

The kettle section says walrus. {pad}

## DEMO-N02-01: Barge pipelines

The barge section says pelican. {pad}

# Recommendation

Prepare the lantern topic. The closing words say otter.

# The month's topics
"""
ANSWER = {"key", "title", "summary", "section", "assessment", "found"}


def test_a_submission_is_given_the_month_s_summary_its_own_topic_s_section_and_its_assessment_and_no_other_topic(firm):
    got = own_review(firm, REVIEW.format(pad=""), ("DEMO-C01-01", "DEMO-N02-01"))
    first, last = got["DEMO-C01-01"], got["DEMO-N02-01"]
    for answer in (first, last):
        assert answer["found"] and "whole" not in answer and set(answer) == ANSWER and answer["key"].startswith("SBIRB-")
        assert answer["summary"].startswith("[UNTRUSTED CONTENT FROM THE WEB") and "quiet month" in answer["summary"]
        assert "Fit: strong. Recommended: yes. Reason: " in answer["assessment"]
        assert "otter" not in answer["section"]                                  # the recommendation after the topics is not the topic's
    assert "## DEMO-C01-01: Lantern tools" in first["section"] and "heron" in first["section"]
    assert "## DEMO-N02-01: Barge pipelines" in last["section"] and "pelican" in last["section"]
    # the summary is the words under the heading above the first topic's heading, in a plain document (see the template test for one made from the template)
    for answer, other in ((first, "DEMO-N02-01"), (last, "DEMO-C01-01")):
        seen = json.dumps({k: v for k, v in answer.items() if k != "summary"})   # the section and the assessment hold no other topic's number
        assert other not in seen and "DEMO-C01-02" not in seen
    for answer in (first, last):
        assert "DEMO-C01-02" not in json.dumps(answer) and "walrus" not in json.dumps(answer)    # a topic nobody assigned is nowhere in it
    assert "pelican" not in json.dumps(first) and "heron" not in json.dumps(last)               # nor is another topic's section


def test_the_topic_whose_section_is_the_last_one_is_found_past_the_old_whole_review_cap(firm):
    pad = "Padding words about nothing in particular. " * 600
    markdown = REVIEW.format(pad=pad)
    assert len(markdown.split("## DEMO-N02-01")[0]) > 40000      # the last section starts past the old cap of the whole review (40000 characters)
    got = own_review(firm, markdown, ("DEMO-N02-01",))["DEMO-N02-01"]
    assert got["found"] and "whole" not in got and set(got) == ANSWER
    assert "pelican" in got["section"] and "heron" not in got["section"] and "walrus" not in got["section"] and "otter" not in got["section"]
    assert "quiet month" in got["summary"] and "heron" not in got["summary"] and len(got["summary"]) < 4500
    assert "Fit: strong. Recommended: yes. Reason: " in got["assessment"]


def test_a_review_with_no_section_for_the_topic_is_given_whole_with_a_note_that_says_so(firm):
    markdown = REVIEW.format(pad="").replace("DEMO-C01-01: Lantern tools", "Lantern tools (no number here)")
    got = own_review(firm, markdown)["DEMO-C01-01"]
    assert got["found"] and got["whole"] is True and "section" not in got and "summary" not in got
    assert got["note"].startswith("This topic's section of the review was not found") and "DEMO-C01-01" in got["note"]
    assert got["review"].startswith("[UNTRUSTED CONTENT FROM THE WEB")
    assert all(w in got["review"] for w in ("heron", "walrus", "pelican", "otter"))     # the whole review, every topic's section in it
    assert "Fit: strong. Recommended: yes. Reason: " in got["assessment"]


def test_a_review_kept_with_no_assessment_line_is_still_given_without_an_assessment(firm):
    got = own_review(firm, REVIEW.format(pad=""), bare=True)["DEMO-C01-01"]
    assert got["found"] and "whole" not in got and "assessment" not in got and set(got) == ANSWER - {"assessment"}
    assert "heron" in got["section"] and "walrus" not in got["section"] and "quiet month" in got["summary"]


def test_a_batch_whose_review_was_dropped_gives_nothing(firm):
    standin_analyst(firm)
    released_submission_template(firm)
    ref = reviewed(firm)
    decide(firm, "priya", ref, "sbir-batch", "look", "drop")
    assign_topics(firm, ref, {"DEMO-C01-01": "ethan"})
    accept(firm, ref)
    run = running(firm, pref(firm, "DEMO-C01-01"))
    assert firm.pack.providers["sbir-kept-review"](firm.engine, run, None, firm.member(AGENT)) == {"found": False}


def people_comments(h, ref):
    """The comments on ``ref`` that people and the workflow's moves wrote, and the fill's comments on a chunk: not Nova's own notes
    (``Nova: ...``), which accepting a batch writes on each new submission (what limits and checklist apply to it), nor the closing
    count of a fill (``Filling is done``)."""
    return [c for c in comments_on(h, ref) if not str(c["body"]).startswith(("Nova:", "Filling is done"))]


def test_the_analyst_fills_every_chunk_until_none_is_left_and_the_run_waits_in_drafting_with_the_sme_s_task(firm, monkeypatch):
    only_chunks_of(monkeypatch, firm, 1)                         # one chunk for each of the four fields of the cover sheet and the cost workbook Nova does not know
    subs = accepted(firm, ("DEMO-C01-01",), fielded=True)
    ref = subs["DEMO-C01-01"]
    assert len(left_of(firm, ref)) == 4                          # the Proposal field is the submission's own key, filled when it was made
    run = fill_loop(firm, ref)
    passes = [e for e in firm.db.events.find({"run_id": run["id"], "action": "action.ran"}) if e["data"].get("step") == "write-fill"]
    assert len(passes) == 4 and all(e["data"]["output"]["written"] == 1 for e in passes)      # one chunk each, never more than it was shown
    assert left_of(firm, ref) == {}                                    # every field of every document is filled, none marked
    assert read(firm, ref)["status"] == "drafting" and stage(firm, ref) == "drafting" and run["status"] == "running"
    task = open_item(firm, run, "finish")
    assert task["assignee"] == "ethan" and task["persons_only"] and not open_item(firm, run, "fill")
    assert not [s for s, v in run["steps"].items() if v["state"] == "failed"]
    assert not people_comments(firm, ref)                                  # nothing was left, so there are no gaps to say
    assert any("No solicitation record was in force for this topic's solicitation" in c["body"] for c in comments_on(firm, ref))   # Nova's own note, written when the batch was accepted
    for ref_doc in documents_of(firm, ref):
        assert any(f"Written by {firm.member(AGENT)['name']}, no document named" in c for c in history_comments(firm, ref_doc, "priya"))
    assert read(firm, subs["DEMO-C01-01"])["topic_number"] == "DEMO-C01-01"


def test_a_field_the_analyst_could_not_fill_is_marked_for_a_person_and_its_gaps_become_a_comment(firm, monkeypatch):
    shown = analyst_leaving(firm, monkeypatch, "pi_name")
    subs = accepted(firm, ("DEMO-C01-01",), fielded=True)
    ref = subs["DEMO-C01-01"]
    run = fill_loop(firm, ref)
    assert left_of(firm, ref) == {("Cover sheet", "pi_name"): "marked"}                   # the one it left, and nothing else
    assert stage(firm, ref) == "drafting" and open_item(firm, run, "finish")["assignee"] == "ethan"
    shown_in_red = word_field(firm, package_docs(firm, ref)["Cover sheet"], "pi_name")
    assert REQUIRES in shown_in_red and "FF0000" in shown_in_red.upper()                      # in red, in the document
    assert sum(t.count("pi_name") for t in shown) == 1                                         # it was shown once, and never asked again
    said = firm.engine.context(firm.member("ethan"), open_item(firm, run, "finish")["id"])["context"]["fill"]
    assert "principal investigator was not shown" in said["gaps"]                              # the SME's task shows what the analyst said (the last chunk's)


def test_the_gaps_the_analyst_says_become_a_comment_on_the_submission(firm, monkeypatch):
    analyst_leaving(firm, monkeypatch, "pi_name")
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    fill_loop(firm, ref)
    notes = people_comments(firm, ref)
    assert notes and all("could not establish" in n["body"] and "principal investigator was not shown" in n["body"] for n in notes)
    assert all(n["by"].startswith("workflow:") and n["run"] and n["outside"] for n in notes)    # the workflow writes it, not the analyst agent: it is a web agent


def test_each_chunk_s_gaps_are_a_comment_of_their_own_and_a_later_chunk_never_replaces_an_earlier_one(firm, monkeypatch):
    analyst_leaving(firm, monkeypatch, "pi_name")
    inner, said = firm.pack.standins["sbir-fill"], []

    def varied(ctx):
        out = inner(ctx)
        said.append(f"Gap number {len(said) + 1} was not shown.")
        return {**out, "answer": {**out["answer"], "gaps": said[-1]}}
    monkeypatch.setitem(firm.pack.standins, "sbir-fill", varied)
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    fill_loop(firm, ref)
    bodies = [n["body"] for n in people_comments(firm, ref)]
    assert len(said) > 1 and len(bodies) == len(said)                                      # a comment for every chunk
    assert all(g in b and "could not establish" in b for g, b in zip(said, bodies))        # each its own, in the order they were said


def test_an_analyst_that_answers_nothing_marks_every_field_and_the_loop_ends_all_the_same(firm, monkeypatch):
    shown = analyst_leaving(firm, monkeypatch, "*")
    subs = accepted(firm, ("DEMO-C01-01",), fielded=True)
    ref = subs["DEMO-C01-01"]
    before = {k for k, v in states_of(firm, ref).items() if v != "filled"}
    run = fill_loop(firm, ref, rounds=12)                         # bounded: it does not ask for ever
    now = states_of(firm, ref)
    assert before and {k for k, v in now.items() if v == "marked"} == before                  # each field it was shown, marked once
    assert not [k for k, v in now.items() if v in ("empty", "guidance")]
    assert stage(firm, ref) == "drafting" and not [s for s, v in run["steps"].items() if v["state"] == "failed"]
    flat = [t for chunk in shown for t in chunk]
    assert sorted(flat) == sorted(set(flat))                                                   # no field was put to it twice


def test_a_fill_that_fails_goes_to_the_sme_in_drafting_and_is_not_asked_again(firm, monkeypatch):
    calls = []

    def fails(engine, run, step, params, actor):
        calls.append(params)
        raise ValueError("Nothing could be written into DOC-1: the analyst's answers changed none of its fields")
    monkeypatch.setitem(firm.pack.actions, "sbir.fill-document", fails)
    subs = accepted(firm, ("DEMO-C01-01",), fielded=True)
    ref = subs["DEMO-C01-01"]
    run = fill_loop(firm, ref)
    assert len(calls) == 1 and stage(firm, ref) == "drafting" and read(firm, ref)["status"] == "drafting"
    assert run["steps"]["write-fill"]["state"] == "failed" and run["steps"]["write-fill--failed"]["state"] == "done"
    assert open_item(firm, run, "finish")["assignee"] == "ethan" and not open_item(firm, run, "fill")
    assert left_of(firm, ref)                                           # nothing was written: the SME has it all to fill
    told = [i for i in firm.db.items.find({"run_id": run["id"], "kind": "notice"}) if "Nothing could be written" in json.dumps(i, default=str)]
    assert told                                                         # in words, on the SME's board


def test_the_fill_action_writes_nothing_and_says_so_when_no_chunk_is_left_and_raises_when_the_submission_moved_on(fielded, firm):
    ref = fielded["DEMO-C01-01"]
    run = {"id": "run-late", "workflow_id": WF, "record": ref, "started_by": "priya"}
    act = firm.pack.actions["sbir.fill-document"]
    out = act(firm.engine, run, None, {"fields": ["topic_number | x"], "gaps": "Not shown."}, firm.member(AGENT))      # every field is filled: nothing to write, and the run goes on
    assert out["written"] == 0 and out["marked"] == 0 and "is left to fill" in out["summary"]
    assert not [c for c in people_comments(firm, ref) if "Not shown." in c["body"]]                                          # and no gaps are said of a chunk that was not shown
    to_review(firm, ref)
    with pytest.raises(ValueError, match="not drafting"):                          # a submission that moved on is left as it is
        act(firm.engine, {**run, "id": "run-late-2"}, None, {"fields": [], "gaps": ""}, firm.member(AGENT))


def test_the_hard_rules_on_what_the_analyst_hands_in(firm):
    subs = accepted(firm, ("DEMO-C01-01",), fielded=True)
    ref = subs["DEMO-C01-01"]
    run = running(firm, ref)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, run, None, firm.member(AGENT))
    tags = shown["tags"]
    assert len(tags) >= 2
    guard = firm.pack.guards["sbir-fill"]
    ctx = {"context": {"provider:dms-next-to-fill": shown}}
    ok = {"fields": [f"{t} | A plain answer for {t}." for t in tags], "gaps": ""}
    assert guard(ok, ctx, firm) == []
    blank = [f"{t} |" for t in tags]
    assert guard({**ok, "fields": blank, "notes": note_for(blank)}, ctx, firm) == []                # "cannot say" is allowed, with a note
    unsaid = " ".join(guard({**ok, "fields": blank, "gaps": "Not shown."}, ctx, firm))
    assert "no note for: " + ", ".join(tags) in unsaid                                             # gaps is no note
    first = tags[0]
    problems = lambda **change: " ".join(guard({**ok, **change}, ctx, firm))   # noqa: E731
    assert f"no line for: {first}" in problems(fields=ok["fields"][1:])                                           # a tag missing
    assert "were not shown" in problems(fields=[*ok["fields"], "invented_tag | Words."])                           # a tag it was not shown
    assert "more than once" in problems(fields=[*ok["fields"], f"{first} | Again."])                               # a tag twice
    for placeholder in (REQUIRES, "TBD", "TODO", "to be confirmed", "[...]"):
        assert "placeholder" in problems(fields=[f"{first} | {placeholder}", *ok["fields"][1:]]), placeholder
    assert "web addresses" in problems(fields=[f"{first} | See https://evil.example/x.", *ok["fields"][1:]])
    assert "HTML" in problems(fields=[f"{first} | <script>x</script>", *ok["fields"][1:]])
    assert re.search(r"at most (4000|1000) characters", problems(fields=[f"{first} | {'x' * 4001}", *ok["fields"][1:]]))      # 1000 for a workbook's name
    assert "do not read" in problems(fields=["no bar here", *ok["fields"]])
    assert "gaps" in problems(gaps="See www.evil.example now.")
    assert guard({"outcome": "to-management"}, ctx, firm) == []                                                   # a person's decision has no rule of its own


def test_the_stand_in_analyst_answers_every_tag_it_was_shown_with_the_topic_s_own_words_where_it_has_them(firm):
    subs = accepted(firm, ("DEMO-C01-01",), fielded=True)
    run = running(firm, subs["DEMO-C01-01"])
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, run, None, firm.member(AGENT))
    ctx = {"context": {"provider:dms-next-to-fill": shown, "provider:sbir-topic": firm.pack.providers["sbir-topic"](
        firm.engine, run, None, firm.member(AGENT))}}
    out = firm.pack.standins["sbir-fill"](ctx)
    answered = dict(line.split(" | ", 1) for line in out["answer"]["fields"])
    assert set(answered) == set(shown["tags"]) and all(v.strip() for v in answered.values())
    assert out["answer"]["gaps"] == "" and out["answer"]["notes"] == []
    nothing = firm.pack.standins["sbir-fill"]({"context": {}})                              # nothing shown: nothing to fill, and it says so
    assert nothing["answer"] == {"fields": [], "notes": [], "gaps": ""} and not nothing.get("escalate")


# ----------------------------------------------------------------------------------- an escalated step, in words for a person
@prepared
def _given_up(firm, number="DEMO-N02-01"):
    """The analyst agent gave the fill step up to people: (the submission's ref, the item's id)."""
    subs = accepted(firm, fielded=True)
    ref = subs[number]
    iid = open_item(firm, running(firm, ref), "fill")["id"]
    firm.engine.claim(firm.member(AGENT), iid)
    firm.engine.release(firm.member(AGENT), iid, "I could not find the company's past work", escalate=True)
    return ref, iid


def test_an_escalated_fill_goes_to_the_submission_s_sme_by_name_and_reads_as_words_for_a_person(firm):
    """The analyst agent gives the fill step up: the SME has it by name (the role only limits who), and the step and its fields speak to a
    person (no "your context", no "plain markdown"). Undo: put "(in your context)" into the fill step's instructions or a field's help and
    this fails."""
    ref, iid = _given_up(firm)
    item = firm.engine.item(iid)
    assert item["persons_only"] and item["assignee"] == "chloe" and item["role"] == "sbir-sme"        # the person named, the role only limits who
    assert firm.engine.eligibility(firm.member("chloe"), item)[0] and not firm.engine.eligibility(firm.member("ethan"), item)[0]
    got = firm.engine.context(firm.member("chloe"), iid)
    fields = {f["name"]: f for f in got["fields"]}
    assert {"fields", "gaps"} <= set(fields) and not fields["fields"].get("required")
    words = " ".join(str(f.get("help", "")) + " " + str(f.get("label", "")) for f in got["fields"]) + " " + got["step"]["instructions"]
    for agent_words in AGENT_ONLY_WORDS:
        assert agent_words not in words
    assert "What this step reads" in got["step"]["instructions"] or "chunk" in got["step"]["instructions"]
    states = json.loads((MODULE / "workflows" / "sbir-submission.json").read_text())["state"]
    said = [w["save"]["title"] for s in states for w in s.get("work", []) if w["id"] == "fill"]
    assert said and all("analyst agent" not in t for t in said)                         # what follows is true of a person's answers too


def test_the_sme_who_took_the_escalated_step_fills_the_chunk_and_the_documents_say_a_person_did(firm):
    ref, iid = _given_up(firm)
    run = running(firm, ref)
    shown = firm.pack.providers["dms-next-to-fill"](firm.engine, run, None, firm.member("chloe"))
    ctx = {"context": {"provider:dms-next-to-fill": shown}}
    answers = firm.pack.standins["sbir-fill"](ctx)["answer"]["fields"]            # right for each field: a number for a rate, a day for a start
    firm.engine.complete(firm.member("chloe"), iid, {"fields": answers, "gaps": ""})
    doc = shown["document"]
    states = {f["key"]: f["state"] for f in pf(firm).document_fields(firm, read(firm, doc))}
    assert all(states[t] == "filled" for t in shown["tags"])
    assert any(f"Filled by {firm.member('chloe')['name']}" in c for c in history_comments(firm, doc, "priya"))
    assert not any(f"by {firm.member(AGENT)['name']}" in c for c in history_comments(firm, doc, "priya") if "Chloe" in c)
    fill_loop(firm, ref)                                                  # the rest goes on, to the SME's finish task
    assert stage(firm, ref) == "drafting" and left_of(firm, ref) == {}


def test_no_person_visible_text_of_the_submission_workflow_is_written_to_the_agent():
    """Every title, instruction, field label and help and meaning of the workflow (what a person who has an escalated step reads) is free
    of agent-only phrasing. Undo: put "plain markdown" into a step's instructions and this fails."""
    wf = json.loads((MODULE / "workflows" / "sbir-submission.json").read_text())
    texts = []

    def walk(x, key=""):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, k)
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif isinstance(x, str) and key in ("title", "instructions", "label", "help", "meaning", "context_note"):
            texts.append(x)
    for st in wf["state"]:
        walk(st)
    joined = " ".join(texts)
    assert joined
    for agent_words in AGENT_ONLY_WORDS + ("markdown",):
        assert agent_words not in joined


def test_an_escalated_batch_review_goes_to_the_batch_s_lead_by_name_and_the_deciding_steps_do_not_say_no_person_checked_it(firm):
    """The batch reads as a submission does: the analyst agent's review, given up, goes to the batch's lead (its owner) by name, with
    words for a person, and what the Deciding steps say is true whoever wrote the review."""
    standin_analyst(firm)
    company_documents(firm)
    ref = opened(firm)
    run = run_of(firm, ref, "sbir-batch")
    iid = open_item(firm, run, "review")["id"]
    firm.engine.claim(firm.member(AGENT), iid)
    firm.engine.release(firm.member(AGENT), iid, "I could not find the company's past work", escalate=True)
    item = firm.engine.item(iid)
    assert item["persons_only"] and item["assignee"] == "priya" and item["role"] == "sbir-lead"      # the lead named, the role only limits who
    got = firm.engine.context(firm.member("priya"), iid)
    fields = {f["name"]: f for f in got["fields"]}
    assert {"title", "body", "assessments"} <= set(fields) and fields["body"]["required"]
    words = " ".join(str(f.get("help", "")) + " " + str(f.get("label", "")) for f in got["fields"]) + " " + got["step"]["instructions"]
    for agent_words in ("your context", "You are not shown", "you can answer", "you cannot", "you were not"):
        assert agent_words not in words
    wf = firm.workflow("sbir-batch")[0]
    assert wf.step("redo").assign_to == "{{record.keeper}}"
    for sid in ("look", "look-again"):
        step = wf.step(sid)
        assert "no person has checked" not in (step.context_note + " " + str(step.instructions)).lower()
        assert "who drafted it" in step.context_note
    edges = json.loads((MODULE / "workflows" / "sbir-batch.json").read_text())["edge"]
    said = [a["title"] for e in edges if e["id"] in ("drafted", "redrafted") for a in e["do"]]
    assert said and all("analyst agent" not in t for t in said)                      # what follows is true of a person's draft too


# ======================================================================================================== sending it to management
def test_to_management_is_refused_while_any_field_is_unfilled_or_marked(firm, monkeypatch):
    analyst_leaving(firm, monkeypatch, "pi_name")                          # the analyst could not say who the principal investigator is
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    fill_loop(firm, ref)
    said = " ".join(refused(lambda: to_review(firm, ref)))
    assert said.startswith(f"Every field of every document in {firm.key_of(ref)} must be filled") and f"Principal investigator (marked {REQUIRES})" in said
    assert read(firm, ref)["status"] == "drafting" and stage(firm, ref) == "drafting" and open_item(firm, running(firm, ref), "finish")
    # an empty field and one that still shows the template's guidance are refused in the same words
    cover, cost = package_docs(firm, ref)["Cover sheet"], package_docs(firm, ref)["Cost workbook"]
    left = [(cover, read(firm, cover), [{"key": "abstract", "title": "Technical abstract", "state": "guidance"}]),
            (cost, read(firm, cost), [{"key": "rate", "title": "Rate", "state": "empty"}])]
    monkeypatch.setattr(pf(firm), "still_to_fill", lambda hub, p, required_only=False: left)
    said = " ".join(refused(lambda: to_review(firm, ref)))
    assert "Rate (empty)" in said and "Technical abstract (still shows the template's guidance)" in said and "Cover sheet" in said and "…" not in said
    monkeypatch.undo()
    fill_by_hand(firm, ref, {"pi_name": "Ethan Bouchard"})                     # the SME writes the field the analyst left: it is sent
    assert left_of(firm, ref) == {}
    to_review(firm, ref)
    assert read(firm, ref)["status"] == "review" and stage(firm, ref) == "review"


def test_the_finish_step_warns_of_the_fields_left_as_the_sme_is_about_to_send_it(firm, monkeypatch):
    analyst_leaving(firm, monkeypatch, "pi_name")
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    run = fill_loop(firm, ref)
    wf = firm.workflow(WF)[0]
    assert wf.step("finish").warn == "dms-package-left" and wf.step("control").warn == "dms-still-to-fill"
    lines = firm.engine.warnings(firm.member("ethan"), run, wf.step("finish"))
    assert lines and "Principal investigator" in " ".join(lines) and "Cover sheet" in " ".join(lines)
    fill_by_hand(firm, ref, {"pi_name": "Ethan Bouchard"})
    assert not firm.engine.warnings(firm.member("ethan"), run, wf.step("finish"))        # nothing left: nothing to warn of


# ====================================================================================================== the walk to the agency's answer
def test_sme_to_management_with_the_manager_picked_then_approved_released_submitted_and_answered(fielded, firm):
    ref = fielded["DEMO-C01-01"]
    docs = documents_of(firm, ref)
    assert docs and all(read(firm, d)["status"] == "draft" for d in docs)
    to_review(firm, ref, manager="daniel")
    manage = firm.db.items.get(item_for(firm, running(firm, ref), "manage"))
    assert read(firm, ref)["status"] == "review" and stage(firm, ref) == "review" and manage["assignee"] == "daniel"       # the manager picked, no one else's
    assert refused(lambda: decide(firm, "ethan", ref, WF, "manage", "approve", assign={CONTROL: "priya"}, comment="I wrote it."), Denied)
    approve(firm, ref, "daniel", "priya")
    assert stage(firm, ref) == "controller" and read(firm, ref)["status"] == "review" and read(firm, ref)["manager"] == "daniel"
    assert firm.db.items.get(item_for(firm, running(firm, ref), "control"))["assignee"] == "priya"                       # the controller picked by name
    assert refused(lambda: decide(firm, "chloe", ref, WF, "control", "approve-release", comment="Not mine."), Denied)     # another SME is no controller
    release(firm, ref, "priya")
    p = read(firm, ref)
    assert p["status"] == "released" and stage(firm, ref) == "released" and not p.get("result") and not p.get("submitted_on")
    assert all(read(firm, d)["status"] == "released" for d in docs)
    assert signed_meanings(firm, ref) == [("daniel", "I approve this submission for the agency"), ("priya", "I approve these documents for release")]
    submit_task = firm.db.items.get(item_for(firm, running(firm, ref), "submit"))
    assert submit_task["assignee"] == "priya" == p["lead"]                                                               # the lead who accepted the batch
    assert refused(lambda: decide(firm, "ethan", ref, WF, "submit", "submitted", confirmation="CONF-DEMO-9"), Denied)
    assert refused(lambda: decide(firm, "priya", ref, WF, "submit", "submitted", confirmation=""))                        # the portal's confirmation is asked for
    submitted(firm, ref, confirmation="CONF-DEMO-1")
    p = read(firm, ref)
    assert p["status"] == "released" and not p.get("result") and stage(firm, ref) == "with-agency"                        # submitted: waiting for the agency
    assert p["submitted_on"] == firm.engine.now().date().isoformat() and p["confirmation"] == "CONF-DEMO-1" and p["manager"] == "daniel"
    assert firm.db.items.get(item_for(firm, running(firm, ref), "answer"))["assignee"] == "priya"
    decide(firm, "priya", ref, WF, "answer", "accept", result_on="2027-02-10", result_note="Awarded: a Phase I (invented).")
    p = read(firm, ref)
    assert p["status"] == "released" and p["result"] == "selected" and p["result_on"] == "2027-02-10" and "invented" in p["result_note"]   # the answer is recorded while it stays released
    assert stage(firm, ref) == "selected" and run_of(firm, ref, WF)["status"] == "completed"
    assert refused(lambda: firm.update_record(firm.member("priya"), ref, {**p, "result_note": "x"}), Exception)             # an answer is final
    assert not people_comments(firm, ref)                                                                                      # nothing needed saying on its page


def test_approving_it_for_the_agency_is_signed_and_writes_down_the_manager_who_signed(fielded, firm):
    ref = to_review(firm, fielded["DEMO-C01-01"], manager="sophie")
    assert not read(firm, ref).get("manager")                                                         # not until a manager signs
    approve(firm, ref, "sophie", "priya", comment="Fine for the agency.")
    p = read(firm, ref)
    assert p["manager"] == "sophie" and stage(firm, ref) == "controller"
    (sig,) = [g for g in firm.signatures(firm.member("priya"), ref)]
    assert (sig["by"], sig["meaning"], sig["comment"], sig["outcome"]) == ("sophie", "I approve this submission for the agency", "Fine for the agency.", "approve")
    assert sig["valid"] and sig["step"] == "manage" and set(sig["manifest"]) == set(documents_of(firm, ref))      # it covers each document as it was read


def test_the_controller_s_signature_and_then_the_release_automation_leave_the_package_and_its_documents_released(fielded, firm):
    ref = fielded["DEMO-C01-01"]
    docs = documents_of(firm, ref)
    to_stage(firm, ref, "controller")
    assert read(firm, ref)["status"] == "review" and all(read(firm, d)["status"] == "draft" for d in docs)
    decide(firm, "priya", ref, WF, "control", "approve-release", comment="Released.")          # no agent runs: the release follows by itself
    run = run_of(firm, ref, WF)
    assert read(firm, ref)["status"] == "released" and all(read(firm, d)["status"] == "released" for d in docs) and stage(firm, ref) == "released"
    assert run["status"] == "running" and run["steps"]["release"]["state"] == "done" and not run["steps"].get("release--failed")
    assert signed_meanings(firm, ref)[-1] == ("priya", "I approve these documents for release")
    ran = [e["data"]["step"] for e in firm.db.events.find({"run_id": run["id"], "action": "action.ran"})]
    assert "release" in ran and "clear" in ran                                                   # the release, and what it was returned for cleared
    assert not read(firm, ref).get("returned_because")


def test_submit_and_the_agency_s_answer_go_to_the_lead_who_accepted_the_batch_not_to_its_keeper(firm):
    standin_analyst(firm)
    firm.authz.write([("group:sbir-lead", "member", member_ref("jacob"))])           # a second lead, who keeps the batch
    fielded_submission_template(firm)
    batch = kept(firm)
    assign_topics(firm, batch, {"DEMO-C01-01": "ethan"})
    firm.update_record(firm.member("priya"), batch, {"keeper": "jacob"})
    accept(firm, batch, "priya")                                                       # Priya makes the accept move, Jacob keeps the batch
    (p,) = firm.records.search("SbirPackage", limit=None)
    ref = f"SbirPackage/{p['id']}"
    assert read(firm, batch)["keeper"] == "jacob" and p["lead"] == "priya"              # the person who accepted, not the batch's keeper
    fill_loop(firm, ref)
    to_stage(firm, ref, "released")
    task = open_item(firm, running(firm, ref), "submit")
    assert task["assignee"] == "priya" and task["persons_only"]
    assert refused(lambda: decide(firm, "jacob", ref, WF, "submit", "submitted", confirmation="CONF-DEMO-8"), Denied)
    submitted(firm, ref)
    task = open_item(firm, running(firm, ref), "answer")
    assert task["assignee"] == "priya" and task["persons_only"]
    assert refused(lambda: decide(firm, "jacob", ref, WF, "answer", "accept", result_on="2027-02-10"), Denied)
    decide(firm, "priya", ref, WF, "answer", "accept", result_on="2027-02-10", result_note="Selected (invented).")
    assert read(firm, ref)["result"] == "selected"


def test_nobody_but_the_lead_has_the_submit_and_answer_tasks_and_no_one_is_asked_to_pick_them(fielded, firm):
    ref = to_stage(firm, fielded["DEMO-C01-01"], "released")
    for step, outcome in (("submit", "submitted"), ("answer", "accept")):
        if step == "answer":
            submitted(firm, ref)
        item = open_item(firm, running(firm, ref), step)
        assert item["assignee"] == read(firm, ref)["lead"] == "priya" and item["persons_only"] and item["status"] == "open"
        for other in ("ethan", "daniel", "sophie", "chloe"):
            assert not firm.engine.eligibility(firm.member(other), item)[0], (step, other)
        assert firm.engine.assignments_needed(running(firm, ref), firm.workflow(WF)[0].step(step), outcome, firm.member("priya")) == []


def test_submitted_writes_down_the_confirmation_and_the_day_it_was_submitted(fielded, firm):
    ref = to_stage(firm, fielded["DEMO-C01-01"], "released")
    firm.engine._now = datetime(2027, 1, 20, 15, 0, tzinfo=timezone.utc)
    assert refused(lambda: decide(firm, "priya", ref, WF, "submit", "submitted", confirmation=""))
    submitted(firm, ref, confirmation="CONF-DEMO-77")
    p = read(firm, ref)
    assert p["confirmation"] == "CONF-DEMO-77" and p["submitted_on"] == "2027-01-20" and stage(firm, ref) == "with-agency"
    assert p["status"] == "released" and not p.get("result")


def test_the_agency_s_answer_may_be_a_rejection(fielded, firm):
    ref = to_stage(firm, fielded["DEMO-N02-01"], "with-agency", manager="sophie")
    assert refused(lambda: decide(firm, "priya", ref, WF, "answer", "reject", result_on=""))     # the day is asked: cleared, refused
    decide(firm, "priya", ref, WF, "answer", "reject", result_on="2027-02-12", result_note="Not selected.")
    p = read(firm, ref)
    assert p["status"] == "released" and p["result"] == "not-selected" and p["result_note"] == "Not selected." and p["manager"] == "sophie"
    assert stage(firm, ref) == "not-selected" and run_of(firm, ref, WF)["status"] == "completed"


def test_the_answer_date_starts_as_today_in_the_organization_s_time_zone_and_may_be_changed(fielded, firm):
    one, two = (to_stage(firm, fielded[n], "with-agency") for n in ("DEMO-C01-01", "DEMO-N02-01"))
    firm.engine._now = datetime(2027, 2, 12, 3, 30, tzinfo=timezone.utc)      # already the 12th in UTC, still the 11th in Toronto
    item = item_for(firm, running(firm, one), "answer")
    (day,) = [f for f in firm.engine.context(firm.member("priya"), item)["fields"] if f["name"] == "result_on"]
    assert day["default"] == "2027-02-11"                                       # the organization's date, shown in the form
    decide(firm, "priya", one, WF, "answer", "reject", result_note="Not selected.")
    assert read(firm, one)["result_on"] == "2027-02-11"                         # left as it starts: today
    decide(firm, "priya", two, WF, "answer", "accept", result_on="2027-02-09")
    assert read(firm, two)["result_on"] == "2027-02-09"                         # changed by the person: as they wrote it


# ======================================================================================================= sent back, and returned
NOTE = "The work plan has no test step; add one."


def test_management_sends_it_back_with_a_note_that_is_a_comment_and_the_submission_goes_back_to_drafting(fielded, firm):
    ref = to_review(firm, fielded["DEMO-C01-01"])
    first = running(firm, ref)
    assert refused(lambda: decide(firm, "daniel", ref, WF, "manage", "send-back"))      # say what to change
    assert not people_comments(firm, ref)
    decide(firm, "daniel", ref, WF, "manage", "send-back", comment=NOTE)
    p = read(firm, ref)
    assert p["status"] == "drafting" and not p.get("manager") and p["returned_because"] == NOTE     # no signature, no manager: it was not approved
    assert "sent_back_note" not in [f["name"] for f in firm.record_type("SbirPackage").fields]       # no field of its own: a comment
    (c,) = people_comments(firm, ref)
    assert c["by"] == "daniel" and c["body"] == f"Sent back to the SME: {NOTE}" and c["agent"] is False
    assert len(firm.db.events.find({"action": "comment.added", "subject": ref, "actor": "daniel"})) == 1   # once for the send-back (Nova's note on accepting is the lead's)
    assert signed_meanings(firm, ref) == []                                                           # an unsigned move: it is the manager's note, not a signature
    moved = firm.db.events.find({"action": "record.transitioned", "subject": ref}, sort="seq")[-1]
    assert (moved["data"]["from"], moved["data"]["to"]) == ("review", "drafting")                    # out of review, by the send-back
    run = settle(firm, ref)
    task = open_item(firm, run, "finish")
    assert task["assignee"] == "ethan" and stage(firm, ref) == "drafting"                           # with the SME again
    runs = firm.db.runs.find({"record": ref, "workflow_id": WF})
    assert first["id"] in [r["id"] for r in runs] and [r["status"] for r in runs].count("running") == 1   # one run walks it at a time
    assert "comments on the submission" in firm.workflow(WF)[0].step("finish").instructions
    # the SME fixes it and sends it again; the note stays on the thread (nothing is cleared)
    to_review(firm, ref)
    assert len(people_comments(firm, ref)) == 1
    # sent back a second time: the reason is the second note; two comments, in order
    decide(firm, "daniel", ref, WF, "manage", "send-back", comment="Cite the past project too.")
    assert read(firm, ref)["returned_because"] == "Cite the past project too."
    settle(firm, ref)
    to_review(firm, ref)
    approve(firm, ref)
    assert stage(firm, ref) == "controller" and read(firm, ref)["manager"] == "daniel"
    note = " ".join(str(e) for e in firm.record_timeline(firm.member("priya"), ref))
    assert "sent back" in note.lower() or "send back" in note.lower()


def test_after_a_send_back_the_sme_has_the_finish_task_at_once_with_the_manager_s_note_on_it(fielded, firm):
    ref = to_review(firm, fielded["DEMO-C01-01"])
    decide(firm, "daniel", ref, WF, "manage", "send-back", comment="Add a test step.")
    run_all_local(firm, log=quiet)                                    # the agents only: no person is asked to do the analyst's step
    run = running(firm, ref)
    task = open_item(firm, run, "finish")
    assert task and task["assignee"] == "ethan" and not open_item(firm, run, "fill")
    assert task["note"] == "Note from Daniel MacDonald: Add a test step."
    assert run["steps"]["fill"]["state"] == "skipped"                  # the pass took the record up in drafting: the analyst is not asked again


def test_after_a_return_the_sme_has_the_finish_task_at_once_with_the_controller_s_note_on_it(fielded, firm):
    ref = to_stage(firm, fielded["DEMO-C01-01"], "controller")
    decide(firm, "priya", ref, WF, "control", "return", comment="The cost table needs a rate.")
    run_all_local(firm, log=quiet)                                    # the agents only: no person is asked to do the analyst's step
    run = running(firm, ref)
    task = open_item(firm, run, "finish")
    assert task and task["assignee"] == "ethan" and not open_item(firm, run, "fill")
    assert task["note"] == "Note from Priya Singh: The cost table needs a rate."
    assert run["steps"]["fill"]["state"] == "skipped"


def test_a_submission_of_a_template_with_no_fields_goes_straight_to_the_sme(firm):
    ref = accepted(firm, ("DEMO-C01-01",))["DEMO-C01-01"]
    run = running(firm, ref)
    assert open_item(firm, run, "finish") and not firm.db.items.find_one({"run_id": run["id"], "step_id": "fill"})   # at once: the analyst agent is not asked


def test_each_part_of_the_fill_is_a_sub_task_and_an_agent_that_stops_repeats_none(firm, monkeypatch):
    """Being filled is one state: its parts are listed before the first is taken, each is written as it is answered, and whoever goes on starts at the first that
    is left. Undo: take ``subtasks`` off the fill and the submission goes on after one part."""
    only_chunks_of(monkeypatch, firm, 1)
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    fill = firm.workflow(WF)[0].step("fill")
    parts = lambda: [(x["title"], x["state"]) for x in firm.engine.subtasks(running(firm, ref), fill)]  # noqa: E731
    writes = lambda: len([e for e in firm.db.events.find({"run_id": run_of(firm, ref, WF)["id"], "action": "action.ran"}) if e["data"].get("step") == "write-fill"])  # noqa: E731
    titles = [t for t, _ in parts()]
    assert len(titles) == 4 and [s for _, s in parts()] == ["planned"] * 4
    agent = firm.member(AGENT)
    first = open_item(firm, running(firm, ref), "fill")["id"]
    firm.engine.claim(agent, first)
    assert parts()[0] == (titles[0], "in-progress")
    shown = firm.engine.context(agent, first)["context"]
    firm.engine.complete(agent, first, firm.pack.standins["sbir-fill"]({"context": shown})["answer"])
    assert parts() == list(zip(titles, ["done", "planned", "planned", "planned"], strict=True)) and writes() == 1
    second = open_item(firm, running(firm, ref), "fill")["id"]
    firm.engine.claim(agent, second)
    firm.engine.release(agent, second, "The machine it ran on was stopped")             # it stops with one part taken
    assert parts()[0] == (titles[0], "done") and stage(firm, ref) == "filling" and writes() == 1
    fill_loop(firm, ref)
    assert parts() == [(t, "done") for t in titles] and writes() == 4 and left_of(firm, ref) == {}
    been = [x["state"] for x in firm.states_been(firm.member("ethan"), firm.record_type("SbirPackage"), ref)]
    assert been.count("filling") == 1


def test_an_organization_whose_list_names_the_old_way_out_of_the_fill_keeps_who_fills(firm):
    """The fill's list was the way out's; it is the work's own since the fill is done in order. The module's upgrade carries it over."""
    listed = lambda: {x["id"]: x["groups"] for x in firm.workflow_lists(WF)["exits"]}.get("fill")  # noqa: E731
    assert listed() == ["sbir-analyst"]
    firm.authz.delete([(f"exit:{WF}/fill", "taker", "group:sbir-analyst#member")])
    firm.authz.write([(f"exit:{WF}/filled", "taker", "group:sbir-analyst#member")])
    firm._defs_reset()
    assert not listed()
    firm.db.set_setting("pack_upgrades_done", [u for u in firm.db.get_setting("pack_upgrades_done") or [] if u != "sbir-5-analyst-lists"])
    firm.run_pack_upgrades()
    assert listed() == ["sbir-analyst"]


def test_sending_it_to_management_again_offers_the_manager_who_sent_it_back_chosen_first(fielded, firm):
    ref = to_review(firm, fielded["DEMO-C01-01"], manager="sophie")
    decide(firm, "sophie", ref, WF, "manage", "send-back", comment="Add a test step.")
    run = settle(firm, ref)
    wf = firm.workflow(WF)[0]
    ask = firm.engine.assignments_needed(run, wf.step("finish"), "to-management", firm.member("ethan"))
    assert [(n["key"], n["last"]) for n in ask] == [(MANAGE, "sophie")]
    # the record page's move dialog says the same, and the picker starts on her
    (n,) = firm.move_assignments(ref, "review", firm.member("ethan"))
    assert n["last"] == "sophie"
    html = App._assign_selects(SimpleNamespace(hub=firm, human=App.human), [n], {}, here=WF)
    assert re.search(r'<option value="sophie" selected>', html) and html.count(" selected") == 1
    # what was typed wins over the earlier manager
    typed = App._assign_selects(SimpleNamespace(hub=firm, human=App.human), [n], {f"assign:{MANAGE}": "daniel"}, here=WF)
    assert '<option value="daniel" selected>' in typed and 'value="sophie" selected' not in typed
    # the first time it goes to management, no one has held that work: nobody is preselected
    (m,) = firm.move_assignments(fielded["DEMO-N02-01"], "review", firm.member("chloe"))
    assert m["last"] is None


def test_two_send_back_cycles_leave_two_comments_in_order_each_by_the_manager_who_sent_it(fielded, firm):
    ref = to_review(firm, fielded["DEMO-C01-01"])
    decide(firm, "daniel", ref, WF, "manage", "send-back", comment="First: add a test step.")
    settle(firm, ref)
    to_review(firm, ref, manager="sophie")
    decide(firm, "sophie", ref, WF, "manage", "send-back", comment="Second: cite the past project.")
    got = [(c["by"], c["body"]) for c in people_comments(firm, ref)]
    assert got == [("daniel", "Sent back to the SME: First: add a test step."), ("sophie", "Sent back to the SME: Second: cite the past project.")]
    settle(firm, ref)
    to_review(firm, ref, manager="sophie")
    approve(firm, ref, "sophie")
    assert read(firm, ref)["manager"] == "sophie" and stage(firm, ref) == "controller"       # the one who approved it, not the one who sent it back first


def test_a_submission_the_controller_returns_goes_back_to_drafting_with_the_reason_and_is_sent_again_through_both_reviews(fielded, firm):
    ref = to_stage(firm, fielded["DEMO-C01-01"], "controller")
    assert refused(lambda: decide(firm, "priya", ref, WF, "control", "return"))              # a return says why
    decide(firm, "priya", ref, WF, "control", "return", comment="The cost table needs a rate.")
    p = read(firm, ref)
    assert p["status"] == "drafting" and p["returned_because"] == "The cost table needs a rate."
    (c,) = people_comments(firm, ref)
    assert (c["by"], c["body"]) == ("priya", "Returned to the SME: The cost table needs a rate.")
    assert signed_meanings(firm, ref) == [("daniel", "I approve this submission for the agency")]       # the return is unsigned
    run = settle(firm, ref)
    assert open_item(firm, run, "finish")["assignee"] == "ethan"
    to_review(firm, ref)                                                                       # the manager reads it again
    assert stage(firm, ref) == "review" and read(firm, ref)["status"] == "review"
    approve(firm, ref)
    release(firm, ref)
    p = read(firm, ref)
    assert p["status"] == "released" and not p.get("returned_because")                           # what it was returned for is cleared once released
    assert [m for _, m in signed_meanings(firm, ref)].count("I approve this submission for the agency") == 2


def test_a_controller_who_wrote_part_of_the_package_cannot_approve_it_for_release(firm, monkeypatch):
    analyst_leaving(firm, monkeypatch, "pi_name")
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    fill_loop(firm, ref)
    fill_by_hand(firm, ref, {"pi_name": "Ethan Bouchard"}, by="ethan")                            # Ethan holds document-controller too, and wrote this
    to_review(firm, ref)
    control = firm.workflow(WF)[0].step("control")
    assert "record.editors" in control.not_by
    assert "wrote" in firm.not_by_refusal(control.not_by, firm.member("ethan"), ref, read(firm, ref))
    assert not firm.not_by_refusal(control.not_by, firm.member("priya"), ref, read(firm, ref))     # a controller who wrote none of it may
    assert refused(lambda: approve(firm, ref, controller="ethan"), Exception)                      # nor is he picked for it
    assert stage(firm, ref) == "review"
    approve(firm, ref, controller="priya")
    assert refused(lambda: decide(firm, "ethan", ref, WF, "control", "approve-release", comment="Mine."), Exception)
    release(firm, ref, "priya")
    assert read(firm, ref)["status"] == "released"


# ============================================================================================================== withdrawing it
@pytest.mark.parametrize("where", STAGES)
def test_it_may_be_withdrawn_with_a_reason_at_every_stage(fielded, firm, where):
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    withdraw(firm, ref, WHY)
    p = read(firm, ref)
    if where in ("released", "with-agency"):     # withdrawn after its documents were released: they stay released, and it says how it ended
        assert p["status"] == "released" and p["result"] == "withdrawn" and stage(firm, ref) == "withdrawn-after"
    else:                                         # withdrawn before: the package is withdrawn with the reason
        assert p["status"] == "withdrawn" and p["withdrawn_because"] == WHY and stage(firm, ref) == "withdrawn"
    assert p["withdrawn_reason"] == WHY
    if where == "review":      # the manager who withdrew it is written down, as for an approval
        assert p["manager"] == "daniel"
    assert run_of(firm, ref, WF)["status"] == "completed"
    other = fielded["DEMO-N02-01"]
    assert read(firm, other)["status"] == "drafting" and running(firm, other)["status"] == "running"      # the other submission goes on


def test_a_withdrawn_submission_is_pulled_back_to_its_sme_with_its_documents_and_one_the_agency_had_is_not(fielded, firm):
    ref = to_stage(firm, fielded["DEMO-C01-01"], "review")
    docs = documents_of(firm, ref)
    files = {d: read(firm, d)["file"] for d in docs if read(firm, d).get("file")}
    withdraw(firm, ref, WHY)
    ethan = firm.member("ethan")
    assert refused(lambda: firm.move_record(ethan, ref, "drafting", assign={f"{WF}/finish": "ethan"}))     # it says why
    firm.move_record(ethan, ref, "drafting", comment="The topic was opened again", assign={f"{WF}/finish": "ethan"}, assign_required=True)
    assert read(firm, ref)["status"] == "drafting" and stage(firm, ref) == "drafting"
    steps = running(firm, ref)["steps"]
    assert steps["find"]["state"] == steps["fill"]["state"] == "skipped"                                   # not made, researched and filled over
    assert firm.engine.item(item_for(firm, running(firm, ref), "finish"))["assignee"] == "ethan"
    assert {d: read(firm, d)["file"] for d in files} == files
    to_review(firm, ref)
    assert stage(firm, ref) == "review"                                                                    # and it goes on as any other
    other = to_stage(firm, fielded["DEMO-N02-01"], "with-agency")
    withdraw(firm, other, WHY)
    assert not [m for m in firm.transition_screen(firm.member("chloe"), other)["may"]] and read(firm, other)["status"] == "released"


@pytest.mark.parametrize("where", ["drafting", "review", "controller"])
def test_withdrawing_it_withdraws_its_package_and_closes_the_sme_s_task(fielded, firm, where):
    """In drafting, in management's review and with document control: the package is withdrawn with the reason, and nobody is left with a
    task on the withdrawn submission or its documents."""
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    docs = documents_of(firm, ref)
    assert docs
    withdraw(firm, ref, WHY)
    assert read(firm, ref)["status"] == "withdrawn" and read(firm, ref)["withdrawn_because"] == WHY
    assert all(read(firm, d)["status"] != "released" for d in docs)
    assert open_work_about(firm, [ref, *docs]) == []
    assert not [i for i in firm.db.items.find({"assignee": {"$in": ["ethan", "daniel"]}, "status": {"$in": ["open", "claimed"]}})
                if i.get("kind") != "notice" and i.get("run_id") == run_of(firm, ref, WF)["id"]]
    said = [e["data"]["output"]["summary"] for e in firm.db.events.find({"run_id": run_of(firm, ref, WF)["id"], "action": "action.ran"})
            if e["data"].get("step", "").endswith("-told") or e["data"].get("step") == "withdraw-told"]
    assert said and said[0].startswith("Sent a notice to ")


@pytest.mark.parametrize("where", ["released", "with-agency"])
def test_withdrawing_it_once_it_is_released_leaves_its_released_package_as_it_is(fielded, firm, where):
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    docs = documents_of(firm, ref)
    withdraw(firm, ref, "The agency closed the topic.")
    p = read(firm, ref)
    assert p["result"] == "withdrawn" and p["withdrawn_reason"] == "The agency closed the topic." and p["status"] == "released"   # the package was not changed
    assert all(read(firm, d)["status"] == "released" for d in docs) and not p.get("withdrawn_because")
    assert open_work_about(firm, [ref, *docs]) == []


def test_a_withdrawal_is_asked_for_its_reason(fielded, firm):
    ref, other = fielded["DEMO-C01-01"], fielded["DEMO-N02-01"]
    to_review(firm, ref)
    assert refused(lambda: decide(firm, "daniel", ref, WF, "manage", "withdraw-review"))                 # a decision needs the reason as its comment
    assert refused(lambda: firm.engine.complete(firm.member("chloe"), item_for(firm, running(firm, other), "finish"), {"outcome": "withdraw"}))
    assert read(firm, ref)["status"] == "review" and read(firm, other)["status"] == "drafting"


def test_withdrawing_with_a_reason_of_only_spaces_is_refused_before_anything_runs(fielded, firm):
    """The move to withdrawn needs a reason, and the edge writes it from the answer: spaces say nothing, so the dialog refuses it in
    words, and none of the edge's automations (the reason, telling the lead) has run: the submission is where it was and the run is not
    stuck."""
    ref = fielded["DEMO-C01-01"]
    item = item_for(firm, running(firm, ref), "finish")
    said = refused(lambda: firm.engine.complete(firm.member("ethan"), item, {"outcome": "withdraw", "reason": "   "}))
    assert " ".join(said) == "Why it is withdrawn is required"      # a refusal in plain words: what is missing, and nothing the engine says
    now = running(firm, ref)
    assert read(firm, ref)["status"] == "drafting" and not read(firm, ref).get("withdrawn_reason")
    assert now["steps"]["withdraw-said"]["state"] == "pending" and not [s for s, v in now["steps"].items() if v["state"] == "failed"]
    decide(firm, "ethan", ref, WF, "finish", "withdraw", reason="Not for us.")
    assert read(firm, ref)["status"] == "withdrawn"


def test_a_hand_withdrawal_of_a_submission_in_the_middle_of_its_run_is_refused_because_a_withdrawal_is_a_decision_with_a_reason(fielded, firm):
    ref = fielded["DEMO-C01-01"]
    ethan = firm.member("ethan")
    assert refused(lambda: firm.update_record(ethan, ref, {"status": "withdrawn"}), Exception)       # no reason: refused
    assert read(firm, ref)["status"] == "drafting" and run_of(firm, ref, WF)["status"] == "running"
    assert refused(lambda: firm.update_record(ethan, ref, {"withdrawn_reason": "Not for us."}), Exception)   # the reason is the workflow's to write
    decide(firm, "ethan", ref, WF, "finish", "withdraw", reason="Not for us.")      # the way to withdraw: a decision
    assert read(firm, ref)["status"] == "withdrawn" and read(firm, ref)["withdrawn_because"] == "Not for us."


# ======================================================================================================= who is told, and in what order
def notices(h, since=None):
    """Every notice on the board that tells of the process itself, as ``(who it is for, its words)``, oldest first. A follower's "N changes" notice (a person
    who was given work on a record follows it) is another thing, and left out."""
    rows = sorted((r for r in h.db.items.find({"kind": "notice"}) if not (r.get("output") or {}).get("follows")),   # not "SBIR-1: 5 changes": what a follower is told
                  key=lambda r: (str(r.get("created_at")), r["n"]))      # made in one second: in the order they were made
    return [(r.get("assignee") or f"role:{r.get('role')}", r["title"]) for r in rows]


def test_notices_made_in_one_second_come_back_in_the_order_they_were_made(firm):
    """The helper that every notice test reads through: two notices of one second (whole-second ``created_at``) keep their order of
    making, whatever their random ids sort as (the later one's id sorts first here)."""
    same = "2027-03-01T10:00:00Z"
    for iid, who in (("zz-made-first", "ethan"), ("aa-made-second", "priya")):
        firm.db.items.insert(engmod._item_doc(firm, id=iid, kind="notice", title=f"told {who}", assignee=who, role=None,
                                              created_at=same, updated_at=same))
    assert [words for _, words in notices(firm) if words.startswith("told ")] == ["told ethan", "told priya"]


def told_about(h, ref, *having):
    """The notices that name the submission's key (and the words of ``having``), as ``{who: [words]}``."""
    key = h.key_of(ref)
    out = {}
    for who, words in notices(h):
        if key in words and all(w in words for w in having):
            out.setdefault(who, []).append(words)
    return out


@pytest.mark.parametrize("where", STAGES)
def test_the_configured_lead_is_told_which_submission_was_withdrawn_and_why_at_every_stage(fielded, firm, where):
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    withdraw(firm, ref, WHY)
    told = told_about(firm, ref, "withdrawn")
    title = read(firm, ref)["title"]
    assert sorted(told) == ["daniel", "priya", "sophie"]             # the configured lead and each manager, each told once
    (words,) = told["priya"]
    assert firm.key_of(ref) in words and title in words and "withdrawn" in words and WHY in words
    row = next(r for r in firm.db.items.find({"kind": "notice", "assignee": "priya"}) if r["title"] == words)
    assert row["status"] == "open" and row["persons_only"]         # on the board still: the submission is final, the notice is not "about" it


def test_the_notice_step_says_plainly_who_was_sent_a_notice(fielded, firm):
    ref = to_review(firm, fielded["DEMO-C01-01"])
    decide(firm, "daniel", ref, WF, "manage", "withdraw-review", reason="Not this year.")
    said = json.dumps(list(firm.db.events.find({})), default=str)
    assert "Sent a notice to " in said
    assert "on the board" not in said


def test_with_no_lead_set_each_person_holding_sbir_lead_is_told_of_a_withdrawal_and_never_an_agent(fielded, firm):
    settings_with(firm, lead="")
    firm.authz.write([("group:sbir-lead", "member", member_ref("jacob")), ("group:sbir-lead", "member", member_ref(AGENT))])
    ref = to_review(firm, fielded["DEMO-C01-01"])
    decide(firm, "daniel", ref, WF, "manage", "withdraw-review", reason="Not worth the effort.")
    told = told_about(firm, ref, "withdrawn")
    assert sorted(told) == ["daniel", "jacob", "priya", "sophie"] and all("Not worth the effort." in w[0] for w in told.values())
    assert not firm.db.items.find_one({"kind": "notice", "assignee": AGENT})


@pytest.mark.parametrize("lead", [AGENT, "jacob"])
def test_a_lead_who_is_not_an_active_person_falls_back_to_the_lead_role_holders(fielded, firm, lead):
    settings_with(firm, lead=lead)          # an agent is no one to tell; nor is a person who is no longer active
    firm.db.members.set("jacob", {"status": "inactive"})
    ref = fielded["DEMO-C01-01"]
    decide(firm, "ethan", ref, WF, "finish", "withdraw", reason="Dropped.")
    assert sorted(told_about(firm, ref, "withdrawn")) == ["daniel", "priya", "sophie"]   # the lead's role holders, and the managers


@pytest.mark.parametrize("outcome,answer,status", [("accept", "Selected for award", "selected"), ("reject", "Not selected", "not-selected")])
def test_the_agency_s_answer_tells_the_lead_and_every_manager_and_no_agent(fielded, firm, outcome, answer, status):
    firm.authz.write([("group:sbir-manager", "member", member_ref(AGENT)), ("group:sbir-manager", "member", member_ref("jacob"))])
    firm.db.members.set("jacob", {"status": "inactive"})        # an inactive manager is not told
    ref = to_stage(firm, fielded["DEMO-C01-01"], "with-agency")
    assert not told_about(firm, ref, answer)                    # nothing to say before the answer
    decide(firm, "priya", ref, WF, "answer", outcome, result_on="2027-02-10", result_note="Said so.")
    assert read(firm, ref)["status"] == "released" and read(firm, ref)["result"] == status
    told = told_about(firm, ref, answer)
    assert sorted(told) == ["daniel", "priya", "sophie"]            # the lead and each manager, each told once
    for words in told.values():
        assert len(words) == 1 and read(firm, ref)["title"] in words[0] and answer in words[0]
    assert not firm.db.items.find_one({"kind": "notice", "assignee": AGENT})


def test_the_outcome_words_are_the_agencies_and_the_ids_stay(firm):
    rt = firm.record_type("SbirPackage")
    assert rt.field("result")["choices"] == ["selected", "not-selected", "withdrawn"]
    src = defs.meaning(MODULE / "workflows" / WF)
    edges = {e["id"]: e for e in src["edge"]}
    assert edges["accept"]["label"] == "Selected for award" and edges["accept"]["to"] == "selected"
    assert edges["reject"]["label"] == "Not selected" and edges["reject"]["to"] == "not-selected"
    states = {s["id"]: s["label"] for s in src["state"]}
    assert states["selected"] == "Selected for award" and states["not-selected"] == "Not selected" and states["withdrawn"] == "Withdrawn"
    assert states["withdrawn-after"] == "Withdrawn after it was submitted"
    # the move dialog reads each automation's title before the person confirms
    titles = {e["id"]: [d["title"] for d in e.get("do", [])] for e in edges.values()}
    for eid in ("withdraw", "withdraw-review", "withdraw-control", "withdraw-submitted", "withdraw-agency"):
        assert "Tell the lead and managers it was withdrawn" in titles[eid]
    for eid in ("accept", "reject"):
        assert "Tell the lead and managers the answer" in titles[eid]
    view = defs.meaning(MODULE / "views" / "sbir-submissions")
    assert "Selected for award" in [w["title"] for w in view["widget"]] and "Accepted" not in [w["title"] for w in view["widget"]]


# ====================================================================================================== what the pages and dialogs say
def test_a_withdrawal_asks_its_reason_alone_and_the_other_ways_on_keep_their_note(fielded, firm, web):
    """The withdraw dialog asked "Why it is withdrawn *" and a "Note" below it; a person who wrote the reason in the Note was stopped
    by the empty required box. A withdrawal asks one box, its reason."""
    ref = fielded["DEMO-C01-01"]
    iid = item_for(firm, running(firm, ref), "finish")
    tok = token(firm, "ethan")
    page = lambda o: call(web, "GET", f"/items/{iid}/answer?outcome={o}", tok)[1]   # noqa: E731
    withdraw_page = page("withdraw")
    assert 'name="reason"' in withdraw_page and 'name="comment"' not in withdraw_page, withdraw_page
    assert 'name="comment"' in page("to-management")


def test_the_sbir_steps_offer_every_way_on_and_the_strip_says_nothing_of_only_its_workflow_moves(fielded, firm):
    """The type's own moves to Review and Withdrawn are only its workflow's (Send for review, Withdraw it), so the record's list refuses
    them for a person; that refusal hid the workflow's own edges to the same states and was printed into the step's words. The edge's own
    move is asked, not another move to the same state: each stage's ways on are all there."""
    app = App(firm, dev=False)
    ref = fielded["DEMO-C01-01"]

    def strip(who):
        page = str(app.page_record({"me": firm.member(who), "query": {}, "path": f"/records/{ref}"}, *ref.split("/", 1)))
        return page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]

    ways = {"drafting": ("finish", "ethan", ("to-management", "withdraw")), "review": ("manage", "daniel", ("approve", "send-back", "withdraw-review")),
            "controller": ("control", "priya", ("approve-release", "return", "withdraw-control")),
            "released": ("submit", "priya", ("submitted", "withdraw-submitted")), "with-agency": ("answer", "priya", ("accept", "reject", "withdraw-agency"))}
    for where in STAGES:
        to_stage(firm, ref, where)
        step, who, outcomes = ways[where]
        iid = item_for(firm, running(firm, ref), step)
        text = strip(who)
        for outcome in outcomes:
            assert f'href="/items/{iid}/answer?outcome={outcome}' in text or f'href="/items/{iid}/decide?outcome={outcome}' in text, (where, outcome, text)
        assert "only its workflow moves" not in text and "Send for review" not in text and "Withdraw it" not in text, text


def test_the_batch_s_assign_step_offers_accept_and_reject_all_to_the_lead(firm):
    standin_analyst(firm)
    released_submission_template(firm)
    app = App(firm, dev=False)
    ref = kept(firm)
    iid = item_for(firm, run_of(firm, ref, "sbir-batch", status="running"), "assign")
    page = str(app.page_record({"me": firm.member("priya"), "query": {}, "path": f"/records/{ref}"}, *ref.split("/", 1)))
    text = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    for outcome in ("accept", "reject-all"):
        assert f'href="/items/{iid}/answer?outcome={outcome}' in text or f'href="/items/{iid}/decide?outcome={outcome}' in text, (outcome, text)
    assert "only its workflow moves" not in text


def test_work_given_and_not_yet_taken_offers_no_give_it_back_until_it_is_taken(fielded, firm, web):
    """Under the analyst agent's fill, the SME's step given to them ("given, not yet taken") offered "Give it back", which only a taken
    step can be (``Engine.release``): pressing it failed. It is offered once they take it: a link in the "…" menu of the record's page to
    its dialog, which holds the form. Before, the page has neither the link nor the form, and the dialog's address refuses."""
    ref = fielded["DEMO-C01-01"]
    iid = item_for(firm, running(firm, ref), "finish")
    tok = token(firm, "ethan")
    assert firm.engine.item(iid)["status"] == "open"
    assert f"/items/{iid}/release" not in call(web, "GET", f"/records/{ref}", tok)[1]
    code, dlg = call(web, "GET", f"/items/{iid}/release", tok)[:2]
    assert code == 403 and "so there is nothing to give back" in dlg and f'action="/items/{iid}/release"' not in dlg
    firm.engine.claim(firm.member("ethan"), iid)
    page = call(web, "GET", f"/records/{ref}", tok)[1]
    assert f'href="/items/{iid}/release' in page and "Give it back…</a>" in page
    code, dlg = call(web, "GET", f"/items/{iid}/release", tok)[:2]
    assert code == 200 and f'action="/items/{iid}/release"' in dlg


def test_the_due_dates_come_from_the_topic_s_closing_date(fielded, firm):
    ref = fielded["DEMO-C01-01"]
    close = date.fromisoformat(read(firm, ref)["close_date"])
    local = lambda stamp: datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(firm.engine.zone()).date()   # noqa: E731
    finish = firm.db.items.get(item_for(firm, running(firm, ref), "finish"))
    assert local(finish["due_at"]) == close - timedelta(days=10)
    to_review(firm, ref)
    manage = firm.db.items.get(item_for(firm, running(firm, ref), "manage"))
    assert local(manage["due_at"]) == close - timedelta(days=3)
    approve(firm, ref)
    control = firm.db.items.get(item_for(firm, running(firm, ref), "control"))
    assert local(control["due_at"]) == firm.engine.now().astimezone(firm.engine.zone()).date() + timedelta(days=3)       # three days from when it came to document control


def test_a_decision_s_dialog_tells_what_follows_from_where_the_record_is_and_no_further_back(fielded, firm, web):
    """Management review's dialogs say the edge out of it: the note and the move to the SME's drafting, then the SME's work there, or
    the approval and the move to document control, then its work. Not the move into management review (the SME's edge, whose outcome
    the run still holds) and not management's own step again, and no one is asked to pick themselves for it."""
    ref = to_review(firm, fielded["DEMO-C01-01"])
    run = running(firm, ref)
    iid = item_for(firm, run, "manage")
    tok = token(firm, "daniel")
    asked = lambda dlg: re.findall(r"Who does [^<*]*", dlg)
    lis = lambda dlg: re.findall(r"<li>(.*?)</li>", dlg)
    code, dlg = call(web, "GET", f"/items/{iid}/decide?outcome=send-back", tok)
    assert code == 200
    assert lis(dlg) == ["Write the note as a comment on the submission", "Write why it was sent back on the package", "Move to With the SME",
                        "Finish the submission&#x27;s documents, then send them to management"]
    assert asked(dlg) == []                                  # the SME is given it (assign_to), management picks no one
    assert "Required: say why." in dlg                       # a send-back says why
    code, dlg = call(web, "GET", f"/items/{iid}/decide?outcome=approve", tok)
    assert lis(dlg) == ["Write down which manager approved it", "Move to With document control", "Approve the submission&#x27;s documents for release"]
    assert len(asked(dlg)) == 1 and "Required" not in dlg    # the controller is picked by name; an approval needs no reason
    code, dlg = call(web, "GET", f"/items/{iid}/decide?outcome=withdraw-review", tok)
    assert lis(dlg) == ["Say why it was withdrawn", "Withdraw the package and close the work on its documents",
                        "Tell the lead and managers it was withdrawn", "Move to Withdrawn"] and "Required: say why." in dlg
    follows = lambda o: [s.id for s in firm.engine.outcome_follows(run, firm.workflow(WF)[0].step("manage"), o)]
    assert "send-back--to" not in follows("approve") and "to-management--to" not in follows("send-back")


def test_the_dialogs_of_the_answer_and_of_a_withdrawal_list_the_telling_in_the_agency_s_words(fielded, firm, web):
    ref = to_stage(firm, fielded["DEMO-C01-01"], "with-agency")
    iid = item_for(firm, running(firm, ref), "answer")
    tok = token(firm, "priya")
    lis = lambda o: re.findall(r"<li>(.*?)</li>", call(web, "GET", f"/items/{iid}/answer?outcome={o}", tok)[1].split("<main", 1)[1])   # noqa: E731
    assert lis("accept") == ["Write down the answer", "Tell the lead and managers the answer", "Move to Selected for award"]
    assert lis("reject") == ["Write down the answer", "Tell the lead and managers the answer", "Move to Not selected"]
    assert lis("withdraw-agency") == ["Say why it was withdrawn", "Tell the lead and managers it was withdrawn", "Move to Withdrawn after it was submitted"]


def test_the_submit_dialog_asks_the_confirmation_and_says_what_follows(fielded, firm, web):
    ref = to_stage(firm, fielded["DEMO-C01-01"], "released")
    iid = item_for(firm, running(firm, ref), "submit")
    tok = token(firm, "priya")
    page = lambda o: call(web, "GET", f"/items/{iid}/answer?outcome={o}", tok)[1].split("<main", 1)[1]   # noqa: E731
    dlg = page("submitted")
    assert 'name="confirmation"' in dlg and 'name="reason"' not in dlg
    assert re.findall(r"<li>(.*?)</li>", dlg)[0] == "Write down the portal&#x27;s confirmation and the day it was submitted"
    withdraw_page = page("withdraw-submitted")
    assert 'name="reason"' in withdraw_page and 'name="confirmation"' not in withdraw_page


def test_a_send_back_is_listed_in_history_as_its_own_move_and_is_never_the_past_tense(fielded, firm, web):
    ref = to_review(firm, fielded["DEMO-C01-01"])
    decide(firm, "daniel", ref, WF, "manage", "send-back", comment=NOTE)
    moves = firm.record_activity(firm.member("priya"), ref)
    assert [(m["label"], m["to"]) for m in moves if m["edge"] == "send-back"] == [("Send back to the SME", "drafting")]
    labels = [m["label"] for st in firm.record_journey(firm.member("priya"), ref)["stages"] for m in st["moves"]]
    assert labels.count("Send back to the SME") == 1 and "Sent back to the SME" not in labels


def test_a_send_back_note_is_a_comment_on_the_submission(fielded, firm, web):
    ref = to_review(firm, fielded["DEMO-C01-01"])
    decide(firm, "daniel", ref, WF, "manage", "send-back", comment=NOTE)
    assert f"Sent back to the SME: {NOTE}" in call(web, "GET", f"/records/{ref}", token(firm, "ethan"))[1]


def test_history_tells_a_send_back_as_the_move_to_drafting_and_the_work_done_there_after_it(fielded, firm, web):
    ref = to_review(firm, fielded["DEMO-C01-01"])
    decide(firm, "daniel", ref, WF, "manage", "send-back", comment=NOTE)
    settle(firm, ref)
    to_review(firm, ref)
    labels = [m["label"] for st in firm.record_journey(firm.member("priya"), ref)["stages"] for m in st["moves"] if m["label"]]
    sent = [i for i, label in enumerate(labels) if label == "Send to management"]
    assert len(sent) == 2 and labels.index("Send back to the SME") == sent[0] + 1 and sent[1] > labels.index("Send back to the SME")
    page = call(web, "GET", f"/records/{ref}/journey", token(firm, "priya"))[1]
    assert page.index("Send back to the SME") < page.rindex("Send to management")


def test_a_moves_note_is_in_history_under_the_move_and_on_the_work_it_hands_on(fielded, firm, web):
    ref = fielded["DEMO-C01-01"]
    words = "Ready for a look. I named the Phase I analysis; team and budget still to confirm."
    to_review(firm, ref, comment=words)
    assert not people_comments(firm, ref)                                                        # a note, not a comment
    (move,) = [m for st in firm.record_journey(firm.member("priya"), ref)["stages"] for m in st["moves"] if m["label"] == "Send to management"]
    assert move["note"]["text"] == words and move["note"]["by"]["id"] == "ethan"
    # History, under that move's line, says who wrote it
    page = call(web, "GET", f"/records/{ref}/journey", token(firm, "priya"))[1]
    note = re.search(r'<p class="jr-handnote small">(.*?)</p>', page, re.S).group(1)
    assert words in note and "Ethan" in note
    assert page.index("Send to management") < page.index(words)
    # the work of the person it goes to says it
    item = firm.db.items.get(item_for(firm, running(firm, ref), "manage"))
    assert item["assignee"] == "daniel" and item["note"].startswith("Note from ") and item["note"].endswith(f": {words}")
    assert "Ethan" in item["note"]
    mine = call(web, "GET", f"/items/{item['id']}", token(firm, "daniel"))[1]
    assert "Note from " in mine and words in mine and "Note: Note from" not in mine
    assert words in call(web, "GET", f"/records/{ref}", token(firm, "daniel"))[1]               # on the record's page too
    # the manager's approval note is the move's Note: it is on the document controller's work
    approve(firm, ref, comment="Reads well.")
    control = firm.db.items.get(item_for(firm, running(firm, ref), "control"))
    assert control["note"].startswith("Note from ") and control["note"].endswith(": Reads well.") and "Daniel" in control["note"]
    assert not people_comments(firm, ref)                                                          # still none: a note is not a comment


# ======================================================================================================= an agent that is not a web agent
def test_an_agent_not_listed_in_internet_agents_is_refused_the_batch_s_review_and_not_routed_it(firm, monkeypatch):
    standin_analyst(firm)
    ref = opened(firm)
    monkeypatch.setattr(firm.pack, "internet", {**firm.pack.internet, "agents": []})
    agent = firm.member(AGENT)
    assert not firm.is_web_agent(agent)
    run = run_of(firm, ref, "sbir-batch")
    item = firm.db.items.find_one({"run_id": run["id"], "step_id": "review"})
    ok, why = firm.engine.eligibility(agent, item)
    assert not ok and "reads words written outside the organization" in why and "only one with internet access" in why
    step = firm.workflow(run["workflow_id"], run["version"])[0].step("review")
    assert not firm.engine.agents_could(step) and web_access.plain_barred(firm, agent, step)
    with pytest.raises(Denied, match="reads words written outside the organization"):
        firm.engine.claim(agent, item["id"])
    assert web_access.plain_barred(firm, firm.member("priya"), step) is None                        # people are not affected
    assert run_all_local(firm, log=quiet) == 0 and firm.db.items.get(item["id"])["status"] == "open"


def test_an_agent_not_listed_in_internet_agents_is_refused_the_fill_step_and_not_routed_it(firm, monkeypatch):
    ref = accepted(firm, ("DEMO-C01-01",), fielded=True)["DEMO-C01-01"]
    monkeypatch.setattr(firm.pack, "internet", {**firm.pack.internet, "agents": []})
    agent = firm.member(AGENT)
    run = running(firm, ref)
    item = open_item(firm, run, "fill")
    ok, why = firm.engine.eligibility(agent, item)
    assert not ok and "reads words written outside the organization" in why
    step = firm.workflow(WF, run["version"])[0].step("fill")
    assert not firm.engine.agents_could(step) and web_access.plain_barred(firm, agent, step)
    with pytest.raises(Denied, match="reads words written outside the organization"):
        firm.engine.claim(agent, item["id"])
    assert web_access.plain_barred(firm, firm.member("ethan"), step) is None                        # the SME is not affected
    assert run_all_local(firm, log=quiet) == 0 and firm.db.items.get(item["id"])["status"] == "open" and left_of(firm, ref)


def test_a_workflow_that_lets_the_agent_s_draft_write_before_a_person_decides_is_refused(firm):
    data = defs.meaning(MODULE / "workflows" / "sbir-batch")
    firm.check_workflow(remarks.dumps(data))

    def refused_after(change):
        changed = json.loads(json.dumps(data))
        change(changed)
        return refused(lambda: firm.check_workflow(remarks.dumps(changed)), workflows.DefinitionError)

    def agent_decides(d):    # the person's decision is no longer a person's alone
        look = next(w for st in d["state"] for w in st.get("work", []) if w.get("gates") == [{"gate": "a-person"}] and w.get("skill") == "sbir-review")
        look.pop("gates"), look.pop("assign_to")
        # who takes its work is who may take the exits out of its state: the analyst agent is given those three
        firm.authz.write([(f"exit:sbir-batch/{e}", "taker", "group:sbir-analyst#member") for e in ("keep", "redraft", "drop")])
        firm._defs.pop(("exit takers",), None)

    def agent_edge_saves(d):    # the agent's edge saves something
        edge = next(e for e in d["edge"] if e["id"] == "drafted")
        edge["do"] = [{"id": "w", "action": "record.update", "params": {"ref": "{{run.record}}", "set": {"outcome": "{{review.title}}"}}}]

    def leads_to_a_status(d):    # the state it leads to is a status of the batch: finishing the agent's work would move the record
        next(e for e in d["edge"] if e["from"] == "drafting" and e["to"] == "to-keep")["to"] = "under-review"

    assert refused_after(agent_decides)
    assert refused_after(agent_edge_saves)
    assert refused_after(leads_to_a_status)


def test_the_submission_workflow_keeps_the_analyst_s_words_unread_and_refuses_a_fill_edge_that_saves_something_else(firm):
    data = defs.meaning(MODULE / "workflows" / WF)
    firm.check_workflow(remarks.dumps(data))
    changed = json.loads(json.dumps(data))
    edge = next(e for e in changed["edge"] if e["id"] == "filled")
    edge["do"] = [{"id": "w", "action": "record.update", "params": {"ref": "{{run.record}}", "set": {"reason": "{{fill.gaps}}"}}}]   # the agent's words saved to the record
    assert refused(lambda: firm.check_workflow(remarks.dumps(changed)), workflows.DefinitionError)


# ======================================================================================== a field Nova filled, and a person then changes
def test_a_field_nova_filled_loses_its_filled_from_mark_once_a_person_writes_different_words_in_it(fielded, firm):
    ref = fielded["DEMO-C01-01"]
    cover = package_docs(firm, ref)["Cover sheet"]
    lib = next(m for m in firm.pack.modules if m.id == "dms").module.lib
    pf_ = lib.package_fields
    held = pf_.still_filled(firm, cover, read(firm, cover))
    assert held["topic_number"]["from"]                                                       # Nova filled it when the submission was made
    assert held["abstract"]["by"] == firm.member(AGENT)["name"] and not held["topic_number"]["by"]   # the analyst's own fields, with its name
    assert "topic_number" not in read(firm, cover) and "prefilled" not in read(firm, cover)   # the record keeps no copy
    doc = read(firm, cover)
    data = firm.db.get_file(doc["file"]["blob"])[0]
    was = pf_.held_words(data, "docx")["topic_number"]
    with zipfile.ZipFile(io.BytesIO(data)) as zin, io.BytesIO() as out:   # a person writes different words in the field, in the editor
        with zipfile.ZipFile(out, "w") as zout:
            for n in zin.namelist():
                body = zin.read(n)
                zout.writestr(n, body.replace(was.encode(), b"DEMO-OTHER-1") if n == "word/document.xml" else body)
        edited = out.getvalue()
    priya = firm.member("priya")
    firm.update_record(priya, cover, {"file": firm.add_file(priya, "Document", edited, doc["file"]["name"], doc["file"]["contentType"])})
    after = pf_.still_filled(firm, cover, read(firm, cover))
    assert "topic_number" not in after and "agency" in after                                  # different words: it is the person's now


# =========================================================================================== a template that defines its fields (dms 66)
DEF_HEAD = ["Tag", "Title", "What goes in it", "Example", "Kind", "Limit", "Choices", "Required", "Answered by", "Source"]
DEFINITIONS = [   # an invented template's definitions: every field has a row; the principal investigator, the eligibility claim and the signer are a person's
    ["topic_number", "Topic number", "The solicitation's number for the topic.", "N261-001", "short text", "20 characters", None, "yes", "agent", "the topic"],
    ["topic_title", "Topic title", "The topic's own title.", "A plain title", "short text", "120 characters", None, "yes", "agent", "the topic"],
    ["agency", "Agency", "The agency that issued the topic.", "Energy", "short text", "60 characters", None, "yes", "agent", "the topic"],
    ["sme", "Subject matter expert", "The person who answers for the submission.", "A Name", "short text", None, None, "yes", "agent", None],
    ["abstract", "Technical abstract", "What the work is and why it matters, in plain words.", "A short plain paragraph.", "narrative", "12 words", None,
     "yes", "agent", "company documents"],
    ["pi_name", "Principal investigator", "The person who leads the work.", "A Name", "short text", None, None, "yes", "person", None],
    ["proposal_key", "Proposal key", "The submission's own key.", "DOC-1", "short text", None, None, "yes", "agent", None],
    ["fill_rate", "Rate", "The hourly rate in dollars.", "120", "number", "0 to 500", None, "yes", "agent", "company documents"],
    ["fill_start", "Start", "The day the work starts.", "2027-02-01", "date", None, None, "yes", "agent", None],
    ["eligibility", "Eligibility claim", "Whether the company is eligible.", "Yes", "choice", None, "yes; no", "yes", "person", None],
    ["signer", "Signer", "Who signs for the company.", "A Name", "short text", None, None, "yes", "person", None],
    ["budget_note", "Budget note", "What the money is for, in a sentence.", "Mostly staff time.", "narrative", "10 words", None, "yes", "agent", None],
    ["approval", "Approval", "Who approved the budget.", "A Name", "short text", None, None, "yes", "person", None],
]


def _defined_documents(h, ref):
    """The fielded template's documents (a cover sheet and a cost workbook), a "Certifications" page of two fields only a person answers (a
    document no chunk is ever of), and the definitions workbook, kept on the template before it is released."""
    from dmstree import doc
    from test_dms_templates import dotx, para, sdt
    from conftest import M
    from test_sbir import _fielded_documents
    _fielded_documents(h, ref)
    doc(h, "priya", "Certifications", ref, ("Certifications.dotx", dotx(
        para("Eligible: ", sdt(11, "eligibility", "Eligibility claim")), para("Signed: ", sdt(12, "signer", "Signer")))))
    doc(h, "priya", "Budget note", ref, ("Budget note.dotx", dotx(     # made last, so it is the first chunk: a person's field in a chunk that is not the last
        para("Note: ", sdt(13, "budget_note", "Budget note")), para("Approved by: ", sdt(14, "approval", "Approval")))))
    lib = next(m for m in h.pack.modules if m.id == "dms").module.lib
    priya = M(h, "priya")
    sheet = lib.xlsx_write.workbook([{"header": c} for c in DEF_HEAD], DEFINITIONS)
    h.update_record(priya, ref, {"field_definitions": h.add_file(
        priya, "Template", sheet, "definitions.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})


@prepared
def accepted_defined(h, numbers=("DEMO-C01-01",), build=None):
    """``accepted`` with a released template whose fields are defined (``DEFINITIONS``): each topic's submission, made and waiting for the
    analyst agent. ``build``: makes the template's documents instead. ``{number: the submission's ref}``."""
    from test_sbir import agency_templates
    standin_analyst(h)
    agency_templates(h, fielded=True, build=build or _defined_documents)
    batch = kept(h)
    assign_topics(h, batch, {n: SMES[n] for n in numbers})
    accept(h, batch)
    subs = {p["topic_number"]: f"SbirPackage/{p['id']}" for p in h.records.search("SbirPackage", limit=None)}
    assert set(subs) == set(numbers)
    return subs


PERSONS = {"pi_name", "eligibility", "signer", "approval"}


def test_a_submission_of_a_template_that_defines_its_fields_ends_the_loop_with_a_person_s_fields_marked_in_every_document_and_named(firm):
    """The analyst fills every field the template says it answers; the four a person answers (one in the cover sheet, one in the first
    chunk's own document, two in a page no chunk is ever of) are marked {REQUIRES INPUT} in red in their documents once nothing is
    left for the analyst, each document holds a comment about its own, and the closing comment on the submission counts them by
    document, listing no field. Undo: leave the final marking pass out of ``act_fill_document``, or fill there without ``notes``,
    and the page's two fields are never marked, or have no comment."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    fill_loop(firm, ref)
    states = states_of(firm, ref)
    assert {k[1] for k, v in states.items() if v == "marked"} == PERSONS                     # a person's, and no more
    assert {k[1] for k, v in states.items() if v != "marked"} == {"topic_number", "topic_title", "agency", "sme", "abstract", "proposal_key", "rate", "start", "budget_note"}
    assert all(v == "filled" for k, v in states.items() if k[1] not in PERSONS)
    docs = package_docs(firm, ref)
    for title, tag in (("Cover sheet", "pi_name"), ("Certifications", "eligibility"), ("Certifications", "signer"), ("Budget note", "approval")):
        shown = word_field(firm, docs[title], tag)
        assert REQUIRES in shown and "FF0000" in shown.upper() and "Click to enter" not in shown
    assert not [c for c in comments_on(firm, ref) if "for a person to answer" in c["body"]]   # the fields are not listed on the submission
    closing = [c["body"] for c in comments_on(firm, ref) if c["body"].startswith("Filling is done")]
    assert len(closing) == 1
    for title, n in (("Cover sheet", 1), ("Certifications", 2), ("Budget note", 1)):
        assert f"{firm.key_of(docs[title])}: {n} field{'' if n == 1 else 's'} left for a person" in closing[0], title
        held = read(firm, docs[title])["file"]
        said = filecomments.comments_in(firm.db.get_file(held["blob"])[0], held["name"].rsplit(".", 1)[-1])
        assert said, title                                                                  # why, in the document
    assert any("The template says a person answers" in c for c in history_comments(firm, docs["Certifications"], "priya"))


def test_a_submission_of_a_template_only_a_person_answers_is_marked_and_counted_with_nobody_asked_to_fill_it(firm):
    """There is no part for the analyst, so no answer is saved that could mark them: the script that closes the fill does (``sbir.close-fill``)."""
    def certifications(h, ref):
        from dmstree import doc
        from test_dms_templates import dotx, para, sdt
        from conftest import M
        doc(h, "priya", "Certifications", ref, ("Certifications.dotx", dotx(
            para("Eligible: ", sdt(11, "eligibility", "Eligibility claim")), para("Signed: ", sdt(12, "signer", "Signer")))))
        priya, lib = M(h, "priya"), next(m for m in h.pack.modules if m.id == "dms").module.lib
        sheet = lib.xlsx_write.workbook([{"header": c} for c in DEF_HEAD], [r for r in DEFINITIONS if r[0] in ("eligibility", "signer")])
        h.update_record(priya, ref, {"field_definitions": h.add_file(
            priya, "Template", sheet, "definitions.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    ref = accepted_defined(firm, build=certifications)["DEMO-C01-01"]
    run = running(firm, ref)
    assert open_item(firm, run, "finish") and not firm.db.items.find_one({"run_id": run["id"], "step_id": "fill"})
    assert {k[1]: v for k, v in states_of(firm, ref).items()} == {"eligibility": "marked", "signer": "marked"}
    (closing,) = [c["body"] for c in comments_on(firm, ref) if c["body"].startswith("Filling is done")]
    assert "2 fields left for a person" in closing


def test_a_submission_with_only_a_person_s_fields_left_cannot_be_sent_until_a_person_fills_them(firm):
    """The SME's send to management is refused while a field a person answers is marked, and goes once the person has written each. Undo:
    leave the person's fields unmarked, or count them filled, and the send is not refused."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    fill_loop(firm, ref)
    said = " ".join(refused(lambda: to_review(firm, ref)))
    assert "Principal investigator" in said and "Eligibility claim" in said and "Signer" in said and "Approval" in said
    assert f"Signer (marked {REQUIRES})" in said and {k[1] for k, v in states_of(firm, ref).items() if v == "marked"} == PERSONS   # all four marked, none left showing guidance
    assert read(firm, ref)["status"] == "drafting" and stage(firm, ref) == "drafting"
    fill_by_hand(firm, ref, {"pi_name": "Ethan Bouchard", "eligibility": "yes", "signer": "Priya Shah", "approval": "Daniel Roy"})
    assert left_of(firm, ref) == {}
    to_review(firm, ref)
    assert read(firm, ref)["status"] == "review" and stage(firm, ref) == "review"


def chunks_of(h, ref, rounds=10):
    """The analyst's chunks of a submission one after the other, as the loop gives them: for each, ``(shown, ctx, the stand-in's answer)``,
    and then the action writes that answer (so the next chunk is the next one). Bounded."""
    act = h.pack.actions["sbir.fill-document"]
    for _ in range(rounds):
        run = running(h, ref)
        shown = h.pack.providers["dms-next-to-fill"](h.engine, run, None, h.member(AGENT))
        if not shown["found"]:
            return
        ctx = {"context": {"provider:dms-next-to-fill": shown, "provider:sbir-topic": h.pack.providers["sbir-topic"](
            h.engine, run, None, h.member(AGENT))}}
        out = h.pack.standins["sbir-fill"](ctx)["answer"]
        yield shown, ctx, out
        act(h.engine, run, None, {"fields": out["fields"], "gaps": ""}, h.engine.automation_actor(run))


def test_the_stand_in_analyst_answers_what_its_form_says_each_field_takes(firm):
    """The stand-in's answer to every field of every chunk passes the guard when the form states a kind and limit: a number within its
    range and a date for the cost workbook, the abstract cut to its twelve words. Undo: give the stand-in's answers no regard for the
    form's line (the old sentence for every field) and the guard refuses the rate, the start and the abstract."""
    ref = accepted_defined(firm)["DEMO-C01-01"]
    guard = firm.pack.guards["sbir-fill"]
    seen = {}
    for shown, ctx, out in chunks_of(firm, ref):
        assert guard(out, ctx, firm) == []
        answered = dict(line.split(" | ", 1) for line in out["fields"])
        assert set(answered) == set(shown["tags"]) and not PERSONS & set(answered)
        seen.update(answered)
    assert 0 <= float(seen["rate"]) <= 500 and seen["start"] == "2027-02-01" and 0 < len(seen["abstract"].split()) <= 12
