"""A copy of words an agent wrote that nobody has read keeps the mark (``agent_writes.copied``): a template made from a folder, a package
made from a template, a document filled from one. And the note that says so names the step only to who may see it."""
import json

import pytest

from builders import agent_writes as world
from conftest import M, tree_org
from dmstree import doc, folder, from_folder, office, read, ref, release, space, status, template, tree_of, use
from nova import acting, agent_writes, visibility
from nova.web.server import App
from test_dms_fill_figures import brief, lib as dms_lib
from test_dms_templates import dms as filling, fake, release as release_template  # noqa: F401 - fixtures

UNREAD = {"by": "Admin agent", "step": "Draft it", "run": "run-elsewhere", "at": "2026-03-02T10:00:00Z", "n": 2, "fields": ["title"],
          "words": True}


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def mark(h, r: str, **over):
    h.records.mark_unread(*r.split("/"), {**UNREAD, **over})


def of(h, r: str):
    return agent_writes.mark_of(read(h, r))


def drafts(h) -> tuple[str, str]:
    """A folder with one document an agent wrote and nobody has read, and one nobody marked: ``(folder, the marked document)``."""
    top = folder(h, "rana", "Past work", space(h, "Past"))
    written = ref(doc(h, "rana", "Summary", top, ("Summary.docx", office("docx", "summary"))))
    doc(h, "rana", "Plan", top, ("Plan.docx", office("docx", "plan")))
    mark(h, written)
    h.records.mark_kept(*written.split("/"), {"by": "Admin agent", "at": "2026-03-01T09:00:00Z", "outside": True})
    return ref(top), written


def test_a_template_made_from_a_folder_keeps_the_mark_and_stays_a_draft_until_a_person_releases_it(dms):
    h = dms
    top, written = drafts(h)
    _, got = from_folder(h, top, "From past work")
    made = tree_of(h, got["template"])
    copy = made[("Summary",)]
    assert got["gaps"] == [] and copy["status"] == "draft"
    assert agent_writes.mark_of(copy)["by"] == "Admin agent" and agent_writes.mark_of(copy)["step"] == "Draft it"
    assert copy["meta"]["kept"]["outside"] is True
    assert agent_writes.mark_of(made[("Plan",)]) is None
    assert of(h, got["template"])["by"] == "Admin agent" and status(h, got["template"]) == "draft"
    assert of(h, written) == UNREAD   # the source is as it was
    for r in (ref(copy), got["template"]):   # a person says they have read each, which the marks are waiting for
        with acting.at_a_page(h.member("amara")):
            h.mark_read(h.member("amara"), r)
    release(h, got["template"], who="rana")   # people release what is in it, then it
    assert status(h, got["template"]) == "released" and of(h, got["template"]) is None


def test_a_package_made_from_a_template_keeps_the_mark_of_what_it_copies(dms):
    h = dms
    t = template(h, "sam", "Pack", space(h))
    written = ref(doc(h, "sam", "Summary", t, ("Summary.docx", office("docx", "summary"))))
    release(h, ref(t))
    mark(h, written)
    _, got = use(h, ref(t))
    assert agent_writes.mark_of(tree_of(h, got["package"])[("Summary",)])["by"] == "Admin agent"


@pytest.mark.parametrize("may_open", [True, False])
def test_a_copy_that_would_be_in_force_at_once_is_refused_and_names_what_to_read_only_to_who_may_open_it(dms, monkeypatch, may_open):
    h = dms
    top, written = drafts(h)
    real = agent_writes.not_a_draft
    monkeypatch.setattr(agent_writes, "not_a_draft",   # a kind of document that is in force as soon as it is made
                        lambda hub, rec: "is in force" if rec["resourceType"] == "Document" else real(hub, rec))
    if not may_open:
        monkeypatch.setattr(agent_writes, "_opens", lambda *a: False)
    _, got = from_folder(h, top, "From past work")
    assert set(tree_of(h, got["template"])) == {("Plan",)} and of(h, got["template"]) is None
    words = " ".join(got["gaps"])
    assert "it has to be read first" in words, words
    assert ("an agent wrote into “Summary”" in words) is may_open and ("what it is copied from" in words) is not may_open


def test_a_document_filled_from_a_template_that_carries_the_mark_carries_it(filling, fake):
    hub = filling
    fake()
    tpl = release_template(hub, "Brief template (invented)", brief())
    mark(hub, tpl)
    run = {"id": "r", "record": tpl, "workflow_id": "w", "version": 1, "title": "t"}
    values = {k: "" for k in ("theme", "approach", "schedule", "owner", "step", "risks", "cost")} | {"theme": "Depot"}
    got = dms_lib(hub).templates.act_fill(hub.engine, run, None, {"template": tpl, "title": "Depot brief (invented)", "keeper": "sam",
                                                                 "values": values}, hub.engine.automation_actor(run))
    assert of(hub, got["reference"])["by"] == "Admin agent" and of(hub, got["reference"])["step"] == "Draft it"


# -------------------------------------------------------------------------------------------- what the note on the page says
@pytest.mark.parametrize("hidden", [None, "record", "run", "step"])
def test_the_note_names_the_step_only_to_who_may_see_the_run_its_record_and_the_step(hub, monkeypatch, hidden):
    refs = world.build(hub)
    world.seat(hub, "later")
    ref_ = refs["sheet"]
    run = hub.engine.start(M(hub, "rana"), "later", record=ref_)
    mark(hub, ref_, run=run["id"], step="Write")
    me, app = M(hub, "amara"), App(hub)
    if hidden == "record":   # the run is about another record, which they may not open
        other = refs["mine"]
        hub.db.runs.set(run["id"], {"record": other})
        real = agent_writes._opens
        monkeypatch.setattr(agent_writes, "_opens", lambda h, m, r: r != other and real(h, m, r))
    elif hidden == "run":
        monkeypatch.setattr(visibility, "may_see_run", lambda *a, **k: False)
    elif hidden == "step":
        monkeypatch.setattr(visibility.Viewer, "step_visible", lambda *a, **k: (False, ["Sheet"]))
    found = of(hub, ref_)
    for said in (app.unread_note(me, hub.records.read(*ref_.split("/")), ref_), agent_writes.moving_words(hub, me, found)):
        assert "read yet" in said and "Admin agent" in said
        assert ("Write”" in said) is (hidden is None), said
