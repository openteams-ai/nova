"""An agent fills in the screens a piece of work asks, and one an automation shows it (issue #592, phase 4a): it is given the screen's
fields tab by tab, its answer is held to what a person's is, and what it can't answer it leaves empty and says why.

Walked on the invented boatyard of ``gates_yard``, with a stand-in for the model."""
import json
import types

import pytest

from conftest import M
from gates_yard import a_task, a_yard
from nova import acting, agent_screens, mcp_names, web_access
from nova.agents.runner import run_all_local
from nova.hub import Invalid
from nova.models import ModelGateway
from test_gates_asked import stored, the_item, use
from test_screens_on_moves import BIG, BIG_OFF, SIGN_OFF, dialog, flow, refused, the_yard, to_checking
from test_shown_screens import BIG_LESSONS, LESSONS, asked, asks, do, shared, showing, told
from test_web import call, follow, server, token  # noqa: F401 - server is a fixture

AGENT = "yard-agent"
SKILL = "job-estimate"
SLIP = {"record.due": "2027-03-01", "record.slip_note": "north slip", "record.paint": "blue"}
MINE = {"to": AGENT, "skill": SKILL, "say": "Say how long it took."}


def a_flow(passes="sign-off", **work):
    """The yard's job, checked by whoever works by the estimate: a person of the group, or the agent."""
    doc = flow(passes=passes)
    doc["state"][1]["work"] = [{**a_task("check"), "skill": SKILL, "context": ["record:yardwork"], **work}]
    return doc


def an_agents_yard(doc):
    the_yard(doc)
    next(m for m in doc["members"] if m["id"] == AGENT)["profile"]["max_risk"] = "high"
    doc["groups"].append({"id": "books-desk", "name": "Books desk", "description": "Keeps the yard's rates."})
    for on in doc["access"]["schemes"]["books"].values():
        on.append("books-desk")
    doc["access"]["workflows"]["yard-job"]["exits"] = {"pass": ["shipwright"], "back": ["shipwright"]}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    big = {**BIG, "screens": {"sign-off": "yard-big-off", "lessons": "yard-big-lessons"}}
    return a_yard(tmp_path_factory.getbasetemp() / "agents-fill-screens", monkeypatch, key="agents-fill-screens", job=shared(), flow=a_flow(),
                  edit=an_agents_yard, files={"types/BigJob.json": big, "screens/yard-sign-off.json": SIGN_OFF, "screens/yard-big-off.json": BIG_OFF,
                                              "screens/yard-lessons.json": LESSONS, "screens/yard-big-lessons.json": BIG_LESSONS})


def use_type(hub, long=None, **move):
    """The yard's job, its move to being worked on changed, and the fields of its screen ``long``."""
    t = shared()
    t["lifecycle"]["transition"] = [{**t["lifecycle"]["transition"][0], **move}, *t["lifecycle"]["transition"][1:]]
    if long:
        t["screen"][1]["tab"][0]["fields"] = long
    if "sign" in move:
        t["signature"] = [{"meaning": move["sign"]}]
    hub.approve(M(hub, "finn"), "type", "Job", hub.propose("type", M(hub, "una"), json.dumps(t))["version"])


def works(hub, *answers) -> list[dict]:
    """The agents' worker, once, over a stand-in that gives ``answers`` in turn (the last one again). What it was given each time."""
    given = []

    def answer(ctx):
        given.append(ctx)
        return answers[min(len(given), len(answers)) - 1]
    run_all_local(hub, gateway=ModelGateway(hub, standins={SKILL: answer}, scripted=True), log=lambda *a: None, rounds=1)
    return given


def answers(**output):
    return {"answer": {"outcome": "pass", "note": "so", **output}, "reason": "read from the job"}


def its_view(hub, ref, who=AGENT) -> dict:
    return hub.engine.context(M(hub, who), the_item(hub, ref)["id"])


def problems(hub, ref, **output) -> list[str]:
    with pytest.raises(Invalid) as err:
        hub.engine.complete(M(hub, AGENT), the_item(hub, ref)["id"], {"outcome": "pass", "note": "so", **output})
    return list(err.value.problems) or [str(err.value)]


# ---------------------------------------------------------------------------------------- what it is given, and gives
def test_an_agents_answer_to_a_screen_of_several_tabs_lands_in_the_same_fields_as_a_persons(hub):
    theirs, its = to_checking(hub), to_checking(hub)
    hub.db.items.set(the_item(hub, theirs)["id"], {"assignee": "bo"})
    do(hub, "bo", theirs, "pass", record={"hours": 6, "due": "2027-03-01", "slip_note": "north slip", "paint": "blue"})
    given = works(hub, answers(**SLIP, **{"record.hours": 6}))
    assert len(given) == 1
    assert [{k: stored(hub, ref).get(k) for k in ("stage", "hours", "due", "slip_note", "paint")} for ref in (theirs, its)] == [
        {"stage": "working", "hours": 6, "due": "2027-03-01", "slip_note": "north slip", "paint": "blue"}] * 2
    item = the_item(hub, its)
    ended = hub.db.events.find_one({"action": "item.completed", "actor": AGENT, "run_id": item["run_id"]})["data"]
    assert ended["filled"] == ["due", "hours", "paint", "slip_note"] and "north slip" not in json.dumps(ended)   # which fields, not what


def test_it_is_given_the_fields_tab_by_tab_and_none_it_may_not_read(hub):
    ref = to_checking(hub, hours=3)
    asked_of = {f["name"]: f for f in its_view(hub, ref)["fields"] if f["name"].startswith("record.")}
    assert [(f["tab"], n) for n, f in asked_of.items()] == [("Work", "record.hours"), ("Slip", "record.due"), ("Slip", "record.slip_note"),
                                                            ("Boat", "record.paint")]   # (no day rate: only the yard lead reads it)
    assert asked_of["record.paint"]["choices"] == ["red", "blue"] and asked_of["record.hours"]["now"] == 3
    assert asked_of["record.due"]["required"] and asked_of["record.due"]["outcomes"] == ["pass"]
    prompt = given_prompt(hub, ref)
    assert prompt.index("Work:") < prompt.index("- record.hours") < prompt.index("Slip:") < prompt.index("- record.due") < prompt.index("Boat:")
    assert "Now: 3" in prompt and "rate" not in prompt and prompt.index("- note") < prompt.index("The record's own fields")
    said = problems(hub, ref, **SLIP, **{"record.rate": 40})
    assert len(said) == 1 and said[0].endswith("Paint, not rate"), said


def given_prompt(hub, ref) -> str:
    from nova import models
    return models.build_prompt(M(hub, AGENT), its_view(hub, ref))[1]


def test_what_is_wrong_is_said_all_at_once_in_words_it_can_act_on(hub):
    ref = to_checking(hub)
    said = problems(hub, ref, **{"record.paint": "green", "record.slip_note": "north slip"})
    assert any(p.startswith("Paint") and "red" in p and "blue" in p for p in said), said
    assert "Due is required: fill it in from what you were given, or escalate" in said, said
    assert any(p.startswith("Hours is empty") and "record.hours" in p and "left_empty" in p for p in said), said
    assert len(said) == 3 and stored(hub, ref)["stage"] == "checking", said
    given = works(hub, answers(**{"record.paint": "green"}), answers(**SLIP, left_empty=["record.hours: nobody has worked on it"]))
    assert len(given) == 2 and "Due is required" in given[1]["step"]["instructions"]   # it is asked again with them
    assert stored(hub, ref)["paint"] == "blue"


def test_a_field_left_empty_says_why_on_the_record_and_one_the_record_holds_is_kept(hub):
    ref = to_checking(hub, hours=5)
    hub.engine.complete(M(hub, AGENT), the_item(hub, ref)["id"], {
        "outcome": "pass", "note": "so", "record.due": "2027-03-01", "record.hours": None,
        "left_empty": ["record.paint: the letter names no colour @bo", "Slip note: no slip is given yet"]})
    rec = stored(hub, ref)
    assert rec["hours"] == 5 and not rec.get("paint") and rec["stage"] == "working"
    said = list(hub.db.live_comments.find({"ref": ref}))
    assert len(said) == 1 and said[0]["by"] == AGENT and not said[0]["mentions"]
    assert "Paint: the letter names no colour (at)bo" in said[0]["body"] and "Slip note: no slip is given yet" in said[0]["body"]


def test_a_chat_acting_for_a_person_is_given_the_same_fields(hub):
    ref = to_checking(hub)
    of = lambda who: [(f["name"], f.get("tab")) for f in its_view(hub, ref, who)["fields"]]  # noqa: E731
    its, by_hand = of(AGENT), of("bo")
    with acting.acting_for(hub, M(hub, "bo"), "a-chat"):
        chats = of("bo")
        assert chats == [f for f in its if f[0] != "left_empty"] and len(chats) > len(by_hand)
        named = mcp_names.Names(hub, M(hub, "bo")).asked(the_item(hub, ref)["id"])   # so it may name a person or a record in one
        assert [f["name"] for f in named] == [n for n, _ in chats]
        hub.engine.complete(M(hub, "bo"), the_item(hub, ref)["id"], {"outcome": "pass", "note": "so", **SLIP})
    assert not any(n.startswith("record.") for n, _ in by_hand)   # a person's dialog draws the tabs itself
    assert stored(hub, ref)["due"] == "2027-03-01"


# ---------------------------------------------------------------------------------------- what is a person's
def test_a_screen_with_a_signature_is_a_persons(hub):
    use_type(hub, sign="I pass this job")
    ref = to_checking(hub)
    item = the_item(hub, ref)
    assert item["persons_only"] and not hub.engine.eligibility(M(hub, AGENT), item)[0] and hub.engine.eligibility(M(hub, "bo"), item)[0]
    assert works(hub, answers(**SLIP)) == [] and stored(hub, ref)["stage"] == "checking"


def test_what_an_answer_cannot_hold_is_a_persons(hub):
    use(hub, a_flow(passes="long"))
    use_type(hub, requires=["due", "parts"], long=["due", "parts"])
    ref = to_checking(hub)
    assert [f["name"] for f in its_view(hub, ref)["fields"] if f["name"].startswith("record.")] == ["record.due"]   # (not the table)
    assert len(works(hub, answers(**{"record.due": "2027-03-01"}))) == 1   # it isn't asked again for what it can't give
    item = the_item(hub, ref)
    assert item["persons_only"] and "Parts is required, and it is a person's to fill in" in item["note"]


def test_an_agent_that_reads_the_web_is_given_no_screen(hub, monkeypatch):
    ref = to_checking(hub)
    run, wf, step = hub.engine.step_of(the_item(hub, ref))
    monkeypatch.setattr(web_access, "checked", lambda *a, **k: [])
    assert "fills in a screen of the record" in web_access.work_barred(hub, M(hub, AGENT), the_item(hub, ref), wf, step)
    assert hub.engine._agent_fits(M(hub, AGENT), step, SKILL, run=run)
    monkeypatch.setattr(hub, "is_web_agent", lambda m: m["id"] == AGENT)
    assert not hub.engine._agent_fits(M(hub, AGENT), step, SKILL, run=run)


def test_what_it_had_when_it_passed_the_work_up_starts_the_persons_screen(hub, server):  # noqa: F811
    ref = to_checking(hub)
    works(hub, {"answer": {"outcome": "pass", **SLIP}, "escalate": True, "reason": "the slip may be taken"})
    page = dialog(hub, server, "bo", ref)
    assert 'value="2027-03-01"' in page and "north slip" in page


def test_a_held_answer_waits_whole_for_its_sponsor_and_the_track_says_which_fields(hub, server):  # noqa: F811
    use(hub, a_flow(risk="high"))
    ref = to_checking(hub)
    works(hub, answers(**SLIP, left_empty=["record.hours: nobody has worked on it"]))
    assert stored(hub, ref)["stage"] == "checking" and not stored(hub, ref).get("due")
    held = hub.db.events.find_one({"action": "item.held"})["data"]
    assert held["filled"] == ["due", "paint", "slip_note"] and held["left_empty"] == ["hours"] and "north slip" not in json.dumps(held)
    hold = hub.db.items.find_one({"kind": "hold"})
    code, page = call(server, "GET", f"/items/{hold['_id']}", token(hub, "una"))
    assert code == 200 and "Slip note" in page and "north slip" in page and "nobody has worked on it" in page
    hub.engine.decide(M(hub, "una"), hold["_id"], "approve", "")
    assert (stored(hub, ref)["stage"], stored(hub, ref)["slip_note"]) == ("working", "north slip")


def test_what_it_says_of_a_field_only_some_may_read_is_told_to_them_alone(hub, server):  # noqa: F811
    hub.set_roles(M(hub, "una"), AGENT, ["shipwright", "books-desk"])
    hub.approve_roles(M(hub, "finn"), AGENT)   # (what an agent may read is widened by two people)
    ref, other = to_checking(hub), to_checking(hub)
    works(hub, {"answer": {"outcome": "pass", **SLIP, "record.rate": 41.5}, "escalate": True, "reason": "the slip may be taken"})
    item = the_item(hub, ref)
    drafts = {who: hub.engine.item_given(M(hub, who), item)["agent_draft"]["answer"] for who in ("bo", "una")}
    assert "record.rate" not in drafts["bo"] and drafts["bo"]["record.paint"] == "blue" and drafts["una"]["record.rate"] == 41.5
    assert "record.rate" not in hub.engine.context(M(hub, "bo"), item["id"])["agent_draft"]["answer"]
    for path in (f"/items/{item['id']}", f"/items/{item['id']}/answer?outcome=pass", f"/records/{ref}"):
        code, page = follow(server, path, token(hub, "bo"))   # (a job is read inside its berth holder)
        assert code == 200 and "41.5" not in page, path
    hub.engine.complete(M(hub, "bo"), the_item(hub, other)["id"], {"outcome": "back", "note": "so"})
    do(hub, "bo", other)
    hub.engine.complete(M(hub, AGENT), the_item(hub, other)["id"], {
        "outcome": "pass", "note": "so", **SLIP, "left_empty": ["record.hours: nobody worked on it", "record.rate: the books have no rate yet"]})
    said = hub.db.live_comments.find_one({"ref": other})["body"]
    assert "nobody worked on it" in said and "the books" not in said
    ended = [e["data"] for e in hub.db.events.find({"action": "item.completed", "actor": AGENT})]
    assert [d["left_empty"] for d in ended if "left_empty" in d] == [["hours", "rate"]]   # it was asked both, and gave both reasons


def test_an_unapplied_answer_is_shown_without_a_field_its_reader_may_not_read(monkeypatch):
    fields = {"rate": {"name": "rate", "data_class": "books"}, "due": {"name": "due"}}
    hub = types.SimpleNamespace(record_type_for_reading=lambda t: types.SimpleNamespace(field=fields.get))
    monkeypatch.setattr(agent_screens.visibility, "may_field", lambda hub, m, rt, f, where=None: m["id"] == "una" or "data_class" not in f)
    of = lambda who, v: agent_screens.readable(hub, {"id": who, "kind": "person", "roles": []}, "Job/1", v)  # noqa: E731
    held = {"outcome": "pass", "record": {"rate": 40, "due": "2027-03-01"}, "left_empty": {"rate": "no word of it"}}
    draft = {"record.rate": 40, "record.due": "2027-03-01", "left_empty": ["record.rate: no word of it"]}
    assert of("bo", held) == {"outcome": "pass", "record": {"due": "2027-03-01"}, "left_empty": {}}
    assert of("bo", draft) == {"record.due": "2027-03-01", "left_empty": {}}
    assert of("una", held) is held and of("una", draft) is draft


# ---------------------------------------------------------------------------------------- one an automation shows
def shows(**to):
    doc = showing(asks(**(to or MINE)))
    doc["state"][1]["work"] = a_flow()["state"][1]["work"]
    return doc


def to_be_worked(hub, **data):
    ref = to_checking(hub, due="2027-03-01", **data)
    do(hub, "bo", ref, "pass", record={})
    return ref


def test_an_automation_asks_an_agent_which_fills_it_in_whoever_is_there(hub):
    use(hub, shows())
    ref = to_be_worked(hub)
    with hub.engine.someone_there(M(hub, "bo")) as opens:
        do(hub, "bo", ref, "finish")
    assert opens == [] and told(hub, ref) == [(AGENT, "lessons")]
    given = works(hub, {"answer": {"record.hours": 9, "left_empty": ["record.paint: the letter names no colour"]}, "reason": "read"})
    assert len(given) == 1 and given[0]["step"]["instructions"].startswith("Say how long it took.")
    assert [f["name"] for f in given[0]["fields"]] == ["record.hours", "record.paint", "left_empty"]   # (not its skill's own, nor what only a move gives)
    rec = stored(hub, ref)
    assert (rec["hours"], rec.get("paint"), rec["stage"]) == (9, None, "done") and asked(hub, ref) == []


def test_one_it_passes_up_goes_to_the_person_it_would_have_been_and_is_one_piece_of_work(hub):
    use(hub, shows())
    ref = to_be_worked(hub)
    hub.assign(M(hub, "una"), ref, "mel")   # who has the job then has its work
    do(hub, "mel", ref, "finish")
    works(hub, {"answer": {"record.hours": 9}, "escalate": True, "reason": "nobody wrote it down"})
    assert told(hub, ref) == [("mel", "lessons")]


@pytest.mark.parametrize("why", ["switched off", "nobody answers for it", "no longer works by the skill", "may not change a job"])
def test_an_agent_that_cannot_take_it_leaves_it_to_people(hub, why):
    use(hub, shows())
    its = hub.db.members.get(AGENT)
    if why == "switched off":
        hub.set_status(M(hub, "una"), AGENT, "disabled")
    elif why == "may not change a job":
        hub.set_roles(M(hub, "una"), AGENT, [])
    else:
        hub.db.members.set(AGENT, {"sponsor": None} if "answers" in why else {"profile": {**its["profile"], "skills": []}})
    ref = to_be_worked(hub)
    hub.assign(M(hub, "una"), ref, "mel")
    do(hub, "mel", ref, "finish")
    assert told(hub, ref) == [("mel", "lessons")]


@pytest.mark.parametrize("to, says", [
    ({"to": AGENT}, "to names an agent, which works by a skill: say which (skill)"),
    ({"to": AGENT, "skill": "job-guess"}, "there is no skill 'job-guess'"),
    ({"to": "nobody"}, "this organization has no such person or agent"),
])
def test_an_agent_named_without_what_it_works_by_is_refused(hub, to, says):
    said = refused(hub, "workflow", shows(**to))
    assert any(says in p for p in said), said
