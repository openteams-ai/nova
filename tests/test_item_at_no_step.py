"""A work item may be at no step of its workflow: a notice about the run as a whole, and the item of a run whose steps have
items of their own. Reading one answers as reading any other does, to whom it is for and to no one else."""
import json

import pytest
from conftest import M
from test_own_action_withheld import a_visit, flow, post, put_in_force
from test_web import token

from nova import mcp
from nova.hub import Denied
from nova.web.server import App


def begun(hub, beside=()):
    """The work on a visit that jo starts, with the tasks ``beside`` its first."""
    doc = json.loads(flow({"x": "1"}, action="context.set"))
    doc["state"][0]["work"] += beside
    put_in_force(hub, json.dumps(doc))
    return hub.engine.run(hub.engine.start(M(hub, "jo"), "own-weigh", record=a_visit(hub))["id"])


def read(hub, who, path):
    code, _, body = App(hub, dev=False).respond("GET", path, {"authorization": f"Bearer {token(hub, who)}"}, b"")
    return code, json.loads(body)


def test_a_notice_at_no_step_is_read_as_its_own_words(hub):
    (iid,) = hub.engine.alert(begun(hub), None, "Look at this", assignee="rana")
    code, ctx = read(hub, "rana", f"/api/items/{iid}/context")
    assert code == 200 and ctx["item"]["title"] == ctx["step"]["title"] == "Look at this" and ctx["step"]["kind"] == "notice"
    assert ctx["context"] == {} and ctx["fields"] == [] and ctx["draft"] is None and ctx["skill"] is None and ctx["seen"]
    code, pad = read(hub, "rana", f"/api/items/{iid}/scratch")
    assert code == 200 and pad["sections"] == []
    said = mcp.call_tool(hub, "core", M(hub, "rana"), "read_item", {"item": iid})
    assert not said.get("isError") and said["content"][0]["text"] == "Look at this (notice)"


def test_it_is_read_under_the_same_checks(hub):
    (iid,) = hub.engine.alert(begun(hub), None, "Look at this", assignee="rana")
    for who in ("jo", "amara"):                                       # it is rana's
        for what in ("context", "scratch"):
            code, said = read(hub, who, f"/api/items/{iid}/{what}")
            assert code == 403 and "context" not in said, (who, what)
        assert mcp.call_tool(hub, "core", M(hub, who), "read_item", {"item": iid})["isError"]
    agent = next(m for m in hub.members("agent") if m["status"] == "active")
    with pytest.raises(Denied):
        hub.engine.context(agent, iid)


@pytest.mark.parametrize("verb", ["claim", "complete", "decide", "release", "ask-again", "take-over", "sources", "internet",
                                  "scratch", "parts", "thinking", "model"])
def test_what_it_cannot_be_asked_is_refused_in_words(hub, verb):
    (iid,) = hub.engine.alert(begun(hub), None, "Look at this", assignee="rana")
    code, _, said = post(hub, "rana", f"/api/items/{iid}/{verb}", {}, "application/json")
    assert 400 <= code < 500 and json.loads(said)["error"], (verb, code, said[:200])


def test_the_item_of_a_run_whose_steps_have_their_own_is_refused_in_words(hub):
    run = begun(hub, [{"id": "ask", "title": "Ask", "kind": "task", "fields": [{"name": "said", "type": "text"}]}])
    item = hub.db.items.find_one({"run_id": run["id"], "step_id": ""})
    assert item["kind"] == "wait" and item["status"] == "waiting"
    code, said = read(hub, "jo", f"/api/items/{item['_id']}/context")
    assert code == 403 and "waiting on" in said["error"]
