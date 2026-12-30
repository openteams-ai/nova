"""A record's states come from the workflow it follows (#768): a document under a workflow with states of its own, chosen for one
space, beside one under the shipped workflow."""
import json

import pytest

from conftest import M, item_for, set_access, tree_org
from dmstree import doc, pdf, ref
from nova.hub import Denied, Invalid
from nova.specification_effects import followers, lost
from specs import WORKFLOWS, approve, draft, follows, held, space
from test_check_together import in_force
from test_module_workflows import open_run

OWN = {"id": "yard-flow", "title": "Keep a yard note", "record": "Document", "summary": "A yard note, written and approved.",
       "start": {"to": "being-done"},
       "state": [{"id": "being-done", "label": "Being done", "tone": "active",
                  "work": [{"id": "write", "title": "Write it", "kind": "task", "default_to": ["{{record.keeper}}"], "gates": [{"gate": "a-person"}]}]},
                 {"id": "waiting", "label": "Waiting for approval", "locked": True, "tone": "attention",
                  "work": [{"id": "check", "title": "Approve it", "kind": "gate", "signer": "person", "meaning": "I approve this",
                            "unsigned": ["return"], "say_why": ["return"],
                            "gates": [{"gate": "not-earlier", "wrote": True, "work": ["write"]}]}]},
                 {"id": "closed", "label": "Closed", "in_force": True, "terminal": True, "tone": "done"}],
       "edge": [{"id": "send", "from": "being-done", "to": "waiting", "label": "Send for approval"},
                {"id": "approve", "from": "waiting", "to": "closed", "label": "Approve"},
                {"id": "return", "from": "waiting", "to": "being-done", "label": "Return"}]}


@pytest.fixture
def yard(hub):
    tree_org(hub)
    try:
        in_force(hub, ("workflow", OWN))
    except Invalid as ex:
        raise AssertionError(ex.problems)
    set_access(hub, "yard-flow", exits={"send": ["document-author"], "approve": ["document-controller"],
                                        "return": ["document-controller"]})
    spec = approve(hub, draft(hub, WORKFLOWS, workflows=follows(Document="yard-flow")))
    return hub, space(hub, "Yard", workflow_specification=spec), space(hub, "Office")


def made(hub, where, title="Gate rota"):
    return ref(doc(hub, "sam", title, where, ("Rota.pdf", pdf("rota"))))


def test_a_document_under_a_workflow_with_its_own_states_goes_through_them(yard):
    hub, there, _ = yard
    one = made(hub, there)
    rec = held(hub, one)
    rt = hub.type_for(hub.record_type("Document"), rec)
    assert rec["meta"]["workflow"] == "yard-flow" and rec["status"] == "being-done"
    assert rt.states() == ["being-done", "waiting", "closed"] and rt.state_label("waiting") == "Waiting for approval"
    assert rt.marked("in_force") == ("closed",) and set(rt.marked("locked")) == {"waiting", "closed"}
    assert hub.at_start(rec) and not hub.marked(rec, "in_force")
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "yard-flow", one), "write"), {})
    assert held(hub, one)["status"] == "waiting"
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "yard-flow", one), "check"), "approve", "")
    rec = held(hub, one)
    assert rec["status"] == "closed" and hub.marked(rec, "in_force") and hub.marked(rec, "finished")
    for who in ("sam", "amara", "rana"):
        with pytest.raises((Invalid, Denied)):
            hub.update_record(M(hub, who), one, {"title": "Another"})


def test_the_same_type_in_another_space_is_as_shipped(yard):
    hub, _, office = yard
    rec = held(hub, made(hub, office, "Office rota"))
    rt = hub.type_for(hub.record_type("Document"), rec)
    assert rec["meta"]["workflow"] == "dms-document" and rec["status"] == "draft"
    assert rt.states() == hub.record_type("Document").states() and rt.states_by is None


def test_a_state_the_record_s_workflow_has_not_is_refused_whoever_writes_it(yard):
    hub, there, office = yard
    one = made(hub, there)
    for who in (M(hub, "sam"), M(hub, "rana"), {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}):
        for state in ("released", "draft"):
            with pytest.raises((Invalid, Denied)):
                hub.update_record(who, one, {"status": state})
    with pytest.raises((Invalid, Denied)):
        hub.create_record(M(hub, "sam"), "Document", {"title": "Born released", "owned_by": {"reference": there}, "status": "released"})
    with pytest.raises((Invalid, Denied)):
        hub.update_record(M(hub, "sam"), made(hub, office, "Office rota"), {"status": "waiting"})
    assert held(hub, one)["status"] == "being-done"


def test_a_locked_state_is_edited_by_nobody(yard):
    hub, there, _ = yard
    one = made(hub, there)
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "yard-flow", one), "write"), {})
    for who in ("sam", "rana", "amara"):
        with pytest.raises((Invalid, Denied)):
            hub.update_record(M(hub, who), one, {"title": "Another"})
    assert held(hub, one)["title"] == "Gate rota"


def test_a_workflow_specification_offers_it_and_says_what_records_would_no_longer_have(yard):
    hub, _, _ = yard
    bare = {**OWN, "id": "yard-list", "title": "Keep a list", "state": [{"id": "open", "label": "Open", "work": [OWN["state"][0]["work"][0]]},
                                                                      {"id": "shut", "label": "Shut", "terminal": True}],
            "start": {"to": "open"}, "edge": [{"id": "shut", "from": "open", "to": "shut", "label": "Shut it"}]}
    in_force(hub, ("workflow", bare))
    assert hub.other_workflow_problems("Document", "yard-list") == []
    assert lost(hub, "Document", "dms-document", "yard-list")[:4] == [
        "Nothing in this workflow is marked in force, so no controlled document is ever in force here.",
        "Nothing in this workflow is locked, so a controlled document can be edited in every state.",
        "Nothing in this workflow puts a record aside, so no controlled document is discarded here.",
        "None of its moves asks for an approval, so no controlled document is approved here."]
    assert "so no controlled document is ever in force here" not in " ".join(lost(hub, "Document", "dms-document", "yard-flow"))
    assert "Document" in followers(hub)
    assert "has states of its own" in " ".join(packaged(hub))


def packaged(hub) -> list[str]:
    in_force(hub, ("workflow", {**OWN, "id": "yard-pack", "record": "DocumentPackage"}))
    return hub.other_workflow_problems("DocumentPackage", "yard-pack")
