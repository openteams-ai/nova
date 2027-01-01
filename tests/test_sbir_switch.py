"""The switch's first safeguard (#770): with the module installed and its workflows approved as the organization's own beside it
(``builders/sbir_switch.py``), the module's clock and guards act only for a run on a version that runs the module's code."""
import json
from datetime import timedelta

import pytest

from builders import sbir_switch
from builders.sbir import sbir_code
from conftest import quiet
from nova import acting, list_actions
from nova.hub import Invalid
from nova.agents.runner import run_all_local
from test_dms_templates import fake  # noqa: F401 - fake is a fixture
from test_sbir import (AGENT, NOON, accept, assign_topics, batches, company_documents, decide, fielded_submission_template, firm_of, package_docs,
                       read, ref_of, run_of)
from test_sbir_solicitation import approve as approve_profile
from test_sbir_solicitation import make as make_solicitation
from test_sbir_submission import WF, fill_loop, to_review
from test_sbir_submission import approve, release, stage

pytestmark = pytest.mark.usefixtures("at_a_page")

AGENCIES = (("DOE", "Department of Energy"), ("NSF", "National Science Foundation"), ("NASA", "National Aeronautics and Space Administration"))


def with_agencies(h):
    """The Agency records the month's own collection follows."""
    have = {a.get("identifier") for a in h.records.search("Agency", limit=None)}
    for code, name in AGENCIES:
        if code not in have:
            h.create_record(h.member("priya"), "Agency", {"name": name, "identifier": code, "responsible": "priya"})


def versions(h, rtype):
    return {r["id"]: run_of(h, ref_of(rtype, r))["version"] for r in h.records.search(rtype, limit=None)}


def test_a_batch_begun_before_is_collected_by_the_module_s_clock_and_one_begun_after_by_its_own_work_each_once(monkeypatch):
    h = firm_of(monkeypatch)
    with_agencies(h)
    h.engine._now = NOON
    h.engine.start(h.member("priya"), "sbir-batch")
    (old,) = batches(h)
    sbir_switch.switch(h, monkeypatch)
    h.engine.start(h.member("priya"), "sbir-batch")
    new = next(b for b in batches(h) if b["id"] != old["id"])
    assert versions(h, "SbirBatch")[old["id"]] < versions(h, "SbirBatch")[new["id"]]
    lib, asked = sbir_code(h), []
    for name in ("_step", "_attached"):
        inner = getattr(lib.collect, name)

        def told(hub, *a, _inner=inner):
            asked.extend(x["id"] for x in a if isinstance(x, dict) and x.get("resourceType") == "SbirBatch")
            return _inner(hub, *a)
        monkeypatch.setattr(lib.collect, name, told)
    for minute in (1, 3, 5, 7):   # the clock comes round, oldest batch first, before the new batch's own work has run
        h.engine._now = NOON + timedelta(minutes=minute)
        lib.collect.collect(h, h.engine._now)
    assert read(h, ref_of("SbirBatch", old)).get("snapshot") and not read(h, ref_of("SbirBatch", new)).get("snapshot")
    for minute in (8, 10, 12):
        h.engine._now = NOON + timedelta(minutes=minute)
        h.engine.tick(h.engine._now)
    assert asked == [old["id"]]
    got = {b["id"]: read(h, ref_of("SbirBatch", b)) for b in batches(h)}
    assert got[old["id"]].get("snapshot") and got[new["id"]].get("snapshot")
    assert run_of(h, ref_of("SbirBatch", new))["steps"]["asking"]["state"] == "done"
    held = lambda b: {(t["solicitation_number"], t["topic_number"]) for t in got[b["id"]].get("topics") or []}   # noqa: E731
    assert (held(old) or held(new)) and not held(old) & held(new)


def asked(h, monkeypatch):
    """``(skill, run version, not asked)`` for every answer the module's guards were put to, from here on."""
    lib, seen = sbir_code(h), []
    inner = lib.config.checked_otherwise

    def told(hub, skill, ctx):
        out = inner(hub, skill, ctx)
        seen.append((skill, (ctx.get("run") or {}).get("version"), out))
        return out
    monkeypatch.setattr(lib.config, "checked_otherwise", told)
    return seen


def to_the_end(h, ref, at=lambda point: None):
    """A submission from its first piece of work to the agency's answer; ``at`` is called where it waits."""
    at("filling")
    fill_loop(h, ref)
    at("drafting")
    for doc in package_docs(h, ref).values():
        if (read(h, doc).get("meta") or {}).get("unread"):   # what an organization's own road asks a person first
            with acting.at_a_page(h.member(read(h, ref)["sme"])):
                h.mark_read(h.member(read(h, ref)["sme"]), doc)
    to_review(h, ref, manager="daniel")
    at("review")
    approve(h, ref)
    at("controller")
    release(h, ref)
    at("released")
    decide(h, "priya", ref, WF, "submit", "submitted", confirmation="CONF-DEMO-1")
    at("with-agency")
    decide(h, "priya", ref, WF, "answer", "accept", result_on="2027-02-10", result_note="")
    assert stage(h, ref) == "selected"


def switching(h, monkeypatch, when):
    def at(point):
        if point == when:
            with_agencies(h)
            sbir_switch.switch(h, monkeypatch)
    return at


@pytest.mark.parametrize("when", ["pending", "drafting", "to-keep", "under-review"])
def test_a_batch_begun_before_finishes_on_its_version_and_its_submission_is_asked_only_its_own_checks(monkeypatch, when):
    h = firm_of(monkeypatch)
    company_documents(h)
    fielded_submission_template(h)
    seen = asked(h, monkeypatch)
    at = switching(h, monkeypatch, when)
    h.engine._now = NOON
    h.engine.start(h.member("priya"), "sbir-batch")
    (b,) = batches(h)
    batch = ref_of("SbirBatch", b)
    at("pending")
    sbir_code(h).collect.collect(h, NOON)
    assert read(h, batch)["topics"]
    at("drafting")
    run_all_local(h, log=quiet)
    at("to-keep")
    decide(h, "priya", batch, "sbir-batch", "look", "keep")
    run_all_local(h, log=quiet)
    at("under-review")
    assign_topics(h, batch, {"DEMO-C01-01": "ethan"})
    accept(h, batch)
    assert run_of(h, batch, "sbir-batch")["version"] == 1 and read(h, batch)["status"] == "released"
    (sub,) = [f"SbirPackage/{p['id']}" for p in h.records.search("SbirPackage", limit=None)]
    assert run_of(h, sub, WF)["version"] == 2
    def card(point):   # the module's list of what is still open reads the new run too
        if point in ("filling", "drafting"):
            rows = list_actions.worked_out(h, h.member("priya"), "sbir.still-open", sub)["rows"]
            assert [r["cells"][1] for r in rows] == (["Fields still to fill"] if point == "filling" else []), (point, rows)
    to_the_end(h, sub, card)
    assert all(skipped == (version > 1) for _, version, skipped in seen), seen
    assert {v for _, v, _ in seen} == {1, 2}, seen


@pytest.mark.parametrize("when", ["filling", "drafting", "review", "controller", "released", "with-agency"])
def test_a_submission_begun_before_finishes_on_its_version(monkeypatch, when):
    h = firm_of(monkeypatch)
    company_documents(h)
    fielded_submission_template(h)
    seen = asked(h, monkeypatch)
    h.engine._now = NOON
    h.engine.start(h.member("priya"), "sbir-batch")
    (b,) = batches(h)
    batch = ref_of("SbirBatch", b)
    sbir_code(h).collect.collect(h, NOON)
    run_all_local(h, log=quiet)
    decide(h, "priya", batch, "sbir-batch", "look", "keep")
    assign_topics(h, batch, {"DEMO-C01-01": "ethan"})
    accept(h, batch)
    (sub,) = [f"SbirPackage/{p['id']}" for p in h.records.search("SbirPackage", limit=None)]
    to_the_end(h, sub, switching(h, monkeypatch, when))
    assert run_of(h, sub, WF)["version"] == 1
    assert seen and not [x for x in seen if x[2]], seen


@pytest.mark.parametrize("when", ["drafting", "checking", "after"])
def test_a_solicitation_s_profile_begun_before_finishes_on_its_version_and_one_begun_after_is_asked_only_its_own_check(monkeypatch, when):
    h = firm_of(monkeypatch)
    h.db.members.set(AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["sbir-solicitation"]}})
    seen = asked(h, monkeypatch)
    at = switching(h, monkeypatch, when)
    if when == "after":
        with_agencies(h)
        sbir_switch.switch(h, monkeypatch)
    ref = make_solicitation(h)
    at("drafting")
    run_all_local(h, log=quiet)
    at("checking")
    approve_profile(h, ref)
    assert read(h, ref)["status"] == "in-force"
    version = run_of(h, ref, "sbir-solicitation")["version"]
    assert version == (2 if when == "after" else 1)
    assert seen and all(skipped == (v > 1) for _, v, skipped in seen), seen


def test_an_old_batch_s_accept_is_still_refused_at_the_click_once_a_newer_workflow_is_in_force(monkeypatch):
    """The guard looks for the assignees' table in the version its run is on, not in the one now in force."""
    h = firm_of(monkeypatch)
    company_documents(h)
    fielded_submission_template(h)
    h.engine._now = NOON
    h.engine.start(h.member("priya"), "sbir-batch")
    (b,) = batches(h)
    batch = ref_of("SbirBatch", b)
    sbir_code(h).collect.collect(h, NOON)
    run_all_local(h, log=quiet)
    decide(h, "priya", batch, "sbir-batch", "look", "keep")
    with_agencies(h)
    sbir_switch.switch(h, monkeypatch)
    with pytest.raises(Invalid) as refused:
        accept(h, batch)   # nobody is chosen in the table
    assert str(refused.value) == "the answer does not pass the step's checks", refused.value   # the guard's, before the edge's action


def test_research_areas_said_on_the_settings_page_are_the_ones_researched(monkeypatch):
    h = firm_of(monkeypatch)
    areas = [{"id": "need", "name": "The need", "questions": ["Who needs it?"], "words": ["need"]}]
    row = h.propose_setting(h.member("daniel"), "sbir", {"research_areas": json.dumps(areas)})
    h.approve_policy(h.member("sophie"), "setting", "sbir", row["version"])
    assert sbir_code(h).dossier.areas(h) == areas
