"""What the OpenTeams overlay declares of itself: a custom overlay on the base organization with document control and the SBIR
module, its groups and agents, its SBIR settings, the parts of document control it leaves out, and what the module's workflows
are with its groups: the stops where a person decides on the analyst's draft."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import defs
from conftest import snapshot_hub
from nova import pack as packmod
from nova import web_access, workflows
from sbir_people import install_with_people
from test_rules import _stops_that_decide_on_a_draft

ROOT = Path(__file__).resolve().parent.parent
OVERLAY = ROOT / "overlays" / "openteams"
LEFT_OUT = ("dms-training", "dms-training-ask", "dms-training-due", "dms-read-signed", "dms-periodic-review",
            "dms-template-fill")


def test_it_is_the_base_organization_with_document_control_and_the_sbir_module():
    ot = packmod.load("openteams", run_modules=False)
    assert [m.id for m in ot.modules] == ["spaces", "dms", "sbir"]
    assert ot.id == "openteams" and ot.base == "base" and ot.organization["timezone"] == "America/Toronto"


def test_a_pack_group_that_says_people_only_is_kept_so_and_the_overlays_sbir_groups_say_it():
    doc = json.loads((packmod.find("openteams") / "pack.json").read_text())
    said = {r["id"]: r.get("people_only") for r in doc["groups"]}
    assert said["sbir-lead"] and said["sbir-manager"] and said["sbir-sme"] and not said.get("sbir-analyst")


def test_the_openteams_overlay_declares_its_sbir_settings():
    pack = packmod.load("openteams", run_code=False)
    assert pack.settings == [] and set(pack.organization["sbir"]) >= {"agencies", "keywords", "research_areas", "space"}   # what it says; the form is the module's
    group = next(g for part in pack.all_parts() for g in part.settings if g["key"] == "sbir")
    assert {f["name"] for f in group["fields"]} >= {"lead", "space", "topics_folder", "submissions_folder"}
    assert not {"proposals_folder", "proposal_template"} & {f["name"] for f in group["fields"]}   # the proposal step is gone
    assert pack.organization["requires_core"] == "1.146"


@pytest.fixture
def firm(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    return snapshot_hub("sbir:openteams:leave-out", "openteams", lambda h: install_with_people(h, "openteams"))


def test_the_openteams_overlay_installs_without_the_six_and_keeps_the_review_and_release_of_documents(firm):
    ids = lambda kind: {r["id"] for r in firm.db.records.find({"type": "View"})} if kind == "view" else \
        {r[f"{kind}_id"] for r in getattr(firm.db, f"{kind}_versions").find({})}   # noqa: E731
    assert firm.pack.left_out["workflows"] == sorted(LEFT_OUT)
    for wid in LEFT_OUT:
        assert not firm.db.workflow_versions.exists({"workflow_id": wid}), wid
    assert {"dms-document", "sbir-batch"} <= ids("workflow")
    assert "TrainingRecord" not in ids("type") and "dms-training" not in ids("view")
    assert {"Document", "Space", "DocumentFolder"} <= ids("type") and "dms-documents" in ids("view")
    assert firm.view("base-trainingrecord-list") is None and firm.record_type("TrainingRecord") is None


def test_the_overlay_s_lists_name_only_ways_out_and_work_its_workflows_have(firm):  # noqa: F811
    """The log at every start warns of any other; a piece of work done in order (each part of a fill, a score) has a list of its own."""
    assert [w for w in firm.access_warnings() if "The access lists name" in w] == []


def test_only_the_stops_where_a_person_reads_the_analyst_s_draft_are_stops_outside_the_record_s_status():
    """In the SBIR batch workflow only the two stops where a person reads an agent's draft qualify (the other stops are stops
    inside a controlled document's draft, which its kind cannot widen), and in the submission's none does: the analyst agent
    fills the package's documents, and a person reads them only after Nova has looked at what is left."""
    p = packmod.load("openteams", run_code=False)
    sbir = next(m for m in p.modules if m.id == "sbir")
    flows = {wf.id: wf for wf in map(workflows.parse, sbir.workflow_sources.values())}
    for wid, stops in (("sbir-batch", {"to-keep", "to-keep-again"}), ("sbir-submission", set())):
        wf = flows[wid]
        for st in wf.steps:
            st._resolve = p.step_takers
        states = {st["id"] for st in wf.shape["states"]}
        assert _stops_that_decide_on_a_draft(wf, SimpleNamespace(outside_read=sbir.outside_read, outside={}), states) == stops, wid


def test_the_overlay_names_no_subject_and_its_agency_is_a_plain_type_with_a_sidebar_entry():
    p = packmod.load("openteams", run_code=False)
    assert p.subjects == [] and p.subject_decl("Agency") is None
    (sbir,) = [m for m in p.modules if "Agency" in m.type_sources]
    assert sbir.id == "sbir" and "Agency" in sbir.organization["shortcuts"] and "shortcuts" not in p.organization


# ------------------------------------------------------------------------------------ what the shipped overlay is
def test_the_shipped_overlay_is_document_control_its_sbir_work_and_its_agencies_only():
    """This organization requires document control (dms), the SBIR module on it, and nothing else, no connector. What is its own is its pack.json."""
    pack = packmod.load("openteams")
    assert pack.requires == ["spaces", "dms", "sbir"] and [m.id for m in pack.modules] == ["spaces", "dms", "sbir"] and pack.connectors == [] and pack.connector_settings == {}
    assert pack.subjects == [] and pack.subject == {}   # its work is about no one kind of thing: Agency is a plain type with a sidebar entry
    assert not (set(pack.type_sources) | set(pack.workflow_sources) | set(pack.skills) | set(pack.view_sources)) and not pack.scripts
    types = {t for part in pack.all_parts() for t in part.type_sources}
    assert {"Agency", "SbirBatch", "SbirPackage", "Space"} <= types and "WikiPage" not in types and "SbirProposal" not in types
    assert sorted(a["id"] for a in pack.members if a.get("kind") == "agent") == ["sbir-analyst", "sbir-researcher", "sbir-reviewer"]
    assert pack.internet["agents"] == ["sbir-analyst", "sbir-researcher", "sbir-reviewer"] and [s["id"] for s in pack.internet["mcp"]] == ["public-data"]
    assert pack.internet["search"]["provider"] == "searxng" and "url" not in pack.internet["search"]   # where it answers is the server's to say
    assert sorted(f.name for f in (ROOT / "modules" / "sbir" / "skills").iterdir()) == ["sbir-dossier.json", "sbir-fill.json", "sbir-improve.json", "sbir-research.json", "sbir-review.json", "sbir-reviewer.json", "sbir-solicitation.json", "sbir-template.json"]


def test_the_overlay_gives_the_roles_to_people_and_the_analyst_only_its_own():
    overlay = defs.meaning(OVERLAY / "pack")
    assert overlay["base"] == "base" and "contracts" not in " ".join(overlay["requires"]) and overlay["requires"] == ["dms>=100", "sbir>=16"]
    members = {m["id"]: m for m in overlay["members"]}
    agent = members["sbir-analyst"]
    assert agent["kind"] == "agent" and agent["groups"] == ["sbir-analyst"] and agent["profile"]["model"] == "anthropic/claude-sonnet-5-5"
    assert agent["profile"]["max_risk"] == "low" and agent["profile"]["thinking"] == "high"
    assert agent["profile"]["skills"] == ["sbir-review", "sbir-dossier", "sbir-fill", "sbir-improve", "sbir-solicitation"]
    assert "sbir-analyst" in overlay["internet"]["agents"] and overlay["internet"]["only"]["sbir-analyst"] == ["search", "fetch", "mcp:public-data"]
    assert overlay["internet"]["comments"]["agents"] == ["sbir-analyst"]
    assert any("sbir-analyst" in h["agents"] for h in overlay["models"]["hosted"])
    for m in members.values():
        if m.get("kind") == "agent":
            assert not set(m.get("groups") or []) & {"sbir-lead", "sbir-manager", "sbir-sme"}, m["id"]
    assert "stand_in" not in overlay["organization"]["sbir"] and "lead" not in overlay["organization"]["sbir"]
    assert list(members) == ["sbir-analyst", "sbir-researcher", "sbir-reviewer"] and {m["sponsor"] for m in members.values()} == {"first-owner"}   # the overlay names no person: they come from Tapas


def test_the_overlay_names_its_groups_and_types_in_the_organization_s_own_words():
    """The groups are the overlay's own, so their names and descriptions are written where they are defined (``groups``);
    nothing is set on a module's group (``role_words`` is gone), and the overlay sets no words on a module's type."""
    pack = packmod.load(str(OVERLAY), run_code=False)
    own = {r["id"]: r for r in pack.roles if r["id"].startswith("sbir-")}
    assert {k: v["name"] for k, v in own.items()} == {
        "sbir-lead": "SBIR lead", "sbir-manager": "SBIR manager", "sbir-sme": "SBIR subject-matter expert",
        "sbir-analyst": "SBIR analyst", "sbir-researcher": "SBIR researcher", "sbir-reviewer": "SBIR reviewer"}
    assert all(v.get("description") for v in own.values())
    assert not hasattr(pack, "role_words") and pack.type_words == {}   # its own, not a module's words set without replacing them
    assert not [g for m in pack.modules for g in m.roles if g["id"].startswith("sbir-")]   # none of them is a module's: the sbir module only says which it needs
    needs = next(m for m in pack.modules if m.id == "sbir").needs_groups
    assert {g["id"] for g in needs} == {*own, "document-controller"} <= {r["id"] for r in pack.roles}
