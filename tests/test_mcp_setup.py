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
    assert set(ts) == {"list_definitions", "read_definition", "check_change"}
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
    assert {t["name"] for t in ts} == {"setup__list_definitions", "setup__read_definition", "setup__check_change"}


# ================================================================== check_change (phase 2)
def check(hub, who="jo", **a):
    return call(hub, SETUP, who, "check_change", a)


def stored(hub):
    """What the version tables and the track hold now."""
    return ({t: hub.db[t].count({}) for t in ("type_versions", "workflow_versions", "view_versions", "block_versions")},
            hub.track.list(limit=1)[0]["seq"])


def visit_with(hub, *added, drop=()):
    """The text of a type Visit with fields added or dropped, as a page would propose it."""
    data = json.loads(hub._active_row("type", "Visit")["source"])
    return json.dumps(data | {"field": [*(f for f in data["field"] if f["name"] not in drop), *added]})


def test_check_change_is_a_read_only_tool(hub):
    on(hub)
    ts = {t["name"]: t for t in mcp.tools(hub, SETUP, M(hub, "jo"))}
    assert ts["check_change"]["annotations"]["readOnlyHint"] is True


def test_ops_that_add_a_field_give_a_diff_and_the_impact(hub):
    on(hub)
    before = stored(hub)
    out = text_of(check(hub, kind="type", id="Visit",
                        ops=[{"op": "add_field", "name": "bay", "label": "Bay", "type": "string"}]))
    assert out["problems"] == [] and out["ok"] is True
    assert '+      "name": "bay",' in out["diff"] and out["diff"].startswith("--- in force")
    assert "New field Bay." in out["impact"]
    assert out["refused_at_approval"] == []
    after = stored(hub)
    assert after[0] == before[0]  # nothing stored
    assert after[1] - before[1] == 1  # the track holds this call and nothing else
    assert hub.track.list(limit=1)[0]["action"] == "mcp.called"


def test_a_bad_op_says_why_with_its_number(hub):
    on(hub)
    out = text_of(check(hub, kind="type", id="Visit", ops=[{"op": "add_field", "name": "ok", "type": "string"},
                                                           {"op": "remove_field", "name": "nothing_here"}]))
    assert out["ok"] is False and out["problems"][0].startswith("op 2 (remove_field)")
    assert out["diff"] == "" and out["impact"] == []


def test_ops_and_text_are_given_one_or_the_other(hub):
    on(hub)
    both = check(hub, kind="type", id="Visit", ops=[{"op": "set_key", "set": {}}], text="{}")
    neither = check(hub, kind="type", id="Visit")
    assert both["isError"] and neither["isError"]
    assert "ops" in text_of(neither)["reason"] and "text" in text_of(neither)["reason"]


def test_a_text_for_a_new_view_is_checked_and_shown_as_new(hub):
    on(hub)
    view = json.dumps({"id": "open-visits", "title": "Open visits",
                       "widget": [{"kind": "table", "title": "Visits", "type": "Visit", "columns": ["title"], "limit": 20}]})
    out = text_of(check(hub, kind="view", id="open-visits", text=view))
    assert out["problems"] == [] and out["impact"][0].startswith("A new screen, Open visits")
    assert '+  "id": "open-visits"' in out["diff"]
    wrong = text_of(check(hub, kind="view", id="other-id", text=view))
    assert wrong["ok"] is False and "not 'other-id'" in wrong["problems"][0]
    broken = text_of(check(hub, kind="view", id="open-visits", text="{not json"))
    assert broken["ok"] is False and broken["problems"]


def test_ops_on_a_definition_that_is_not_there_ask_for_its_text(hub):
    on(hub)
    out = check(hub, kind="view", id="no-such-view", ops=[{"op": "set_key", "set": {"title": "x"}}])
    assert out["isError"] and text_of(out)["error"] == "not_found"


def test_a_workflow_change_gives_a_diff_and_what_agents_may_do(hub, monkeypatch):
    on(hub)
    seen = []
    real = hub.agent_impact_of
    monkeypatch.setattr(hub, "agent_impact_of", lambda old, new: seen.append((old.id, new.id)) or ["Agents may now: x."] + real(old, new))
    out = text_of(check(hub, kind="workflow", id="workshop-referral",
                        ops=[{"op": "add_state", "id": "on-hold", "label": "On hold", "tone": "waiting"}]))
    assert out["problems"] == [] and '"id": "on-hold"' in out["diff"]
    assert out["impact"][0] == "Agents may now: x." and seen == [("workshop-referral", "workshop-referral")]


def test_an_unknown_action_or_skill_in_a_workflow_is_refused_in_the_checks_words(hub):
    on(hub)
    src = hub._active_row("workflow", "workshop-referral")["source"]
    bad = src.replace('"skill": "workshop-referral-letter"', '"skill": "no-such-skill"')
    assert bad != src
    out = text_of(check(hub, kind="workflow", id="workshop-referral", text=bad))
    assert out["ok"] is False and any("no-such-skill" in p for p in out["problems"])
    with pytest.raises(Exception) as exc:  # what the page's own proposal says
        hub.propose_workflow(M(hub, "jo"), bad, "x")
    assert all(p in str(exc.value.problems) for p in out["problems"])


def test_a_workflow_naming_a_block_that_is_only_proposed_is_refused(hub):
    from test_rules import FEE_WF
    on(hub)
    block = hub.block("workshop-missed-appointment-fee")[1]["source"]
    mine = json.dumps({**json.loads(block), "id": "fee-pending"})
    hub.propose_block(M(hub, "jo"), mine, "waiting")
    text = FEE_WF.replace('block = "workshop-missed-appointment-fee"', 'block = "fee-pending"')
    assert text != FEE_WF
    assert hub.propose_workflow(M(hub, "jo"), text, "the page accepts a proposed block")["version"]  # (as the page does)
    out = text_of(check(hub, kind="workflow", id="fee-check", text=text))
    assert out["ok"] is False and any("there is no approved block 'fee-pending'" in p for p in out["problems"])
    ok = text_of(check(hub, kind="workflow", id="fee-check", text=FEE_WF))
    assert ok["problems"] == []


def test_a_type_change_that_breaks_an_active_workflow_is_named(hub):
    on(hub)
    before = stored(hub)
    out = text_of(check(hub, kind="type", id="Visit", ops=[{"op": "remove_field", "name": "cancelled_late"}]))
    assert out["problems"] == [] and out["ok"] is False
    assert any(p.startswith("Appointment request:") and "cancelled_late" in p for p in out["refused_at_approval"])
    assert stored(hub)[0] == before[0]
    # what approving really does is the same refusal
    version = hub.propose("type", M(hub, "rana"), visit_with(hub, drop=("cancelled_late",)))["version"]
    with pytest.raises(Exception) as exc:
        hub.approve(M(hub, "amara"), "type", "Visit", version)
    assert out["refused_at_approval"] == exc.value.problems


def test_the_simulation_leaves_the_type_in_force_as_it_was(hub):
    on(hub)
    row = hub._active_row("type", "Visit")
    check(hub, kind="type", id="Visit", ops=[{"op": "remove_field", "name": "cancelled_late"}])
    again = hub._active_row("type", "Visit")
    assert again["version"] == row["version"] and again["source"] == row["source"]
    assert hub.record_type("Visit").field("cancelled_late")


def test_building_on_a_waiting_version_changes_that_text(hub):
    on(hub)
    first = hub.propose("type", M(hub, "rana"), visit_with(
        hub, {"name": "bay", "label": "Bay", "type": "string"}))["version"]
    out = text_of(check(hub, kind="type", id="Visit", based_on=first,
                        ops=[{"op": "add_field", "name": "dock", "label": "Dock", "type": "string"}]))
    assert out["problems"] == []
    assert '"name": "dock"' in out["diff"] and '"name": "bay"' in out["diff"]  # the new field, on the waiting one's
    gone = check(hub, kind="type", id="Visit", based_on=99, ops=[{"op": "set_key", "set": {}}])
    assert gone["isError"] and "not waiting" in text_of(gone)["reason"]


def test_impact_of_gives_the_notes_impact_and_agent_impact_give(hub):
    v = hub.propose("type", M(hub, "rana"), visit_with(
        hub, {"name": "bay", "label": "Bay", "type": "string"}))["version"]
    notes = hub.impact("type", "Visit", v)
    assert notes and notes == hub.impact_of("type", "Visit", hub._def_get("type", "Visit"),
                                            hub._def_parse("type", hub._def_row("type", "Visit", v)["source"]))
    w = json.loads(hub._active_row("workflow", "workshop-referral")["source"])
    w["state"].append({"id": "on-hold", "label": "On hold", "tone": "waiting"})
    wv = hub.propose_workflow(M(hub, "jo"), json.dumps(w), "x")["version"]
    new = hub.workflow("workshop-referral", wv)[0]
    assert hub.agent_impact("workshop-referral", wv) == hub.agent_impact_of(hub.workflow("workshop-referral")[0], new)
