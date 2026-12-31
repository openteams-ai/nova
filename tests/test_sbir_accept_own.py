"""Accepting a batch by an organization's own action, all its submissions in one answer (#770), beside the module's ``sbir.accept-batch``: the same batch on two
organizations made alike, one with the module's workflow and one with its own version of it, and what is left behind compared."""
import json
import time
import warnings

import pytest

from builders.sbir_own import APPROVER
from conftest import say_access
from nova import asks, schema
from nova.hub import Denied, Invalid
from test_sbir import FakeSite, assign_topics, decide, firm, firm_of, kept, numbers, read, refused, reviewed, run_of, sbir_gov, submissions, topics_csv  # noqa: F401
from test_sbir_agency_templates import A, B, batch_of, navy  # noqa: F401
from test_sbir_setup_own import ALONE, OWN, own_action, said
from test_sbir_template_missing import NASA, NAVY, accept_only
from test_sbir_accept_profile import NOVA, general, number_of, profile
from test_sbir_agency_templates import agency_template, topics
from test_sbir_submission import SMES

READS = ["SbirPackage", "SbirSolicitation", "SbirTemplate", "Agency", "DocumentFolder"]


def own_workflow():
    """The module's batch workflow with its accepting step replaced by one that calls the organization's own action."""
    wf = json.loads((OWN.parent / "workflows" / "sbir-batch.json").read_text(encoding="utf-8"))
    edge = next(e for e in wf["edge"] if e["id"] == "accept")
    # the own action reads the Word table itself and stands first on the way: what follows it in the module's waits for it
    do = [s for s in edge["do"] if s["action"] != "sbir.read-assignees"]
    edge["do"] = [{"id": s["id"], "title": s["title"], "action": "own.accept-batch", "reads": READS, "params": s["params"]}
                  if s["action"] == "sbir.accept-batch" else s for s in do]
    return wf


def own_in_force(h):
    boss = h.member(APPROVER)
    own_action(h, "accept-batch")
    try:
        got = h.propose_workflow(boss, json.dumps(own_workflow()))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, "sbir-batch", got["version"], alone=ALONE)


def ready(firm, how, rows=None):
    h = firm[0]
    say_access(h, "sbir", {"view": ["everyone"]}, by="priya", approver=APPROVER)
    if how == "own":
        own_in_force(h)
    return h, batch_of(h, rows or {A: NAVY, B: NASA})


def path(h, ref):
    out = []
    while ref:
        rec = h.records.read(*ref.split("/", 1))
        out.append(rec.get("title") or rec.get("name"))
        ref = schema.ref_of(rec.get("parent") or rec.get("owned_by")) if rec.get("parent") or rec.get("owned_by") else None
    return "/".join(reversed(out))


LEFT_OUT = ("id", "meta", "batch", "agency_record", "owned_by", "parent", "made_from", "new_template")   # ids, which differ between organizations


def left_behind(h, ref):
    batch = read(h, ref)
    made = sorted(submissions(h), key=lambda p: int(h.key_of(f"SbirPackage/{p['id']}").rsplit("-", 1)[1]))
    out = {"batch": batch.get("status"), "rows": [(r["topic_number"], r.get("assignee"), bool(r.get("submission"))) for r in batch["topics"]],
           "submissions": []}
    for p in made:
        sref = f"SbirPackage/{p['id']}"
        out["submissions"].append({"key": h.key_of(sref), "at": path(h, sref), "limits": h.row_of(sref).get("limits"),
                                   "agency": path(h, schema.ref_of(p["agency_record"])) if p.get("agency_record") else None,
                                   "of_this_batch": schema.ref_of(p.get("batch")) == ref, "run": run_of(h, sref, "sbir-submission")["status"],
                                   "made": sorted((e["action"], e["actor_kind"]) for e in h.db.events.find({"subject": sref, "action": "record.created"})),
                                   **{k: v for k, v in p.items() if k not in LEFT_OUT}})
    signed = [e for e in h.db.events.find({"action": "record.signed"}) if e["subject"] == ref]
    out["signed"] = sorted((e["actor_kind"], (e.get("signed") or e.get("data", {})).get("meaning", "")) for e in signed)
    out["history"] = [(e["actor_kind"], e["data"].get("comment")) for e in h.db.events.find({"subject": ref, "action": "record.updated"})
                      if "Submissions made" in str(e["data"].get("comment"))]
    return out


def accepted(monkeypatch, how, rows=None):
    h, ref = ready(navy.__wrapped__(firm_of(monkeypatch)), how, rows)
    accept_only(h, ref)
    return h, ref, left_behind(h, ref)


def test_a_batch_is_accepted_alike(monkeypatch):
    got = {how: accepted(monkeypatch, how)[2] for how in ("module", "own")}
    theirs, ours = got["module"], got["own"]
    assert len(theirs["submissions"]) == 2 and theirs["batch"] == "released"
    # where they differ: the module's words stand in the batch's history and name the submissions' keys, which an own answer cannot know
    # before they are made; the organization's own says the topics, as a comment of whoever accepted
    assert theirs.pop("history") and not ours.pop("history")
    assert ours == theirs


@pytest.mark.parametrize("how", ["module", "own"])
def test_a_failure_on_the_last_topic_leaves_nothing(navy, how, monkeypatch):
    h, ref = ready(navy, how)
    real = h.create_record

    def failing(actor, rtype, data, *a, **k):
        if rtype == "SbirPackage" and data["title"].startswith(B):
            raise Invalid("not this one (invented)")
        return real(actor, rtype, data, *a, **k)
    folders = len(h.records.search("DocumentFolder", limit=None))
    with monkeypatch.context() as m:
        m.setattr(h, "create_record", failing)
        if how == "module":
            refused(lambda: decide(h, "priya", ref, "sbir-batch", "assign", "accept"))
        else:
            decide(h, "priya", ref, "sbir-batch", "assign", "accept")
    assert not submissions(h) and len(h.records.search("DocumentFolder", limit=None)) == folders and read(h, ref)["status"] != "released"
    assert not any(r.get("submission") for r in read(h, ref)["topics"]) and not [c for c in said(h, ref) if "Submissions made" in c]
    if how == "module":
        accept_only(h, ref)
    else:   # the step stands failed and the batch where it was; a policy owner runs it again
        run = run_of(h, ref, "sbir-batch")
        assert run["steps"]["make"]["state"] == "failed", run["steps"]["make"]
        h.engine.retry(h.member(APPROVER), run["id"], "make")
    assert sorted(p["topic_number"] for p in submissions(h)) == [A, B] and read(h, ref)["status"] == "released"


def test_a_topic_that_has_a_submission_gets_no_second(navy):
    h, ref = ready(navy, "own")
    batch = read(h, ref)
    row = next(r for r in batch["topics"] if r["topic_number"] == A)
    h.create_record(NOVA, "SbirPackage", {"title": f"{A} made before", "owned_by": batch["owned_by"], "topic_number": A,
                                                      "solicitation_number": row.get("solicitation_number"), "batch": {"reference": ref},
                                                      "keeper": SMES[A], "sme": SMES[A], "no_task": True}, start_workflow=False)
    accept_only(h, ref)
    assert sorted(p["topic_number"] for p in submissions(h)) == [A, B]


def test_the_batch_s_own_submission_is_found_among_more_than_one_search_gives(navy):
    h, ref = ready(navy, "own")
    batch = read(h, ref)
    row = next(r for r in batch["topics"] if r["topic_number"] == A)

    def made(title, **data):
        h.create_record(NOVA, "SbirPackage", {"title": title, "owned_by": batch["owned_by"], "keeper": SMES[A], "sme": SMES[A],
                                              "no_task": True, **data}, start_workflow=False)

    made(f"{A} made before", topic_number=A, solicitation_number=row.get("solicitation_number"), batch={"reference": ref})
    other = h.create_record(NOVA, "SbirBatch", {"title": "An earlier month's topics", "period": "2026-11", "keeper": batch["keeper"],
                                                "parent": batch["parent"]}, start_workflow=False)
    for n in range(201):   # more than one search gives, all of the same solicitation as none of this batch's
        made(f"Another {n}", topic_number=A, solicitation_number="ANOTHER-1", batch={"reference": f"SbirBatch/{other['id']}"})
    accept_only(h, ref)
    assert sorted(p["topic_number"] for p in submissions(h) if (p.get("batch") or {}).get("reference") == ref) == [A, B]


@pytest.mark.parametrize("how", ["module", "own"])
def test_who_may_not_accept_may_not(navy, how):
    h, ref = ready(navy, how)
    for who in ("ethan", "daniel"):
        with pytest.raises(Denied):
            decide(h, who, ref, "sbir-batch", "assign", "accept")
    assert not submissions(h) and read(h, ref)["status"] != "released"


@pytest.mark.parametrize("how", ["module", "own"])
def test_with_no_topic_assigned_it_is_refused_in_the_same_words_and_the_table_is_read_again(navy, how):
    h = navy[0]
    say_access(h, "sbir", {"view": ["everyone"]}, by="priya", approver=APPROVER)
    if how == "own":
        own_in_force(h)
    ref = kept(h)
    if how == "module":
        told = " ".join(refused(lambda: decide(h, "priya", ref, "sbir-batch", "assign", "accept")))
    else:
        decide(h, "priya", ref, "sbir-batch", "assign", "accept")
        told = run_of(h, ref, "sbir-batch")["steps"]["assign"]["again"]
    assert "No topic is assigned yet. In the table of topics in the batch's Word document" in told
    assert not submissions(h) and read(h, ref)["status"] != "released"
    assign_topics(h, ref, {A: "ethan"})
    accept_only(h, ref)   # the lead's work is open again, and the table is read anew
    assert [p["topic_number"] for p in submissions(h)] == [A] and read(h, ref)["status"] == "released"


def test_a_search_that_was_cut_refuses_the_accept_and_makes_nothing(navy, monkeypatch):
    h, ref = ready(navy, "own")
    find = asks.CALLS["records.find"]

    def cut(self, member, **given):   # as if there were more agencies than one search gives
        return None if given.get("whole") and given["type"] == "Agency" else find(self, member, **given)

    monkeypatch.setitem(asks.CALLS, "records.find", cut)
    decide(h, "priya", ref, "sbir-batch", "assign", "accept")
    assert "more than 200 records of type Agency" in run_of(h, ref, "sbir-batch")["steps"]["assign"]["again"]
    assert not submissions(h) and read(h, ref)["status"] != "released"


def test_a_solicitation_s_profile_sets_the_submission_alike(monkeypatch):
    got = {}
    for how in ("module", "own"):
        firm = firm_of(monkeypatch)
        h = firm[0] if isinstance(firm, tuple) else firm
        say_access(h, "sbir", {"view": ["everyone"]}, by="priya", approver=APPROVER)
        if how == "own":
            own_in_force(h)
        general(h)
        ref = kept(h)
        profile(h, number_of(h, ref, A), max_proposals=5)
        assign_topics(h, ref, {A: SMES[A], B: SMES[B]})
        accept_only(h, ref)
        got[how] = [(p["topic_number"], p.get("limits"), p.get("portal_checklist"), h.row_of(f"SbirPackage/{p['id']}").get("limits"))
                    for p in sorted(submissions(h), key=lambda p: p["topic_number"])]
    assert got["module"][0][2] and got["own"] == got["module"]


@pytest.mark.parametrize("why", ["cap", "two templates"])
def test_what_refuses_the_module_s_accept_refuses_in_the_same_words(monkeypatch, why):
    said = {}
    for how in ("module", "own"):
        h, dod, nav = navy.__wrapped__(firm_of(monkeypatch))
        say_access(h, "sbir", {"view": ["everyone"]}, by="priya", approver=APPROVER)
        if how == "own":
            own_in_force(h)
        for n in range(2 if why == "two templates" else 1):
            agency_template(h, nav, "I", f"Navy Phase I {n}")
        ref = kept(h)
        topics(h, ref, **{A: {**NAVY, "solicitation_number": "DEMO-CAP-01"}, B: {**NAVY, "solicitation_number": "DEMO-CAP-01"}})
        assign_topics(h, ref, {A: SMES[A], B: SMES[B]})
        if why == "cap":
            profile(h, "DEMO-CAP-01", max_proposals=1)
        if how == "module":
            said[how] = " ".join(refused(lambda: decide(h, "priya", ref, "sbir-batch", "assign", "accept")))
        else:
            decide(h, "priya", ref, "sbir-batch", "assign", "accept")
            said[how] = run_of(h, ref, "sbir-batch")["steps"]["assign"]["again"]
        assert not submissions(h) and read(h, ref)["status"] != "released"
    words = said["module"][said["module"].index("Not accepted"):].split(" Nothing was made.")[0]
    assert ("allows 1 proposal(s)" if why == "cap" else "Two released templates are for Phase I") in words and words in said["own"]


def test_more_topics_than_one_accept_makes_are_refused_and_nothing_is_made(navy, monkeypatch):
    h = navy[0]
    say_access(h, "sbir", {"view": ["everyone"]}, by="priya", approver=APPROVER)
    own_in_force(h)
    topics = [f"X{100 + i}" for i in range(60)]
    sbir_gov(h, monkeypatch, site=FakeSite(topics_csv(*topics)), agencies=["DOE"], max_topics=60)
    ref = kept(h)
    assign_topics(h, ref, {n: "ethan" for n in topics})
    decide(h, "priya", ref, "sbir-batch", "assign", "accept")
    assert "one accept makes at most 59" in run_of(h, ref, "sbir-batch")["steps"]["assign"]["again"]
    assert not submissions(h) and read(h, ref)["status"] != "released"


@pytest.mark.parametrize("how", ["module", "own"])
def test_a_large_batch_is_accepted(navy, how, monkeypatch):
    """Fifty-nine topics, each with its own submission: with the month's folder, the most records the action says it makes."""
    h = navy[0]
    say_access(h, "sbir", {"view": ["everyone"]}, by="priya", approver=APPROVER)
    if how == "own":
        own_in_force(h)
    topics = [f"X{100 + i}" for i in range(59)]
    sbir_gov(h, monkeypatch, site=FakeSite(topics_csv(*topics)), agencies=["DOE"], max_topics=59)
    ref = reviewed(h)
    decide(h, "priya", ref, "sbir-batch", "look", "keep")
    assert numbers(h, ref) == topics, numbers(h, ref)[:12]
    assign_topics(h, ref, {n: "ethan" for n in topics})
    start = time.monotonic()
    accept_only(h, ref)
    took = time.monotonic() - start
    warnings.warn(f"TIMING {how}: {len(topics)} submissions accepted in {took:.1f} s")
    assert sorted(p["topic_number"] for p in submissions(h)) == topics and read(h, ref)["status"] == "released"
