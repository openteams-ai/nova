"""A finished record is pulled back, and one that was sent on is taken back (issue #602, phase 4). Everything is invented."""
import json

import pytest

import test_doable_everyday as chat
from conftest import M, private
from gates_yard import a_yard, job_flow, job_type
from nova import acting, mcp_moves, schema, workflows
from nova.catalog import lifecycle_fit
from nova.hub import Conflict, Denied, Invalid
from nova.states import no_edge_leaves, status_at, terminal_states, ways
from nova.web.server import App
from test_dms_control import page_of
from test_web import call, server, token  # noqa: F401 - server is a fixture
from yardspace import _kind, basins, make

AGAIN = {"id": "again", "label": "Pull back", "from": "done", "to": "working"}
REASK = {"id": "reask", "label": "Ask again", "from": "dropped", "to": "asked"}
WHY = "The seal leaks"


def flow(*more, **over) -> dict:
    """The yard's job, with ways back out of the states its work is finished in. The yard's agent may ask for one; only people work on it."""
    doc = job_flow(**over)
    doc["state"][2]["work"][0]["persons_only"] = True
    doc["edge"] += [dict(e) for e in more or (AGAIN, REASK)]
    return doc


def problems_of(doc) -> list[str]:
    with pytest.raises(workflows.DefinitionError) as e:
        workflows.parse(json.dumps(doc))
    return e.value.problems


# ------------------------------------------------------------------------------------------------------ what a workflow may say
def test_a_way_out_of_a_finished_state_is_a_pull_back_and_no_edge_a_run_takes():
    shape = workflows.parse(json.dumps(flow())).shape
    assert [e["id"] for e in shape["pull_backs"]] == ["again", "reask"]
    assert not {"again", "reask"} & {e["id"] for e in shape["edges"]} and {"again", "drop"} <= {e["id"] for e in ways(shape)}
    assert terminal_states(shape) == no_edge_leaves(shape) == ["done", "dropped"]      # as if they were not there: a run still ends there
    assert status_at(shape, "working", ["asked", "working"], "asked") == "working"


@pytest.mark.parametrize("more, said", [
    ({"when": "record.hours > 1"}, "takes no when"),
    ({"do": [{"id": "tell", "title": "Tell", "action": "message.send", "params": {}}]}, "takes no do"),
    ({"screen": "sign-off"}, "takes no screen"),
    ({"to": "dropped"}, "to a state where it is not"),
])
def test_a_pull_back_is_only_a_move_made_by_hand(more, said):
    wrong = [p for p in problems_of(flow({**AGAIN, **more})) if said in p]
    assert len(wrong) == 1 and "again" in wrong[0]


def test_nothing_is_pulled_back_from_a_final_state_nor_from_where_it_is_put_aside():
    wf = workflows.parse(json.dumps(flow()))
    fit = lambda **lc: lifecycle_fit(schema.parse(json.dumps(job_type(lifecycle={**job_type()["lifecycle"], **lc}))), wf)  # noqa: E731
    assert not [p for p in fit() if "again" in p]
    assert [p for p in fit(final=["done"]) if "edge again" in p and "final" in p]
    # from a stop that is no state of the record, nobody pulls it back by hand
    stop = flow({**AGAIN, "from": "handed-over"})
    stop["state"].append({"id": "handed-over", "label": "Handed over", "terminal": True})
    stop["edge"].append({"id": "hand", "label": "Hand over", "from": "working", "to": "handed-over"})
    said = lifecycle_fit(schema.parse(json.dumps(job_type())), workflows.parse(json.dumps(stop)))
    assert [p for p in said if "'handed-over' is none of them" in p]


# ----------------------------------------------------------------------------------------------------------------- pulling back
LISTENS = {"id": "yard-hears", "title": "Hears of it", "record": "Job", "trigger": {"event": "record.transitioned:Job", "when": "event.pulled_back == true"},
           "start": {"label": "It came back", "do": [{"id": "note", "title": "Note it", "action": "record.update",
                                                       "params": {"ref": "{{run.record}}", "set": {"paint": "blue"}}}]}}


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    def heard(doc):
        doc["access"]["workflows"]["yard-hears"] = {"start": ["yard-lead"]}
        doc["access"]["workflows"]["yard-job"]["exits"] = {e["id"]: ["yard-lead", "shipwright"] for e in job_flow()["edge"]}   # so work is given to one of them
    return a_yard(tmp_path_factory.getbasetemp() / "pulled", monkeypatch, flow(), files={"workflows/yard-hears.json": LISTENS}, edit=heard,
                  key="pulled-back")


@pytest.fixture
def hub(yard):
    return yard


def a_job(hub, *way, who="una") -> str:
    """A job, walked by whoever it is given to along these ways out of its states."""
    una = M(hub, who)
    holder = hub.create_record(una, "Holder", {"name": "Ada Poole"}) if not hub.records.search("Holder", limit=1) else hub.records.search("Holder", limit=1)[0]
    ref = f"Job/{hub.create_record(una, 'Job', {'holder': {'reference': 'Holder/' + holder['id']}, 'what': 'Mend the hatch'})['id']}"
    for out in way:
        go(hub, ref, out, who)
    return ref


def item(hub, ref) -> dict:
    run = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-job", "status": "running"})
    return next(i for i in hub.db.items.find({"run_id": run["id"]}) if i["status"] in ("open", "claimed", "waiting") and i["kind"] != "notice")


def go(hub, ref, out, who="una"):
    i, m = item(hub, ref), M(hub, who)
    if out in ("pass", "back"):
        hub.engine.claim(m, i["id"])
        return hub.engine.decide(m, i["id"], out, "Seen")
    return hub.engine.complete(m, i["id"], {"note": "x", **({"outcome": out} if out in ("finish", "drop") else {})})


def at(hub, ref) -> str:
    """The address of its page: a job's is under its holder's."""
    return App(hub, dev=False).record_href(ref)


def stage(hub, ref) -> str:
    return hub.records.read(*ref.split("/"))["stage"]


def test_a_finished_job_is_pulled_back_with_a_reason_and_somebody_has_its_work_again(yard):
    hub, una = yard, M(yard, "una")
    job = a_job(hub, "ask", "pass", "finish")
    assert stage(hub, job) == "done" and hub.finished([hub.records.read(*job.split("/"))]) == {job}
    first = hub.db.runs.find_one({"record": job, "workflow_id": "yard-job"})
    with pytest.raises(Invalid, match="Say why it is opened again"):
        hub.move_record(una, job, "working", assign={"yard-job/work": "bo"})
    assert stage(hub, job) == "done"
    with pytest.raises(Invalid, match="choose who does"):                            # as a page and a chat ask it
        hub.move_record(una, job, "working", comment=WHY, assign_required=True)
    hub.move_record(una, job, "working", comment=WHY, assign={"yard-job/work": "bo"}, assign_required=True)
    assert stage(hub, job) == "working" and not hub.finished([hub.records.read(*job.split("/"))])
    now = item(hub, job)
    assert now["step_id"] == "work" and now["assignee"] == "bo"
    run = hub.engine.run(now["run_id"])
    assert run["ctx"]["run"]["previous"] == first["id"] and run["steps"]["check"]["state"] == "skipped"     # it goes on there: not asked and checked again
    ev = hub.db.events.find_one({"subject": job, "action": "record.transitioned", "data.pulled_back": True})
    assert ev["data"]["comment"] == WHY and (ev["data"]["from"], ev["data"]["to"]) == ("done", "working")
    # the rest is as ever: it is finished again by its own work
    go(hub, job, "finish", "bo")
    assert stage(hub, job) == "done"


def test_where_the_workflow_starts_its_first_work_is_done_again(yard):
    hub = yard
    job = a_job(hub, "ask", "pass", "drop")
    hub.move_record(M(hub, "una"), job, "asked", comment=WHY, assign={"yard-job/ask-for": "una"})
    assert stage(hub, job) == "asked" and item(hub, job)["step_id"] == "ask-for"


def test_a_workflow_hears_that_a_record_was_pulled_back(yard):
    hub = yard
    job = a_job(hub, "ask", "pass", "finish")
    assert not hub.records.read(*job.split("/")).get("paint")                      # finished is no pull back
    hub.move_record(M(hub, "una"), job, "working", comment=WHY)
    assert hub.records.read(*job.split("/"))["paint"] == "blue"


def test_gates_say_who_may_pull_it_back(tmp_path, monkeypatch):
    hub = a_yard(tmp_path, monkeypatch, flow({**AGAIN, "gates": [{"gate": "field-value", "field": "due", "is": "filled"}]}))
    assert "Pull back" in " ".join(words for words, _ in App(hub, dev=False).gates_used()["field-value"])   # the library says where it is asked
    job = a_job(hub, "ask", "pass", "finish")
    una = M(hub, "una")
    with pytest.raises(Denied, match="Due has to be filled in"):
        hub.move_record(una, job, "working", comment=WHY)
    hub.update_record(una, job, {"due": "2026-12-30"})
    hub.move_record(una, job, "working", comment=WHY)
    assert stage(hub, job) == "working"


def test_the_page_asks_why_and_who(hub, server):  # noqa: F811
    job = a_job(hub, "ask", "pass", "finish")
    una = M(hub, "una")
    m = next(m for m in hub.transition_screen(una, job)["may"] if m["to"] == "working")
    assert m["label"] == "Pull back" and m["why"] is True and m["asks_first"] is True and [a["title"] for a in m["assign"]] == ["Work"]
    code, html = call(server, "GET", f"{at(hub, job)}/move?to=working", token(hub, "una"))
    assert code == 200 and "Why it is opened again" in html and 'name="_comment" rows="3" required' in html and 'name="assign:yard-job/work"' in html
    code, html = call(server, "POST", f"{at(hub, job)}/move", token(hub, "una"), form={"to": "working", "_screen": "1", "assign:yard-job/work": "bo"})
    assert code == 422 and "Say why it is opened again" in html and stage(hub, job) == "done"
    code, _ = call(server, "POST", f"{at(hub, job)}/move", token(hub, "una"),
                   form={"to": "working", "_screen": "1", "assign:yard-job/work": "bo", "_comment": WHY})
    assert code in (200, 303) and stage(hub, job) == "working" and item(hub, job)["assignee"] == "bo"
    assert WHY in call(server, "GET", f"{at(hub, job)}?tab=history", token(hub, "una"))[1]
    # a move that is none asks for no reason
    other = a_job(hub)
    assert not [m for m in hub.transition_screen(una, other)["may"] if m["why"]]


def test_a_chat_is_told_to_say_why(yard):
    hub, una = yard, M(yard, "una")
    job = a_job(hub, "ask", "pass", "finish")
    rec = hub.read_record(una, job, raw=True)
    rt = hub.type_for(hub.record_type("Job"), rec)
    args = {"id": job, "version": rec["meta"]["versionId"], "to": "working", "assign": "Bo Zwicker"}
    with pytest.raises(Invalid, match="Say why it is opened again"):
        mcp_moves.move(hub, una, rt, job, rec, args, 1)
    after, lost = mcp_moves.move(hub, una, rt, job, rec, {**args, "comment": WHY}, 1)
    assert after["stage"] == "working" and lost == ""


# ----------------------------------------------------------------------------------------------------------------- taking it back
def test_whoever_sent_it_on_takes_it_back_until_the_next_person_has_acted(yard):
    hub, una, bo = yard, M(yard, "una"), M(yard, "bo")
    job = a_job(hub)
    assert hub.take_back_offer(una, job) is None                                    # nobody sent it here: it is new
    hub.engine.complete(una, item(hub, job)["id"], {"note": "The hatch"}, assign={"yard-job/check": "bo"})
    assert stage(hub, job) == "checking" and item(hub, job)["assignee"] == "bo"
    assert hub.take_back_offer(bo, job) is None
    offer = hub.take_back_offer(una, job)
    assert (offer["from"], offer["to"], offer["to_label"], offer["why"]) == ("checking", "asked", "Asked", None)
    with pytest.raises(Invalid, match="nothing to take back"):
        hub.take_back(bo, job)
    with pytest.raises(Conflict):
        hub.take_back(una, job, expected_version="1")
    was = hub.db.runs.find_one({"record": job, "status": "running", "workflow_id": "yard-job"})["id"]
    hub.take_back(una, job, "Wrong hatch")
    assert stage(hub, job) == "asked" and hub.engine.run(was)["status"] == "cancelled"
    mine = item(hub, job)
    assert mine["step_id"] == "ask-for" and mine["assignee"] == "una"
    ev = hub.db.events.find_one({"subject": job, "action": "record.transitioned", "data.taken_back": True})
    assert ev["actor"] == "una" and ev["data"]["comment"] == "Wrong hatch"
    assert hub.take_back_offer(una, job) is None                                    # and that is no sending on
    # sent on again, the next person takes it: from then on it is theirs to send back
    hub.engine.complete(una, mine["id"], {"note": "The fore hatch"}, assign={"yard-job/check": "bo"})
    hub.engine.claim(bo, item(hub, job)["id"])
    assert "has started on it" in hub.take_back_offer(una, job)["why"] and M(hub, "bo")["name"] in hub.take_back_offer(una, job)["why"]
    with pytest.raises(Invalid, match="ask them to send it back"):
        hub.take_back(una, job)
    assert stage(hub, job) == "checking"


def test_nobody_takes_back_what_is_finished_and_no_agent_does(yard):
    hub, una = yard, M(yard, "una")
    job = a_job(hub, "ask", "pass", "finish")
    assert hub.take_back_offer(una, job) is None
    other = a_job(hub, "ask")
    assert hub.take_back_offer(una, other) and hub.take_back_offer({**una, "kind": "agent"}, other) is None
    with pytest.raises(Denied):
        hub.take_back({**una, "status": "inactive"}, other)


def test_a_gate_on_the_way_back_is_asked_of_whoever_takes_it_back(tmp_path, monkeypatch):
    hub = a_yard(tmp_path, monkeypatch, job_flow([{"gate": "field-value", "field": "due", "is": "filled"}], on="back"))
    job = a_job(hub, "ask")
    assert "Due has to be filled in" in hub.take_back_offer(M(hub, "una"), job)["why"]
    with pytest.raises(Invalid, match="Due has to be filled in"):
        hub.take_back(M(hub, "una"), job)


def test_it_is_taken_back_on_its_page(hub, server):  # noqa: F811
    job = a_job(hub, "ask")
    una, bo = token(hub, "una"), token(hub, "bo")
    page = at(hub, job)
    back = f"{page}/take-back"
    assert back in call(server, "GET", page, una)[1] and back not in call(server, "GET", page, bo)[1]
    html = call(server, "GET", back, una)[1]
    assert "goes back to Asked" in html and 'name="_version"' in html
    assert "You did not send it where it is now" in call(server, "GET", back, bo)[1]
    assert call(server, "POST", back, bo, form={})[0] in (403, 422) and stage(hub, job) == "checking"
    code, _ = call(server, "POST", back, una, form={"comment": "Wrong hatch"})
    assert code in (200, 303) and stage(hub, job) == "asked"


# --------------------------------------------------------------------------------------------------------- what it sits under
REFIT = _kind("Refit", "Refit", key="RFT", owner=("Basin",), lifecycle=(["open", "over"], [("open", "over"), ("over", "open")], {"terminal": ["over"]}))
PART = _kind("Fitting", "Fitting", key="FIT", owner=("Refit",), lifecycle=(["todo", "done"], [("todo", "done"), ("done", "todo")], {"terminal": ["done"]}))
FOLLOWS = {"id": "refit-again", "title": "Open the refit again", "record": "Fitting", "trigger": {"event": "record.transitioned:Fitting",
           "when": "event.pulled_back == true"}, "start": {"label": "A fitting came back", "do": [
               {"id": "open-it", "title": "Open the refit again", "action": "record.update",
                "params": {"ref": "{{record.owned_by.reference}}", "set": {"status": "open"}}}]}}


@pytest.fixture
def refit(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    una, finn = hub.member("una"), hub.member("finn")
    for doc in (REFIT, PART):
        hub.approve(finn, "type", doc["id"], hub.propose("type", una, json.dumps(doc), "refits")["version"])
    top = make(hub, "Refit", "Winter refit", ids["Harbour"])
    parts = [make(hub, "Fitting", n, top) for n in ("Winch", "Rudder")]
    for r in (*parts, top):
        hub.move_record(una, r, "done" if r != top else "over")
    return hub, top, parts


def test_a_finished_record_says_what_under_it_was_pulled_back_and_stays_as_it_was(refit):
    hub, top, (winch, rudder) = refit
    una = hub.member("una")
    under = lambda: hub.pulled_back_under(una, hub.record_type("Refit"), hub.records.read(*top.split("/")))  # noqa: E731
    page = lambda: page_of(hub, "una", top)  # noqa: E731
    assert under() == [] and "was pulled back" not in page()
    hub.move_record(una, winch, "todo", comment=WHY)
    assert under() == [winch] and "1 item under it was pulled back" in page() and "Winch" in page()
    assert hub.records.read(*top.split("/"))["status"] == "over"
    hub.move_record(una, winch, "done")                                            # finished again: nothing to say
    assert under() == []


def test_its_workflow_may_listen_for_it_and_come_back_too(refit):
    hub, top, (winch, _) = refit
    una, finn = hub.member("una"), hub.member("finn")
    hub.approve_workflow(finn, FOLLOWS["id"], hub.propose_workflow(una, json.dumps(FOLLOWS), "refits follow")["version"])
    hub.move_record(una, winch, "todo", comment=WHY)
    assert hub.records.read(*top.split("/"))["status"] == "open"


def test_taking_back_is_pressed_on_the_page(yard):
    hub, una = yard, M(yard, "una")
    job = a_job(hub)
    assert "nothing to take back" in chat.refused(chat.do(hub, "una", "record.take_back", job), "invalid")
    hub.engine.complete(una, item(hub, job)["id"], {"note": "The hatch"}, assign={"yard-job/check": "bo"})
    out = chat.ok(chat.do(hub, "una", "record.take_back", job))
    assert out["done"] is False and out["link"] == f"/records/{job}/take-back" and stage(hub, job) == "checking"
    assert "nothing to take back" in chat.refused(chat.do(hub, "bo", "record.take_back", job), "invalid")
    other = a_job(hub)
    hub.engine.complete(una, item(hub, other)["id"], {"note": "The keel"}, assign={"yard-job/check": "bo"})
    hub.engine.claim(M(hub, "bo"), item(hub, other)["id"])
    assert "has started on it" in chat.refused(chat.do(hub, "una", "record.take_back", other), "invalid")
    with acting.acting_for(hub, una, "desk-model") as me, pytest.raises(Denied):
        hub.take_back(me, job)
    private(hub, job, ["bo"])
    assert chat.do(hub, "una", "record.take_back", job)["isError"]
