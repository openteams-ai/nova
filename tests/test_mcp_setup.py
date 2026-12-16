"""The ``setup`` MCP server (issue #82): read, check and propose changes to record types, workflows and views from a chat.
Its own access list, its read tools, and what it refuses by name."""
import json

import pytest

from conftest import M
from nova import mcp
from test_mcp import call, enable, names, token

SETUP = "setup"


def on(hub, **who):
    enable(hub, SETUP, **who)


def text_of(out):
    return out["structuredContent"]


# ------------------------------------------------------------------ switched on like every server
def test_setup_is_off_until_two_policy_owners_switch_it_on(hub):
    assert not mcp.server(hub, SETUP)
    assert SETUP in mcp.RESERVED and SETUP in {s["id"] for s in mcp.servers(hub)}
    mcp.ask_access(hub, M(hub, "rana"), SETUP, roles=["workshop-front-desk"], reason="setup", acknowledged=True,
                   clients=[{"name": "test client", "runs_in": mcp.residency(hub)}])
    assert not mcp.server(hub, SETUP)  # asked, not approved
    mcp.approve_access(hub, M(hub, "amara"), SETUP)
    assert mcp.server(hub, SETUP)


def test_a_member_outside_its_access_list_is_refused(hub):
    on(hub, roles=["workshop-technician"], members=["rana"])
    with pytest.raises(Exception):
        token(hub, "jo", [SETUP], on=False)  # jo is no technician, nor named
    tok = token(hub, "rana", [SETUP], on=False)
    assert tok


def test_the_read_tools_are_listed_as_read_only(hub):
    on(hub)
    ts = {t["name"]: t for t in mcp.tools(hub, SETUP, M(hub, "jo"))}
    assert set(ts) == {"list_definitions", "read_definition"}
    assert all(t["annotations"]["readOnlyHint"] is True for t in ts.values())
    assert "_call" not in mcp.listed(list(ts.values()))[0]


# ------------------------------------------------------------------ the read tools
def test_list_definitions_gives_what_is_in_force(hub):
    on(hub)
    out = text_of(call(hub, SETUP, "jo", "list_definitions", {"kind": "type"}))
    visit = next(d for d in out["definitions"] if d["id"] == "Visit")
    assert visit["version"] == hub._active_row("type", "Visit")["version"] and visit["label"] and visit["waiting"] == []
    wfs = text_of(call(hub, SETUP, "jo", "list_definitions", {"kind": "workflow"}))["definitions"]
    assert "workshop-referral" in {d["id"] for d in wfs}


def test_list_definitions_names_a_waiting_proposal(hub):
    on(hub)
    src = hub._active_row("type", "Visit")["source"]
    hub.propose("type", M(hub, "rana"), src.replace('"label": "Visit"', '"label": "Visit!"', 1), "a label")
    got = next(d for d in text_of(call(hub, SETUP, "jo", "list_definitions", {"kind": "type"}))["definitions"]
               if d["id"] == "Visit")
    (w,) = got["waiting"]
    assert w["by"] and w["note"] == "a label" and w["version"] > got["version"]


def test_read_definition_gives_the_json_text_in_force_or_a_version(hub):
    on(hub)
    row = hub._active_row("type", "Visit")
    out = text_of(call(hub, SETUP, "jo", "read_definition", {"kind": "type", "id": "Visit"}))
    assert out["text"] == row["source"] and out["version"] == row["version"] and out["status"] == "active"
    assert json.loads(out["text"])["id"] == "Visit"
    again = text_of(call(hub, SETUP, "jo", "read_definition", {"kind": "type", "id": "Visit", "version": row["version"]}))
    assert again["text"] == row["source"]
    wf = text_of(call(hub, SETUP, "jo", "read_definition", {"kind": "workflow", "id": "workshop-referral"}))
    assert wf["text"] == hub.workflow("workshop-referral")[1]["source"]


def test_an_unknown_definition_is_not_found(hub):
    on(hub)
    out = call(hub, SETUP, "jo", "read_definition", {"kind": "type", "id": "Nothing"})
    assert out["isError"] and text_of(out)["error"] == "not_found"
    out = call(hub, SETUP, "jo", "read_definition", {"kind": "type", "id": "Visit", "version": 99})
    assert out["isError"]


@pytest.mark.parametrize("kind", ["block", "skill", "action", "agent", "settings", "script"])
def test_anything_but_the_three_kinds_is_refused_in_words(hub, kind):
    on(hub)
    for tool, args in (("list_definitions", {"kind": kind}), ("read_definition", {"kind": kind, "id": "x"})):
        out = call(hub, SETUP, "jo", tool, args)
        assert out["isError"] and text_of(out)["error"] == "denied"
        assert "record types, workflows and views" in text_of(out)["reason"]
        assert "changed in Nova" in text_of(out)["reason"]


def test_every_call_is_on_the_track(hub):
    on(hub)
    call(hub, SETUP, "jo", "list_definitions", {"kind": "type"})
    call(hub, SETUP, "jo", "read_definition", {"kind": "block", "id": "x"})
    evs = [e for e in hub.track.list(limit=5000) if e["subject"] == f"mcp:{SETUP}"]
    assert sorted(e["data"]["tool"] for e in evs if e["action"] == "mcp.called") == ["list_definitions", "read_definition"]
    assert any(e["action"] == "mcp.refused" and "record types" in e["data"]["reason"] for e in evs)


def test_setup_tools_show_on_all_with_the_server_name(hub):
    on(hub)
    ts = mcp.all_tools(hub, M(hub, "jo"), [SETUP])
    assert {t["name"] for t in ts} == {"setup__list_definitions", "setup__read_definition"}
