"""A record's states come from the workflow it follows (#768): a document under a workflow with states of its own, chosen for one
space, beside one under the shipped workflow."""
import json
import re

import pytest

from conftest import M, item_for, set_access, tree_org
from dmstree import NOVA, doc, pdf, ref
from nova import actions, restrictions, store
from nova.hub import Denied, Invalid
from nova.specification_effects import followers, lost
from nova.web.server import App
from specs import WORKFLOWS, approve, draft, follows, held, space, again
from test_check_together import in_force
from test_module_added_pages import _at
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

PLAIN = {"id": "yard-list", "title": "Keep a list", "record": "Document", "summary": "A list, open and then shut.", "start": {"to": "open"},
         "state": [{"id": "open", "label": "Open", "work": [OWN["state"][0]["work"][0]]}, {"id": "shut", "label": "Shut", "terminal": True}],
         "edge": [{"id": "shut", "from": "open", "to": "shut", "label": "Shut it"}]}
GADGET = {"id": "Gadget", "extends": "Page", "owner": ["Space", "Gadget"], "key": "GDG", "label": "Gadget", "plural": "Gadgets",
          "scheme": "documents", "field": [{"name": "parent", "type": "reference", "target": ["Gadget"], "rel": "parent"}]}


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
    return hub, space(hub, "Yard", workflow_specification=spec), space(hub, "Office", workflow_specification=f"{WORKFLOWS}/standard")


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
    assert rt.states() == ["draft", "review", "released", "retiring", "superseded", "discarded"] and rt.states_by == "dms-document"
    assert rt.states() == hub.record_type("Document").states()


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
    in_force(hub, ("workflow", PLAIN))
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


def page(hub, path: str, who: str = "sam") -> str:
    code, _, said = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    assert code == 200, (path, code)
    return said.decode()


def test_its_pages_say_the_workflow_s_words_and_a_list_of_both_breaks_nothing(yard):
    hub, there, office = yard
    one = made(hub, there)
    made(hub, office, "Office rota")
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "yard-flow", one), "write"), {})
    shown = page(hub, f"/records/{one}", "amara")
    assert "Waiting for approval" in shown and "Closed" in shown
    listed = page(hub, "/records/Document", "amara")
    assert "Gate rota" in listed and "Office rota" in listed
    rows = listed[listed.find("<table><tr><th>Key"):]
    assert rows.count("Waiting for approval") == 1
    assert "Waiting for approval" in page(hub, f"/records/{one}?tab=history", "amara")


def test_a_type_with_no_states_has_those_of_its_workflow(yard):
    hub, there, _ = yard
    in_force(hub, ("type", GADGET), ("workflow", {**PLAIN, "id": "gadget-flow", "record": "Gadget"}),
             ("type", {**GADGET, "workflow": {"id": "gadget-flow"}}))
    set_access(hub, "gadget-flow", exits={"shut": ["document-controller"]})
    again(hub)
    rec = hub.create_record(M(hub, "rana"), "Gadget", {"title": "Winch", "owned_by": {"reference": there}})
    one = ref(rec)
    rt = hub.type_for(hub.record_type("Gadget"), held(hub, one))
    assert held(hub, one)["status"] == "open" and rt.states() == ["open", "shut"] and rt.field("status")["choices"] == ["open", "shut"]
    assert hub.at_start(held(hub, one))
    with pytest.raises(Invalid):
        hub.update_record(M(hub, "rana"), one, {"status": "released"})
    assert "Open" in page(hub, f"/records/{one}", "rana")
    hub.engine.complete(M(hub, "amara"), item_for(hub, open_run(hub, "gadget-flow", one), "write"), {})
    assert held(hub, one)["status"] == "shut" and hub.marked(held(hub, one), "finished")


def test_an_action_is_told_the_state_the_space_s_workflow_gives_a_record(yard):
    """What an action is given of a record it asks for, works on or checks (``actions.given_as``): a type that lists no states and names no
    workflow has those of the one its space gives it. Undo: read the type's own lifecycle."""
    hub, *_ = yard
    in_force(hub, ("type", GADGET), ("workflow", {**PLAIN, "id": "gadget-flow", "record": "Gadget"}))
    set_access(hub, "gadget-flow", exits={"shut": ["document-controller"]})
    again(hub)
    there = space(hub, "Workshop", workflow_specification=approve(hub, draft(hub, WORKFLOWS, workflows=follows(Gadget="gadget-flow"))))
    one = ref(hub.create_record(M(hub, "rana"), "Gadget", {"title": "Winch", "owned_by": {"reference": there}}))
    given = lambda: {k: actions.given_as(hub, hub.record_type("Gadget"), one, held(hub, one), ["title"])[k] for k in ("state", "finished")}   # noqa: E731
    assert not hub.record_type("Gadget").lifecycle and given() == {"state": "open", "finished": False}
    hub.engine.complete(M(hub, "amara"), item_for(hub, open_run(hub, "gadget-flow", one), "write"), {})
    assert given() == {"state": "shut", "finished": True}


def test_two_states_of_one_name_in_two_workflows_are_two_states(yard):
    hub, there, _ = yard
    other = {**OWN, "id": "dock-flow", "state": [OWN["state"][0], {"id": "waiting", "label": "Waiting for parts", "work": OWN["state"][1]["work"]},
                                                  OWN["state"][2]]}
    in_force(hub, ("workflow", other))
    spec = approve(hub, draft(hub, WORKFLOWS, workflows=follows(Document="dock-flow")))
    dock = space(hub, "Dock", workflow_specification=spec)
    set_access(hub, "dock-flow", exits={"send": ["document-author"], "approve": ["document-controller"], "return": ["document-controller"]})
    mine, theirs = made(hub, there), made(hub, dock, "Dock rota")
    for wid, one in (("yard-flow", mine), ("dock-flow", theirs)):
        hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, wid, one), "write"), {})
    said = {one: hub.type_for(hub.record_type("Document"), held(hub, one)) for one in (mine, theirs)}
    assert [said[x].state_label("waiting") for x in (mine, theirs)] == ["Waiting for approval", "Waiting for parts"]
    assert said[mine].is_marked("waiting", "locked") and not said[theirs].is_marked("waiting", "locked")
    with pytest.raises((Invalid, Denied)):
        hub.update_record(M(hub, "sam"), mine, {"title": "Another"})
    hub.update_record(M(hub, "rana"), theirs, {"title": "Another"})


def test_a_run_under_way_finishes_on_the_version_it_began_on(yard):
    hub, there, _ = yard
    one = made(hub, there)
    renamed = json.loads(json.dumps(OWN).replace('"waiting"', '"checking"'))
    in_force(hub, ("workflow", renamed))
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "yard-flow", one), "write"), {})
    assert held(hub, one)["status"] == "waiting"
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "yard-flow", one), "check"), "approve", "")
    assert held(hub, one)["status"] == "closed"
    assert held(hub, made(hub, there, "Later rota"))["status"] == "being-done"


def agent(hub) -> None:
    hub._create_member(M(hub, "rana"), {"id": "quill", "kind": "agent", "name": "Quill agent", "sponsor": "sam",
                                        "roles": ["document-author"],
                                        "profile": {"model": "standin", "max_risk": "low", "skills": ["yard-writing"]}})


def test_made_by_a_person_written_by_an_agent_signed_and_closed_by_an_automation(yard):
    hub, _, _ = yard
    write = {"id": "write", "title": "Write it", "kind": "task", "skill": "yard-writing", "fields": [{"name": "said", "type": "text"}]}
    filed = {**OWN, "id": "filed-flow", "state": [
        {**OWN["state"][0], "work": [write]}, OWN["state"][1],
        {"id": "filing", "label": "Being filed", "locked": True,
         "work": [{"id": "file", "title": "File it", "kind": "wait", "until": "record.title != ''"}]},
        OWN["state"][2]],
        "edge": [OWN["edge"][0], {**OWN["edge"][1], "to": "filing"}, OWN["edge"][2],
                 {"id": "filed", "from": "filing", "to": "closed", "label": "Filed"}]}
    skill = "---\nid: yard-writing\ntitle: Write a yard note\norganization_rules: false\n---\n\nSay what was written.\n"
    hub.approve(M(hub, "amara"), "skill", "yard-writing", hub.propose("skill", M(hub, "rana"), skill)["version"])
    in_force(hub, ("workflow", filed))
    set_access(hub, "filed-flow", exits={"send": ["document-author"], "approve": ["document-controller"],
                                         "return": ["document-controller"]})
    spec = approve(hub, draft(hub, WORKFLOWS, workflows=follows(Document="filed-flow")))
    where = space(hub, "Filing", workflow_specification=spec)
    agent(hub)
    one = made(hub, where)
    hub.engine.complete(M(hub, "quill"), item_for(hub, open_run(hub, "filed-flow", one), "write"), {"said": "written"})
    assert held(hub, one)["status"] == "waiting"
    with pytest.raises((Invalid, Denied)):   # signed by a person, never an agent
        hub.engine.decide(M(hub, "quill"), item_for(hub, open_run(hub, "filed-flow", one), "check"), "approve", "")
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "filed-flow", one), "check"), "approve", "")
    hub.engine.tick()
    assert held(hub, one)["status"] == "closed"
    assert [s["meaning"] for s in hub._signatures_of(one, held(hub, one))] == ["I approve this"]
    with pytest.raises((Invalid, Denied)):
        hub.update_record(NOVA, one, {"status": "released"})


def test_an_agent_does_its_work_and_changes_nothing_where_it_is_locked(yard):
    hub, there, _ = yard
    agent(hub)
    one = made(hub, there)
    open_work = item_for(hub, open_run(hub, "yard-flow", one), "write")
    with pytest.raises((Invalid, Denied)):   # "a-person" on the work: no agent's
        hub.engine.complete(M(hub, "quill"), open_work, {})
    hub.engine.complete(M(hub, "sam"), open_work, {})
    with pytest.raises((Invalid, Denied)):
        hub.update_record(M(hub, "quill"), one, {"title": "Another"})
    with pytest.raises((Invalid, Denied)):
        hub.engine.decide(M(hub, "quill"), item_for(hub, open_run(hub, "yard-flow", one), "check"), "approve", "")
    assert held(hub, one)["status"] == "waiting"


def test_a_list_of_them_asks_no_more_for_more_than_one_of_the_shipped_workflow(yard, monkeypatch):
    hub, there, office = yard
    monkeypatch.setattr(restrictions, "_TTL", float("inf"))

    def reads() -> int:
        asked = []
        page(hub, "/records/Document", "amara")   # what is read once is read
        with monkeypatch.context() as m:
            for name in ("find", "find_one", "get", "count"):
                real = getattr(store.Collection, name)
                m.setattr(store.Collection, name, (lambda real, name: lambda self, *a, **k: (asked.append((self.name, name)),
                                                                                             real(self, *a, **k))[1])(real, name))
            page(hub, "/records/Document", "amara")
        return len(asked)

    def grows(where) -> int:
        made(hub, where, f"One {where}")
        few = reads()
        for n in range(4):
            made(hub, where, f"Rota {n} {where}")
        return reads() - few

    shipped = grows(office)
    assert grows(there) <= shipped


# ------------------------------------------------------------------------------------------------ a version without a state
def without(doc: dict, was: str, now: str) -> dict:
    """The workflow with the state ``was`` under another id: records in it are in a state this version has not."""
    return json.loads(json.dumps(doc).replace(f'"{was}"', f'"{now}"'))


def closed(hub, there) -> str:
    one = made(hub, there)
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "yard-flow", one), "write"), {})
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "yard-flow", one), "check"), "approve", "")
    return one


def as_it_was(hub, one: str, label: str) -> bool:
    """In ``closed`` still, in force and locked, under the words it had there."""
    rec = held(hub, one)
    with pytest.raises((Invalid, Denied)):
        hub.update_record(M(hub, "sam"), one, {"title": "Another"})
    return rec["status"] == "closed" and hub.marked(rec, "in_force") and hub.marked(rec, "locked") and hub.marked(rec, "finished") \
        and hub.type_for(hub.record_type(one.split("/")[0]), rec).state_label("closed") == label


def test_a_record_in_a_state_its_workflow_drops_keeps_it_with_its_lock(yard):
    hub, there, _ = yard
    before, during = closed(hub, there), made(hub, there, "Crane rota")
    in_force(hub, ("workflow", without(OWN, "closed", "shut")))
    assert as_it_was(hub, before, "Closed") and "Closed" in page(hub, f"/records/{before}")
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "yard-flow", during), "write"), {})   # on the version it began on
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "yard-flow", during), "check"), "approve", "")
    assert as_it_was(hub, during, "Closed")
    in_force(hub, ("workflow", {**without(OWN, "closed", "shut"), "title": "Keep a yard note, again"}))   # a version later still
    assert as_it_was(hub, before, "Closed")
    rt = hub.type_for(hub.record_type("Document"), held(hub, made(hub, there, "Gate rota, new")))
    assert rt.states() == ["being-done", "waiting", "shut"]


def test_so_does_one_of_a_type_that_has_no_states_of_its_own(yard):
    hub, there, _ = yard
    flow = {**PLAIN, "id": "gadget-flow", "record": "Gadget"}
    flow["state"] = [flow["state"][0], {"id": "closed", "label": "Closed", "terminal": True, "in_force": True}]
    flow["edge"] = [{**flow["edge"][0], "to": "closed"}]
    in_force(hub, ("type", GADGET), ("workflow", flow), ("type", {**GADGET, "workflow": {"id": "gadget-flow"}}))
    set_access(hub, "gadget-flow", exits={"shut": ["document-controller"]})
    again(hub)
    one = ref(hub.create_record(M(hub, "rana"), "Gadget", {"title": "Winch", "owned_by": {"reference": there}}))
    hub.engine.complete(M(hub, "amara"), item_for(hub, open_run(hub, "gadget-flow", one), "write"), {})
    in_force(hub, ("workflow", without(flow, "closed", "away")))
    with pytest.raises((Invalid, Denied)):
        hub.update_record(M(hub, "rana"), one, {"title": "Another"})
    assert hub.marked(held(hub, one), "in_force") and hub.record_type("Gadget").states() == ["open", "away"]


def test_one_in_a_state_only_its_type_has_is_held_by_the_type(yard):
    hub, _, office = yard
    rec = held(hub, agreed(hub, office))   # a type that lists its states: agreed under the workflow it names
    first = without(lease_flow("lease-short", TWO), "agreed", "closed")
    assert {"written", "agreed"} <= set(hub.record_type("Lease").states())
    in_force(hub, ("workflow", first), ("workflow", without(first, "written", "begun")))
    there = {**rec, "status": "agreed", "meta": {**rec["meta"], "workflow": "lease-short"}}
    assert hub.marked(there, "in_force") and hub.marked(there, "locked")


# ------------------------------------------------------------------------------------------------ a workflow the type named before
THREE, TWO = ["written", "looked-at", "agreed"], ["written", "agreed"]


def lease(states: list[str], flow: str | None = None) -> dict:
    return {"id": "Lease", "extends": "Page", "owner": ["Space"], "key": "LEASE", "label": "Lease", "plural": "Leases", "scheme": "documents",
            **({"workflow": {"id": flow}} if flow else {}), "field": [{"name": "status", "type": "choice", "choices": states}],
            "lifecycle": {"field": "status", "initial": "written", "locked": ["agreed"], "in_use": "agreed", "terminal": ["agreed"],
                          **({"abandoned": {st: st for st in states[:-1]}} if flow else {})}}


def lease_flow(wid: str, states: list[str], **marks) -> dict:
    work = OWN["state"][0]["work"][0]
    return {"id": wid, "title": wid, "record": "Lease", "summary": "A lease, written and agreed.", "start": {"to": "written"},
            "state": [*({"id": s, "label": s.capitalize(), "work": [{**work, "id": f"do-{s}"}]} for s in states[:-1]),
                      {"id": "agreed", "label": "Agreed", "terminal": True, **marks}],
            "edge": [{"id": f"to-{b}", "from": a, "to": b, "label": f"To {b}"} for a, b in zip(states, states[1:])]}


def said_no(hub, *pairs) -> list[str]:
    """What is wrong with the definitions, each approved in turn; empty where all came into force."""
    try:
        in_force(hub, *pairs)
    except Invalid as ex:
        return ex.problems or [str(ex)]
    return []


def agreed(hub, there, **marks) -> str:
    """A lease under the workflow its type names, gone through to where the type locks it."""
    assert said_no(hub, ("type", lease(THREE)), ("workflow", lease_flow("lease-flow", THREE, **marks)), ("type", lease(THREE, "lease-flow")),
                   ("workflow", lease_flow("lease-new", TWO, in_force=True))) == []
    for wid in ("lease-flow", "lease-new"):
        set_access(hub, wid, exits={"to-looked-at": ["document-controller"], "to-agreed": ["document-controller"]} if wid == "lease-flow"
                   else {"to-agreed": ["document-controller"]})
    again(hub)
    one = ref(hub.create_record(M(hub, "rana"), "Lease", {"title": "The shed", "owned_by": {"reference": there}}))
    for s in THREE[:2]:
        hub.engine.complete(M(hub, "amara"), item_for(hub, open_run(hub, "lease-flow", one), f"do-{s}"), {})
    return one


def held_fast(hub, one: str) -> bool:
    rec = held(hub, one)
    with pytest.raises((Invalid, Denied)):
        hub.update_record(M(hub, "rana"), one, {"title": "The other shed"})
    return rec["status"] == "agreed" and hub.marked(rec, "locked") and hub.marked(rec, "in_force")


def test_a_type_that_drops_a_state_lets_none_of_its_records_out_of_its_lock(yard):
    hub, there, _ = yard
    one = agreed(hub, there)   # its workflow says nothing of the lock, as one from before the marks
    assert held_fast(hub, one)
    assert said_no(hub, ("type", lease(TWO, "lease-new"))) == []
    assert hub.record_type("Lease").workflow["id"] == "lease-new" and held(hub, one)["meta"]["workflow"] == "lease-flow"
    assert held_fast(hub, one)
    # nor is that workflow given to a space's records as one with states of its own, until it says what the type does
    assert "does not mark the state 'agreed' as in force" in " ".join(hub.other_workflow_problems("Lease", "lease-flow"))
    assert said_no(hub, ("workflow", lease_flow("lease-flow", THREE, in_force=True))) == []
    assert hub.other_workflow_problems("Lease", "lease-flow") == [] and held_fast(hub, one)


def test_one_whose_workflow_marks_the_same_has_that_workflow_s_states(yard):
    hub, there, _ = yard
    one = agreed(hub, there, in_force=True)
    assert said_no(hub, ("type", lease(TWO, "lease-new"))) == []
    assert hub.type_for(hub.record_type("Lease"), held(hub, one)).states() == THREE and held_fast(hub, one)


def test_a_state_that_only_holds_steps_is_no_stage_of_its_own(yard):
    hub, there, _ = yard
    inside = [{**s, **({"within": "open"} if s["id"] in ("being-done", "waiting") else {})} for s in OWN["state"]]
    inside = [{k: v for k, v in s.items() if k != "locked"} for s in inside]   # the state they are in says it, if any does
    in_force(hub, ("workflow", {**OWN, "state": [{"id": "open", "label": "Open", "work": []}, *inside]}))
    one = made(hub, there)
    rec = held(hub, one)
    assert rec["status"] == "open"

    def stages():
        said = page(hub, f"/records/{one}/workflow", "amara")
        return [re.sub("<[^>]+>", "", x) for x in re.findall(r'<li class="wfs-[^"]*".*?(?=<li|</ol>)', said, re.S)]
    assert [x.split(" (")[0] for x in stages()] == ["Now: Open · Being done", "Waiting for approval", "Closed"]
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "yard-flow", one), "write"), {})
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "yard-flow", one), "check"), "approve", "")
    assert held(hub, one)["status"] == "closed"
    assert stages() == ["Being done (done)", "Waiting for approval (done)", "Now: Closed"]
