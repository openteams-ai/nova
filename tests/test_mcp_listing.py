"""What a chat's list of tools leaves out, since its model is sent the list with every message (#790): the bounds a call is checked
against, and a title said twice. What is listed is shorter; what is refused is refused as before."""
import json

from nova import mcp
from conftest import M
from test_mcp import enable


def rpc(hub, method: str, params=None, sid: str = "organization") -> dict:
    msg = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return mcp.handle(hub, sid, M(hub, "jo"), msg)[0]["result"]


def refused(hub, name: str, args: dict, sid: str = "organization") -> str:
    got = rpc(hub, "tools/call", {"name": name, "arguments": args}, sid)
    assert got["isError"], got
    return got["content"][0]["text"]


def test_the_list_leaves_out_the_bounds_and_the_second_title(hub):
    enable(hub, "organization")
    listed = rpc(hub, "tools/list")["tools"]
    whole = {t["name"]: t for t in mcp.tools(hub, "organization", M(hub, "jo"))}
    said = json.dumps([t["inputSchema"] for t in listed])
    assert '"maxLength"' not in said and '"pattern"' not in said and '"additionalProperties": false' not in said
    assert {t["name"] for t in listed} == {n for n, t in whole.items() if not t.get("_unlisted")}
    for t in listed:
        assert t["title"] and "title" not in t["annotations"], t["name"]
        assert set(t["inputSchema"]["properties"]) == set(whole[t["name"]]["inputSchema"]["properties"]), t["name"]
    assert whole["read_customer"]["inputSchema"]["properties"]["id"]["maxLength"] == 300   # the check still has it


def test_a_value_the_list_no_longer_bounds_is_refused_in_words(hub):
    enable(hub, "organization")
    assert "longer than 300 characters" in refused(hub, "read_customer", {"id": "x" * 301})
    assert "colour: is not an argument of this tool" in refused(hub, "read_customer", {"id": "CUS-1", "colour": "red"})
    enable(hub, "core")
    assert "is not in the expected form" in refused(hub, "claim_item", {"item": "no such item!"}, "core")


def test_what_only_looks_like_a_bound_stays():
    tool = {"name": "t", "title": "One", "annotations": {"title": "Another", "readOnlyHint": True}, "_call": ("read", None),
            "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
                "pattern": {"type": "string", "maxLength": 5, "description": "the pattern"},
                "maxLength": {"type": "array", "items": {"type": "string", "pattern": "x"}},
                "more": {"type": "object", "additionalProperties": {"type": "string", "maxLength": 3}, "default": {"pattern": "kept"}}}}}
    assert mcp.listed([tool]) == [{"name": "t", "title": "One", "annotations": {"title": "Another", "readOnlyHint": True},
                                   "inputSchema": {"type": "object", "properties": {
                                       "pattern": {"type": "string", "description": "the pattern"},
                                       "maxLength": {"type": "array", "items": {"type": "string"}},
                                       "more": {"type": "object", "additionalProperties": {"type": "string"}, "default": {"pattern": "kept"}}}}}]
    assert tool["inputSchema"]["additionalProperties"] is False   # the list given is not changed
