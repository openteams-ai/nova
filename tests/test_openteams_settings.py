"""What the OpenTeams overlay declares of itself: a custom overlay on the base organization with document control, its
people-only groups, its SBIR settings, the parts of document control it leaves out, and the stops of its own workflows where
a person decides on the analyst's draft."""

import json
from types import SimpleNamespace

import pytest

from conftest import snapshot_hub
from nova import pack as packmod
from nova import web_access, workflows
from openteams_people import install_with_people
from test_rules import _stops_that_decide_on_a_draft

LEFT_OUT = ("dms-training", "dms-training-ask", "dms-training-due", "dms-read-signed", "dms-periodic-review",
            "dms-template-fill")


def test_it_is_the_base_organization_with_document_control():
    ot = packmod.load("openteams", run_modules=False)
    assert [m.id for m in ot.modules] == ["dms"]
    assert ot.id == "openteams" and ot.base == "base" and ot.organization["timezone"] == "America/Toronto"


def test_a_pack_group_that_says_people_only_is_kept_so_and_the_overlays_sbir_groups_say_it():
    doc = json.loads((packmod.find("openteams") / "pack.json").read_text())
    said = {r["id"]: r.get("people_only") for r in doc["groups"]}
    assert said["sbir-lead"] and said["sbir-manager"] and said["sbir-sme"] and not said.get("sbir-analyst")


def test_the_openteams_overlay_declares_its_sbir_settings():
    pack = packmod.load("openteams", run_code=False)
    group = next(g for g in pack.settings if g["key"] == "sbir")
    assert {f["name"] for f in group["fields"]} >= {"lead", "space", "topics_folder", "submissions_folder"}
    assert not {"proposals_folder", "proposal_template"} & {f["name"] for f in group["fields"]}   # the proposal step is gone
    assert pack.organization["requires_core"] == "1.95"


@pytest.fixture
def firm(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    return snapshot_hub("openteams:leave-out", "openteams", lambda h: install_with_people(h))


def test_the_openteams_overlay_installs_without_the_six_and_keeps_the_review_and_release_of_documents(firm):
    ids = lambda kind: {r[f"{kind}_id"] for r in getattr(firm.db, f"{kind}_versions").find({})}   # noqa: E731
    assert firm.pack.left_out["workflows"] == sorted(LEFT_OUT)
    for wid in LEFT_OUT:
        assert not firm.db.workflow_versions.exists({"workflow_id": wid}), wid
    assert {"dms-document", "openteams-sbir-monthly"} <= ids("workflow")
    assert "TrainingRecord" not in ids("type") and "dms-training" not in ids("view")
    assert {"Document", "DocumentSpace", "DocumentFolder"} <= ids("type") and "dms-documents" in ids("view")
    assert firm.view("base-trainingrecord-list") is None and firm.record_type("TrainingRecord") is None


def test_only_the_stops_where_a_person_reads_the_analyst_s_draft_are_stops_outside_the_record_s_status():
    """In the SBIR batch workflow only the two stops where a person reads an agent's draft qualify (the other stops are stops
    inside a controlled document's draft, which its kind cannot widen), and in the submission's none does: the analyst agent
    fills the package's documents, and a person reads them only after Nova has looked at what is left."""
    p = packmod.load("openteams", run_code=False)
    flows = {wf.id: wf for wf in map(workflows.parse, p.workflow_sources.values())}
    for wid, stops in (("openteams-sbir-batch", {"to-keep", "to-keep-again"}), ("openteams-sbir-submission", set())):
        wf = flows[wid]
        for st in wf.steps:
            st._resolve = p.step_takers
        states = {st["id"] for st in wf.shape["states"]}
        assert _stops_that_decide_on_a_draft(wf, SimpleNamespace(outside_read=p.outside_read, outside={}), states) == stops, wid


def test_the_overlay_names_no_subject_and_its_agency_is_a_plain_type_with_a_sidebar_entry():
    p = packmod.load("openteams", run_code=False)
    assert p.subjects == [] and p.subject_decl("Agency") is None
    assert "Agency" in p.type_sources and "Agency" in p.organization["shortcuts"]
