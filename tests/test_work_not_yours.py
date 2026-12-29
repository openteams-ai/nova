"""Work that is not yours to open answers as work that never was: every address and every tool that takes an item's id asks
``Engine.item_for`` before it says anything (``App._dispatch``, ``mcp._answer``), so whoever an item is not for is answered in the same
words, with the same code, as for an id nobody ever had. Walked on the workshop (tests/packs/workshop)."""

import json
import re

import pytest

from conftest import M, item_for, run_of
from nova import mcp
from nova.agents.runner import HttpClient, Refused
from nova.web.server import App
from test_journey import _visit
from test_web import call, server, token  # noqa: F401 - server is a fixture

NEVER = "item-0123456789abcdef0123"
WORDS = "there is no such item, or it is not yours to open"


STATES = {   # the work in each state it can be in, for whoever it is not for
    "open": {}, "taken": {"status": "claimed", "claimed_by": "noor"}, "done": {"status": "done"}, "cancelled": {"status": "cancelled"},
    "a notice": {"kind": "notice", "assignee": "noor", "role": None}}


@pytest.fixture
def hidden(hub, worked):
    """``(id, put)``: work that Jo, of the front desk, may not open (a decision on a customer's reading), and what puts it in one of ``STATES``."""
    iid = item_for(hub, run_of(hub, "workshop-reading-review"), "review")
    was = hub.db.items.get(iid)
    first = {k: was.get(k) for state in STATES.values() for k in state}
    yield iid, lambda name: hub.db.items.set(iid, {**first, **STATES[name]})
    hub.db.items.set(iid, first)


def _addresses(hub):
    """Every address that takes an item's id, one for each of its verbs: ``(method, path with {})``."""
    out = []
    for method, rx, _, auth in App(hub).routes:
        if not re.search(r"/items/(\(|\[)", rx.pattern):
            continue
        assert auth and "(?P<iid>" in rx.pattern, f"{rx.pattern}: name the item's id iid, so that who it is for is asked"
        path = re.sub(r"\(\?P<iid>[^)]*\)", "{}", rx.pattern).strip("^$").removesuffix("/?")
        verbs = re.search(r"\(\?P<verb>([^)]*)\)", path)
        out += [(method, path.replace(verbs[0], v)) for v in verbs[1].split("|")] if verbs else [(method, path)]
    return [*out, ("POST", "/board/move")]


def _told(hub, server, who, method, path, iid):  # noqa: F811
    body = {"json": {"body": {}}, "form": {"form": {"to": "prog", "item": iid} if path == "/board/move" else {"note": "x"}}}
    kind = {} if method == "GET" else body["json" if path.startswith("/api/") else "form"]
    code, page = call(server, method, path.format(iid), token(hub, who), **kind)
    return code, page.replace(iid, "THE-ITEM")


def test_every_address_of_an_item_answers_whoever_it_is_not_for_as_for_an_id_that_never_was(hub, hidden, server):  # noqa: F811
    (iid, put), addresses = hidden, _addresses(hub)
    assert len(addresses) > 25 and ("POST", "/items/{}/claim") in addresses and ("POST", "/api/items/{}/release") in addresses
    never = {at: _told(hub, server, "jo", *at, NEVER) for at in addresses}
    for at, (code, page) in never.items():
        assert code == 404 and WORDS in page.lower(), (at, page)
    for state in STATES:
        put(state)
        before = hub.db.items.get(iid)
        for at in addresses:
            assert _told(hub, server, "jo", *at, iid) == never[at], (at, state)
        assert hub.db.items.get(iid) == before


def test_every_tool_that_takes_an_items_id_answers_the_same_way(hub, hidden):
    iid, put = hidden
    for who in ("jo", "scheduling-agent"):
        member, asked = M(hub, who), 0
        for tool in mcp.tools(hub, "core", member):
            props = tool["inputSchema"].get("properties", {})
            if not any(k == "item" or "item's id" in str(p.get("description")) for k, p in props.items()):
                continue
            assert props["item"] == mcp.ITEM_ID, f"{tool['name']}: say the item's id with ITEM_ID, so that who it is for is asked"
            more = {k: {"string": "x", "object": {}}[props[k]["type"]] for k in tool["inputSchema"].get("required", []) if k != "item"}

            def told(i):
                return json.dumps(mcp.call_tool(hub, "core", member, tool["name"], {"item": i, **more}), default=str).replace(i, "THE-ITEM")
            never = told(NEVER)
            assert WORDS in never and '"isError": true' in never, (who, tool["name"], never)
            for state in STATES:
                put(state)
                assert told(iid) == never, (who, tool["name"], state)
            asked += 1
        assert asked >= 4, who


def test_the_queue_lists_the_open_work_that_is_theirs_to_open_or_to_take(hub, worked, server):  # noqa: F811
    rows = [hub.engine.item(r["id"]) for r in hub.db.items.find({"status": {"$in": ["open", "claimed"]}})]
    kept = 0
    for who in ("jo", "noor", "rana", "scheduling-agent", "service-admin-agent"):
        me, eng = M(hub, who), hub.engine
        listed = {i["id"] for i in json.loads(call(server, "GET", "/api/queue", token(hub, who))[1])["items"]}
        for item in rows:
            opens = WORDS not in call(server, "GET", f"/api/items/{item['id']}/context", token(hub, who))[1]
            assert (item["id"] in listed) == opens, (who, item["id"])
            assert item["id"] in listed or not eng.eligibility(me, item)[0], (who, item["id"])
            kept += item["id"] not in listed
        assert {i["id"] for i in eng.inbox(me)} <= listed, who   # nothing they may take is missing
    assert kept > 3


def test_whoever_may_open_it_or_take_it_is_answered_as_before(hub, worked, server):  # noqa: F811
    iid = item_for(hub, run_of(hub, "workshop-reading-review"), "review")
    assert call(server, "GET", f"/api/items/{iid}/context", token(hub, "amara"))[0] == 200
    assert call(server, "POST", f"/items/{iid}/claim", token(hub, "amara"), form={})[0] == 303
    code, page = call(server, "POST", f"/items/{iid}/release", token(hub, "noor"), form={})   # hers to see, and not hers to take
    assert code == 403 and "only whoever is working on an item gives it back" in page.lower()
    code, page = call(server, "POST", f"/items/{NEVER}/claim", token(hub, "amara"), form={})   # a policy owner, of an id that never was
    assert code == 404 and WORDS in page.lower()


def test_a_policy_owner_hands_on_work_of_another_group_only_where_they_may_open_its_record(hub, worked, server):  # noqa: F811
    rana = token(hub, "rana")
    visit = item_for(hub, _visit(hub, upto="reading")[0], "triage")   # its record is hers to open; the step is not
    assert call(server, "GET", f"/items/{visit}", rana)[0] == 404
    code, page = call(server, "GET", f"/items/{visit}/take-over", rana)
    assert code == 200 and "Give it to someone else" in page
    form = {"to": "noor", "pick": "1", "note": "You know this customer."}
    assert call(server, "POST", f"/items/{visit}/take-over", rana, form=form)[0] == 303
    assert hub.engine.item(visit)["assignee"] == "noor"
    reading = item_for(hub, run_of(hub, "workshop-reading-review"), "review")   # neither is
    for method, more in (("GET", {}), ("POST", {"form": {**form, "to": "amara"}})):
        code, page = call(server, method, f"/items/{reading}/take-over", rana, **more)
        assert code == 404 and WORDS in page.lower(), method
    assert hub.engine.item(reading)["assignee"] is None


def test_an_agents_worker_takes_it_as_a_refusal(hub, worked, server):  # noqa: F811
    client = HttpClient(server, token(hub, "scheduling-agent"))
    with pytest.raises(Refused, match=WORDS):
        client.claim(item_for(hub, run_of(hub, "workshop-reading-review"), "review"))
