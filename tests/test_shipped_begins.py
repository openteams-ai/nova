"""Where a record that a module ships begins (nova/begins_at.py): where its workflow begins, or later only by moves that ask nobody. What
matters: no file brings in a record as released that nobody approved, at an install, at an upgrade or through the text of one that is there."""
import html
import json

import pytest

from conftest import M
from nova import begins_at
from nova.hub import Hub, Invalid
from nova.web.server import App
from test_shipped_records import hub, modules, the, the_yard, upgrade, version, write  # noqa: F401 - fixtures

NOTICE = {
    "id": "Notice", "key": "NTC", "label": "Notice", "plural": "Notices", "scheme": "yard-data", "title": "{name}",
    "workflow": {"id": "yard-notice", "when": "record.status == 'draft'"},   # (one that starts on every new record takes it to its own start)
    "field": [{"name": "name", "type": "string", "required": True}, {"name": "text", "type": "string"}, {"name": "status", "type": "string"},
              {"name": "keeper", "type": "member"}, {"name": "hung_by", "type": "member"}, {"name": "count", "type": "number", "by": "workflow"}],
    "lifecycle": {
        "field": "status", "initial": "draft", "starts": ["found"], "terminal": ["burnt"], "abandoned": {"draft": "draft", "ready": "dropped"},
        "states": ["draft", "ready", "released", "open", "closed", "hung", "kept", "sealed", "burnt", "found", "elsewhere", "dropped"],
        "transition": [{"from": ["ready"], "to": "hung", "label": "Hang it", "stamp": ["hung_by"]},
                       {"from": ["ready"], "to": "kept", "label": "Keep it", "only_by": {"fields": ["keeper"]}},
                       {"from": ["ready"], "to": "sealed", "label": "Seal it", "sign": "Sealed"},
                       {"from": ["sealed"], "to": "burnt", "label": "Burn it"},
                       {"from": ["ready"], "to": "elsewhere", "by": "workflow", "label": "Send it off"}]}}
STATES = [("draft", "write", "task"), ("ready", "send", "task"), ("asking", "decide", "gate"), ("released", None, None), ("open", None, None), ("closed", None, None)]
FLOW = {
    "id": "yard-notice", "title": "Notice", "record": "Notice", "start": {"to": "draft"},
    "state": [{"id": s, "label": s.capitalize(), **({"work": [{"id": w, "title": w.capitalize(), "kind": k, "gates": [{"gate": "a-person"}],
                                                              **({"meaning": "Approved"} if k == "gate" else {})}]} if w else {"terminal": True})}
              for s, w, k in STATES],
    "edge": [{"id": "written", "label": "Written", "from": "draft", "to": "ready"},
             {"id": "ask", "label": "Ask for it", "from": "ready", "to": "asking"},
             {"id": "approve", "label": "Approve", "from": "asking", "to": "released"}, {"id": "back", "label": "Send it back", "from": "asking", "to": "draft"},
             {"id": "open-it", "label": "Open it", "from": "ready", "to": "open", "gates": [
                 {"any": [{"gate": "in-group", "groups": ["yard-lead"]}, {"gate": "field-value", "field": "text", "is": "filled"}]}]},
             {"id": "close-it", "label": "Close it", "from": "ready", "to": "closed", "gates": [{"gate": "in-group", "groups": ["yard-lead"]}]}]}


def notices(modules, flow=FLOW, **records) -> None:  # noqa: F811
    doc = json.loads((modules / "yard" / "module.json").read_text())
    write(modules / "yard" / "module.json", {**doc, "schemes": [{**doc["schemes"][0], "record_types": ["Checklist", "Notice"]}]})
    write(modules / "yard" / "types" / "Notice.json", NOTICE)
    write(modules / "yard" / "workflows" / "yard-notice.json", flow)
    for name, data in records.items():
        write(modules / "yard" / "records" / "Notice" / f"yard-{name}.json", {"name": name.capitalize(), **data})


@pytest.fixture
def noticed(hub, modules):  # noqa: F811
    """The yard with notices, one of them shipped with no state."""
    notices(modules, plain={"text": "Mind the step"})
    version(modules, "yard", "2")
    upgrade(hub)
    return hub


def test_one_that_names_no_state_begins_where_its_workflow_does_with_its_work(noticed):
    assert the(noticed, "Notice/yard-plain")["status"] == "draft"
    assert [r["workflow_id"] for r in noticed.db.runs.find({"record": "Notice/yard-plain"})] == ["yard-notice"]


@pytest.mark.parametrize("state, why", [
    ("draft", None), ("ready", None), ("found", None),   # where it begins, one plain move on, and where the type lets anyone make one
    ("hung", None), ("open", None),                      # by hand; and by a way out that may hold with nobody asked
    ("released", "On the way to “Released”, the move “Approve” asks for an approval, which nobody gives by installing something"),
    ("closed", "the move “Close it” asks for somebody in particular (“The person is in a group”)"),
    ("kept", "the move “Keep it” asks for somebody its type names"),
    ("sealed", "the move “Seal it” asks for a signature"),
    ("burnt", "On the way to “Burnt”, the move “Seal it” asks for a signature"),   # past it too
    ("elsewhere", "the move “Send it off” asks for work outside its own workflow"),
    ("dropped", "no move leads from there to “Dropped”"), ("lost", "a notice has no state 'lost'")])
def test_a_file_names_a_later_state_only_where_no_move_on_the_way_asks_anybody(noticed, state, why):
    said = begins_at.refusal(noticed, noticed.record_type("Notice"), {"name": "x", "status": state})
    assert said is None if why is None else why in said


@pytest.mark.parametrize("wrote", [{"hung_by": {"reference": "Member/lee"}}, {"count": 3}])
def test_what_a_move_or_a_workflow_writes_is_not_a_file_s_to_say(noticed, wrote):
    said = begins_at.refusal(noticed, noticed.record_type("Notice"), {"name": "x", **wrote})
    assert "only a move or a workflow writes that, so no file says it" in said


def test_work_that_only_some_may_do_asks_too_and_a_workflow_not_in_force_says_nothing(noticed, monkeypatch):
    flow = json.loads(json.dumps(FLOW))
    flow["state"][0]["work"][0]["gates"] += [{"gate": "not-earlier", "started": True}]
    with noticed._as_if_in_force([("workflow", "yard-notice", json.dumps(flow))]):
        said = begins_at.refusal(noticed, noticed.record_type("Notice"), {"name": "x", "status": "ready"})
    assert "the move “Written” asks for somebody in particular (“The person did not do earlier work on it”)" in said
    rt = noticed.record_type("Notice")
    monkeypatch.setattr(type(noticed), "_own_workflow", lambda self, rt: None)
    assert "its workflow yard-notice is not in force" in begins_at.refusal(noticed, rt, {"name": "x", "status": "ready"})


def page(hub, who, path) -> str:  # noqa: F811
    status, _, body = App(hub, dev=True).handle("GET", path, {"cookie": f"nova_as={M(hub, who)['id']}"}, b"")
    assert status == 200
    return html.unescape(body.decode())


def test_the_review_of_a_version_says_why_and_nobody_signs_for_it(noticed, modules):  # noqa: F811
    notices(modules, out={"status": "released"}, soon={"status": "ready"})
    version(modules, "yard", "3")
    said = page(noticed, "lee", "/modules/yard")
    assert "these records cannot begin as their files say" in said and "Notice/yard-out: a notice begins as draft." in said
    assert "Notice/yard-soon: made" in said and "Notice/yard-out: made" not in said and "I have reviewed it" not in said
    with pytest.raises(Invalid) as no:
        noticed.approve_module_code(M(noticed, "lee"), "yard")
    assert "asks for an approval" in no.value.problems[0] and len(no.value.problems) == 1
    notices(modules, out={"status": "ready"})
    version(modules, "yard", "4")
    upgrade(noticed)
    assert [the(noticed, f"Notice/yard-{n}")["status"] for n in ("out", "soon")] == ["ready", "ready"]


def test_nor_does_a_module_go_in_with_one(noticed, modules, monkeypatch):  # noqa: F811
    """At its review; and at the install, whatever the review said."""
    write(modules / "paint" / "records" / "Notice" / "paint-out.json", {"name": "Out", "status": "released"})
    with pytest.raises(Invalid) as no:
        upgrade(noticed, "paint")
    assert "cannot begin as their files say" in str(no.value) and "paint" not in noticed.installed_modules()
    monkeypatch.setattr(Hub, "_check_shipped", staticmethod(lambda *a: None))
    with pytest.raises(Invalid) as no:
        upgrade(noticed, "paint")
    assert "asks for an approval" in no.value.problems[0] and "paint" not in noticed.installed_modules() and the(noticed, "Notice/paint-out") is None


def test_an_upgrade_leaves_it_out_and_says_why(noticed, modules, monkeypatch):  # noqa: F811
    monkeypatch.setattr(Hub, "_check_shipped", staticmethod(lambda *a: None))
    notices(modules, out={"status": "released"})
    version(modules, "yard", "3")
    upgrade(noticed)
    [(ref, why)] = noticed.shipped_waiting("yard")
    assert ref == "Notice/yard-out" and "asks for an approval" in why and the(noticed, ref) is None


def test_a_newer_text_never_moves_the_record_that_is_there(noticed, modules):  # noqa: F811
    ref = "Notice/yard-plain"
    notices(modules, plain={"text": "Mind both steps", "status": "ready"})
    version(modules, "yard", "3")
    upgrade(noticed)
    assert (the(noticed, ref)["text"], the(noticed, ref)["status"]) == ("Mind both steps", "draft") and noticed.shipped_waiting("yard") == []
    noticed.update_record(M(noticed, "lee"), ref, {"text": "Ours"})
    notices(modules, plain={"text": "Mind them all", "status": "hung", "count": 4})
    version(modules, "yard", "4")
    upgrade(noticed)
    offer = noticed.shipped_offer(ref)["data"]
    assert offer["text"] == "Mind them all" and offer.get("status") in (None, "draft") and offer.get("count") is None
    noticed.take_shipped(M(noticed, "lee"), ref)
    now = the(noticed, ref)
    assert (now["text"], now["status"], now.get("count")) == ("Mind them all", "draft", None)


def stricter(hub, wid="yard-notice") -> None:  # noqa: F811
    """The organization's own change: only a lead says that a notice is written."""
    flow = json.loads(json.dumps({**FLOW, "id": wid}))
    flow["edge"][0]["gates"] = [{"gate": "in-group", "groups": ["yard-lead"]}]
    hub.approve_workflow(M(hub, "kai"), wid, hub.propose_workflow(M(hub, "lee"), json.dumps(flow), "a lead reads it first")["version"])


LEFT = "Notice/yard-soon: a notice begins as draft. On the way to “Ready”, the move “Written” asks for somebody in particular"


def test_an_upgrade_goes_on_without_what_only_the_organization_s_own_workflow_keeps_out(noticed, modules):  # noqa: F811
    """The review names the record and why, and so do the result and the Modules page."""
    stricter(noticed)
    notices(modules, plain={"text": "Mind both steps"}, soon={"status": "ready"})
    version(modules, "yard", "3")
    plan = noticed.module_plan("yard")
    assert plan["records_refused"] == [] and plan["records_left_out"][0].startswith(LEFT) and len(plan["records_left_out"]) == 1
    said = page(noticed, "lee", "/modules/yard")
    assert "Left out: what the organization changed itself asks for more" in said and LEFT in said and "I have reviewed it" in said
    assert "Notice/yard-soon: made" not in said
    out = upgrade(noticed)
    assert out["version"] == "3" and [x.startswith(LEFT) for x in out["records_left_out"]] == [True]
    assert the(noticed, "Notice/yard-soon") is None and the(noticed, "Notice/yard-plain")["text"] == "Mind both steps"
    assert LEFT in page(noticed, "lee", "/records/NovaModule") and LEFT not in page(noticed, "ada", "/records/NovaModule")


def test_what_the_module_s_own_workflow_asks_for_still_keeps_the_version_out(noticed, modules):  # noqa: F811
    stricter(noticed)
    notices(modules, soon={"status": "ready"}, out={"status": "released"})
    version(modules, "yard", "3")
    with pytest.raises(Invalid) as no:
        upgrade(noticed)
    assert [x.partition(":")[0] for x in no.value.problems] == ["Notice/yard-out"] and noticed.module_version("yard") == "2"


def test_an_install_brings_all_of_a_module_or_none_of_it(noticed, modules):  # noqa: F811
    stricter(noticed)
    write(modules / "paint" / "records" / "Notice" / "paint-soon.json", {"name": "Soon", "status": "ready"})
    with pytest.raises(Invalid) as no:   # so nobody signs for one that would not go in
        noticed.approve_module_code(M(noticed, "lee"), "paint")
    assert "On the way to “Ready”" in no.value.problems[0]


def test_a_stricter_workflow_that_a_space_goes_by_is_the_organization_s_own_too(noticed, modules, monkeypatch):  # noqa: F811
    stricter(noticed, "yard-strict")
    monkeypatch.setattr(Hub, "_chosen_workflow", lambda self, rt, rec: "yard-strict" if rt.id == "Notice" else (rt.workflow or {}).get("id"))
    notices(modules, soon={"status": "ready"})
    version(modules, "yard", "3")
    assert upgrade(noticed)["records_left_out"][0].startswith(LEFT) and the(noticed, "Notice/yard-soon") is None


def test_the_organization_s_own_files_go_on_without_it_as_well(noticed, tmp_path):
    stricter(noticed)
    d = tmp_path / "overlays" / "yardco"
    write(d / "records" / "Notice" / "ours.json", {"name": "Ours", "status": "ready"})
    noticed.review_pack(M(noticed, "lee"), str(d))
    out = noticed.upgrade_pack(M(noticed, "kai"))
    assert out["records_left_out"][0].startswith("Notice/ours: a notice begins as draft.") and the(noticed, "Notice/ours") is None


def test_the_organization_s_own_files_are_held_to_the_same(tmp_path, modules):  # noqa: F811
    notices(modules)
    d = the_yard(tmp_path)
    write(d / "records" / "Notice" / "ours.json", {"name": "Ours", "status": "released"})
    with pytest.raises(Invalid) as no:
        Hub(tmp_path / "state", pack=str(d)).install(str(d))
    assert "asks for an approval" in " ".join([str(no.value), *no.value.problems])


def test_and_so_is_a_newer_version_of_them(noticed, tmp_path):
    d = tmp_path / "overlays" / "yardco"
    write(d / "records" / "Notice" / "ours.json", {"name": "Ours", "status": "released"})
    with pytest.raises(Invalid) as no:
        noticed.review_pack(M(noticed, "lee"), str(d))
    assert "Notice/ours: a notice begins as draft." in no.value.problems[0]
