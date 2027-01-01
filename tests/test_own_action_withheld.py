"""What an organization's own action says of its run (its log, its traceback, its error, what it was given) is withheld from
someone who may not read a value it was given (#151). On a visit: the visit is in one access scheme, its reason in a narrower
one, which the front desk (jo) and the workshop manager (rana, a policy owner) do not read and the technician (amara, one
too) does. The sandbox here is the real one."""
import json
import urllib.parse

import pytest
from conftest import M, set_access
from test_own_actions import approved, in_force
from test_web import token

from nova import engine as engmod
from nova import mcp
from nova.visibility import Viewer
from nova.web.server import App

SECRET = "Zebrafinch"
ASKS = "you need access to Service record to see why"   # the scheme by its name, as a person reads it
LOOKS = """def run(input):
    given = [*input['record']['fields'].values(), input['params'].get('note'), input['record']['state']]
    why = ' '.join(x for x in given if x)
    print('saw ' + why)
    raise ValueError('cannot take ' + why)
"""
TELLS = LOOKS.replace("    raise ValueError('cannot take ' + why)\n", "    return {}\n")


def look_action(code=LOOKS, reads=("reason_text",)):
    return json.dumps({"id": "weigh", "title": "Weigh a visit", "record": "Visit", "reads": list(reads), "writes": {},
                       "params": [{"name": "note", "type": "text"}], "code": code})


def flow(params=None, action="own.weigh"):
    """A workflow about a visit that names no scheme (so whoever sees the visit sees its steps): a person's step, then, on
    the way to done, the action."""
    return json.dumps({
        "id": "own-weigh", "title": "Weigh it", "record": "Visit", "trigger": {}, "start": {"to": "looking"},
        "state": [{"id": "looking", "label": "Looking", "work": [
            {"id": "look", "title": "Look", "kind": "task", "fields": [{"name": "found", "type": "text"}]}]},
            {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "ok", "from": "looking", "to": "done", "label": "Go on", "do": [
            {"id": "weigh", "title": "Weigh", "action": action, "params": params or {}}]}]})


def a_visit(hub, status="finished"):
    """A visit that its own workflow does not walk (it is put in as it is), with a reason only a service reader sees."""
    customer = hub.records.search("Customer")[0]
    v = hub.records.create("Visit", {
        "status": status, "class": {"code": "AMB"}, "subject": {"reference": f"Customer/{customer['id']}"},
        "plannedStartDate": "2026-03-03T09:00", "participant": [{"individual": {"reference": "Practitioner/amara"}}],
        "reasonCode": [{"text": f"{SECRET} cough"}]})
    return f"Visit/{v['id']}"


def put_in_force(hub, source):
    in_force(hub, source)
    set_access(hub, "own-weigh", start=["workshop-front-desk"], exits={"ok": ["workshop-front-desk"]})


def begun(hub, status="finished"):
    """jo starts the work on a visit: the run, and its open item."""
    run = hub.engine.start(M(hub, "jo"), "own-weigh", record=a_visit(hub, status))
    item = hub.db.items.find_one({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})
    return run, item and item["id"]


def go(hub):
    """jo starts the work on a visit and does its step; the action runs on the way out. Returns the run."""
    run, item = begun(hub)
    hub.engine.complete(M(hub, "jo"), item, {"found": "nothing"})
    return hub.engine.run(run["id"])


def failed(hub, reads=("reason_text",), params=None):
    approved(hub, look_action(reads=reads))
    put_in_force(hub, flow(params))
    run = go(hub)
    assert run["steps"]["weigh"]["state"] == "failed" and SECRET in run["steps"]["weigh"]["error"]
    return run


def get(hub, who, path):
    code, _, body = App(hub, dev=False).respond("GET", path, {"authorization": f"Bearer {token(hub, who)}"}, b"")
    assert code == 200, (who, path, code, body[:300])
    return body.decode()


def event(hub, who, run, action):
    """The run's one event ``action`` about the action's step, as ``who`` is told of it."""
    (ev,) = [e for e in json.loads(get(hub, who, f"/api/runs/{run['id']}"))["events"]
             if e["action"] == action and e["subject"] == "step:weigh"]
    return ev["data"]


# ---------------------------------------------------------------------------------------------- the run and the track
@pytest.mark.parametrize("who", ["jo", "rana"])   # rana is a policy owner: no exception
def test_who_may_not_read_the_field_sees_that_it_failed_and_nothing_of_the_value(hub, who):
    run = failed(hub)
    seq = hub.db.events.find_one({"run_id": run["id"], "action": "step.failed"})["seq"]
    for path in (f"/api/runs/{run['id']}", f"/api/runs?record={run['record']}",
                 "/api/events", f"/api/events/{seq}/chain", *(["/track", f"/track/{seq}"] if who == "rana" else [])):
        page = get(hub, who, path)
        assert SECRET not in page and "to see why" in page, path
    st = json.loads(get(hub, who, f"/api/runs/{run['id']}"))["steps"]["weigh"]
    assert st["state"] == "failed" and st["error"] == ASKS
    assert "log" not in st and "traceback" not in st
    was = hub.db.events.find_one({"run_id": run["id"], "action": "step.failed"})["data"]
    assert SECRET in was["error"] and SECRET in was["log"] and SECRET in was["traceback"]      # what is stored is as it was
    assert event(hub, who, run, "step.failed") == {
        "step": "weigh", "action": "own.weigh", "action_version": 1, "code_sha256": was["code_sha256"],
        "error": ASKS, "hidden": "content needs access to: workshop-service"}


def test_who_may_read_the_field_sees_all_of_it(hub):
    run = failed(hub)
    st = json.loads(get(hub, "amara", f"/api/runs/{run['id']}"))["steps"]["weigh"]
    assert all(SECRET in st[k] for k in ("error", "log", "traceback"))
    ev = event(hub, "amara", run, "step.failed")
    assert all(SECRET in ev[k] for k in ("error", "log", "traceback")) and "hidden" not in ev


def test_one_that_ran_keeps_its_log_and_what_it_was_given(hub):
    approved(hub, look_action(TELLS, reads=[]))
    put_in_force(hub, flow({"note": "why: {{record.reasonCode}}"}))     # it reads nothing itself: the step gives it the value
    run = go(hub)
    assert run["steps"]["weigh"]["state"] == "done"
    ev = event(hub, "jo", run, "action.ran")
    assert "log" not in ev and "params" not in ev and "error" not in ev
    assert ev["writes"] == {"set": [], "create": [], "comment": False} and ev["action_version"] == 1 and ev["code_sha256"]
    assert ev["hidden"] == "content needs access to: workshop-service" and SECRET not in json.dumps(ev)
    ev = event(hub, "amara", run, "action.ran")
    assert SECRET in ev["log"] and SECRET in ev["params"]["note"] and "hidden" not in ev


def test_an_action_that_read_only_the_records_own_scheme_is_shown_as_it_was(hub):
    approved(hub, look_action(reads=["setting"]))
    put_in_force(hub, flow({"note": "{{record.class.code}}"}))
    run = go(hub)
    for who in ("jo", "amara"):
        ev = event(hub, who, run, "step.failed")
        assert ev["error"] == run["steps"]["weigh"]["error"] and "cannot take AMB" in ev["error"], who
        assert "saw AMB" in ev["log"] and "cannot take AMB" in ev["traceback"] and "hidden" not in ev, who
        assert json.loads(get(hub, who, f"/api/runs/{run['id']}"))["steps"]["weigh"]["log"] == ev["log"], who


def test_who_may_not_read_the_record_is_not_told_what_an_action_that_reads_nothing_more_says(hub):
    """The code is always told its record's state. Someone who may not read visits is still listed the work about one."""
    hub.add_member(M(hub, "rana"), {"id": "kim", "kind": "person", "name": "Kim Lee", "roles": []})
    approved(hub, look_action(reads=[]))
    put_in_force(hub, flow())
    run = go(hub)
    assert "cannot take finished" in run["steps"]["weigh"]["error"]
    for path in (f"/runs/{run['id']}", f"/api/runs/{run['id']}"):
        page = get(hub, "kim", path)
        assert "cannot take finished" not in page and "saw finished" not in page and "to see why" in page, path
    assert event(hub, "kim", run, "step.failed")["hidden"] == "content needs access to: workshop-visits"
    assert "cannot take finished" in event(hub, "jo", run, "step.failed")["error"]


def test_the_error_of_a_core_action_is_shown_as_it_was(hub, monkeypatch):
    def down(*_a, **_k):
        raise ValueError("the pager is down")
    monkeypatch.setitem(engmod.CORE_ACTIONS, "record.comment", down)
    put_in_force(hub, flow({"by": "jo", "body": "why: {{record.class.code}}"}, action="record.comment"))
    run = go(hub)
    assert json.loads(get(hub, "jo", f"/api/runs/{run['id']}"))["steps"]["weigh"]["error"] == "the pager is down"
    ev = event(hub, "jo", run, "step.failed")
    assert ev["error"] == "the pager is down" and "hidden" not in ev


def test_the_version_that_ran_says_what_was_read_not_the_one_in_force_now(hub):
    run = failed(hub)
    approved(hub, look_action(reads=[]), author="sam")              # the next version reads nothing of the reason
    assert hub.action("weigh")[1]["version"] == 2
    assert event(hub, "jo", run, "step.failed")["error"] == ASKS
    later = go(hub)                                                 # pinned to version 2: it is told only the visit's state
    ev = event(hub, "jo", later, "step.failed")
    assert ev["action_version"] == 2 and "cannot take finished" in ev["error"] and "hidden" not in ev


def test_a_run_with_no_pin_goes_by_the_version_its_events_name(hub):
    run = failed(hub)
    ctx = hub.db.runs.get(run["id"])["ctx"]
    ctx["run"].pop("actions")
    hub.db.runs.set(run["id"], {"ctx": ctx})
    assert SECRET in event(hub, "amara", run, "step.failed")["error"]
    assert event(hub, "jo", run, "step.failed")["hidden"] == "content needs access to: workshop-service"


def test_a_version_that_cannot_be_read_as_approved_is_withheld_from_everyone(hub):
    run = failed(hub)
    row = hub.db.action_versions.get("weigh@1")
    hub.db.action_versions.set("weigh@1", {"source": row["source"].replace("reason_text", "setting")})
    hub._sealed_ok.clear()
    for who in ("jo", "amara"):
        ev = event(hub, who, run, "step.failed")
        assert ev["error"].startswith("the reason isn't shown") and "log" not in ev, who
        assert ev["hidden"] == "content of an action whose version can't be read"
        assert SECRET not in get(hub, who, f"/api/runs/{run['id']}"), who


def test_a_workflow_version_that_cannot_be_read_withholds_the_actions_events(hub):
    run = failed(hub)
    hub.engine.retry(M(hub, "amara"), run["id"], "weigh", "once more")   # its event quotes the error and names no action
    hub.db.workflow_versions.update({"workflow_id": "own-weigh"}, {"$set": {"source": "{}"}})
    hub._sealed_ok.clear()
    evs = hub.db.events.find({"run_id": run["id"]})
    assert any(SECRET in json.dumps(e["data"]) for e in evs if e["action"] == "step.retried")
    assert Viewer(hub, M(hub, "jo")).workflow_of_run(run["id"]) is None
    assert SECRET not in json.dumps(Viewer(hub, M(hub, "jo")).events(evs))


def test_a_name_the_type_no_longer_has_counts_as_every_scheme_of_the_type(hub, monkeypatch):
    approved(hub, look_action(reads=["setting"]))
    put_in_force(hub, flow())
    run = go(hub)
    assert "hidden" not in event(hub, "jo", run, "step.failed")
    was = hub.record_type("Visit")

    class Changed:                                  # the type as it is after ``setting`` was taken off it
        def __getattr__(self, name):
            return getattr(was, name)

        def field(self, name):
            return None if name == "setting" else was.field(name)
    real = hub.record_type_for_reading
    monkeypatch.setattr(hub, "record_type_for_reading", lambda t: Changed() if t == "Visit" else real(t))
    jo, amara = ([e for e in Viewer(hub, M(hub, w)).events(hub.db.events.find({"run_id": run["id"]}))
                  if e["action"] == "step.failed"][0]["data"] for w in ("jo", "amara"))
    assert jo["error"] == ASKS and "cannot take AMB" in amara["error"]


def test_a_job_and_a_retry_say_nothing_of_the_value_either(hub):
    approved(hub, look_action(reads=[]))
    put_in_force(hub, flow({"note": "why: {{record.reasonCode}}"}))
    hub.jobs_async = True
    run = go(hub)
    job = hub.engine.job_start(run["id"], "weigh")
    assert SECRET in event(hub, "amara", run, "step.started")["params"]["note"]
    ev = event(hub, "jo", run, "step.started")
    assert "params" not in ev and ev["block"] == "own.weigh" and ev["block_version"] == 1
    hub.engine.job_finish(job, *hub.engine.job_call(job))
    hub.engine.retry(M(hub, "rana"), run["id"], "weigh", "once more")
    assert SECRET in event(hub, "amara", run, "step.retried")["error"]
    ev = event(hub, "jo", run, "step.retried")
    assert ev["error"] == ASKS and ev["reason"] == "once more"
    job = hub.engine.job_start(run["id"], "weigh")                  # its work is cancelled while it runs: its answer is late
    hub.engine.cancel(M(hub, "rana"), run["id"], "not wanted")
    hub.engine.job_finish(job, *hub.engine.job_call(job))
    assert SECRET in event(hub, "amara", run, "step.late")["error"]
    assert event(hub, "jo", run, "step.late")["error"] == ASKS
    assert SECRET not in get(hub, "jo", f"/api/runs/{run['id']}")


# ------------------------------------------------------------------------------------------- the history and the notice
def ran_of(hub, who, ref):
    """What the move along the edge ran, as the record's page and its history each tell ``who``: ``(line, step)``."""
    (move,) = [m for m in hub.record_activity(M(hub, who), ref) if m["edge"] == "ok"]
    (line,) = move["ran"]
    steps = [s for stage in hub.record_journey(M(hub, who), ref)["stages"] for m in stage["moves"] for s in m.get("steps") or []]
    (step,) = [s for s in steps if s["title"] == "Weigh"]
    return line, step


@pytest.mark.parametrize("who", ["jo", "rana"])
def test_the_history_says_that_it_failed_and_nothing_of_the_value(hub, who):
    ref = failed(hub)["record"]
    line, step = ran_of(hub, who, ref)
    assert line["state"] == step["status"] == "failed"
    assert line["error"] == step["error"] == ASKS
    assert SECRET not in json.dumps([hub.record_activity(M(hub, who), ref), hub.record_journey(M(hub, who), ref)], default=str)


def test_the_history_says_all_of_it_to_who_may_read_the_field(hub):
    line, step = ran_of(hub, "amara", failed(hub)["record"])
    assert line["error"] == step["error"] and f"cannot take {SECRET} cough" in line["error"]


def test_the_history_of_an_action_that_read_only_the_records_own_scheme_is_as_it_was(hub):
    approved(hub, look_action(reads=["setting"]))
    put_in_force(hub, flow())
    line, step = ran_of(hub, "jo", go(hub)["record"])
    assert line["error"] == step["error"] and "cannot take AMB" in line["error"]


def test_an_action_that_is_a_states_own_work_says_nothing_of_the_value_in_the_history(hub):
    approved(hub, look_action())
    doc = json.loads(flow())
    (edge,) = doc["edge"]
    act = {**edge.pop("do")[0], "kind": "automation"}
    doc["state"].insert(1, {"id": "weighing", "label": "Weighing", "work": [act]})
    doc["edge"] = [{**edge, "to": "weighing"}, {"id": "out", "from": "weighing", "to": "done", "label": "Weighed"}]
    put_in_force(hub, json.dumps(doc))
    ref = go(hub)["record"]
    for who, said in (("jo", ASKS), ("amara", f"cannot take {SECRET} cough")):
        (line,) = [x for st in hub.record_journey(M(hub, who), ref)["stages"] for x in st["lines"] if x.get("title") == "Weigh"]
        assert line["status"] == "failed" and said in line["error"], who


def notices(hub, run, manager="rana"):
    """The words of each notice of the run, by whom (or which group) it is for: as they read it, and as ``manager`` does what is for a group."""
    return {i.get("assignee") or i.get("role"): hub.engine.item_told(M(hub, i.get("assignee") or manager), i)["title"]
            for i in hub.db.items.find({"run_id": run["id"], "kind": "notice"})}


def test_the_notice_of_a_failure_says_where_the_reason_is_and_not_the_value(hub):
    run = failed(hub)
    told = notices(hub, run)
    said = ("Weigh failed: the reason is on the record's page. Waiting on it: Move to Done. Other steps go on. "
            "The record did not move.")
    assert told == {   # the group a failure goes to, and jo, who did the work before it
        "workshop-manager": f"{said} Fix the cause, then try it again from the record's page, where it shows as Stuck.",
        "jo": f'After your "Look": {said} A policy owner has been told and can try it again.'}
    assert SECRET not in json.dumps(hub.db.items.find({"run_id": run["id"]}), default=str)


def test_the_notice_says_nothing_of_a_value_the_step_gave_it_either(hub):
    assert all("the reason is on the record's page" in t for t in
               notices(hub, failed(hub, reads=(), params={"note": "why: {{record.reasonCode}}"})).values())


def test_the_notice_of_an_action_that_read_only_the_records_own_scheme_says_why(hub):
    approved(hub, look_action(reads=["setting"]))
    put_in_force(hub, flow())
    told = notices(hub, go(hub))
    assert set(told) == {"workshop-manager", "jo"} and all("cannot take AMB" in t for t in told.values())


def test_the_notice_of_a_core_actions_failure_says_why(hub, monkeypatch):
    def down(*_a, **_k):
        raise ValueError("the pager is down")
    monkeypatch.setitem(engmod.CORE_ACTIONS, "record.comment", down)
    put_in_force(hub, flow({"by": "jo", "body": "why: {{record.class.code}}"}, action="record.comment"))
    assert all("Weigh failed: the pager is down. " in t for t in notices(hub, go(hub)).values())


def test_the_notice_of_an_action_whose_version_cannot_be_read_does_not_quote_it(hub):
    approved(hub, look_action())
    put_in_force(hub, flow())
    run, item = begun(hub)
    row = hub.db.action_versions.get("weigh@1")
    hub.db.action_versions.set("weigh@1", {"source": row["source"].replace("saw", "read")})   # changed outside change control
    hub._sealed_ok.clear()
    hub.engine.complete(M(hub, "jo"), item, {"found": "nothing"})
    assert "not as it was approved" in hub.engine.run(run["id"])["steps"]["weigh"]["error"]
    assert all("the reason is on the record's page" in t for t in notices(hub, run).values())


# ------------------------------------------------------------------------------------------------- the record's page
def page_of(hub, who, path):
    """The page at ``path``, as ``who`` is shown it: a record's address sends them on to its key's."""
    code, hdr, body = App(hub, dev=False).respond("GET", path, {"authorization": f"Bearer {token(hub, who)}"}, b"")
    if code == 303:
        to = dict(hdr)["Location"].split("#")[0]
        return get(hub, who, to if "?" in to or "?" not in path else f"{to}?{path.split('?')[1]}")
    return body.decode()


@pytest.mark.parametrize("path", ["/records/{ref}", "/records/{ref}?tab=history"])
def test_the_records_page_shows_the_value_only_to_who_may_read_the_field(hub, path):
    path = path.format(ref=failed(hub)["record"])
    for who in ("jo", "rana"):
        page = page_of(hub, who, path)
        assert "Stuck: “Weigh” did not go through" in page and ASKS in page and SECRET not in page, who
    assert f"cannot take {SECRET} cough" in page_of(hub, "amara", path)


def test_a_card_of_open_work_shows_the_value_only_to_who_may_read_the_field(hub):
    """A visit's work is listed on its customer's page too, as a card that says where it stands."""
    ref = failed(hub)["record"]
    customer = hub.records.read(*ref.split("/"))["subject"]["reference"]
    for path in (f"/customers/{customer.split('/')[1]}", f"/records/{customer}"):
        page = page_of(hub, "jo", path)
        assert "Stopped" in page and ASKS in page and SECRET not in page, path
        assert f"cannot take {SECRET} cough" in page_of(hub, "amara", path), path


def unreadable_workflow(hub):
    hub.db.workflow_versions.update({"workflow_id": "own-weigh"}, {"$set": {"source": "{}"}})
    hub._sealed_ok.clear()


def test_a_run_whose_workflow_cannot_be_read_says_nothing_of_the_value_to_anyone(hub):
    run = failed(hub)
    unreadable_workflow(hub)
    for who in ("jo", "amara"):
        got = json.loads(get(hub, who, f"/api/runs/{run['id']}"))
        st = got["steps"]["weigh"]
        assert st["state"] == "failed" and st["error"].startswith("the reason isn't shown"), who
        assert "log" not in st and "traceback" not in st and st["action_version"] == 1 and SECRET not in json.dumps(got), who


def test_a_run_with_no_own_action_whose_workflow_cannot_be_read_says_its_error_to_who_reads_every_field(hub, monkeypatch):
    """Nothing says any more what the error was worked out from, so who may not read a field of the record is not told it."""
    def down(*_a, **_k):
        raise ValueError("the pager is down")
    monkeypatch.setitem(engmod.CORE_ACTIONS, "record.comment", down)
    put_in_force(hub, flow({"by": "jo", "body": "hello"}, action="record.comment"))
    run = go(hub)
    unreadable_workflow(hub)
    told = {who: json.loads(get(hub, who, f"/api/runs/{run['id']}"))["steps"]["weigh"]["error"] for who in ("amara", "jo")}
    assert told["amara"] == "the pager is down" and told["jo"].endswith(": not shown to you")


# --------------------------------------------------------------------------------- what the person who sets it going is told
def post(hub, who, path, data, kind="application/x-www-form-urlencoded"):
    body = json.dumps(data) if kind == "application/json" else urllib.parse.urlencode(data)
    code, hdr, out = App(hub, dev=False).respond(
        "POST", path, {"authorization": f"Bearer {token(hub, who)}", "content-type": kind}, body.encode())
    return code, dict(hdr).get("Location"), out.decode()


@pytest.mark.parametrize("how", ["api", "form", "mcp"])
def test_who_does_the_step_is_told_nothing_of_the_value_when_the_action_after_it_fails(hub, how):
    approved(hub, look_action())
    put_in_force(hub, flow())
    run, item = begun(hub)
    if how == "api":
        code, _, said = post(hub, "jo", f"/api/items/{item}/complete", {"output": {"found": "nothing"}}, "application/json")
        assert code == 200, said[:300]
    elif how == "form":
        code, to, said = post(hub, "jo", f"/items/{item}/complete", {"found": "nothing"})
        assert code == 303, said[:300]
        page = page_of(hub, "jo", to.split("#")[0])
        assert "Stuck: “Weigh” did not go through" in page
        said += page
    else:
        said = json.dumps(mcp.call_tool(hub, "core", M(hub, "jo"), "complete_item", {"item": item, "output": {"found": "nothing"}}),
                          default=str)
    assert SECRET in hub.engine.run(run["id"])["steps"]["weigh"]["error"] and SECRET not in said


def test_who_moves_the_record_is_told_nothing_of_the_value_when_the_action_after_it_fails(hub):
    """The work waits for the visit to be triaged; jo's move of the visit ends the wait, and the action runs."""
    approved(hub, look_action())
    doc = json.loads(flow())
    doc["state"][0]["work"] = [{"id": "look", "title": "Wait for triage", "kind": "wait", "until": "record.status == 'triaged'"}]
    in_force(hub, json.dumps(doc))
    set_access(hub, "own-weigh", start=["workshop-front-desk"])
    run, _ = begun(hub, "arrived")
    code, to, said = post(hub, "jo", f"/records/{run['record']}/move", {"to": "triaged"})
    assert code == 303, said[:300]
    page = page_of(hub, "jo", to.split("#")[0])
    assert SECRET in hub.engine.run(run["id"])["steps"]["weigh"]["error"]
    assert "Stuck: “Weigh” did not go through" in page and SECRET not in said + page
