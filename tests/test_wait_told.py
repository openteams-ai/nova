"""What a piece of work waits for is told step by step: each step by its title to whoever may see it, and as "a step you may not see" to
anybody else, on every page, list, tool, refusal and notice that says it. On a visit's work, whose check in the workshop reads the service
records: the technicians (amara, liam) read those; the front desk (jo) and the workshop's manager (rana) do not, so what the workflow does
for itself is not named to them."""
import html
import json
import re

import pytest
from conftest import M, set_access
from test_linked_for_each import CRATE, PARCEL, WAIT_ALL
from test_own_action_withheld import a_visit, notices
from test_own_actions import in_force
from test_start_makes import DAY, FLOW, HOW, day, runs  # noqa: F401
from test_web import token

from nova import mcp, views
from nova.web.server import App

TITLE, HIDDEN = "Weigh the crate", "a step you may not see"
WORDS = {"waiting": "waiting: {}", "failed": "stopped: {} failed", "running": "under way: {}", "queued": "in the queue: {}"}
SHUT = ("jo", "rana")      # rana is a policy owner: no exception
OPEN = ("amara", "liam")


def weigh(engine, run, step, params, actor):
    raise ValueError("the scale is out")


@pytest.fixture
def stopped(hub):
    """The run of a visit's work that stopped at its own weighing, once jo has looked."""
    hub.pack.actions["test.weigh"] = weigh
    in_force(hub, json.dumps({
        "id": "own-weigh", "title": "Weigh it", "record": "Visit", "trigger": {}, "start": {"to": "looking"},
        "state": [
            {"id": "looking", "label": "Looking", "work": [{"id": "look", "title": "Look", "kind": "task", "fields": [{"name": "found", "type": "text"}]}]},
            {"id": "checking", "label": "Checking", "work": [{"id": "check", "title": "Check it", "kind": "task", "context": ["record:workshop-service"],
                                                              "fields": [{"name": "right", "type": "text"}]}]},
            {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "ok", "from": "looking", "to": "checking", "label": "Go on", "do": [{"id": "weigh", "title": TITLE, "action": "test.weigh"}]},
                 {"id": "out", "from": "checking", "to": "done", "label": "Finish"}]}))
    set_access(hub, "own-weigh", start=["workshop-front-desk"], exits={"ok": ["workshop-front-desk"], "out": ["workshop-technician"]})
    run = hub.engine.start(M(hub, "jo"), "own-weigh", record=a_visit(hub))
    item = hub.db.items.find_one({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})
    hub.engine.complete(M(hub, "jo"), item["id"], {"found": "nothing"})
    run = hub.engine.run(run["id"])
    assert run["steps"]["weigh"]["state"] == "failed"
    return hub, run


def put(hub, run, **steps):
    """The run with these steps in these states, and its item as the engine then writes it."""
    row = hub.engine.run(run["id"])
    for sid, st in steps.items():
        row["steps"][sid] = st
    hub.engine._save(row)
    hub.engine._show_waiting(row, hub.workflow_of(row)[0], row["item"])
    return hub.engine.item(row["item"])


def answer(hub, who, method, path, body=None):
    app = App(hub, dev=False)
    for _ in range(3):
        code, head, got = app.respond(method, path, {"authorization": f"Bearer {token(hub, who)}", "content-type": "application/json"},
                                      json.dumps(body).encode() if body is not None else b"")
        if code != 303:
            break
        path = dict(head)["Location"]
    return code, got.decode()


def text(page):
    """A page's words, without its markup."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", page))).split())


def line(state, shown):
    return WORDS[state].format(TITLE if shown else HIDDEN)


# ------------------------------------------------------------------------------------------------ the line itself
@pytest.mark.parametrize("state", WORDS)
def test_each_word_names_the_step_only_to_who_may_see_it(stopped, state):
    hub, run = stopped
    item = put(hub, run, weigh={"state": state})
    assert item["waiting"] == line(state, True) and item["waiting_steps"] == [["weigh", state, line(state, True)]]
    for who in (*SHUT, *OPEN):
        given = hub.engine.item_given(M(hub, who), item)
        assert given["waiting"] == line(state, who in OPEN), who
        assert (TITLE in json.dumps([given["waiting"], given["waiting_steps"], given["step_title"], hub.engine.what(given)])) == (who in OPEN), who
        assert hub.engine.item_given(M(hub, who), given)["waiting"] == given["waiting"]          # given twice, told the same
        assert hub.engine.eligibility(M(hub, who), item) == (False, line(state, who in OPEN)), who


def test_a_waits_time_and_a_count_go_with_the_step_they_are_of(stopped):
    hub, run = stopped
    item = put(hub, run, weigh={"state": "waiting", "wake_at": "2026-03-04T15:00:00+00:00"})
    assert item["waiting"].startswith("waiting until ") and hub.engine.item_given(M(hub, "liam"), item)["waiting"] == item["waiting"]
    assert hub.engine.item_given(M(hub, "jo"), item)["waiting"] == f"waiting: {HIDDEN}"
    counted = {**item, "step_id": "", "step_title": "", "waiting": "Check it: 1 of 3 done", "waiting_steps": [["check", "active", "Check it: 1 of 3 done"]]}
    assert hub.engine.wait_given(M(hub, "liam"), counted) == counted
    assert hub.engine.wait_given(M(hub, "jo"), counted)["waiting"] == f"under way: {HIDDEN}"


def test_what_a_member_may_see_stays_named_and_several_they_may_not_are_said_once(stopped):
    hub, run = stopped
    wf = hub.workflow_of(run)[0]
    move = next(s for s in wf.steps if s.kind == "automation" and s.state == "checking")
    item = put(hub, run, look={"state": "waiting"}, weigh={"state": "failed"}, **{move.id: {"state": "failed"}})
    assert set(item["waiting"].split("; ")) == {"waiting: Look", f"stopped: {TITLE} failed", f"stopped: {move.title} failed"}
    given = hub.engine.item_given(M(hub, "jo"), item)
    assert given["waiting"] == f"waiting: Look; stopped: {HIDDEN} failed" and given["step_title"] == "Look"
    assert given["waiting_steps"] == [["look", "waiting", "waiting: Look"], ["", "failed", f"stopped: {HIDDEN} failed"]]


def test_a_line_kept_without_its_steps_is_told_by_the_run_as_it_is(stopped):
    hub, run = stopped
    hub.db.items.update({"_id": run["item"]}, {"$unset": {"waiting_steps": ""}})
    item = hub.engine.item(run["item"])
    assert "waiting_steps" not in item
    assert hub.engine.item_given(M(hub, "liam"), item)["waiting"] == line("failed", True)
    assert hub.engine.item_given(M(hub, "jo"), item)["waiting"] == line("failed", False)


def test_an_agent_is_told_as_it_is_of_steps_that_are_not_its_work(stopped):
    hub, run = stopped
    agent = next(m for m in hub.members("agent") if m["status"] == "active")
    assert hub.engine.item_given(agent, hub.engine.item(run["item"]))["waiting"] == line("failed", False)


# ------------------------------------------------------------------------------------------------ who tells it
@pytest.mark.parametrize("state", WORDS)
def test_the_pages_of_the_record_and_the_board(stopped, state):
    hub, run = stopped
    put(hub, run, weigh={"state": state})
    for who in (*SHUT, *OPEN):
        for path in (f"/records/{run['record']}", f"/records/{run['record']}?tab=work", "/board"):
            code, page = answer(hub, who, "GET", path)
            said = text(page)
            assert code == 200 and (TITLE in said) == (who in OPEN), (who, path)
            if who in SHUT and not (path == "/board" and state == "waiting"):   # (work at a wait they may not see is not on their board)
                assert HIDDEN in said.replace("A step", "a step"), (who, path)


@pytest.mark.parametrize("state", WORDS)
def test_the_works_own_page(day, state):  # noqa: F811
    narrow = FLOW.replace('id = "piece"\n', 'id = "piece"\ncontext = ["record:workshop-service"]\n')
    day.approve_workflow(M(day, "amara"), "pieces-flow", day.propose_workflow(M(day, "rana"), narrow, "narrower")["version"])
    HOW["fails"] = True
    day.engine.tick(DAY)
    (run,) = runs(day)
    put(day, run, open={"state": state})
    for who in (*SHUT, *OPEN):
        for path in (f"/runs/{run['id']}", f"/items/{run['item']}"):
            code, page = answer(day, who, "GET", path)
            said = text(page)
            assert code == 200 or code == 404 and state == "waiting" and who in SHUT and path.startswith("/items"), (who, path, code)
            assert ("Open the day's writeup" in said) == (who in OPEN), (who, path)


def test_the_api_the_tools_and_a_view(stopped):
    hub, run = stopped
    wait = {"kind": "table", "source": "items", "status": ["waiting"], "where": None, "workflow": None, "type": None, "role": None}
    for who in (*SHUT, *OPEN):
        want = line("failed", who in OPEN)
        code, said = answer(hub, who, "POST", f"/api/items/{run['item']}/claim", {})
        assert 400 <= code < 500 and want in json.loads(said)["error"], (who, said)
        code, said = answer(hub, who, "GET", f"/api/items/{run['item']}/context")
        assert code == 403 and want in json.loads(said)["error"], (who, said)
        told = mcp.call_tool(hub, "core", M(hub, who), "claim_item", {"item": run["item"]})
        assert told["isError"] and want in told["content"][0]["text"], (who, told)
        (row,) = [r for r in views.rows_for(hub, M(hub, who), wait)[0] if r["run_id"] == run["id"]]
        assert row["waiting"] == want, who


def test_what_whoever_did_the_step_before_is_handed_back(hub, stopped):
    hub, run = stopped
    again = hub.engine.start(M(hub, "jo"), "own-weigh", record=a_visit(hub))
    item = hub.db.items.find_one({"run_id": again["id"], "status": {"$in": ["open", "claimed"]}})
    code, said = answer(hub, "jo", "POST", f"/api/items/{item['id']}/complete", {"output": {"found": "nothing"}})
    assert code == 200 and json.loads(said)["waiting"] == line("failed", False)


# ------------------------------------------------------------------------------------------------ notices
FIX = " Fix the cause, then try it again from the record's page, where it shows as Stuck."


def test_a_notice_of_a_failure_names_a_step_to_who_may_see_it(stopped):
    hub, run = stopped
    rest = f" failed. Waiting on it: {HIDDEN}. Other steps go on. The record did not move."
    assert notices(hub, run) == {"workshop-manager": f"A step you may not see{rest}{FIX}",
                                 "jo": f'After your "Look": {HIDDEN}{rest} A policy owner has been told and can try it again.'}


def managers(hub, *who):
    """Only these hold the workshop manager's group, which a failure goes to."""
    was = [t for t in hub.authz.read(obj="group:workshop-manager", relation="member")]
    hub.authz.write([("group:workshop-manager", "member", f"member:{w}") for w in who if ("group:workshop-manager", "member", f"member:{w}") not in was])
    hub.authz.delete([t for t in was if t[2].split(":")[1] not in who])


def told(hub, run, act, *who):
    """The words of the notice for that group once ``act`` is done, as each of ``who`` reads it."""
    managers(hub, *who)
    hub.db.items.delete({"run_id": run["id"], "kind": "notice"})
    act()
    assert hub.db.items.count({"run_id": run["id"], "kind": "notice", "role": "workshop-manager"}) == 1
    return [notices(hub, run, m)["workshop-manager"] for m in who]


def test_one_for_a_group_names_it_to_each_of_them_who_may_see_it(stopped):
    hub, run = stopped

    def failing():
        hub.engine._failed(run, hub.workflow_of(run)[0].step("weigh"), ValueError("the scale is out"), 1)
    amara, rana = told(hub, run, failing, "amara", "rana")
    assert amara.startswith(f"{TITLE} failed: the scale is out. Waiting on it: Check it; Move to Checking; Move to Done. Other")
    assert rana.startswith(f"A step you may not see failed. Waiting on it: {HIDDEN}. Other")


def test_so_do_those_of_a_wait_that_failed_and_of_a_move_that_was_refused(stopped, monkeypatch):
    hub, run = stopped
    wf = hub.workflow_of(run)[0]
    move = next(s for s in wf.steps if s.kind == "automation" and s.state == "checking")

    def broken(*_):
        raise ValueError("no such day")
    monkeypatch.setattr(type(hub.engine), "_check_wait", broken)
    monkeypatch.setattr(type(hub.engine), "_move_record", broken)

    def wait():
        hub.engine._wait_over(hub.engine.run(run["id"]), wf.step("weigh"), 1)

    def moving():
        row = hub.engine.run(run["id"])
        hub.engine._moves_due({**row, "steps": {**row["steps"], move.id: {"state": "done"}}}, wf, 1)
    assert told(hub, run, wait, "rana", "amara") == ["A step you may not see failed", f"{TITLE} failed: no such day"]
    assert told(hub, run, moving, "rana", "amara") == ["A step you may not see: the record did not move to 'checking'",
                                                       f"{move.title}: the record did not move to 'checking': no such day"]


# ------------------------------------------------------------------------------------------------ a wait over several records
def test_the_records_of_a_wait_are_told_to_who_may_see_it_and_the_work_on_each_to_who_may_see_that(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    for src, tid in ((CRATE, "Crate"), (PARCEL, "Parcel")):
        hub.approve(amara, "type", tid, hub.propose("type", rana, src.replace("workshop-service", "workshop-visits"))["version"])
    crate = f"Crate/{hub.create_record(amara, 'Crate', {'name': 'C'})['id']}"
    parcel = f"Parcel/{hub.create_record(amara, 'Parcel', {'name': 'P', 'crate': {'reference': crate}})['id']}"
    in_force(hub, json.dumps({"id": "count-crate", "title": "Count a crate", "record": "Crate", "trigger": {}, "start": {"to": "counting"},
                              "state": [{"id": "counting", "work": [{"id": "count", "title": "Count the hinges", "kind": "task", "context": ["record:workshop-service"],
                                                                     "fields": [{"name": "right", "type": "text"}]}]}, {"id": "counted", "terminal": True}],
                              "edge": [{"id": "ok", "from": "counting", "to": "counted"}]}))
    set_access(hub, "count-crate", start=["workshop-technician"], exits={"ok": ["workshop-technician"]})
    hub.engine.start(amara, "count-crate", record=crate)

    def listed(more=""):
        """What the list of a wait for the parcel's crate says, by who reads it."""
        source = WAIT_ALL.replace('record = "Crate"', 'record = "Parcel"').replace("{{linked.Parcel.crate}}", "{{record.crate}}")
        source = source.replace("each_record.mark == 'checked'", "each_record.name == 'Sealed'").replace('kind = "wait"\n', f'kind = "wait"\n{more}')
        hub.approve_workflow(amara, "wait-parcels", hub.propose_workflow(rana, source, "wait")["version"])
        if not more:   # (its next version keeps its lists)
            set_access(hub, "wait-parcels", start=["workshop-technician"])
        run = hub.engine.run(hub.engine.start(amara, "wait-parcels", record=parcel, allow_duplicate=True)["id"])
        step, app, out = hub.workflow_of(run)[0].step("all-marked"), App(hub, dev=False), {}
        for who in ("jo", "liam"):
            app._local.me = M(hub, who)   # whose page it is
            out[who] = text(app._wait_records_html(M(hub, who), run, step))
        return out
    said = listed()
    assert "CRT-1" in said["liam"] and "Count the hinges" in said["liam"]
    assert "CRT-1" in said["jo"] and HIDDEN in said["jo"] and "Count the hinges" not in said["jo"]
    said = listed('context = ["record:workshop-service"]\n')
    assert "CRT-1" in said["liam"] and said["jo"] == ""


# ------------------------------------------------------------------------------------------------ the steps before, and the parts
def test_the_steps_before_are_named_in_an_items_history_to_who_may_see_them(stopped):
    hub, run = stopped
    item = hub.engine.item(run["item"])
    assert [h["title"] for h in item["history"]] == ["Move to Looking", "Look", TITLE]
    hidden, look = {"title": HIDDEN}, item["history"][1]
    for who in SHUT:
        given = hub.engine.item_given(M(hub, who), item)
        assert given["history"] == [hidden, look, hidden] and hub.engine.item_given(M(hub, who), given)["history"] == given["history"], who
    for who in OPEN:
        assert hub.engine.item_given(M(hub, who), item)["history"] == item["history"], who
    agent = next(m for m in hub.members("agent") if m["status"] == "active")
    assert hub.engine.item_given(agent, item)["history"] == []                      # to an agent they are left out
    again = hub.engine.start(M(hub, "jo"), "own-weigh", record=a_visit(hub))
    mine = hub.db.items.find_one({"run_id": again["id"], "status": {"$in": ["open", "claimed"]}})
    (row,) = [i for i in json.loads(answer(hub, "jo", "GET", "/api/queue")[1])["items"] if i["id"] == mine["id"]]
    assert [h["title"] for h in row["history"]] == [HIDDEN, "Look"]
    done = json.loads(answer(hub, "jo", "POST", f"/api/items/{mine['id']}/complete", {"output": {"found": "nothing"}})[1])
    assert [h["title"] for h in done["history"]] == [HIDDEN, "Look", HIDDEN]
    page = text(App(hub, dev=False)._step_history(M(hub, "jo"), hub.workflow_of(run)[0], hub.engine.item_given(M(hub, "jo"), item)))
    assert page.count("A step you may not see") == 2 and "Look" in page and TITLE not in page


def test_the_parts_of_an_item_are_named_to_who_may_see_each(hub):
    in_force(hub, json.dumps({
        "id": "side-by-side", "title": "Both", "record": "Visit", "trigger": {}, "start": {"to": "looking"},
        "state": [{"id": "looking", "label": "Looking", "work": [
            {"id": "look", "title": "Look", "kind": "task", "fields": [{"name": "found", "type": "text"}]},
            {"id": "check", "title": "Check it", "kind": "task", "context": ["record:workshop-service"], "fields": [{"name": "right", "type": "text"}]}]},
            {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "ok", "from": "looking", "to": "done", "label": "Go on"}]}))
    set_access(hub, "side-by-side", start=["workshop-front-desk"], exits={"ok": ["workshop-front-desk", "workshop-technician"]})
    run = hub.engine.run(hub.engine.start(M(hub, "jo"), "side-by-side", record=a_visit(hub))["id"])
    item = hub.engine.item(run["item"])
    keys = {k["step_id"]: k["_id"] for k in hub.db.items.find({"_id": {"$in": item["children"]}})}
    app = App(hub, dev=False)
    parts = {who: app._item_family(M(hub, who), item, run) for who in ("jo", "liam")}
    assert all(w in text(parts["liam"]) for w in ("Look", "Check it")) and keys["check"] in parts["liam"]
    assert "Look" in text(parts["jo"]) and keys["look"] in parts["jo"] and "A step you may not see" in parts["jo"]
    assert "Check it" not in parts["jo"] and keys["check"] not in parts["jo"]
