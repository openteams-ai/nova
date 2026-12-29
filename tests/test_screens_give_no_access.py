"""What a screen asks is written by who may edit the record (issue #592): whoever finishes the work, or makes the move by hand, needs
what a change of the record by hand needs. Only two things are open to them there that an edit is refused: a state in which the record is
closed to editing, and a field that only a move gives.

Walked on the invented boatyard of ``gates_yard``. Kit checks jobs and passes them on: the Move list has them, the Edit list doesn't."""
import json

import pytest

from conftest import M
from gates_yard import FIELDS, a_yard
from nova import acting, mcp
from nova.hub import Denied, Invalid
from test_agents_fill_screens import AGENT, a_flow, answers, its_view, problems, works
from test_gates_asked import do, facts, stored, the_item, use, version
from test_screens_on_moves import BIG, BIG_OFF, SIGN_OFF, dialog, flow, job, names, the_yard, to_checking, view
from test_shown_screens import asks, finish, to_working, told
from test_web import call, server, token  # noqa: F401 - server is a fixture

ON_IT = [("Work", ["hours"]), ("Slip", ["due", "slip_note"]), ("Boat", ["paint"])]
WAVE = {"from": ["checking"], "to": "working", "label": "Wave it through", "requires": ["due"]}
DUE = "2027-03-01"


def a_checkers_yard(doc):
    the_yard(doc)
    next(m for m in doc["members"] if m["id"] == AGENT)["profile"]["max_risk"] = "high"
    doc["groups"].append({"id": "yard-checker", "name": "Yard checker", "description": "Says whether a job is right, and writes none of it."})
    doc["members"].append({"id": "kit", "name": "Kit Tanner", "groups": ["yard-checker"]})
    lists = doc["access"]["schemes"]
    for on in ("berths", "yardwork"):
        lists[on].setdefault("view", []).append("yard-checker")
    lists["yardwork"]["move"].append("yard-checker")


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "screens-give-no-access", monkeypatch, key="screens-give-no-access", job=job(), flow=flow(),
                  edit=a_checkers_yard, files={"types/BigJob.json": BIG, "screens/yard-sign-off.json": SIGN_OFF, "screens/yard-big-off.json": BIG_OFF})


def the_type(hub, doc=None, **lifecycle):
    """The yard's job, its lifecycle changed."""
    doc = doc or job()
    doc = {**doc, "lifecycle": {**doc["lifecycle"], **lifecycle}}
    hub.approve(M(hub, "finn"), "type", "Job", hub.propose("type", M(hub, "una"), json.dumps(doc))["version"])


def by_hand(hub, who, ref, to="working") -> dict:
    """What the move by hand asks ``who``, and why it is not theirs when it isn't."""
    got = hub.transition_screen(M(hub, who), ref)
    may = next((t for t in got["may"] if t["to"] == to), None)
    return {"asks": [a["name"] for a in may["asks"]], "tabs": [f for t in may["tabs"] for f in t["fields"]], "needs": may["requires"]} if may else {
        "why": next(t["why"] for t in got["may_not"] if t["to"] == to)}


# ---------------------------------------------------------------------------------------- work, finished
def test_the_dialog_shows_the_screen_to_who_may_edit_the_record(hub, server):  # noqa: F811
    ref = to_checking(hub, due=DUE)
    with pytest.raises(Denied):
        hub.update_record(M(hub, "kit"), ref, {"hours": 6})
    assert view(hub, "kit", ref) is None and view(hub, "bo", ref) == ON_IT
    assert [n for n in names(dialog(hub, server, "kit", ref)) if n.startswith("record")] == []
    assert "record:hours" in names(dialog(hub, server, "bo", ref))


def test_what_somebody_who_may_not_edit_it_sends_is_not_written(hub, server):  # noqa: F811
    ref = to_checking(hub, due=DUE)
    iid, before = the_item(hub, ref)["id"], facts(hub, ref)
    with pytest.raises(Invalid, match="the screen asks for nothing you may fill in, not hours"):
        do(hub, "kit", ref, "pass", record={"hours": 6})
    code, said = call(server, "POST", f"/api/items/{iid}/complete", token(hub, "kit"),
                      {"output": {"outcome": "pass", "note": "so", "record": {"hours": 6}}})
    assert code == 422 and "not hours" in said
    assert facts(hub, ref) == before
    form = {"outcome": "pass", "_dialog": "1", "note": "so", "record:hours": "6", "_record_version": version(hub, ref), "assign:yard-job/work": "bo"}
    code, page = call(server, "POST", f"/items/{iid}/complete", token(hub, "kit"), form=form)   # a form that has it all the same
    assert code == 303, page
    assert stored(hub, ref)["stage"] == "working" and stored(hub, ref).get("hours") is None   # the way out is theirs to take


def test_one_the_move_needs_is_said_and_the_move_refused(hub):
    ref = to_checking(hub)
    before = facts(hub, ref)
    with pytest.raises(Invalid) as err:
        do(hub, "kit", ref, "pass")
    assert err.value.problems == ["Due is required, and you may not fill it in"] and facts(hub, ref) == before


def test_the_write_itself_asks_who_may_edit_the_record(hub):
    ref = to_checking(hub)
    screen = (("hours",), the_item(hub, ref)["run_id"])
    with pytest.raises(Denied):
        hub.update_record(M(hub, "kit"), ref, {"hours": 6}, _screen=screen)
    assert hub.update_record(M(hub, "bo"), ref, {"hours": 6}, _screen=screen)["hours"] == 6


def test_a_draft_only_some_people_edit_is_theirs_on_a_screen_too(hub):
    the_type(hub, locked=[], edit_by={"states": ["checking"], "fields": ["keeper"]})
    ref = to_checking(hub, due=DUE, keeper="mel")
    assert view(hub, "bo", ref) is None and view(hub, "mel", ref) == ON_IT
    with pytest.raises(Invalid, match="nothing you may fill in"):
        do(hub, "bo", ref, "pass", record={"hours": 6})
    do(hub, "mel", ref, "pass", record={"hours": 6})
    assert stored(hub, ref)["hours"] == 6


def test_a_field_the_screen_itself_makes_show_is_on_it(hub):
    doc = job()
    next(f for f in doc["field"] if f["name"] == "paint")["show"] = "record.hours > 8"
    the_type(hub, doc)
    ref = to_checking(hub, due=DUE)
    assert view(hub, "bo", ref) == ON_IT
    do(hub, "bo", ref, "pass", record={"hours": 9, "paint": "red"})
    assert stored(hub, ref)["paint"] == "red"


def test_a_screen_shown_afterwards_is_asked_of_somebody_who_may_edit_the_record(hub):
    doc = flow()
    next(e for e in doc["edge"] if e["id"] == "finish")["do"] = [asks(screen="findings", to="kit")]
    use(hub, doc)
    ref = to_working(hub)
    finish(hub, "bo", ref)
    assert told(hub, ref) == [("mel", "findings")]   # who has the record: Kit reads it and may not change it


# ---------------------------------------------------------------------------------------- the same move, by hand
def test_the_same_move_by_hand_asks_the_same_people(hub):
    the_type(hub, transition=[WAVE])
    ref = to_checking(hub, due=DUE)
    assert by_hand(hub, "bo", ref) == {"asks": ["hours", "due", "slip_note", "paint"], "tabs": ["hours", "due", "slip_note", "paint"], "needs": ["Due"]}
    assert by_hand(hub, "kit", ref) == {"asks": [], "tabs": [], "needs": []}
    before = facts(hub, ref)
    with pytest.raises(Denied):
        hub.move_record(M(hub, "kit"), ref, "working", {"hours": 6})
    assert facts(hub, ref) == before
    hub.move_record(M(hub, "kit"), ref, "working", {})
    assert stored(hub, ref)["stage"] == "working" and stored(hub, ref).get("hours") is None


def test_by_hand_too_one_the_move_needs_is_said(hub):
    the_type(hub, transition=[WAVE])
    ref = to_checking(hub)
    assert by_hand(hub, "kit", ref) == {"why": "it needs Due, which you may not fill in"}
    before = facts(hub, ref)
    with pytest.raises(Denied, match="it needs Due, which you may not fill in"):
        hub.move_record(M(hub, "kit"), ref, "working", {})
    with pytest.raises(Denied, match="Due: not yours to fill in here. Kit Tanner may not write yard jobs"):
        hub.move_record(M(hub, "kit"), ref, "working", {"due": DUE})
    assert facts(hub, ref) == before
    hub.move_record(M(hub, "bo"), ref, "working", {"due": DUE})
    assert stored(hub, ref)["due"] == DUE


def test_what_the_move_itself_asks_is_still_whoever_makes_its_to_give(hub):
    the_type(hub, transition=[{**WAVE, "requires": [], "asks": ["hours"]}])
    ref = to_checking(hub, due=DUE)
    assert by_hand(hub, "kit", ref)["asks"] == ["hours"]
    with pytest.raises(Denied):
        hub.move_record(M(hub, "kit"), ref, "working", {"hours": 6, "paint": "red"})
    hub.move_record(M(hub, "kit"), ref, "working", {"hours": 6})
    assert stored(hub, ref)["hours"] == 6


def test_a_types_own_move_asks_its_own_screen_of_the_mover_and_a_shared_one_of_who_may_edit(hub):
    out = {"from": ["working"], "by": "anyone"}
    the_type(hub, transition=[WAVE, {**out, "to": "done", "label": "Close it", "screen": "findings"},
                              {**out, "to": "dropped", "label": "Give it up", "screen": "sign-off"}])
    use(hub, flow(work={"moves": ["done", "dropped"]}))
    ref = to_checking(hub, due=DUE)
    do(hub, "bo", ref, "pass", record={})
    assert by_hand(hub, "kit", ref, "done")["asks"] == ["insured"]   # drawn in the type, for that move: as its ``asks`` are
    assert by_hand(hub, "kit", ref, "dropped")["asks"] == [] and "hours" in by_hand(hub, "bo", ref, "dropped")["asks"]
    first = {who: next(t for t in hub.transition_screen(M(hub, who), ref)["may"] if t["to"] == "dropped")["asks_first"] for who in ("bo", "kit")}
    assert first == {"bo": True, "kit": False}   # with nothing on it for them, the button makes the move at once
    with pytest.raises(Denied):
        hub.move_record(M(hub, "kit"), ref, "dropped", {"hours": 6})
    hub.move_record(M(hub, "kit"), ref, "done", {"insured": True})
    assert (stored(hub, ref)["stage"], stored(hub, ref)["insured"]) == ("done", True)


def test_a_draft_only_some_people_edit_is_theirs_by_hand_too(hub):
    the_type(hub, locked=[], edit_by={"states": ["checking"], "fields": ["keeper"]}, transition=[WAVE])
    ref = to_checking(hub, due=DUE, keeper="mel")
    assert by_hand(hub, "bo", ref)["asks"] == [] and "hours" in by_hand(hub, "mel", ref)["asks"]
    before = facts(hub, ref)
    with pytest.raises(Denied, match="Hours: not yours to fill in here. Only its keeper"):
        hub.move_record(M(hub, "bo"), ref, "working", {"hours": 6})
    with pytest.raises(Denied, match="Only its keeper"):   # nor by a change of the record that moves it
        hub.update_record(M(hub, "bo"), ref, {"stage": "working", "hours": 6})
    assert facts(hub, ref) == before
    hub.move_record(M(hub, "mel"), ref, "working", {"hours": 6})
    assert stored(hub, ref)["hours"] == 6


# ---------------------------------------------------------------------------------------- a chat, and an agent
def test_a_chats_tools_take_only_what_its_person_may_write(hub):
    the_type(hub, locked=[], edit_by={"states": ["checking"], "fields": ["keeper"]})
    ref = to_checking(hub, due=DUE, keeper="mel")
    iid, before = the_item(hub, ref)["id"], facts(hub, ref)
    args = {"id": ref.split("/")[1], "to": "working", "version": version(hub, ref), "answer": {"note": "so"}, "assign": "Bo Zwicker"}
    said = mcp.call_tool(hub, "organization", M(hub, "bo"), "move_job", {**args, "hours": 6})   # on the Edit list, but not its keeper
    assert said["isError"] and "takes no Hours" in json.dumps(said, ensure_ascii=False) and facts(hub, ref) == before, said   # nor dropped in silence
    with acting.acting_for(hub, M(hub, "kit"), "a-chat"):
        assert [f["name"] for f in hub.engine.context(M(hub, "kit"), iid)["fields"] if f["name"].startswith("record.")] == []
        said = mcp.call_tool(hub, mcp.CORE, M(hub, "kit"), "complete_item", {"item": iid, "output": {"outcome": "pass", "note": "so", "record.hours": 6}})
    assert said["isError"] and "not hours" in json.dumps(said) and facts(hub, ref) == before, said
    said = mcp.call_tool(hub, "organization", M(hub, "bo"), "move_job", args)
    assert not said.get("isError"), said
    assert stored(hub, ref)["stage"] == "working" and stored(hub, ref).get("hours") is None


def test_a_move_by_hand_from_a_chat_takes_no_more(hub):
    the_type(hub, locked=[], edit_by={"states": ["checking"], "fields": ["keeper"]}, transition=[WAVE])
    ref = to_checking(hub, due=DUE, keeper="mel")
    args = {"id": ref.split("/")[1], "to": "working", "version": version(hub, ref), "assign": "Bo Zwicker"}
    said = mcp.call_tool(hub, "organization", M(hub, "bo"), "move_job", {**args, "hours": 6})
    assert said["isError"] and "takes no Hours" in json.dumps(said, ensure_ascii=False), said
    assert not mcp.call_tool(hub, "organization", M(hub, "bo"), "move_job", args).get("isError") and stored(hub, ref)["stage"] == "working"


def the_agent_checks(hub):
    use(hub, a_flow())
    hub.set_roles(M(hub, "una"), AGENT, ["yard-checker"])
    hub.approve_roles(M(hub, "finn"), AGENT)   # (what an agent may read is widened by two people)


def test_an_agent_is_held_to_its_own_access(hub):
    the_agent_checks(hub)
    ref = to_checking(hub, due=DUE)
    assert [f["name"] for f in its_view(hub, ref)["fields"] if f["name"].startswith("record.") or f["name"] == "left_empty"] == []
    assert problems(hub, ref, **{"record.hours": 6}) == ["the screen asks for nothing you may fill in, not hours"]
    works(hub, answers())
    assert stored(hub, ref)["stage"] == "working" and stored(hub, ref).get("hours") is None


def test_work_whose_screen_an_agent_may_not_fill_in_goes_to_a_person(hub):
    the_agent_checks(hub)
    ref = to_checking(hub)
    assert len(works(hub, answers())) == 1   # it isn't asked again for what it can't give
    assert stored(hub, ref)["stage"] == "checking"
    item = the_item(hub, ref)
    assert item["persons_only"] and item["claimed_by"] is None and "Due is required, and it is a person's to fill in" in item["note"]


def test_every_field_of_the_yard_that_is_asked_is_one_the_type_has():
    """What the screens above name (a field renamed in ``gates_yard`` would leave them asking nothing)."""
    assert {"hours", "due", "paint", "insured", "keeper"} <= {f["name"] for f in FIELDS}
