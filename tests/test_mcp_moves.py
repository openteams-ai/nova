"""A record moved over MCP (#510, phase 4): the page's own moves with the page's checks. What a move still needs is listed, and
nothing changes; approving and signing are a person's, on the page; "destructive" is said only of what cannot be put right."""
import pytest

import mcp_yard as y
from mcp_yard import call, ok, refused
from nova import mcp

STATUS = {"name": "status", "label": "Status", "type": "choice"}
REFIT = {**y._type("Refit", "yardwork", [
    {**STATUS, "choices": ["planning", "checking", "done", "shelved"]}, {"name": "crew", "label": "Crew", "type": "reference", "target": ["Crew"], "required": True}],
    access={"scope": "crew"}), "lifecycle": {"field": "status", "initial": "planning", "abandoned": {"planning": "shelved", "checking": "shelved"}},
    "workflow": {"id": "refit", "when": "record.status == 'planning'"}}
REFIT_WORK = {
    "id": "refit", "title": "Refit", "record": "Refit", "summary": "A refit is planned, then checked.", "start": {"to": "planning"},
    "state": [{"id": "planning", "label": "Planning", "tone": "active", "work": [
        {"id": "plan", "title": "Plan the refit", "kind": "task", "fields": [
            {"name": "why", "label": "Why", "type": "string", "required": True, "outcomes": ["shelve"]},
            {"name": "days", "label": "Days", "type": "number", "required": True, "outcomes": ["send", "send-fast"]}]}]},
              {"id": "checking", "label": "Checking", "tone": "attention", "work": [
                  {"id": "check", "title": "Check the plan", "kind": "gate", "signer": "person", "meaning": "The plan is sound",
                   "not_by": ["plan"]}]},
              {"id": "done", "label": "Done", "tone": "done", "terminal": True},
              {"id": "shelved", "label": "Shelved", "tone": "ended", "terminal": True}],
    "edge": [{"id": "send", "label": "Send to be checked", "from": "planning", "to": "checking"},
             {"id": "send-fast", "label": "Send in a hurry", "from": "planning", "to": "checking"},
             {"id": "shelve", "label": "Shelve", "from": "planning", "to": "shelved"},
             {"id": "pass", "label": "Pass", "from": "checking", "to": "done"},
             {"id": "back", "label": "Back to planning", "from": "checking", "to": "planning"}]}
# moved by hand: a booking asks who for, and may be freed again; a slip once closed is closed for good
SLIP = {**y._type("Slip", "yardwork", [
    {**STATUS, "choices": ["free", "booked", "approved", "closed"]}, {"name": "booked_for", "label": "Booked for", "type": "member"},
    {"name": "note", "label": "Note", "type": "string"}]),
    "lifecycle": {"field": "status", "initial": "free", "transition": [
        {"from": ["free"], "to": "booked", "label": "Book", "asks": ["booked_for", "note"], "requires": ["booked_for"]},
        {"from": ["booked"], "to": "free", "label": "Free it"},
        {"from": ["booked"], "to": "approved", "label": "Approve"},
        {"from": ["free"], "to": "closed", "label": "Close"}]}}
BERTH = {**y._type("Berth", "yardwork", [{**STATUS, "choices": ["free", "booked"]}]),  # nothing here is for good
         "lifecycle": {"field": "status", "initial": "free", "transition": [
             {"from": ["free"], "to": "booked", "label": "Book"}, {"from": ["booked"], "to": "free", "label": "Free it"}]}}
PACK = y.overlay("moves", types=[REFIT, SLIP, BERTH], workflows=[REFIT_WORK])


def _build(hub):
    una, bo, olive = hub.member("una"), hub.member("bo"), hub.member("olive")
    crew = f"Crew/{hub.create_record(olive, 'Crew', {'what': 'Slip crew', 'people': ['bo', 'sarah', 'olive']})['id']}"
    return {"refit": f"Refit/{hub.create_record(bo, 'Refit', {'what': 'Kestrel refit', 'crew': {'reference': crew}})['id']}",
            "slip": f"Slip/{hub.create_record(una, 'Slip', {'what': 'North slip'})['id']}"}


@pytest.fixture
def hub_ids(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return y.yard("mcp_moves", PACK, _build)


def read(hub, ref):
    return hub.records.read(*ref.split("/", 1))


def move(hub, mid, ref, to, *, model=True, **args):
    t, rid = ref.split("/")
    version = args.pop("version", str(read(hub, ref)["meta"]["versionId"]))
    return call(hub, mid, f"move_{t.lower()}", {"id": rid, "version": version, "to": to, **args}, model=model)


def missing(res):
    refused(res, "missing")
    return res["structuredContent"]["missing"]


def tool(hub, mid, name):
    return next(t for t in mcp.tools(hub, y.ORG, hub.member(mid)) if t["name"] == name)


# ------------------------------------------------------------------------------------------ what is missing
def test_a_move_that_needs_a_person_and_a_field_says_which_and_changes_nothing(hub_ids):
    hub, ids = hub_ids
    before = read(hub, ids["refit"])
    res = move(hub, "bo", ids["refit"], "Send to be checked")
    days, who = missing(res)
    assert (days["argument"], days["field"], days["type"]) == ("answer", "days", "number")
    assert (who["argument"], who["work"]) == ("assign", "Check the plan")
    assert {p["name"] for p in who["people"]} == {"Sarah Martin", "Olive Ash"}  # its crew's, and not Bo, who planned it
    assert "Days (answer.days)" in res["content"][0]["text"] and "who does “Check the plan” (assign)" in res["content"][0]["text"]
    assert res["structuredContent"]["link"] == f"/records/{ids['refit']}"
    assert read(hub, ids["refit"]) == before


def test_given_what_was_missing_the_workflow_moves_it_and_the_person_has_the_work(hub_ids):
    hub, ids = hub_ids
    after = y.last_seq(hub)
    out = ok(move(hub, "bo", ids["refit"], "send", answer={"days": 3}, assign="Sarah"))  # one Sarah is a shipwright
    assert (out["state"], out["link"]) == ("checking", f"/records/{ids['refit']}")
    run = hub.db.runs.find_one({"record": ids["refit"]})
    assert (run["ctx"]["plan"]["days"], run["ctx"]["plan"]["outcome"]) == (3, "send")
    item = next(i for i in hub.db.items.find({"run_id": run["id"]}) if i["status"] == "open")
    assert (item["step_id"], item["assignee"]) == ("check", "sarah")
    called = next(e for e in y.events(hub, after) if e["action"] == "mcp.called")
    done = next(e for e in y.events(hub, after) if e["action"] == "item.completed")
    assert done["cause"] == called["seq"] and done["data"]["via"] == "model"


def test_two_moves_to_one_state_are_both_given_back(hub_ids):
    hub, ids = hub_ids
    res = move(hub, "bo", ids["refit"], "checking", answer={"days": 3}, assign="Sarah")
    refused(res, "which")
    assert [m["to"] for m in res["structuredContent"]["matches"][0]["matches"]] == ["Send to be checked", "Send in a hurry"]
    assert read(hub, ids["refit"])["status"] == "planning"


def test_who_is_given_the_work_is_who_the_page_offers(hub_ids):
    hub, ids = hub_ids
    text = refused(move(hub, "bo", ids["refit"], "send", answer={"days": 3}, assign="Bo"), "invalid")
    assert "may not do it" in text  # he planned it: said, as the page says it
    text = refused(move(hub, "bo", ids["refit"], "send", answer={"days": 3}, assign="Emilie"), "invalid")
    assert "Roy" not in text  # not on its crew: nobody here
    text = refused(move(hub, "bo", ids["refit"], "shelve", answer={"why": "no parts"}, assign="Sarah"), "invalid")
    assert "is given nothing" in text  # never taken in silence
    text = refused(move(hub, "bo", ids["refit"], "shelve", answer={"why": "no parts", "days": 3}), "invalid")
    assert "'days' is nothing “Shelve” asks for: it asks for why" in text
    assert ok(move(hub, "bo", ids["refit"], "shelve", answer={"why": "no parts"}))["state"] == "shelved"


def test_a_move_by_hand_asks_for_its_fields(hub_ids):
    hub, ids = hub_ids
    [row] = missing(move(hub, "una", ids["slip"], "booked", note="for June"))
    assert (row["argument"], row["label"]) == ("booked_for", "Booked for") and read(hub, ids["slip"])["status"] == "free"
    after = y.last_seq(hub)
    out = ok(move(hub, "una", ids["slip"], "booked", booked_for="Mel", note="for June", comment="asked by phone"))
    assert out["note"] == "“Book” keeps no comment, so yours was not kept"  # it asks for none: said, not dropped in silence
    rec = read(hub, ids["slip"])
    assert (rec["status"], rec["booked_for"], rec["note"]) == ("booked", "mel", "for June")
    evs = {e["action"]: e for e in y.events(hub, after)}
    assert evs["record.updated"]["cause"] == evs["mcp.called"]["seq"]


def test_a_state_there_is_no_way_to_says_where_there_is_one(hub_ids):
    hub, ids = hub_ids
    text = refused(move(hub, "una", ids["slip"], "Free it"), "invalid")
    assert "a slip that is free does not move to" in text and "“Book” (booked)" in text
    ok(move(hub, "una", ids["slip"], "Book", booked_for="Mel"))
    text = refused(move(hub, "una", ids["slip"], "closed"), "invalid")
    assert "you may choose “Free it” (free)" in text and "Approve" not in text  # a way on, but a person's on the page


def test_a_move_from_an_older_version_is_refused(hub_ids):
    hub, ids = hub_ids
    hub.update_record(hub.member("bo"), ids["refit"], {**{k: v for k, v in read(hub, ids["refit"]).items() if k != "meta"}, "what": "Kestrel"})
    text = refused(move(hub, "bo", ids["refit"], "shelve", version="1", answer={"why": "no parts"}), "invalid")
    assert "changed since version 1" in text and read(hub, ids["refit"])["status"] == "planning"


# ------------------------------------------------------------------------------------------ what stays a person's, on the page
@pytest.mark.parametrize("model", [False, True])
def test_a_decision_and_a_move_into_force_are_made_on_the_page(hub_ids, model):
    hub, ids = hub_ids
    ok(move(hub, "bo", ids["refit"], "send", answer={"days": 3}, assign="Sarah", model=model))
    for to in ("done", "Pass", "planning"):  # the pass, and the way back that is as much a decision
        res = move(hub, "sarah", ids["refit"], to, model=model)
        assert "is a person's to decide" in refused(res, "denied") and res["structuredContent"]["link"] == f"/records/{ids['refit']}"
    ok(move(hub, "una", ids["slip"], "booked", booked_for="Mel", model=model))
    res = move(hub, "una", ids["slip"], "approved", model=model)
    assert "on the record's page" in refused(res, "denied")
    assert (read(hub, ids["refit"])["status"], read(hub, ids["slip"])["status"]) == ("checking", "booked")
    assert "approved" not in tool(hub, "una", "move_slip")["inputSchema"]["properties"]["to"]["enum"]
    assert "done" not in tool(hub, "una", "move_refit")["inputSchema"]["properties"]["to"]["enum"]


def test_work_that_is_anothers_is_not_moved_by_a_chat(hub_ids):
    hub, ids = hub_ids
    item = next(i for i in hub.db.items.find({}) if i["step_id"] == "plan" and hub.engine.run(i["run_id"])["record"] == ids["refit"])
    hub.engine.claim(hub.member("sarah"), item["id"])
    assert "assigned to Sarah Martin" in refused(move(hub, "bo", ids["refit"], "shelve", answer={"why": "no parts"}), "denied")
    assert "Una Falk" not in refused(move(hub, "una", ids["refit"], "shelve", answer={"why": "no parts"}), "denied")


def test_a_task_for_a_person_alone_is_refused_to_a_chat_before_anything_is_asked(hub_ids):
    hub, ids = hub_ids
    item = next(i for i in hub.db.items.find({}) if i["step_id"] == "plan" and hub.engine.run(i["run_id"])["record"] == ids["refit"])
    hub.db.items.set(item["id"], {"persons_only": 1})
    res = move(hub, "bo", ids["refit"], "shelve")
    assert "only a person does this" in refused(res, "denied") and "missing" not in res["structuredContent"]
    assert missing(move(hub, "bo", ids["refit"], "shelve", model=False))[0]["field"] == "why"


# ------------------------------------------------------------------------------------------ several at once
def test_moves_are_part_of_a_plan_and_what_one_needs_undoes_it(hub_ids):
    hub, ids = hub_ids
    rid, slip = ids["refit"].split("/")[1], ids["slip"].split("/")[1]
    plan = [{"tool": "move_slip", "arguments": {"id": slip, "version": "1", "to": "booked", "booked_for": "me"}},
            {"tool": "update_slip", "arguments": {"id": "$1", "note": "for the refit"}},
            {"tool": "move_refit", "arguments": {"id": rid, "version": "1", "to": "send", "answer": {"days": 2}}}]
    res = call(hub, "bo", "change_several", {"changes": plan}, model=True)
    [row] = missing(res)
    assert (row["change"], row["argument"]) == (3, "assign") and read(hub, ids["slip"])["status"] == "free"
    plan[2]["arguments"]["assign"] = row["people"][0]["id"]
    ok(call(hub, "bo", "change_several", {"changes": plan}, model=True))
    assert (read(hub, ids["slip"])["note"], read(hub, ids["refit"])["status"]) == ("for the refit", "checking")


# ------------------------------------------------------------------------------------------ destructive
def test_destructive_is_only_what_cannot_be_put_right(hub_ids):
    hub, _ = hub_ids

    def hint(name):
        return tool(hub, "una", name)["annotations"]["destructiveHint"]
    assert [n for n in ("update_slip", "move_berth", "move_slip", "delete_slip") if hint(n)] == ["move_slip", "delete_slip"]
    says = tool(hub, "una", "move_slip")["description"]
    assert "Close: free -> closed (cannot be taken back)" in says and "Book: free -> booked (fields: booked_for, note)" in says
    assert says.count("cannot be taken back") == 1
