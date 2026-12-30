"""A module's workflow, record type or view can be said to be "not used here" in the browser, by one policy owner with a reason
and a second to approve it: the same as the overlay's own ``leave_out`` (it is not in force for the organization), kept apart
from the overlay's list, so a change made here wins over the overlay and an overlay upgrade never overwrites it. Using it here
again is the same proposal reversed. The module here is invented (a yard: see test_leave_out)."""

import json

import pytest

from conftest import M
from nova import pack as packmod
from nova.hub import Denied, Hub, Invalid, NotFound
from oldhub import lose_copies
from test_leave_out import a_job, make_overlay, modules, task_flow, write  # noqa: F401 - the invented yard module and its overlay

LEE, KAI = "lee", "kai"


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def _page(app, path, who=LEE):
    code, _, body = app.handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    return code, body.decode()


def _post(app, path, form, who=LEE):
    from urllib.parse import urlencode
    code, hdr, body = app.handle("POST", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin",
                                                "content-type": "application/x-www-form-urlencoded"},
                                 urlencode(form).encode())
    return code, body.decode()


def _yard(tmp_path, leave_out=None, members=None):
    root = make_overlay(tmp_path, leave_out)
    if members:
        doc = json.loads((root / "pack.json").read_text())
        doc["members"] += members
        (root / "pack.json").write_text(json.dumps(doc))
    state = tmp_path / "state"
    hub = Hub(state, pack=str(root))
    hub.install(str(root))
    return root, state, hub


def _out(hub, kind, did, reason="not for us", together=""):
    """Lee proposes, Kai approves."""
    hub.propose_leave_out(M(hub, LEE), kind, did, reason, together)
    return hub.approve_leave_out(M(hub, KAI), kind, did)


# ---- not used here: proposed, approved, out of force

def test_not_used_here_is_proposed_with_a_reason_and_a_second_owner_approves_it_and_it_is_out_of_force(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    lee, kai = M(hub, LEE), M(hub, KAI)
    assert hub._active_row("workflow", "yard-survey")
    with pytest.raises(Invalid, match="say why"):
        hub.propose_leave_out(lee, "workflow", "yard-survey", " ")
    asked = hub.propose_leave_out(lee, "workflow", "yard-survey", "We survey on paper")
    assert asked["proposed"] and hub.leave_out_request("workflow", "yard-survey")["reason"] == "We survey on paper"
    assert hub._active_row("workflow", "yard-survey")                       # nothing changes until it is approved
    assert any(w["what"].startswith("Not using yard-survey here") for w in hub.waiting_approvals(kai))
    with pytest.raises(Denied):
        hub.approve_leave_out(lee, "workflow", "yard-survey")               # not by the one who proposed it
    hub.approve_leave_out(kai, "workflow", "yard-survey")
    assert hub._active_row("workflow", "yard-survey") is None               # out of force, as the pack's own list does
    with pytest.raises(NotFound):
        hub.workflow("yard-survey")
    assert [r["status"] for r in hub.db.workflow_versions.find({"workflow_id": "yard-survey"})] == ["retired"]
    assert hub.pack.left_out == {"workflows": ["yard-survey"]} and hub.leave_out_state("workflow", "yard-survey") == "here"
    assert not hub.authz.read(obj="workflow:yard-survey", relation="starter")
    assert hub.leave_out_request("workflow", "yard-survey") is None
    done = hub.db.events.find_one({"action": "workflow.left_out", "subject": "workflow:yard-survey"})
    assert done["data"]["reason"] == "We survey on paper" and done["data"]["signed"]["meaning"].startswith("I agree")
    # a later start of it is refused, and a restart keeps it out: the change is held in the database, not in memory
    with pytest.raises(NotFound):
        hub.engine.start(lee, "yard-survey", record=a_job(hub))
    hub = Hub(state)
    assert hub.pack_problem is None and hub.pack.left_out == {"workflows": ["yard-survey"]}
    assert hub._active_row("workflow", "yard-survey") is None
    yard = next(m for m in hub.pack.modules if m.id == "yard")
    assert "yard-survey" not in yard.workflow_sources                       # read as the overlay's own list reads it
    assert "yard-survey" not in str(hub.module_plan("yard"))                # and a module upgrade does not offer it again


def test_work_under_way_on_a_workflow_that_is_not_used_here_finishes_on_the_version_it_began_on(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    run = hub.engine.start(M(hub, LEE), "yard-survey", record=a_job(hub))
    _out(hub, "workflow", "yard-survey")
    assert hub.engine.run(run["id"])["status"] == "running"


def test_a_module_workflow_is_not_retired_but_said_to_be_not_used_here(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    with pytest.raises(Invalid, match="comes with the yard module, so it is not retired: say it is not used here"):
        hub.retire(M(hub, LEE), "workflow", "yard-survey", "no")


# ---- still in use: refused, in words

def test_a_definition_still_in_use_is_refused_with_what_uses_it(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    lee = M(hub, LEE)
    with pytest.raises(Invalid) as caught:   # yard-close starts yard-audit, and does not say it is optional
        hub.propose_leave_out(lee, "workflow", "yard-audit", "no audits")
    assert "still in use here" in str(caught.value) and "the workflow yard-close" in str(caught.value) \
        and "starts the workflow yard-audit" in str(caught.value)
    with pytest.raises(Invalid) as caught:   # a view that counts the notes
        hub.propose_leave_out(lee, "type", "Note", "no notes")
    assert "the view yard-notes" in str(caught.value) and "names the type Note" in str(caught.value)
    assert hub.leave_out_request("workflow", "yard-audit") is None and hub._active_row("type", "Note")
    # one that only says it is optional is no problem; and the type goes once the view is left out together with it
    hub.propose_leave_out(lee, "workflow", "yard-survey", "paper")
    hub.withdraw_leave_out(lee, "workflow", "yard-survey")
    _out(hub, "type", "Note", "no notes", together="yard-notes")
    assert hub._active_row("type", "Note") is None and hub._active_row("view", "yard-notes") is None
    assert hub.pack.left_out == {"types": ["Note"], "views": ["yard-notes"]}


def test_the_definition_page_lists_what_keeps_it_in_use_and_nothing_to_press(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    code, page = _page(_app(hub), "/workflows/yard-audit")
    assert code == 200 and "Not used here" in page and "the workflow yard-close" in page
    assert "starts the workflow yard-audit" in page


def test_a_definition_the_organization_owns_is_retired_not_left_out(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    lee, kai = M(hub, LEE), M(hub, KAI)
    out = hub.propose_workflow(lee, json.dumps(task_flow("yard-own", "Ours")), "ours")
    hub.approve_workflow(kai, "yard-own", out["version"])
    with pytest.raises(Invalid, match="the organization's own"):
        hub.propose_leave_out(lee, "workflow", "yard-own", "no")


# ---- using it here again

def test_use_it_here_again_is_the_same_proposal_reversed_and_brings_the_workflow_back(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    lee, kai = M(hub, LEE), M(hub, KAI)
    _out(hub, "workflow", "yard-survey")
    with pytest.raises(Invalid, match="propose them separately"):
        hub.propose_leave_out(lee, "workflow", "yard-job", "x", together="yard-survey")   # not the same direction
    hub.propose_leave_out(kai, "workflow", "yard-survey", "We survey again")
    assert hub.leave_out_request("workflow", "yard-survey")["mode"] == "use"
    assert hub._active_row("workflow", "yard-survey") is None
    with pytest.raises(Denied):
        hub.approve_leave_out(kai, "workflow", "yard-survey")
    hub.approve_leave_out(lee, "workflow", "yard-survey")
    assert hub._active_row("workflow", "yard-survey")["version"] == 2       # a new version of what had been retired
    assert hub.workflow("yard-survey")[0].title == "Survey a job"
    assert hub.authz.read(obj="workflow:yard-survey", relation="starter")
    assert hub.pack.left_out == {} and hub.left_out_local() == {"add": {}, "back": {}}
    assert hub.db.events.find_one({"action": "workflow.used_again", "subject": "workflow:yard-survey"})
    hub.engine.start(lee, "yard-survey", record=a_job(hub))                 # and it starts again
    hub = Hub(state)
    assert hub.pack_problem is None and hub._active_row("workflow", "yard-survey")
    assert "yard-survey" in next(m for m in hub.pack.modules if m.id == "yard").workflow_sources


def test_what_comes_back_is_what_the_module_in_force_brings_whatever_version_came_with_nova(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    lee, kai = M(hub, LEE), M(hub, KAI)
    _out(hub, "workflow", "yard-survey")
    flow = json.loads((modules / "yard" / "workflows" / "yard-survey.json").read_text())
    write(modules / "yard" / "workflows" / "yard-survey.json", {**flow, "title": "Survey a job twice"})   # not reviewed
    hub.propose_leave_out(kai, "workflow", "yard-survey", "We survey again")
    hub.approve_leave_out(lee, "workflow", "yard-survey")
    assert hub.workflow("yard-survey")[0].title == "Survey a job"
    _out(hub, "workflow", "yard-survey")
    lose_copies(hub)   # nothing here is what was put into force
    with pytest.raises(Invalid, match=r"brings the workflow yard-survey \(yard cannot be read as in force here: upgrade it first"):
        hub.propose_leave_out(kai, "workflow", "yard-survey", "We survey again")


def test_a_proposal_can_be_withdrawn_and_only_one_waits_for_a_definition(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    lee, kai = M(hub, LEE), M(hub, KAI)
    hub.propose_leave_out(lee, "workflow", "yard-survey", "paper")
    with pytest.raises(Invalid, match="already proposed"):
        hub.propose_leave_out(kai, "workflow", "yard-survey", "again")
    hub.withdraw_leave_out(kai, "workflow", "yard-survey")                  # another policy owner may decline it
    assert hub.leave_out_request("workflow", "yard-survey") is None and hub._active_row("workflow", "yard-survey")


# ---- the overlay's own list: shown, and brought back the same way

def test_the_overlays_own_leave_out_entries_show_as_not_used_here_and_can_be_brought_back(tmp_path, modules):
    root, state, hub = _yard(tmp_path, {"workflows": ["yard-survey"], "types": ["Note"], "views": ["yard-notes"]})
    lee, kai = M(hub, LEE), M(hub, KAI)
    app = _app(hub)
    assert hub.leave_out_state("workflow", "yard-survey") == "pack" and hub.leave_out_state("type", "Note") == "pack"
    code, page = _page(app, "/records/WorkflowDefinition")
    assert code == 200 and "Not used here" in page and "yard-survey" in page and "From the organization's pack" in page
    code, page = _page(app, "/records/View")
    assert "yard-notes" in page and "From the organization's pack" in page
    code, page = _page(app, "/records/TypeDefinition")
    assert ">Note<" in page or "Note</code>" in page
    with pytest.raises(Invalid):
        hub.class_of("Note")                                                # left out: not a record type here
    with pytest.raises(Invalid) as caught:                                  # the view names the type, which is still out
        hub.propose_leave_out(lee, "view", "yard-notes", "Notes help")
    assert "cannot come back yet" in str(caught.value) and "names the type Note" in str(caught.value) \
        and "Together with" in str(caught.value)
    # brought back, each by a second owner: the type first (nothing else waits on it), then the view, then the workflow
    hub.propose_leave_out(lee, "type", "Note", "Notes help", together="yard-notes")
    hub.approve_leave_out(kai, "type", "Note")
    hub.propose_leave_out(kai, "workflow", "yard-survey", "Surveys help")
    hub.approve_leave_out(lee, "workflow", "yard-survey")
    assert hub._active_row("type", "Note") and hub._active_row("view", "yard-notes") and hub._active_row("workflow", "yard-survey")
    assert hub.pack.left_out == {} and hub.left_out_local()["back"] == {"workflows": ["yard-survey"], "types": ["Note"],
                                                                     "views": ["yard-notes"]}
    assert hub.class_of("Note") == "yard-data"                              # in its scheme again
    hub.create_record(lee, "Note", {"text": "Check the keel"})
    # after a restart the overlay's file still leaves them out, and what was brought back here wins
    hub = Hub(state)
    assert hub.pack_problem is None and hub.pack.left_out == {}
    assert hub._active_row("workflow", "yard-survey") and hub.class_of("Note") == "yard-data"
    assert hub.left_out_file()["workflows"] == ["yard-survey"]              # the overlay's own list is as it was
    assert hub.leave_out_state("workflow", "yard-survey") is None
    assert hub.leave_out_plan(packmod.load(hub._pack_path(), run_code=False)) == []   # an upgrade retires nothing of it


def test_an_overlay_upgrade_does_not_overwrite_a_change_made_here(tmp_path, modules):
    root, state, hub = _yard(tmp_path, {"workflows": ["yard-survey"]})
    lee, kai = M(hub, LEE), M(hub, KAI)
    hub.propose_leave_out(lee, "workflow", "yard-survey", "Surveys help")
    hub.approve_leave_out(kai, "workflow", "yard-survey")
    _out(hub, "view", "yard-notes", "no notes")                             # one more, said here
    doc = json.loads((root / "pack.json").read_text())
    write(root / "pack.json", {**doc, "leave_out": {"workflows": ["yard-audit", "yard-close", "yard-survey"],
                                                        "views": ["yard-notes"]}})
    hub = Hub(state)
    assert hub.pack_problem is None and hub.overlay_state()["differs"]        # on disk, not yet in force
    assert hub._active_row("workflow", "yard-survey") and hub._active_row("workflow", "yard-audit")
    hub.review_pack(M(hub, LEE))
    out = hub.upgrade_pack(M(hub, KAI))
    assert out["retired"] == ["workflow yard-audit", "workflow yard-close"]   # the new entries; what is back stays back
    assert hub._active_row("workflow", "yard-survey")
    assert hub.left_out_local() == {"add": {}, "back": {"workflows": ["yard-survey"]}}   # the view: the overlay now says it too
    hub = Hub(state)
    assert hub.pack_problem is None
    assert hub.pack.left_out == {"workflows": ["yard-audit", "yard-close"], "views": ["yard-notes"]}
    # the overlay drops the entry it had: the change made here is no longer needed
    write(root / "pack.json", {**doc, "leave_out": {"views": ["yard-notes"]}})
    hub = Hub(state)
    hub.review_pack(M(hub, KAI))
    hub.upgrade_pack(M(hub, LEE))
    assert hub.left_out_local() == {"add": {}, "back": {}} and hub._active_row("workflow", "yard-survey")


# ---- who sees the buttons

def test_a_person_who_is_not_a_policy_owner_sees_no_button_and_cannot_propose(tmp_path, modules):
    root, state, hub = _yard(tmp_path, {"workflows": ["yard-survey"]},
                             members=[{"id": "mo", "name": "Mo Chiasson", "groups": []}])
    app, mo = _app(hub), M(hub, "mo")
    for path in ("/records/WorkflowDefinition", "/workflows/yard-job"):
        code, page = _page(app, path, "mo")
        assert code == 200 and "Use it here again" not in page and ">Not used here</button>" not in page, path
    for path, button in (("/records/WorkflowDefinition", "Use it here again"), ("/workflows/yard-job", ">Not used here</button>")):
        code, page = _page(app, path, LEE)
        assert button in page, path
    with pytest.raises(Denied):
        hub.propose_leave_out(mo, "workflow", "yard-job", "no")
    code, body = _post(app, "/define/not-used/workflow/yard-job/propose", {"reason": "no"}, "mo")
    assert code >= 400
    assert hub.leave_out_request("workflow", "yard-job") is None


def test_the_buttons_on_the_pages_propose_approve_and_withdraw(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    app = _app(hub)
    code, body = _post(app, "/define/not-used/workflow/yard-survey/propose", {"reason": "paper", "back": "/workflows/yard-survey"})
    assert code in (302, 303), body
    code, page = _page(app, "/workflows/yard-survey", LEE)
    assert "Waiting for a second policy owner" in page and "Withdraw the proposal" in page and "Approve and sign" not in page
    code, page = _page(app, "/workflows/yard-survey", KAI)
    assert "Approve and sign" in page
    code, body = _post(app, "/define/not-used/workflow/yard-survey/approve", {"back": "https://elsewhere.example/"}, KAI)
    assert code in (302, 303)
    assert hub._active_row("workflow", "yard-survey") is None
    code, page = _page(app, "/records/WorkflowDefinition", LEE)
    assert "yard-survey" in page and "Set here" in page and "Use it here again" in page
    code, page = _page(app, "/workflows/yard-survey", LEE)
    assert "not used here" in page and "Use it here again" in page
