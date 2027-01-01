"""A screen on a move and on work (issue #592, phase 2): a way out of a workflow and a task each name a screen their record has, and
whoever ends the work fills it in, into the record itself.

Walked on the invented boatyard of ``gates_yard``: a job is checked (a state in which nobody edits it) and signed off with the slip
date, and a big job, on the same workflow, opens a sign-off of its own."""
import contextlib
import json
import re
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import M
from gates_yard import FIELDS, a_task, a_yard, job_flow, job_type
from nova import mcp, schema, screens, workflows
from nova.hub import Conflict, Invalid
from nova.web.server import App, make_handler
from nova.workflows import DefinitionError
from test_gates_asked import a_job, do, facts, stored, the_item, use, version
from test_type_form_in_browser import Page
from test_web import call, server, token  # noqa: F401 - server is a fixture

SIGN_OFF = {"id": "yard-sign-off", "title": "Sign off", "tab": [{"label": "Work", "fields": ["hours", "rate"]},
                                                                {"label": "Slip", "fields": ["due", "slip_note"]},
                                                                {"label": "Boat", "fields": ["paint"]}]}
BIG_OFF = {"id": "yard-big-off", "title": "Sign off a big job", "tab": [{"fields": ["helpers", "due"]}]}
HAND = [{"from": ["checking"], "to": "working", "label": "Pass", "by": "workflow", "requires": ["due"]},
        {"from": ["asked"], "to": "working", "label": "Wave it through"}]


def job(**over):
    """A job nobody edits while it is checked, whose slip note only a move gives and whose rate only the yard lead reads."""
    return job_type(field=[*FIELDS, {"name": "rate", "label": "Day rate", "type": "number", "scheme": "books"},
                           {"name": "slip_note", "label": "Slip note", "type": "string", "by": "move"}],
                    lifecycle={**job_type()["lifecycle"], "locked": ["checking"], "transition": HAND},
                    screens={"sign-off": "yard-sign-off"}, screen=[{"id": "findings", "tab": [{"fields": ["insured"]}]}], **over)


BIG = {"id": "BigJob", "key": "BIG", "extends": "Job", "label": "Big job", "plural": "Big jobs", "scheme": "yardwork", "strict": True,
       "screens": {"sign-off": "yard-big-off"}}


def flow(*, passes="sign-off", work=None, **over):
    """The yard's job, checked by a task: ``passes`` is the screen of the way on."""
    doc = job_flow(**over)
    doc["state"][1]["work"] = [a_task("check", moves=["working"])]
    doc["state"][2]["work"] = [{"id": "work", "title": "Work", "kind": "task", "persons_only": True, **(work or {})}]
    for e in doc["edge"]:
        if e["id"] == "pass" and passes:
            e["screen"] = passes
    return doc


def the_yard(doc):
    doc["schemes"].append({"id": "books", "name": "Books", "record_types": []})
    doc["access"]["schemes"]["books"] = {k: ["yard-lead"] for k in ("view", "create", "edit", "delete", "move")}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "screens-on-moves", monkeypatch, key="screens-on-moves", job=job(), flow=flow(), edit=the_yard,
                  files={"types/BigJob.json": BIG, "screens/yard-sign-off.json": SIGN_OFF, "screens/yard-big-off.json": BIG_OFF})


def to_checking(hub, rtype="Job", **data):
    ref = a_job(hub, **data)
    if rtype != "Job":
        same = {k: stored(hub, ref)[k] for k in ("holder", "what", "stage")} | data
        ref = f"{rtype}/{hub.create_record(M(hub, 'mel'), rtype, same)['id']}"
    do(hub, "bo", ref)
    assert stored(hub, ref)["stage"] == "checking"
    return ref


def view(hub, who, ref, outcome="pass"):
    run, _, step = hub.engine.step_of(the_item(hub, ref))
    got = hub.engine.screen_view(M(hub, who), run, step, outcome)
    return got and [(t["label"], [f["name"] for f in t["fields"]]) for t in got["tabs"] if t["fields"]]


def dialog(hub, server, who, ref, outcome="pass"):  # noqa: F811
    code, page = call(server, "GET", f"/items/{the_item(hub, ref)['id']}/answer?outcome={outcome}", token(hub, who))
    assert code == 200, page
    return page[page.index("<main"):]


def names(page) -> list[str]:
    return list(dict.fromkeys(n for n in re.findall(r'<(?:input|select|textarea)\b[^>]*?\bname="([^"]*)"', page) if not n.startswith("_")))


# ---------------------------------------------------------------------------------------- what may ask one (no organization needed)
def parsed(doc):
    return workflows.parse(json.dumps(doc))


@pytest.mark.parametrize("change, says", [
    (lambda d: d["edge"][1].update(screen="Sign off"), "edge pass: screen is the name its record has a screen under"),
    (lambda d: d["edge"][3].update(screen="sign-off") or d["state"][2]["work"].append(a_task("more")) or d["edge"].pop(4),
     "edge finish: screen: the way out is taken once several pieces of work are done"),
    (lambda d: d["edge"][0].update(screen="sign-off") or d["state"][0].update(work=[{"id": "tell", "kind": "automation", "action": "message.send"}]),
     "edge ask: screen: nobody takes this way out"),
    (lambda d: d["state"][0].update(work=[{**a_task("ask-for"), "screen": "sign-off", "for_each": "record.helpers"}]),
     "step ask-for: screen: the work is done more than once"),
    (lambda d: d["state"][1].update(work=[{"id": "check", "title": "Check it", "kind": "gate", "signer": "person", "meaning": "I checked it"}]),
     "edge pass: screen: the decision that takes this way out is signed"),
    (lambda d: d["state"][1].update(work=[{"id": "check", "title": "Check it", "kind": "gate", "signer": "person", "meaning": "I checked it",
                                           "screen": "findings", "unsigned": ["pass"]}]), "step check: screen: a decision signs the record"),
])
def test_a_screen_nobody_in_particular_fills_in_is_refused(change, says):
    doc = flow()
    change(doc)
    with pytest.raises(DefinitionError) as err:
        parsed(doc)
    assert any(says in p for p in err.value.problems), err.value.problems


def test_a_decision_may_ask_one_on_a_way_out_it_does_not_sign():
    doc = flow(passes="")
    doc["state"][1]["work"] = [{"id": "check", "title": "Check it", "kind": "gate", "signer": "person", "meaning": "I checked it", "unsigned": ["back"]}]
    doc["edge"][2]["screen"] = "findings"
    wf = parsed(doc)
    assert screens.asked_by(wf, wf.step("check"), "back") == ["findings"] and screens.asked_by(wf, wf.step("check"), "pass") == []


def test_work_that_asks_only_a_screen_needs_no_fields_of_its_own():
    doc = flow(work={"persons_only": False})
    with pytest.raises(DefinitionError, match="a task needs fields"):   # two ways out are asked for as outcomes, so one is taken away
        parsed({**doc, "edge": doc["edge"][:4]})
    wf = parsed({**flow(work={"persons_only": False, "screen": "findings"}), "edge": doc["edge"][:4]})
    assert screens.asked_by(wf, wf.step("work")) == ["findings"]


def test_the_works_screen_is_asked_whichever_way_it_ends_and_before_the_ways():
    doc = flow()
    doc["state"][1]["work"][0]["screen"] = "findings"
    wf = parsed(doc)
    check = wf.step("check")
    assert screens.asked_by(wf, check, "pass") == ["findings", "sign-off"] and screens.asked_by(wf, check, "back") == ["findings"]


def test_a_move_by_hand_along_the_way_asks_its_screens_and_one_from_elsewhere_does_not():
    by_hand = schema.move_row(["asked", "checking"], "working", by="anyone", label="Wave it through")
    along = schema.move_row(["checking"], "working", by="workflow", label="Pass", edge="pass")
    back = schema.move_row(["checking"], "asked", by="workflow", label="Send back", edge="back")
    rows = screens.on_ways([by_hand, along, back], parsed(flow()))
    assert [(t["label"], t["from"], t.get("screens")) for t in rows] == [
        ("Wave it through", ["checking"], ["sign-off"]), ("Wave it through", ["asked"], None), ("Pass", ["checking"], ["sign-off"]),
        ("Send back", ["checking"], None)]


# ---------------------------------------------------------------------------------------- approved for every type it can be on
def refused(hub, kind, doc) -> list[str]:
    """Why it cannot be put in force: a workflow is refused as it is proposed, what would break one in force as it is approved."""
    with pytest.raises(Invalid) as err:
        if kind == "workflow":
            hub.propose_workflow(M(hub, "una"), json.dumps(doc))
        else:
            hub.approve(M(hub, "finn"), kind, doc["id"], hub.propose(kind, M(hub, "una"), json.dumps(doc))["version"])
    return err.value.problems


def test_a_name_one_type_lacks_is_said_to_the_approver_and_refuses_nothing(hub):
    lone = {**BIG, "id": "LoneJob", "key": "LON", "label": "Lone job", "plural": "Lone jobs", "screens": {"triage": "yard-big-off"}}
    hub.approve(M(hub, "finn"), "type", "LoneJob", hub.propose("type", M(hub, "una"), json.dumps(lone))["version"])
    assert sorted(hub.screens_missing(parsed(flow(passes="triage")))) == [
        "the screen “triage” is missing for big job: the way out pass asks only what it names itself",
        "the screen “triage” is missing for yard job: the way out pass asks only what it names itself"]
    v = hub.propose_workflow(M(hub, "una"), json.dumps(flow(passes="triage")))["version"]
    assert v
    # and by the type that would leave it without one, while the workflow in force asks it
    put_type = hub.propose("type", M(hub, "una"), json.dumps({**job(), "screens": {}}))["version"]
    hub.approve(M(hub, "finn"), "type", "Job", put_type)
    assert any("“sign-off” is missing for yard job" in w for w in hub.screens_missing(hub._workflow_in_force(flow()["id"])))


def test_a_field_the_move_needs_is_on_the_screen_or_the_workflow_is_refused(hub):
    says = "edge pass: screen: Yard job needs due to move to 'working': the screen shows it, or the type's own move asks it"
    assert says in refused(hub, "workflow", flow(passes="findings"))
    # and when the screen itself drops it
    assert any(says in p for p in refused(hub, "screen", {**SIGN_OFF, "tab": SIGN_OFF["tab"][:1]}))


def test_a_field_is_asked_once(hub):
    doc = flow()
    doc["state"][1]["work"] = [a_task("check", "note", "hours")]
    assert refused(hub, "workflow", doc) == [
        "step check: field hours: the screen asks it of the yard job itself: take it out of one of them"]


def test_a_move_from_any_state_does_not_go_round_a_screen(hub):
    anywhere = {**job(), "lifecycle": {**job()["lifecycle"], "transition": [HAND[0], {"from": "*", "to": "working", "label": "Jump the queue"}]}}
    assert any("Yard job's own move to 'working' is made from any state, and would not ask it" in p for p in refused(hub, "type", anywhere))


# ---------------------------------------------------------------------------------------- filled in, by whoever takes the way
def test_one_workflow_on_two_types_opens_each_types_own_screen(hub):
    assert view(hub, "bo", to_checking(hub)) == [("Work", ["hours"]), ("Slip", ["due", "slip_note"]), ("Boat", ["paint"])]
    assert view(hub, "bo", to_checking(hub, "BigJob")) == [("", ["helpers", "due"])]


def test_what_is_typed_is_the_persons_own_change_of_the_record_in_the_same_step(hub):
    ref = to_checking(hub)
    run = the_item(hub, ref)["run_id"]
    do(hub, "bo", ref, "pass", record={"hours": 6, "due": "2027-03-01", "slip_note": "High tide"})   # locked, and one only a move gives
    rec = stored(hub, ref)
    assert (rec["stage"], rec["hours"], rec["due"], rec["slip_note"]) == ("working", 6, "2027-03-01", "High tide")
    done = hub.db.events.find_one({"action": "item.completed", "run_id": run, "data.step": "check"})
    assert done["data"]["filled"] == ["due", "hours", "slip_note"] and "record" not in done["data"]["output"]
    assert "record" not in hub.engine.run(run)["ctx"]["check"]   # kept in the record, nowhere else
    wrote = hub.db.events.find_one({"action": "record.updated", "cause": done["seq"]})
    assert wrote["actor"] == "bo" and wrote["run_id"] == run


def test_an_edit_of_a_closed_record_is_still_refused(hub):
    ref = to_checking(hub)
    with pytest.raises(Invalid):
        hub.update_record(M(hub, "bo"), ref, {"hours": 6})
    with pytest.raises(Invalid, match="Slip note is given by the move"):
        hub.create_record(M(hub, "bo"), "Job", {"holder": stored(hub, ref)["holder"], "what": "Scrub", "slip_note": "Low"})


@pytest.mark.parametrize("typed, says", [
    ({"due": "2027-03-01", "what": "Something else"}, "the screen asks for Hours, Due, Slip note, Paint, not what"),
    ({"due": "2027-03-01", "rate": 90}, "the screen asks for Hours, Due, Slip note, Paint, not rate"),   # on it, but not for this person
    ({"hours": 6}, "Due is required"),
    ({"due": "2027-03-01", "paint": "green"}, "Paint"),
    (None, "Due is required"),
])
def test_the_server_refuses_what_is_not_on_the_screen_and_what_is_missing(hub, typed, says):
    ref = to_checking(hub)
    before = facts(hub, ref)
    with pytest.raises(Invalid) as err:
        do(hub, "bo", ref, "pass", **({"record": typed} if typed is not None else {}))
    assert says in " ".join([str(err.value), *err.value.problems]), err.value.problems
    assert facts(hub, ref) == before   # nothing written, and the work is open


def test_a_way_that_asks_no_screen_takes_nothing_for_the_record(hub):
    ref = to_checking(hub)
    with pytest.raises(Invalid, match="this asks for nothing of the record itself"):
        do(hub, "bo", ref, "back", record={"hours": 6})
    do(hub, "bo", ref, "back")
    assert stored(hub, ref)["stage"] == "asked"


def test_who_may_read_and_change_a_field_is_asked_it(hub):
    ref = to_checking(hub)
    assert view(hub, "una", ref)[0] == ("Work", ["hours", "rate"]) and view(hub, "bo", ref)[0] == ("Work", ["hours"])
    do(hub, "una", ref, "pass", record={"rate": 90, "due": "2027-03-01"})
    assert stored(hub, ref)["rate"] == 90


def test_a_record_changed_meanwhile_is_not_written_over(hub):
    ref = to_checking(hub)
    it, seen = the_item(hub, ref), version(hub, ref)
    answer = {"outcome": "pass", "note": "so", "record": {"due": "2027-03-01"}}
    hub.update_record({"id": "system", "kind": "automation"}, ref, {"hours": 9})
    before = facts(hub, ref)
    with pytest.raises(Conflict):
        hub.engine.complete(M(hub, "bo"), it["id"], answer, version=seen)
    assert facts(hub, ref) == before
    hub.engine.complete(M(hub, "bo"), it["id"], answer, version=version(hub, ref))
    assert stored(hub, ref)["due"] == "2027-03-01"


def test_a_gate_on_the_way_reads_what_was_typed(hub):
    red = {"gate": "field-value", "field": "paint", "is": "equals", "value": "red"}
    use(hub, flow(gates=[red]))
    ref = to_checking(hub)
    with pytest.raises(Invalid, match="Paint has to be red"):
        do(hub, "bo", ref, "pass", record={"due": "2027-03-01", "paint": "blue"})
    do(hub, "bo", ref, "pass", record={"due": "2027-03-01", "paint": "red"})
    assert stored(hub, ref)["stage"] == "working"


def test_a_move_by_hand_along_the_way_asks_the_same(hub):
    waved = {**HAND[1], "from": ["asked", "checking"], "requires": ["due"]}   # the type's own move, so the one that is made
    by_hand = {**job(), "lifecycle": {**job()["lifecycle"], "transition": [waved]}}
    hub.approve(M(hub, "finn"), "type", "Job", hub.propose("type", M(hub, "una"), json.dumps(by_hand))["version"])
    ref = to_checking(hub)
    way = next(t for t in hub.transition_screen(M(hub, "bo"), ref)["may"] if t["to"] == "working")
    assert way["asks_first"] and [t["label"] for t in way["tabs"]] == ["Work", "Slip", "Boat"]
    assert [a["name"] for a in way["asks"]] == ["hours", "due", "slip_note", "paint"]
    hub.move_record(M(hub, "bo"), ref, "working", {"due": "2027-03-01", "hours": 4})
    rec = stored(hub, ref)
    assert (rec["stage"], rec["due"], rec["hours"]) == ("working", "2027-03-01", 4)


def test_a_chats_tool_is_told_what_the_screen_asks_and_gives_it(hub):
    ref = to_checking(hub)
    args = {"id": ref.split("/")[1], "to": "working", "version": version(hub, ref), "answer": {"note": "so"}}
    said = mcp.call_tool(hub, "organization", M(hub, "bo"), "move_job", args)
    assert said["isError"] and "Due" in json.dumps(said)
    said = mcp.call_tool(hub, "organization", M(hub, "bo"), "move_job", {**args, "due": "2027-03-01", "assign": "Bo Zwicker"})
    assert not said.get("isError"), said
    assert stored(hub, ref)["due"] == "2027-03-01"


# ---------------------------------------------------------------------------------------- the dialog
def test_the_dialog_shows_the_screens_tabs_then_what_the_work_asks(hub, server):  # noqa: F811
    ref = to_checking(hub, hours=2)
    page = dialog(hub, server, "bo", ref)
    assert names(page) == ["outcome", "record:hours", "record:due", "record:slip_note", "record:paint", "note", "assign:yard-job/work"]
    assert page.count('class="tabpanel"') == 3 and "Day rate" not in page
    assert re.search(r'name="record:hours"[^>]*value="2"|value="2"[^>]*name="record:hours"', page)   # what the record holds now
    assert "Day rate" in dialog(hub, server, "una", ref)
    assert "record:" not in dialog(hub, server, "bo", ref, "back")


def test_the_dialog_is_refused_with_what_was_typed_and_taken_when_it_is_right(hub, server):  # noqa: F811
    ref = to_checking(hub)
    iid, bo = the_item(hub, ref)["id"], token(hub, "bo")
    form = {"outcome": "pass", "_dialog": "1", "note": "so", "record:hours": "7", "record:due": "", "_record_version": version(hub, ref),
            "assign:yard-job/work": "bo"}
    code, page = call(server, "POST", f"/items/{iid}/complete", bo, form=form)
    assert code == 422 and "Due is required" in page
    assert re.search(r'<input aria-invalid="true"[^>]*name="record:due"', page)   # so its tab opens
    assert re.search(r'name="record:hours"[^>]*value="7"|value="7"[^>]*name="record:hours"', page)
    code, page = call(server, "POST", f"/items/{iid}/complete", bo, form={**form, "record:due": "2027-03-01"})
    assert code == 303, page
    assert (stored(hub, ref)["stage"], stored(hub, ref)["hours"], stored(hub, ref)["due"]) == ("working", 7, "2027-03-01")


def test_a_move_with_nothing_to_ask_opens_no_dialog(hub):
    """Work that asks nothing of its own, on a way out whose screen shows only what the yard lead may see."""
    money = {"id": "yard-money", "title": "Money", "tab": [{"fields": ["rate"]}]}
    una, finn = M(hub, "una"), M(hub, "finn")
    hub.approve(finn, "screen", "yard-money", hub.propose("screen", una, json.dumps(money))["version"])
    for doc in ({**job(), "screens": {"sign-off": "yard-sign-off", "money": "yard-money"}},):
        hub.approve(finn, "type", "Job", hub.propose("type", una, json.dumps(doc))["version"])
    doc = flow()
    next(e for e in doc["edge"] if e["id"] == "finish")["screen"] = "money"
    use(hub, doc)
    ref = to_checking(hub)
    do(hub, "bo", ref, "pass", record={"due": "2027-03-01"})
    run, _, step = hub.engine.step_of(the_item(hub, ref))
    asked = {who: hub.engine.asks_first(M(hub, who), run, step, "finish") for who in ("bo", "una")}
    assert asked == {"bo": False, "una": True}
    assert not hub.engine.asks_first(M(hub, "una"), run, step, "drop")


def test_an_older_workflow_asks_what_it_did(hub):
    use(hub, flow(passes=""))
    ref = to_checking(hub, due="2027-03-01")
    rows = hub.type_for(hub.record_type("Job"), stored(hub, ref)).lifecycle["transition"]
    assert all(not t.get("screens") and not t.get("tabs") for t in rows)
    assert view(hub, "bo", ref) is None
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


# ---------------------------------------------------------------------------------------- in the browser
@contextlib.contextmanager
def opened(hub, path, who):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))   # (dev: the cookie says who)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with chrome_tab(base + path, cookie=("nova_as", who), window=(1200, 900)) as (chrome, tab, _):
            yield Page(chrome, tab, base)
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.integration   # a browser
def test_a_required_field_on_a_second_tab_stops_the_move_and_opens_that_tab(hub):
    ref = to_checking(hub)
    with opened(hub, f"/items/{the_item(hub, ref)['id']}/answer?outcome=pass", "bo") as page:
        shown = 'fieldset.tabpanel:not([hidden]) legend'
        words = f"document.querySelector('{shown}').textContent"
        page.until("document.querySelector('form.tabbed')")
        assert page.run(words) == "Work"
        page.click("nav.form-tabs a:nth-of-type(3)")
        assert page.run(words) == "Boat"
        page.click('form.tabbed .filters > button.primary')
        page.until(f"{words} === 'Slip'")   # the part with the date that is missing
        assert page.run("document.activeElement.name") == "record:due"
        assert stored(hub, ref)["stage"] == "checking"
