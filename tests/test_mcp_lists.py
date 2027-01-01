"""The list of tools a chat is given (#790): worked out once for those who ask at the same time, and anew for whoever asks after
something changed."""
import json
import threading
import time

import pytest

from conftest import M, dms_org, tree_org
from nova import acting, approved, mcp, permission_lines, specifications
from test_mcp import enable, rpc, server, token  # noqa: F401 - server: a fixture


def listed(server, tok, sid) -> set[str]:
    _, _, body = rpc(server, sid, tok, "tools/list")
    return {t["name"] for t in json.loads(body)["result"]["tools"]}


def test_a_change_of_a_person_s_groups_is_in_the_next_list(hub, server):
    dms_org(hub)
    enable(hub, "dms")
    tok = token(hub, "jo", ["dms"], on=False)
    before = listed(server, tok, "dms")
    assert "create_document" not in before
    hub.set_roles(M(hub, "rana"), "jo", M(hub, "jo")["roles"] + ["document-author"])
    assert "create_document" in listed(server, tok, "dms")


def test_a_change_of_a_specification_is_in_the_next_list(hub, server):
    tree_org(hub)
    enable(hub, "dms")
    tok = token(hub, "sam", ["dms"], on=False)
    def searched() -> str:   # the types a chat is told it may search (one general tool names them all)
        _, _, body = rpc(server, "dms", tok, "tools/list")
        return next((t["inputSchema"]["properties"]["type"]["description"] for t in json.loads(body)["result"]["tools"]
                     if t["name"] == "search_records"), "")
    assert "Controlled document (Document)" in searched()
    lines = specifications.says(hub, permission_lines.STANDARD)["lines"]
    nobody = [{**x, "view": [], "create": [], "edit": [], "move": [], "delete": [], "limit": []} if "Document" in x["types"] else x for x in lines]
    with hub._definitions_change():
        approved.put_again(hub, permission_lines.STANDARD, {"lines": nobody}, "Nobody sees documents")
    hub._request_forgets()
    assert "(Document)" not in searched()


def test_a_person_and_a_model_acting_for_them_are_each_given_their_own(hub):
    dms_org(hub)
    enable(hub, "dms")
    def ask(who):
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        return {t["name"] for t in mcp.handle(hub, "dms", who, msg)[0]["result"]["tools"]}
    person = ask(M(hub, "liam"))
    with acting.acting_for(hub, M(hub, "liam"), "desk chat") as held:
        assert ask(held) == {t["name"] for t in mcp.listed(mcp.tools(hub, "dms", held))}
    assert ask(M(hub, "liam")) == person


def test_those_who_ask_at_once_are_given_one_list_worked_out_after_they_asked():
    together, began, go, made, got = mcp._Together(), threading.Event(), threading.Event(), [], {}

    def work():
        made.append(len(made) + 1)
        if len(made) == 1:
            began.set()
            assert go.wait(10)
        return made[-1]

    def ask(name):
        got[name] = together.get("same", work)

    first = threading.Thread(target=ask, args=("first",))
    first.start()
    assert began.wait(10)
    later = [threading.Thread(target=ask, args=(n,)) for n in ("second", "third", "fourth")]
    for t in later:
        t.start()
    end = time.monotonic() + 10
    while together._asked["same"]["waiting"] < 4:
        assert time.monotonic() < end
        time.sleep(0.001)
    go.set()
    for t in (first, *later):
        t.join(10)
    assert got == {"first": 1, "second": 2, "third": 2, "fourth": 2}   # nobody is given what was begun before they asked
    assert not together._asked and together.get("same", work) == 3     # and nothing is kept


def test_one_whose_work_fails_leaves_the_next_to_work_it_out():
    together = mcp._Together()
    with pytest.raises(ZeroDivisionError):
        together.get("same", lambda: 1 / 0)
    assert together.get("same", lambda: "made") == "made" and not together._asked
