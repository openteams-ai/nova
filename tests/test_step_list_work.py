"""The own list of one step's exits is changed (#761, ``Hub.lists_changed``): the open work that only the group taken off could take goes to who may
take it now, and whoever had it is told, as when another permission specification holds (``tests/test_work_changes_hands.py``). In the boatyard with
the module ``tasks`` (``tests/tasks_yard.py``), where shipwrights and leads take a task that is in progress: Una and Finn lead the yard, Bo is a
shipwright, Mel works in the dock office (all invented)."""
import json
import shutil
from types import SimpleNamespace

import pytest

from conftest import M
from gates_yard import write
from nova import permission_lines as lines
from nova import state_moves
from nova.access_edit import AccessEditMixin
from nova.limited_work import Said
from tasks_yard import a_yard, go, has, space, status, task, work
from test_module_added_pages import _get
from test_work_changes_hands import CHANGED, EVERY, SHUT, again, begun, follow, holder, key, specification, told, unheld

LEAD, BOTH, FLOW = ["yard-lead"], ["shipwright", "yard-lead"], "tasks-simple"
OUT = ("finish", "put-back", "stop")   # the ways out of "In progress"


def _listed(doc: dict) -> None:
    doc["access"]["workflows"][FLOW] = {"exits": {x: list(BOTH) for x in OUT}}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory, monkeypatch, edit=_listed, key="step-list-yard")


def proposed(h, wid: str, exits: dict, **lists) -> dict:
    """Finn proposes these lists for the workflow."""
    return h.propose_access(M(h, "finn"), ("workflow", wid), {"exits": exits, **lists})


def approved_(h, row: dict) -> None:
    h.approve_policy(M(h, "una"), "access", row["key"], row["version"])


def _in_force(h, flow: dict) -> None:
    out = h.propose_workflow(M(h, "finn"), json.dumps(flow))
    state_moves.say_for_version(h, M(h, "finn"), out["workflow_id"], out["version"], False, {})   # work under way stays on its version
    h.approve_workflow(M(h, "una"), out["workflow_id"], out["version"])


def a_job(h) -> str:
    """One that waits for its estimate, for a berth holder of Mel's."""
    mel = M(h, "mel")
    boat = f"Holder/{h.create_record(mel, 'Holder', {'name': 'Emily Clark', 'berth': 'C14', 'phone': '902 555 0142'})['id']}"
    return f"Job/{h.create_record(mel, 'Job', {'holder': {'reference': boat}, 'what': 'Antifoul the hull', 'asked': '2026-11-02', 'stage': 'estimating'})['id']}"


def read(h, wid: str = FLOW) -> str:
    """What Una reads before she approves it."""
    return _get(h, "una", f"/workflows/{wid}/access")


# ------------------------------------------------------------------------------------------------ a list is changed on the workflow's Access tab
def test_open_work_of_the_step_goes_to_who_may_take_it_now_and_whoever_had_it_is_told(hub):
    home = space(hub, "Website")
    sign, post, hers = begun(hub, home, "Paint the sign"), begun(hub, home, "Dig the post in"), begun(hub, home, "Oil the hinges", "una")
    free, later = unheld(hub, begun(hub, home, "Sweep the slip")), task(hub, home, "Stack the masts")
    refs, held = (sign, post, hers, free, later), ["bo", "bo", "una", None, "bo"]
    assert [holder(hub, r) for r in refs] == held and work(hub, free)["role"] == "shipwright"
    row = proposed(hub, FLOW, {x: LEAD for x in OUT})
    page = read(hub)
    assert "2 pieces of open work go to others: whoever has them could not finish them, or not open them, any more." in page
    assert "Nobody could do" not in page and [holder(hub, r) for r in refs] == held
    approved_(hub, row)
    assert [holder(hub, r) for r in refs] == [None, None, "una", None, "bo"]
    assert [work(hub, r)["role"] for r in refs] == ["yard-lead"] * 4 + [None]
    assert has(hub, sign) == "bo" and hub.may(M(hub, "bo"), "view", sign) and status(hub, sign) == "in-progress"
    assert ("Others go on with work that you had.", f"{CHANGED} Others do the work on them now: {key(hub, sign)} and {key(hub, post)}.") in told(hub, "bo")
    assert told(hub, "@yard-lead") == [(f"2 pieces of work are back in the queue. {CHANGED}", "")] and not told(hub, "una") + told(hub, "@shipwright")
    go(hub, "finn", sign, "finish")
    go(hub, "una", free, "finish")
    assert status(hub, sign) == status(hub, free) == "done"


def test_whoever_may_still_take_one_of_the_ways_out_keeps_the_work(hub):
    sign = begun(hub, space(hub), "Paint the sign")
    row = proposed(hub, FLOW, {"finish": LEAD, "stop": LEAD})
    assert "of open work" not in read(hub)
    approved_(hub, row)
    assert holder(hub, sign) == "bo" and not told(hub, "bo") + told(hub, "@yard-lead")


def test_lists_that_stay_as_they_are_move_nothing(hub):
    home = space(hub)
    sign, free = begun(hub, home, "Paint the sign"), unheld(hub, begun(hub, home, "Sweep the slip"))
    before = [work(hub, r) for r in (sign, free)]
    row = proposed(hub, FLOW, {**{x: BOTH for x in OUT}, "begin": LEAD}, start=LEAD)
    assert set(row["payload"]["exits"]) == {"begin"} and "of open work" not in read(hub)
    approved_(hub, row)
    assert [work(hub, r) for r in (sign, free)] == before and not told(hub, "bo") + told(hub, "una") + told(hub, "@yard-lead")


def test_a_draft_an_agent_wrote_goes_with_the_work_and_stays_with_people(hub):
    mel, agent, eng, says = M(hub, "mel"), M(hub, "yard-agent"), hub.engine, {"hours": 6, "summary": "Probably six hours"}
    job = a_job(hub)
    iid = work(hub, job)["_id"]
    eng.claim(agent, iid)
    eng.release(agent, iid, "I am not sure of the paint", escalate=True, draft=says)
    approved_(hub, proposed(hub, "yard-job", {"estimated": ["dock-office", "shipwright"]}))   # one more group: the agent that passed it up is in the other
    assert work(hub, job)["role"] == "dock-office" and not eng.eligibility(agent, eng.item(iid))[0] and eng.eligibility(M(hub, "bo"), eng.item(iid))[0]
    eng.claim(M(hub, "bo"), iid)
    row = proposed(hub, "yard-job", {"estimated": ["dock-office"]})
    assert "1 piece of open work goes to others" in read(hub, "yard-job")
    approved_(hub, row)
    now = work(hub, job)
    assert (now["status"], now["claimed_by"], now["role"], now["persons_only"]) == ("open", None, "dock-office", 1)
    assert [t for t, _ in told(hub, "bo")] == [f"Others do the work on {key(hub, job)} now."]
    eng.claim(mel, iid)
    assert eng.context(mel, iid)["agent_draft"] == {"by": "yard-agent", "answer": says}


# ------------------------------------------------------------------------------------------------ nobody is left
def test_that_nobody_is_left_who_may_take_it_is_said_before_the_approval_and_refuses_nothing(hub):
    home = space(hub)
    sign, free = begun(hub, home, "Paint the sign"), unheld(hub, begun(hub, home, "Sweep the slip"))
    hub.db.members.set("mel", {"status": "disabled"})   # there is nobody else in the dock office
    row = proposed(hub, FLOW, {x: ["dock-office"] for x in OUT})
    assert "Nobody could do 2 pieces of open work any more." in read(hub)
    approved_(hub, row)
    assert [(holder(hub, r), work(hub, r)["role"]) for r in (sign, free)] == [(None, "dock-office")] * 2
    assert told(hub, "una") == told(hub, "finn") == [("Nobody may do 2 pieces of open work now.",
                                                      f"{CHANGED} Put somebody who can open them on the lists that hold: {key(hub, sign)} and {key(hub, free)}.")]


def test_a_signature_is_a_person_s_so_a_group_with_none_in_it_leaves_it_to_nobody(hub):
    job = a_job(hub)
    hub.engine.complete(M(hub, "bo"), work(hub, job)["_id"], {"hours": 6, "summary": "Six hours"})
    assert work(hub, job)["step_id"] == "agree" and hub.may(M(hub, "yard-agent"), "view", job)
    hub.db.members.set("bo", {"status": "disabled"})   # the yard's agent is the only one among the shipwrights then
    row = proposed(hub, "yard-job", {"go-ahead": ["shipwright"], "drop": ["shipwright"]})
    assert "Nobody could do 1 piece of open work any more." in read(hub, "yard-job")
    approved_(hub, row)
    assert [t for t, _ in told(hub, "finn")] == ["Nobody may do 1 piece of open work now."]


def test_who_may_not_open_the_record_where_it_is_is_not_somebody_who_is_left(hub):
    home = space(hub, "Winter storage", who="una")
    follow(hub, home, specification(hub, "Shut", **SHUT))   # only the leads open its tasks
    sign = begun(hub, home, "Paint the sign", "una")
    row = proposed(hub, FLOW, {x: ["shipwright"] for x in OUT})
    assert "Nobody could do 1 piece of open work any more." in read(hub) and "to others" not in read(hub)
    approved_(hub, row)
    assert holder(hub, sign) is None and [t for t, _ in told(hub, "finn")] == ["Nobody may do 1 piece of open work now."]


def test_with_no_list_of_its_own_the_move_list_of_each_record_s_own_space_says_who(hub):
    home, other = space(hub, "Website"), space(hub, "Winter storage")
    follow(hub, home, specification(hub, "Nobody", Task={**EVERY, "move": []}))
    hub.db.items.update({"kind": "notice"}, {"$set": {"status": "done"}}, many=True)
    sign, there = (unheld(hub, begun(hub, other, x)) for x in ("Paint the sign", "Stack the masts"))
    hub.db.records.update({"_id": sign}, {"$set": {"scope": home}})   # (as one made while its Move list named somebody)
    hub.db.items.set(work(hub, sign)["_id"], {"assignee": "bo"})
    row = proposed(hub, FLOW, {x: [] for x in OUT})
    assert "Nobody could do 1 piece of open work any more." in read(hub) and "to others" not in read(hub)
    approved_(hub, row)
    assert (holder(hub, sign), holder(hub, there)) == ("bo", None) and hub.engine.eligibility(M(hub, "mel"), hub.engine.item(work(hub, there)["_id"]))[0]
    assert told(hub, "bo") == [(f"Nobody may do the work on {key(hub, sign)} now.", f"{CHANGED} Nobody may do the work on it now, so it waits: {key(hub, sign)}.")]
    assert [t for t, _ in told(hub, "una")] == ["Nobody may do 1 piece of open work now."]


# ------------------------------------------------------------------------------------------------ work done in order
def test_a_piece_of_work_done_in_order_goes_by_its_own_list_and_not_by_the_next_one_s(hub):
    doc = json.loads(hub.workflow("yard-job")[1]["source"])
    first = {"id": "look", "title": "Look at the boat", "kind": "task", "fields": [{"name": "notes", "type": "text"}]}
    doc["state"][0].update(in_order=True, work=[first, *doc["state"][0]["work"]])
    _in_force(hub, doc)
    approved_(hub, proposed(hub, "yard-job", {"look": ["shipwright"], "estimate": ["shipwright"]}))
    job = a_job(hub)
    hub.db.items.set(work(hub, job)["_id"], {"assignee": "una"})   # (given to her by name)
    before = work(hub, job)
    row = proposed(hub, "yard-job", {"estimate": LEAD})
    assert "of open work" not in read(hub, "yard-job")
    approved_(hub, row)
    assert work(hub, job) == before and not told(hub, "una")
    row = proposed(hub, "yard-job", {"look": ["dock-office"]})
    assert "1 piece of open work goes to others" in read(hub, "yard-job")
    approved_(hub, row)
    assert (work(hub, job)["step_id"], holder(hub, job), work(hub, job)["role"]) == ("look", None, "dock-office")
    assert [t for t, _ in told(hub, "una")] == [f"Others do the work on {key(hub, job)} now."]


# ------------------------------------------------------------------------------------------------ whatever else changes a list
def test_an_upgrade_of_the_overlay_that_changes_a_step_s_list_and_the_move_list_tells_each_once(tmp_path_factory, monkeypatch):
    hub = a_yard(tmp_path_factory, monkeypatch, edit=_listed, key="step-list-upgrade")
    home = space(hub)
    sign, later = begun(hub, home, "Paint the sign"), task(hub, home, "Stack the masts")
    path = shutil.copytree(tmp_path_factory.getbasetemp() / "step-list-upgrade" / "yard", tmp_path_factory.mktemp("later") / "yard")
    doc = json.loads((path / "pack.json").read_text())
    doc["organization"]["version"] = "2"
    doc["access"]["workflows"][FLOW]["exits"] = {x: LEAD for x in OUT}
    doc["access"]["schemes"]["tasks"]["move"] = LEAD
    write(path / "pack.json", doc)
    hub.review_pack(M(hub, "finn"), str(path))   # (this folder: the copy of the yard the test begins with may be one that another process made)
    hub.upgrade_pack(M(hub, "una"))
    assert [(holder(hub, r), work(hub, r)["role"]) for r in (sign, later)] == [(None, "yard-lead")] * 2
    assert told(hub, "bo") == [("Others go on with work that you had.", f"{CHANGED} Others do the work on them now: {key(hub, sign)} and {key(hub, later)}.")]
    assert told(hub, "@yard-lead") == [(f"2 pieces of work are back in the queue. {CHANGED}", "")]


def test_a_new_version_of_a_workflow_changes_no_list_and_open_work_goes_on_by_the_one_it_began_with(hub):
    sign = begun(hub, space(hub), "Paint the sign")
    before, doc = work(hub, sign), json.loads(hub.workflow(FLOW)[1]["source"])
    doc["edge"].append({"id": "hand-in", "label": "Hand it in", "from": "in-progress", "to": "done"})
    _in_force(hub, doc)
    assert work(hub, sign) == before
    approved_(hub, proposed(hub, FLOW, {"hand-in": LEAD}))
    assert work(hub, sign) == before and not told(hub, "bo") + told(hub, "@yard-lead")


def test_a_new_version_of_a_permission_specification_leaves_the_work_of_a_step_with_a_list_of_its_own(hub):
    spec, home = specification(hub, "Yard work", Task=dict(EVERY)), space(hub)
    follow(hub, home, spec)
    sign, later = begun(hub, home, "Paint the sign"), task(hub, home, "Stack the masts")
    again(hub, spec, Task={**EVERY, "move": LEAD})
    assert (holder(hub, sign), holder(hub, later), work(hub, later)["role"]) == ("bo", None, "yard-lead")


def test_a_list_is_the_same_one_under_the_name_its_workflow_has_now():
    h = AccessEditMixin()
    h.renamed_definition = lambda kind, did: {"yard-old": "yard-new"}.get(did, did)
    h._taker_lists = lambda: ({"yard-new/estimated": ["shipwright"], "yard-new/drop": ["yard-lead"]}, {})
    assert h.exits_changed({"yard-old/estimated": ["shipwright"], "yard-old/agreed": ["dock-office"]}) == {
        "yard-new/agreed": ["dock-office"], "yard-new/drop": []}


def test_a_workflow_that_is_not_there_any_more_has_no_move_list_to_go_by(hub):
    step = SimpleNamespace(workflow="yard-gone", exits=["home"], kind="task", under=None)
    assert hub.takers_by(step, Said()) == set() and hub.takers_by(step, Said(exits={"yard-gone/home": LEAD})) == set(LEAD)


def test_what_the_lists_say_of_a_specification_that_is_not_named_is_as_it_is_now(monkeypatch):
    monkeypatch.setattr(lines, "in_force", lambda hub, ref: [f"now {ref}"])
    was = Said(["then"], lines.STANDARD)
    assert was.lines_at(None, None) == was.lines_at(None, lines.STANDARD) == Said(["then"]).lines_at(None, "other") == ["then"]
    assert was.lines_at(None, "other") == ["now other"] and Said().lines_at(None, None) == [f"now {lines.STANDARD}"]
