"""What gathers many records reads each one's states from the workflow it follows (#768): two spaces give documents two workflows,
and a list, a filter, a search, a board, a count and an export over both keep their states apart."""
import copy
import csv
import io
import json

import pytest

from conftest import M, item_for, set_access
from nova import data_request, export, mcp, query, query_help, state_keys, views
from nova.hub import Invalid
from nova.limits import SEE
from specs import WORKFLOWS, approve, draft, follows, held, space, again
from test_check_together import in_force
from test_limits import may_limit
from test_module_workflows import open_run
from test_workflow_states import GADGET, OWN, PLAIN, made, page, yard  # noqa: F401 (the fixture)

# the yard's workflow with a state called as one of the shipped workflow's is
SAME = copy.deepcopy(OWN)
SAME["state"][0].update(id="draft", label="Draft")
SAME["start"] = {"to": "draft"}
SAME["edge"] = json.loads(json.dumps(SAME["edge"]).replace('"being-done"', '"draft"'))


@pytest.fixture
def both(yard):  # noqa: F811
    """A yard document waiting, and two office drafts."""
    hub, there, office = yard
    one = made(hub, there)
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "yard-flow", one), "write"), {})
    return hub, there, office, one, [made(hub, office, "Office rota"), made(hub, office, "Office list")]


OURS = ("Gate rota", "Office rota", "Office list", "Winch")


def ours(hub, who: str = "rana") -> list[dict]:
    return [r for r in hub.search_records(M(hub, who), "Document", limit=None) if hub.title(r) in OURS]


def titles(hub, src: str, who: str = "rana") -> list[str]:
    return sorted(t for r in query.run(hub, M(hub, who), src).rows if (t := hub.title(r)) in OURS)


def test_a_query_names_a_state_of_one_workflow(both):
    hub = both[0]
    assert titles(hub, 'type = Document AND state = "Waiting for approval"') == ["Gate rota"]
    assert titles(hub, 'type = Document AND state = "yard-flow/waiting"') == ["Gate rota"]
    assert titles(hub, 'type = Document AND status = "Waiting for approval"') == ["Gate rota"]
    assert titles(hub, "type = Document AND state = draft") == ["Office list", "Office rota"]
    assert titles(hub, "state = draft") == ["Office list", "Office rota"]
    assert titles(hub, "type = Document AND state != draft") == ["Gate rota"]


def test_a_state_of_the_same_name_in_another_workflow_is_left_out(yard):  # noqa: F811
    hub, there, office = yard
    in_force(hub, ("workflow", SAME))
    made(hub, there)
    made(hub, office, "Office rota")
    assert titles(hub, "type = Document AND state = draft") == ["Office rota"]
    assert titles(hub, 'type = Document AND state = "yard-flow/draft"') == ["Gate rota"]
    rows = page(hub, "/records/Document?f.status=draft", "rana")
    rows = rows[rows.find("<table><tr><th>Key"):]
    assert "Office rota" in rows and "Gate rota" not in rows
    words = state_keys.of(hub, M(hub, "rana"), hub.record_type("Document")).words()
    assert words["draft"] != words["yard-flow/draft"] and words["yard-flow/draft"] == "Draft (Keep a yard note)"


def test_a_list_filters_and_offers_the_states_of_both(both):
    hub = both[0]
    states = views.list_states(hub, hub.record_type("Document"), M(hub, "rana"))
    assert "draft" in states and "yard-flow/waiting" in states
    rows = page(hub, "/records/Document?f.status=yard-flow/waiting", "rana")
    rows = rows[rows.find("<table><tr><th>Key"):]
    assert "Gate rota" in rows and "Office rota" not in rows
    listed = page(hub, "/records/Document", "rana")
    assert "Waiting for approval</option>" in listed


def test_a_board_has_a_column_for_each_workflow_s_state(both):
    hub = both[0]
    rt = hub.record_type("Document")
    rows = ours(hub)
    reach = views.card_states(hub, rt, rows)
    assert "draft" in reach and "yard-flow/waiting" in reach and "waiting" not in reach
    key = views.board_key(hub, M(hub, "rana"), {"type": "Document", "source": "records", "group_by": "status"}, rows)
    assert sorted(key(r) for r in rows) == ["draft", "draft", "yard-flow/waiting"]
    only = [r for r in rows if hub.title(r) == "Gate rota"]
    assert all(s.startswith("yard-flow/") for s in views.card_states(hub, rt, only))


def test_a_count_by_state_and_an_export_say_each_one_s_own(both):
    hub = both[0]
    [ask] = data_request.parse([{"query": "type = Document", "place": "everywhere", "by": "state", "totals": "count"}])
    [got] = data_request.run(hub, M(hub, "rana"), [ask], None)
    said = {r[got.columns[0].name]: r[got.columns[-1].name] for r in got.rows}
    drafts = len(query.run(hub, M(hub, "rana"), "type = Document AND state = draft").rows)
    assert said["Draft"] == drafts and said["Waiting for approval"] == 1 and "Waiting" not in said
    out = export.records_list(hub, M(hub, "rana"), "Document", "csv")
    lines = list(csv.reader(io.StringIO(out.body.decode("utf-8-sig"))))
    at = lines[0].index("Status")
    assert {x[0]: x[at] for x in lines[1:] if x[0] in OURS} == {"Gate rota": "yard-flow/waiting", "Office rota": "draft",
                                                             "Office list": "draft"}


def test_an_agent_s_tools_read_the_same(both):
    hub = both[0]
    tool = next(t for t in mcp.tools(hub, "dms", M(hub, "rana")) if t["name"] == "search_document")
    assert "yard-flow/waiting" in tool["inputSchema"]["properties"]["state"]["enum"]
    got = mcp.call_tool(hub, "dms", M(hub, "rana"), "search_document", {"state": "yard-flow/waiting"})["structuredContent"]["records"]
    assert [(r["title"], r["state"]) for r in got] == [("Gate rota", "yard-flow/waiting")]
    got = mcp.call_tool(hub, "dms", M(hub, "rana"), "search_document", {"state": "draft"})["structuredContent"]["records"]
    assert sorted(r["title"] for r in got if r["title"] in OURS) == ["Office list", "Office rota"]


@pytest.mark.usefixtures("at_a_page")
def test_who_may_open_one_space_is_told_nothing_of_the_other_s_workflow(both):
    hub, there = both[0], both[1]
    may_limit(hub, "Space", "document-controller")
    hub.set_limit(M(hub, "rana"), there, SEE, ["rana"])
    rt, me = hub.record_type("Document"), M(hub, "amara")
    assert not [s for s in views.list_states(hub, rt, me) if "/" in s]
    assert not [s for s in views.card_states(hub, rt, ours(hub, "amara")) if "/" in s]
    assert "Waiting for approval" not in query_help.state_words(hub, me, [rt])
    assert "Waiting for approval" not in page(hub, "/records/Document", "amara")
    for said in ("Waiting for approval", "yard-flow/waiting", "nothing-like-it"):
        with pytest.raises(query.QueryError, match="no state is called"):
            query.run(hub, me, f'type = Document AND state = "{said}"')
    [ask] = data_request.parse([{"query": "type = Document", "place": "everywhere", "by": "state", "totals": "count"}])
    [got] = data_request.run(hub, me, [ask], None)
    assert "Waiting for approval" not in [r["state"] for r in got.rows]
    tool = next(t for t in mcp.tools(hub, "dms", me) if t["name"] == "search_document")
    assert "yard-flow" not in json.dumps(tool["inputSchema"])


NOTICE = {"id": "Notice", "extends": "Page", "owner": ["Space"], "key": "NTC", "label": "Notice", "plural": "Notices", "scheme": "documents",
          "field": [{"name": "status", "type": "choice", "choices": ["draft", "review", "done"]}],
          "lifecycle": {"field": "status", "initial": "draft", "terminal": ["done"], "transition": [
              {"from": "draft", "to": "review", "by": "anyone", "label": "Send"},
              {"from": "review", "to": "done", "by": "anyone", "sign": "I approve this notice", "label": "Approve"}]},
          "signature": [{"meaning": "I approve this notice", "power": "policy_owner", "states": ["review"]}]}


def test_a_power_s_approval_is_waited_for_in_its_own_workflow_s_states_only(yard):  # noqa: F811
    hub, _, office = yard
    work = OWN["state"][0]["work"][0]
    looked = {"id": "notice-yard", "title": "Look at a notice", "record": "Notice", "summary": "A notice, looked at.",
              "start": {"to": "review"}, "state": [{"id": "review", "label": "Looked at", "work": [work]},
                                                   {"id": "filed", "label": "Filed", "terminal": True}],
              "edge": [{"id": "file", "from": "review", "to": "filed", "label": "File"}]}
    try:
        in_force(hub, ("type", NOTICE), ("workflow", looked))
    except Invalid as ex:
        raise AssertionError(ex.problems)
    set_access(hub, "notice-yard", exits={"file": ["document-controller"]})
    spec = approve(hub, draft(hub, WORKFLOWS, workflows=follows(Notice="notice-yard")))
    there = space(hub, "Dock", workflow_specification=spec)
    for where, title in ((there, "Yard notice"), (office, "Office notice")):
        hub.create_record(M(hub, "sam"), "Notice", {"title": title, "owned_by": {"reference": where}})
    mine = next(r for r in hub.search_records(M(hub, "sam"), "Notice", limit=None) if hub.title(r) == "Office notice")
    hub.move_record(M(hub, "sam"), f"Notice/{mine['id']}", "review")
    assert [w["what"] for w in hub.waiting_approvals(M(hub, "rana")) if "notice" in w["what"]] == ["The notice Office notice"]


def test_the_work_on_one_is_finished_where_its_own_workflow_says(both):
    hub, _, _, one, _ = both
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "yard-flow", one), "check"), "approve", "")
    assert held(hub, one)["status"] == "closed"
    assert titles(hub, "type = Document AND finished = true") == ["Gate rota"]
    assert titles(hub, 'type = Document AND state = "Closed"') == ["Gate rota"]


def test_a_type_with_no_states_is_searched_and_listed_by_its_workflow_s(yard):  # noqa: F811
    hub, there, _ = yard
    in_force(hub, ("type", GADGET), ("workflow", {**PLAIN, "id": "gadget-flow", "record": "Gadget"}),
             ("type", {**GADGET, "workflow": {"id": "gadget-flow"}}))
    set_access(hub, "gadget-flow", exits={"shut": ["document-controller"]})
    again(hub)
    hub.create_record(M(hub, "rana"), "Gadget", {"title": "Winch", "owned_by": {"reference": there}})
    assert titles(hub, "type = Gadget AND state = open") == ["Winch"]
    assert "Winch" in page(hub, "/records/Gadget", "rana")


def without_waiting() -> dict:
    """The yard's workflow as a new version has it: nothing waits for approval."""
    flow = copy.deepcopy(OWN)
    flow["state"] = [s for s in flow["state"] if s["id"] != "waiting"]
    flow["edge"] = [{"id": "send", "from": "being-done", "to": "closed", "label": "Close it"}]
    return flow


def test_one_in_a_state_a_new_version_dropped_is_still_listed_boarded_filtered_and_exported(both):
    hub = both[0]
    in_force(hub, ("workflow", without_waiting()))
    rt, me = hub.record_type("Document"), M(hub, "rana")
    rows = page(hub, "/records/Document?f.status=yard-flow/waiting", "rana")
    rows = rows[rows.find("<table><tr><th>Key"):]
    assert "Gate rota" in rows and "Waiting for approval" in rows and "Office rota" not in rows
    assert "yard-flow/waiting" in views.list_states(hub, rt, me)
    assert titles(hub, 'type = Document AND state = "Waiting for approval"') == ["Gate rota"]
    cards = ours(hub)
    reach = views.card_states(hub, rt, cards)
    key = views.board_key(hub, me, {"type": "Document", "source": "records", "group_by": "status"}, cards)
    assert "yard-flow/waiting" in reach and sorted(key(r) for r in cards) == ["draft", "draft", "yard-flow/waiting"]
    assert state_keys.of(hub, me, rt).words()["yard-flow/waiting"] == "Waiting for approval"
    lines = list(csv.reader(io.StringIO(export.records_list(hub, me, "Document", "csv").body.decode("utf-8-sig"))))
    at = lines[0].index("Status")
    assert {x[0]: x[at] for x in lines[1:] if x[0] in OURS}["Gate rota"] == "yard-flow/waiting"


def test_one_left_in_a_state_where_the_work_was_finished_is_still_finished(both):
    hub, _, _, one, _ = both
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "yard-flow", one), "check"), "approve", "")
    flow = copy.deepcopy(OWN)
    flow["state"][2] = {"id": "shut", "label": "Shut", "in_force": True, "terminal": True, "tone": "done"}
    flow["edge"][1]["to"] = "shut"
    in_force(hub, ("workflow", flow))
    assert titles(hub, "type = Document AND finished = true") == ["Gate rota"]
    assert titles(hub, 'type = Document AND state = "Closed"') == ["Gate rota"]
