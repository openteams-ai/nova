"""What a client over MCP is offered of a record type a module handed over to another: the same records, to the same members, on the server
it was let connect to, by the new name and by the one it knew."""

import re

from conftest import M
from nova import mcp, remarks
from test_type_hand_over import fill, mods, now, organization, place, to_two, upgrade  # noqa: F401 - mods is the fixture

ABOUT = r"_(den|room)$"


def offered(h, who, sid="files", opened=None) -> dict[str, str]:
    """``{tool: the type it works on}`` for a member, of the tools about a den or a room."""
    ts = mcp.all_tools(h, M(h, who), opened) if sid == mcp.ALL else mcp.tools(h, sid, M(h, who))
    return {t["name"]: t["_call"][1] for t in ts if re.search(ABOUT, t["name"])}


def call(h, who, name, args, sid="files", opened=None) -> dict:
    out = mcp.handle(h, sid, M(h, who), {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
                     opened=opened)[0]
    return out.get("result") or out


def test_a_server_goes_on_offering_the_type_its_module_gave_away(tmp_path, mods):  # noqa: F811
    h = organization(tmp_path)
    refs = fill(h)
    before = {who: offered(h, who) for who in ("lee", "mia", "tom", "joe")}
    assert set(before["mia"]) == {"search_den", "read_den"} and "create_den" in before["lee"] and not before["joe"]
    to_two(mods)
    upgrade(h)
    for who, was in before.items():
        assert offered(h, who) == {t.replace("_den", "_room"): "Room" for t in was}, who
    # by the name a client knew, with the id it knew
    assert call(h, "lee", "read_den", {"id": refs["closed"].split("/")[1]})["structuredContent"]["ref"] == now(refs["closed"])
    assert "closed" not in str(call(h, "mia", "search_den", {"text": "closed"})["structuredContent"]).casefold()
    new = call(h, "lee", "create_den", {"name": "Loft"})["structuredContent"]
    assert new["ref"].startswith("Room/") and h.read_record(M(h, "lee"), new["ref"])["name"] == "Loft"
    assert call(h, "mia", "create_den", {"name": "Attic"})["error"]["message"] == "Unknown tool: create_den"   # nor could they before
    assert call(h, "lee", "search_lair", {})["error"]["message"] == "Unknown tool: search_lair"


def test_on_the_server_of_all_a_type_that_was_handed_over_is_offered_once(tmp_path, mods):  # noqa: F811
    h = organization(tmp_path)
    refs = fill(h)
    to_two(mods)
    upgrade(h)
    both, one = {"files": {}, "rooms": {}}, {"files": {}}
    assert {t.split("__")[0] for t in offered(h, "lee", mcp.ALL, one)} == {"files"}
    assert {t.split("__")[0] for t in offered(h, "lee", mcp.ALL, both)} == {"rooms"}
    for opened in (one, both):
        got = call(h, "lee", "files__read_den", {"id": refs["open"].split("/")[1]}, mcp.ALL, opened)
        assert got["structuredContent"]["ref"] == now(refs["open"]), opened


def test_an_organization_that_never_had_it_there_is_offered_it_by_the_module_that_has_it(tmp_path, mods):  # noqa: F811
    to_two(mods)
    h = organization(tmp_path, requires=("rooms", "files", "tags"))
    v = h.propose("type", M(h, "lee"), remarks.dumps(place("Den", "Lair", "LAIR", "rooms")))["version"]   # a type of its own, of that name
    h.approve(M(h, "kai"), "type", "Den", v)
    assert h.may_read(M(h, "lee"), "Den") and not offered(h, "lee") and set(offered(h, "lee", "rooms").values()) == {"Room"}
