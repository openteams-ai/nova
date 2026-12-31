"""A workflow that the clock starts in each space that uses it (``trigger.in_spaces``): each space gets its own run and its own record, made there,
and until the record is made only whoever may see work of that type in that space sees the run (all invented)."""
from datetime import datetime

import pytest
from conftest import M, give_workflow_to, notices_told
from specs import RECORDS, WORKFLOWS, approve, draft, follows, offers, space, space_specification
from test_by_space import specification
from test_subtasks import TYPE, edge, open_work, state, task

from nova import limits, space_starts, visibility
from nova.hub import Invalid, member_ref

NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
SUNDAY, EARLY = datetime(2026, 12, 6, 12, 0), datetime(2026, 12, 7, 7, 0)
MONDAY, LATER, NEXT = datetime(2026, 12, 7, 8, 0), datetime(2026, 12, 7, 9, 0), datetime(2026, 12, 14, 8, 0)
KEPT = 'owner = ["Space"]\n' + TYPE
FLOW = ('id = "pieces-flow"\ntitle = "The weekly writeup"\nrecord = "Writeup"\n[trigger]\nschedule = "weekly mon 08:00"\nin_spaces = true\n'
        '[start]\nto = "draft"\nmakes = "open"\n[[start.do]]\nid = "open"\ntitle = "Open the writeup"\naction = "test.open"\n'
        + state("draft", task("piece", script=False)) + state("review") + edge("written", "draft", "review"))
HOW: dict = {}


def act_open(engine, run, step, params, actor):
    if run["space"] in HOW.get("fails", ()):
        raise ValueError("the yard book is missing")
    data = {"title": "The weekly writeup", **({"owned_by": {"reference": HOW["elsewhere"]}} if "elsewhere" in HOW else {})}
    made = engine.hub.create_record(actor, "Writeup", data, run_id=run["id"])
    return {"reference": f"Writeup/{made['id']}"}


def put_in_force(hub, flow=FLOW):
    try:
        hub.approve_workflow(M(hub, "amara"), "pieces-flow", hub.propose_workflow(M(hub, "rana"), flow, "weekly")["version"])
    except Invalid as exc:
        raise AssertionError(exc.problems) from None


@pytest.fixture
def yard(hub):
    HOW.clear()
    hub.pack.actions["test.open"] = act_open
    hub.authz.write([("group:document-controller", "member", member_ref("rana"))])
    hub.approve(M(hub, "amara"), "type", "Writeup", hub.propose("type", M(hub, "rana"), KEPT, "weekly")["version"])
    put_in_force(hub)
    give_workflow_to(hub, "pieces-flow", "workshop-technician")
    hub.engine._now = SUNDAY
    return hub


def runs(hub):
    return {r["space"]: r for r in (hub.engine.run(x["id"]) for x in hub.engine.runs(limit=100)) if r["workflow_id"] == "pieces-flow"}


def writeups(hub):
    return {w["owned_by"]["reference"]: f"Writeup/{w['id']}" for w in hub.records.search("Writeup", limit=None)}


def all_runs(hub):
    return hub.db.runs.count({"workflow_id": "pieces-flow"})


def test_the_clock_starts_one_run_in_each_space_that_uses_it_and_the_record_is_made_there(yard):
    north, south = space(yard, "North shed"), space(yard, "South shed")
    try:
        other = approve(yard, draft(yard, RECORDS, types=offers("SpacePicture")))
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    apart, gone = space(yard, "Office", record_specification=other), space(yard, "Old shed")
    yard.delete_record(M(yard, "rana"), gone, "closed")
    assert set(space_starts.spaces(yard, yard.workflow("pieces-flow")[0])) >= {north, south}
    assert not {apart, gone} & set(space_starts.spaces(yard, yard.workflow("pieces-flow")[0]))
    yard.engine.tick(SUNDAY)
    assert all_runs(yard) == 0
    yard.engine.tick(MONDAY)
    made, ran = writeups(yard), runs(yard)
    assert {north, south} <= set(made) and not {apart, gone} & set(made) and set(made) == set(ran)
    for at in (north, south):
        assert ran[at]["record"] == made[at] and open_work(yard, ran[at]) == ["piece"] and ran[at]["ctx"]["run"]["space"] == at
    n = all_runs(yard)
    yard.engine.tick(LATER)
    assert all_runs(yard) == n


def test_a_space_that_uses_it_from_after_the_hour_starts_with_the_next(yard):
    early = space(yard, "North shed")
    yard.engine.tick(EARLY)
    yard.engine.tick(MONDAY)
    late = space(yard, "South shed")
    yard.engine.tick(LATER)
    assert early in runs(yard) and late not in runs(yard)
    yard.engine.tick(NEXT)
    assert late in runs(yard)


def test_a_space_that_follows_another_workflow_for_the_type_gets_none(yard):
    other = ('id = "other-flow"\ntitle = "Another way"\nrecord = "Writeup"\n[start]\nto = "draft"\n'
             + state("draft", task("look", script=False)) + state("review") + edge("seen", "draft", "review"))
    yard.approve_workflow(M(yard, "amara"), "other-flow", yard.propose_workflow(M(yard, "rana"), other, "another")["version"])
    theirs = approve(yard, draft(yard, WORKFLOWS, workflows=follows(Writeup="other-flow")))
    at = space(yard, "Office", workflow_specification=theirs)
    assert at not in space_starts.spaces(yard, yard.workflow("pieces-flow")[0])


def test_one_that_cannot_make_its_record_ends_as_failed_and_does_not_hold_up_the_others(yard):
    north, south = space(yard, "North shed"), space(yard, "South shed")
    yard.engine.tick(SUNDAY)
    HOW["fails"] = [north]
    yard.engine.tick(MONDAY)
    ran = runs(yard)
    assert ran[south]["record"] and ran[north]["status"] == "cancelled" and ran[north]["failed"] and north not in writeups(yard)
    told = notices_told(yard, {"run_id": ran[north]["id"]})
    assert told and len({n["assignee"] for n in told}) == len(told)
    for n in told:
        assert yard.may(M(yard, n["assignee"]), "edit", north)
        assert n["title"].startswith("The weekly writeup could not start in North shed: ") and "the yard book is missing" in n["title"]
    yard.engine.tick(LATER)
    assert all_runs(yard) == len(ran)


def test_a_record_made_somewhere_else_is_not_kept(yard):
    north, south = space(yard, "North shed"), space(yard, "South shed")
    yard.engine.tick(SUNDAY)
    HOW["elsewhere"] = south
    yard.engine.tick(MONDAY)
    run = runs(yard)[north]
    assert run["status"] == "cancelled" and "not in the space" in run["steps"]["open"]["error"]
    assert list(writeups(yard)) == [south]


def sees(hub, who: str, run: dict) -> tuple:
    """Whether ``who`` sees the run: by its page and lists, its events, its items and the notices about it."""
    me = M(hub, who)
    viewer = visibility.Viewer(hub, me)
    events = [e for e in hub.track.list(run_id=run["id"])]
    items = [hub.engine.item(r["id"]) for r in hub.db.items.find({"run_id": run["id"]})]
    return (visibility.may_see_run(hub, me, run), any(viewer.in_reach(e) for e in events),
            any(visibility.may_see_item(hub, me, {**i, "assignee": me["id"]}, run) for i in items),
            any(r["id"] == run["id"] for r in hub.engine.runs(member=me, limit=100)))


def failed_in(yard, at: str) -> dict:
    yard.engine.tick(SUNDAY)
    HOW["fails"] = [at]
    yard.engine.tick(MONDAY)
    return runs(yard)[at]


def test_before_its_record_a_run_is_seen_only_by_whoever_may_see_that_type_in_that_space(yard):
    by = specification(yard, "Shed", Writeup={a: ["workshop-front-desk"] for a in ("view", "create", "edit")})
    shed = f"Space/{yard.create_record(NOVA, 'Space', {'name': 'Shed', 'space_specification': {'reference': space_specification(yard, permission_specification=by)}})['id']}"
    run = failed_in(yard, shed)
    assert not run["record"]
    assert sees(yard, "jo", run) == (True, True, True, True)
    assert sees(yard, "sam", run) == (False, False, False, False)
    assert all(yard.may(M(yard, n["assignee"]), "view", space_starts.stub(yard.record_type("Writeup"), shed))
               for n in notices_told(yard, {"run_id": run["id"]}) if n["assignee"])


def test_before_its_record_a_run_in_a_limited_space_is_seen_only_by_those_on_the_limit(yard):
    at = space(yard, "North shed")
    yard.write_limit(limits.NOVA, at, limits.SEE, ["rana"], [])
    run = failed_in(yard, at)
    assert sees(yard, "rana", run) == (True, True, True, True)
    assert sees(yard, "sam", run) == (False, False, False, False)
    assert [n["assignee"] for n in notices_told(yard, {"run_id": run["id"]})] == ["rana"]


def test_by_hand_it_starts_in_the_space_named_that_uses_it_and_that_they_may_make_one_in(yard):
    by = specification(yard, "Shed", Writeup={a: ["workshop-front-desk"] for a in ("view", "create", "edit")})
    shed = f"Space/{yard.create_record(NOVA, 'Space', {'name': 'Shed', 'space_specification': {'reference': space_specification(yard, permission_specification=by)}})['id']}"
    at = space(yard, "North shed")
    jo = M(yard, "jo")
    give_workflow_to(yard, "pieces-flow", "workshop-front-desk")
    with pytest.raises(Invalid, match="say which"):
        yard.engine.start(jo, "pieces-flow")
    run = yard.engine.start(jo, "pieces-flow", space=shed)
    assert run["record"] == writeups(yard)[shed]
    for space_ in (at, "Space/none"):
        allowed = space_starts.may_see(yard, jo, "Writeup", space_) and yard.listed(jo, "create", space_starts.stub(yard.record_type("Writeup"), space_), by_hand=False)
        if not allowed:
            with pytest.raises(Invalid, match="is not started there"):
                yard.engine.start(jo, "pieces-flow", space=space_)
    with pytest.raises(Invalid, match="is not started there"):
        yard.engine.start(jo, "pieces-flow", space="Space/none")


@pytest.mark.parametrize("was, now, says", [
    ('schedule = "weekly mon 08:00"\n', "", "needs a schedule"),
    ('makes = "open"\n', "", "needs a schedule"),
    ('in_spaces = true\n', 'in_spaces = "yes"\n', "true or false"),
    ('in_spaces = true\n', 'in_spaces = true\nevent = "record.created:Writeup"\n', "an event names no space"),
    ('action = "test.open"\n', 'action = "record.create"\nparams = { type = "Writeup", data = { title = "W", owned_by = "Space/1" } }\n',
     "made in the space the run starts in"),
])
def test_a_definition_that_could_not_work_so_is_refused(yard, was, now, says):
    assert was in FLOW
    with pytest.raises(Invalid) as refused:
        yard.propose_workflow(M(yard, "rana"), FLOW.replace(was, now), "weekly")
    assert any(says in p for p in refused.value.problems), refused.value.problems


def test_record_create_that_names_no_place_makes_it_in_the_run_s_space(yard):
    put_in_force(yard, FLOW.replace('action = "test.open"\n', 'action = "record.create"\nparams = { type = "Writeup", data = { title = "Weekly" } }\n'))
    at = space(yard, "North shed")
    run = yard.engine.start(NOVA, "pieces-flow", space=at, via_automation=True)
    assert run["record"] == writeups(yard)[at]


def test_a_start_that_fails_is_told_to_who_manages_the_space_and_to_nobody_who_may_not_see_that_type_there(yard, monkeypatch):
    by = specification(yard, "Shed", Writeup={a: ["workshop-front-desk", "document-controller"] for a in ("view", "create", "edit")})
    shed = f"Space/{yard.create_record(NOVA, 'Space', {'name': 'Shed', 'space_specification': {'reference': space_specification(yard, permission_specification=by)}})['id']}"
    start = yard.engine.start

    def refused(*args, **kwargs):
        if kwargs.get("space") == shed:
            raise ValueError("the yard book is missing")
        return start(*args, **kwargs)
    monkeypatch.setattr(yard.engine, "start", refused)
    yard.engine.tick(SUNDAY)
    yard.engine.tick(MONDAY)
    (event,) = [e for e in yard.track.list(subject=shed) if e["action"] == "trigger.failed"]
    seen = {who: visibility.Viewer(yard, M(yard, who)).in_reach(event) for who in ("jo", "sam")}
    assert seen == {"jo": True, "sam": False}
    (run_id,) = [r["_id"] for r in yard.db.runs.find({"space": shed}, fields=["id"])]
    told = notices_told(yard, {"run_id": run_id})
    assert [n["assignee"] for n in told] == ["rana"]
    assert told[0]["title"].startswith("The weekly writeup could not start in Shed: the yard book is missing")
    assert not visibility.may_see_item(yard, M(yard, "sam"), {**told[0], "assignee": "sam"}, yard.engine.run(run_id))
