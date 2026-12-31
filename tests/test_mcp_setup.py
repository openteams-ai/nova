"""The ``setup`` MCP server (issue #82): read, check and propose changes to record types, workflows and views from a chat.
Its own access list, its read tools, and what it refuses by name."""
import json
import urllib.error
import urllib.parse
import urllib.request

import pytest

import specs
from conftest import M, notices_told
from nova import acting, chat_asks, config_ops, mcp, sandbox, specification_set, specifications
from nova.hub import Denied
from test_check_together import FLOW, LOAN, in_force, loans, with_field
from test_mcp import call, enable, names, rpc, server, token  # noqa: F401 - server: a fixture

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
    assert {"list_definitions", "read_definition", "check_change"} <= set(ts)
    assert all(t["annotations"]["readOnlyHint"] is True for n, t in ts.items() if n != "propose_change")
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


@pytest.mark.parametrize("kind", ["script"])
def test_a_kind_the_chat_does_not_build_is_refused_in_words(hub, kind):
    on(hub)
    for tool, args in (("list_definitions", {"kind": kind}), ("read_definition", {"kind": kind, "id": "x"})):
        out = call(hub, SETUP, "jo", tool, args)
        assert out["isError"] and text_of(out)["error"] == "denied"
        assert "record types, workflows, views, screens, skills, gates, settings pages, agent profiles, blocks, actions and specifications" in text_of(out)["reason"]
        assert "changed in Nova" in text_of(out)["reason"]


def test_every_call_is_on_the_track(hub):
    on(hub)
    call(hub, SETUP, "jo", "list_definitions", {"kind": "type"})
    call(hub, SETUP, "jo", "read_definition", {"kind": "script", "id": "x"})
    evs = [e for e in hub.track.list(limit=5000) if e["subject"] == f"mcp:{SETUP}"]
    assert sorted(e["data"]["tool"] for e in evs if e["action"] == "mcp.called") == ["list_definitions", "read_definition"]
    assert any(e["action"] == "mcp.refused" and "record types" in e["data"]["reason"] for e in evs)


def test_setup_tools_show_on_all_with_the_server_name(hub):
    on(hub)
    ts = mcp.all_tools(hub, M(hub, "jo"), [SETUP])
    assert {t["name"] for t in ts} == {
        "setup__list_definitions", "setup__read_definition", "setup__check_change", "setup__propose_change",
        "setup__list_my_proposals"}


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
    out = text_of(check(hub, who="rana", kind="view", id="open-visits", text=view))
    assert out["problems"] == [] and out["impact"][0].startswith("A new screen, Open visits")
    assert '+  "id": "open-visits"' in out["diff"]
    not_theirs = text_of(check(hub, kind="view", id="open-visits", text=view))   # jo is on no list of who makes views
    assert not_theirs["ok"] is False and "views for the whole organization" in not_theirs["problems"][0]
    wrong = text_of(check(hub, who="rana", kind="view", id="other-id", text=view))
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
                        ops=[{"op": "add_state", "id": "on-hold", "label": "On hold", "tone": "waiting"},
                             {"op": "set_state", "id": "on-hold", "set": {"terminal": True}}]))
    assert out["problems"] == [] and '"id": "on-hold"' in out["diff"]
    assert out["impact"][0] == "Agents may now: x." and seen == [("workshop-referral", "workshop-referral")]


def test_a_state_says_that_the_work_is_finished_there_in_the_op_that_adds_it(hub):
    from nova.config_ops import OpError, apply_ops
    on(hub)
    add = {"op": "add_state", "id": "on-hold", "label": "On hold"}
    said = text_of(check(hub, kind="workflow", id="workshop-referral", ops=[add]))
    assert any("nothing leads out of it: say that the work is finished there" in p for p in said["problems"])
    assert text_of(check(hub, kind="workflow", id="workshop-referral", ops=[{**add, "terminal": True}]))["problems"] == []
    # a type lists them; what set_state says is the state's, and false takes it away again
    kiln = json.dumps({"id": "Kiln", "field": [{"name": "status", "type": "choice", "choices": ["cold"]}], "lifecycle": {"field": "status", "initial": "cold"}})
    fired = {"op": "add_state", "id": "fired", "terminal": True}
    typed = lambda *ops: json.loads(apply_ops("type", kiln, list(ops)))["lifecycle"].get("terminal")  # noqa: E731
    assert typed(fired) == ["fired"] and not typed({**fired, "terminal": False})
    flow = json.dumps({"id": "f", "state": [{"id": "a", "terminal": True}]})
    state = lambda op: json.loads(apply_ops("workflow", flow, [op]))["state"][0]  # noqa: E731
    assert state({"op": "set_state", "id": "a", "terminal": False})["terminal"] is False
    assert state({"op": "add_state", "id": "a", "terminal": True}) == {"id": "a", "terminal": True}
    with pytest.raises(OpError, match="terminal is true or false"):
        state({"op": "set_state", "id": "a", "terminal": "yes"})


def test_a_new_workflow_is_not_said_to_have_work_nobody_may_take(hub):
    on(hub)
    doc = json.loads(hub._active_row("workflow", "workshop-referral")["source"])
    doc["id"] = "second-referral"
    assert hub.move_groups(doc["record"])
    out = text_of(check(hub, kind="workflow", id="second-referral", text=json.dumps(doc)))
    assert out["problems"] == [] and out["impact"]
    assert not [n for n in out["impact"] if "Nobody may take" in n], out["impact"]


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
    w["state"].append({"id": "on-hold", "label": "On hold", "tone": "waiting", "terminal": True})
    wv = hub.propose_workflow(M(hub, "jo"), json.dumps(w), "x")["version"]
    new = hub.workflow("workshop-referral", wv)[0]
    assert hub.agent_impact("workshop-referral", wv) == hub.agent_impact_of(hub.workflow("workshop-referral")[0], new)


# ================================================================== propose_change (phase 3)
def propose(hub, who="jo", **a):
    return call(hub, SETUP, who, "propose_change", a)


def counts(hub):
    return {t: hub.db[t].count({}) for t in ("type_versions", "workflow_versions", "view_versions", "block_versions",
                                              "skill_versions")}


BAY = [{"op": "add_field", "name": "bay", "label": "Bay", "type": "string"}]


def proposed_events(hub, kind):
    return [e for e in hub.track.list(limit=5000) if e["action"] == f"{kind}.proposed"]


def test_the_tools_are_marked_as_tapas_reads_them(hub):
    on(hub)
    ts = {t["name"]: t["annotations"] for t in mcp.tools(hub, SETUP, M(hub, "jo"))}
    assert set(ts) == {"list_definitions", "read_definition", "check_change", "propose_change", "list_my_proposals"}
    for name in ("list_definitions", "read_definition", "check_change", "list_my_proposals"):
        assert ts[name]["readOnlyHint"] is True
    # a write that is not destructive: Tapas asks for the extra "cannot be undone" confirmation unless it says so
    assert ts["propose_change"]["readOnlyHint"] is False and ts["propose_change"]["destructiveHint"] is False
    desc = next(t["description"] for t in mcp.tools(hub, SETUP, M(hub, "jo")) if t["name"] == "propose_change")
    assert "check_change first" in desc


def test_a_proposal_from_the_chat_waits_and_the_approvers_are_told(hub):
    on(hub)
    out = text_of(propose(hub, "jo", kind="type", id="Visit", ops=BAY, note="where it is serviced"))
    v = out["version"]
    assert out["status"] == "proposed" and out["link"] == f"/define/types/Visit#v{v}"
    assert '"name": "bay"' in out["diff"] and "New field Bay." in out["impact"]
    row = hub.db.type_versions.find_one({"type_id": "Visit", "version": v})
    assert row["status"] == "proposed" and row["author"] == "jo" and row["note"] == "where it is serviced"
    assert not hub.record_type("Visit").field("bay")  # nothing in force
    told = [i for i in hub.db.items.find({"kind": "notice", "output.waits": f"type:Visit@{v}"})]
    assert {i["assignee"] for i in told} >= {"amara", "rana"} and "jo" not in {i["assignee"] for i in told}


def test_the_proposed_event_says_a_model_wrote_it_and_for_whom(hub):
    on(hub)
    out = text_of(propose(hub, "jo", kind="type", id="Visit", ops=BAY))
    (ev,) = [e for e in proposed_events(hub, "type") if e["data"]["version"] == out["version"]]
    assert ev["actor"] == "jo" and ev["data"]["via"] == "model" and ev["data"]["ops"] == BAY
    assert ev["data"]["client"] == "chat"  # no client named: the credential's, which a bare call has not
    # a model acting for the person is named by its client
    with acting.acting_for(hub, M(hub, "jo"), "desk-model") as me:
        second = mcp.call_tool(hub, SETUP, me, "propose_change", {"kind": "type", "id": "Customer",
                                                                  "ops": [{"op": "add_field", "name": "nick", "label": "Nick", "type": "string"}]})
    assert not second["isError"]
    (ev2,) = [e for e in proposed_events(hub, "type") if e["subject"] == "type:Customer"]
    assert ev2["data"]["via"] == "model" and ev2["data"]["client"] == "desk-model"


def test_a_remarks_only_change_from_the_chat_is_still_a_proposal_and_the_page_goes_into_force(hub):
    on(hub)
    out = text_of(propose(hub, "rana", kind="type", id="Visit", ops=[{"op": "set_key", "set": {"remark": "words only"}}]))
    row = hub.db.type_versions.find_one({"type_id": "Visit", "version": out["version"]})
    assert row["status"] == "proposed" and "remarked" not in out
    assert not [e for e in hub.track.list(limit=5000) if e["action"] == "type.remarked"]
    # the same change by the same policy owner on a page goes into force at once
    data = json.loads(hub._active_row("type", "Customer")["source"])
    page = hub.propose("type", M(hub, "rana"), json.dumps({**data, "remark": "words only"}), "words")
    assert page["remarked"] and hub._active_row("type", "Customer")["version"] == page["version"]
    # and a workflow's
    wf = json.loads(hub._active_row("workflow", "workshop-referral")["source"])
    got = text_of(propose(hub, "rana", kind="workflow", id="workshop-referral", text=json.dumps({**wf, "remark": "why"})))
    assert hub.db.workflow_versions.find_one({"workflow_id": "workshop-referral", "version": got["version"]})["status"] == "proposed"
    assert not [e for e in hub.track.list(limit=5000) if e["action"] == "workflow.remarked"]


def test_the_proposer_never_approves_and_a_second_policy_owner_does(hub):
    on(hub)
    out = text_of(propose(hub, "rana", kind="type", id="Visit", ops=BAY))
    with pytest.raises(Denied):
        hub.approve(M(hub, "rana"), "type", "Visit", out["version"])
    assert "proposed a change does not approve" in hub.approval_refusal(M(hub, "rana"),
                                                                        hub.db.type_versions.get(f"Visit@{out['version']}"))
    hub.approve(M(hub, "amara"), "type", "Visit", out["version"])
    assert hub.record_type("Visit").field("bay")


def test_a_proposal_from_the_chat_cannot_be_put_in_force_by_its_proposer_whoever_they_are(hub):
    """The author is barred, owner or not. The organization's owner may then approve alone, but only as themselves and with a
    reason (issue 121, docs/tapas.md): never the chat for them."""
    on(hub)
    out = text_of(propose(hub, "rana", kind="type", id="Visit", ops=BAY))
    row = hub.db.type_versions.get(f"Visit@{out['version']}")
    assert hub.approval_refusal(M(hub, "rana"), row)  # the author is barred, owner or not
    assert not hub.approval_refusal(M(hub, "amara"), row)
    ev = next(e for e in proposed_events(hub, "type") if e["data"]["version"] == out["version"])
    assert ev["data"]["via"] == "model"  # the track says a model wrote it, whoever approves
    with pytest.raises(Denied, match="proposed a change does not approve"):
        hub.approve(M(hub, "rana"), "type", "Visit", out["version"])
    with acting.acting_for(hub, M(hub, "rana"), "a-chat") as held, pytest.raises(Denied):
        hub.approve(held, "type", "Visit", out["version"], alone="the chat asks")
    assert not hub.record_type("Visit").field("bay")
    hub.approve(M(hub, "rana"), "type", "Visit", out["version"], alone="the only director")
    assert hub.record_type("Visit").field("bay")


def test_a_person_who_may_not_connect_to_setup_proposes_nothing(hub):
    on(hub, roles=["workshop-technician"], members=["rana"])
    before = counts(hub)
    with pytest.raises(Exception):
        token(hub, "jo", [SETUP], on=False)
    assert counts(hub) == before


def test_a_script_is_refused_and_nothing_is_stored(hub):
    on(hub)
    before = counts(hub)
    for kind, did in (("script", "workshop-fee"),):
        out = propose(hub, "jo", kind=kind, id=did, text="{}")
        assert out["isError"] and "changed in Nova" in text_of(out)["reason"]
    assert counts(hub) == before
    assert not [e for e in hub.track.list(limit=5000) if e["action"].endswith(".proposed")]


def test_a_change_with_problems_or_that_breaks_a_workflow_is_refused_and_nothing_is_stored(hub):
    on(hub)
    before = counts(hub)
    bad = propose(hub, "jo", kind="type", id="Visit", ops=[{"op": "remove_field", "name": "nothing_here"}])
    assert bad["isError"] and text_of(bad)["problems"][0].startswith("op 1")
    breaks = propose(hub, "jo", kind="type", id="Visit", ops=[{"op": "remove_field", "name": "cancelled_late"}])
    assert breaks["isError"] and any("cancelled_late" in p for p in text_of(breaks)["problems"])
    assert counts(hub) == before


def test_a_workflow_with_an_unapproved_block_is_not_proposed_from_the_chat(hub):
    from test_rules import FEE_WF
    on(hub)
    block = json.loads(hub.block("workshop-missed-appointment-fee")[1]["source"])
    hub.propose_block(M(hub, "jo"), json.dumps({**block, "id": "fee-pending"}), "waiting")
    before = counts(hub)
    text = FEE_WF.replace('block = "workshop-missed-appointment-fee"', 'block = "fee-pending"')
    out = propose(hub, "jo", kind="workflow", id="fee-check", text=text)
    assert out["isError"] and any("no approved block" in p for p in text_of(out)["problems"])
    assert counts(hub) == before
    ok = propose(hub, "jo", kind="workflow", id="fee-check", text=FEE_WF)
    assert not ok["isError"] and text_of(ok)["link"] == "/workflows/fee-check#v1"


OPEN_VISITS = {"id": "open-visits", "title": "Open visits",
               "widget": [{"kind": "table", "title": "Visits", "type": "Visit", "columns": ["title"], "limit": 20}]}


def test_a_view_is_saved_from_the_chat_as_the_person_may_and_is_in_force_at_once(hub):
    """A view is a record nobody approves (#554): the chat saves it with the person's own rights, and its history says a model wrote it."""
    on(hub)
    refused = propose(hub, "jo", kind="view", id="open-visits", text=json.dumps(OPEN_VISITS))
    assert refused["isError"] and "views for the whole organization" in json.dumps(text_of(refused)) and hub.view("open-visits") is None
    out = text_of(propose(hub, "rana", kind="view", id="open-visits", text=json.dumps(OPEN_VISITS), note="for the desk"))
    assert (out["link"], out["status"], out["version"]) == ("/views/open-visits", "active", 1)
    assert hub.view("open-visits").title == "Open visits" and not hub.db.view_versions.exists({"view_id": "open-visits"})
    more = text_of(propose(hub, "rana", kind="view", id="open-visits", ops=[{"op": "set_key", "set": {"title": "Visits still open"}}]))
    assert more["version"] == 2 and '+  "title": "Visits still open"' in more["diff"] and hub.view("open-visits").title == "Visits still open"
    note = hub.db.record_versions.find_one({"id": "open-visits", "version": 2})["comment"]
    assert "chat, written by a model" in note
    assert NOTE not in page(hub, "/define/views/open-visits")   # nothing waits: nobody is asked to approve it


def test_an_agent_saves_no_view_and_one_with_a_problem_is_not_saved(hub):
    on(hub)
    got = check(hub, kind="view", id="open-visits", text=json.dumps({**OPEN_VISITS, "widget": [{"kind": "table", "type": "Nothing"}]}))
    assert text_of(got)["ok"] is False
    with pytest.raises(Denied, match="an agent makes and changes no views"):
        hub.save_view(M(hub, "scribe-agent"), json.dumps(OPEN_VISITS))
    assert hub.view("open-visits") is None


def test_a_change_built_on_a_waiting_one_is_not_approved_by_its_author(hub):
    on(hub)
    first = text_of(propose(hub, "rana", kind="type", id="Visit", ops=BAY))
    second = text_of(propose(hub, "jo", kind="type", id="Visit", based_on=first["version"],
                             ops=[{"op": "add_field", "name": "dock", "label": "Dock", "type": "string"}]))
    row = hub.db.type_versions.get(f"Visit@{second['version']}")
    assert row["based_on"] == first["version"]
    assert "builds on" in hub.approval_refusal(M(hub, "rana"), row)  # the writer of what it carries is no second person


def test_list_my_proposals_gives_each_status_and_link(hub):
    on(hub)
    a = text_of(propose(hub, "jo", kind="type", id="Visit", ops=BAY))
    b = text_of(propose(hub, "jo", kind="type", id="Customer",
                        ops=[{"op": "add_field", "name": "nick", "label": "Nick", "type": "string"}]))
    hub.approve(M(hub, "rana"), "type", "Visit", a["version"])
    hub.withdraw(M(hub, "jo"), "type", "Customer", b["version"], "no")
    mine = text_of(call(hub, SETUP, "jo", "list_my_proposals", {}))["proposals"]
    by = {p["id"]: p for p in mine}
    assert by["Visit"]["status"].startswith("approved") and by["Visit"]["link"] == a["link"]
    assert by["Customer"]["status"] == "declined or withdrawn"
    assert text_of(call(hub, SETUP, "rana", "list_my_proposals", {}))["proposals"] == []
    only = text_of(call(hub, SETUP, "jo", "list_my_proposals", {"kind": "view"}))["proposals"]
    assert only == []


def test_a_proposal_through_the_http_endpoint_carries_the_credentials_client(hub, server):
    on(hub)
    tok = token(hub, "jo", [SETUP], on=False)
    _, _, body = rpc(server, SETUP, tok, "tools/call", {"name": "propose_change",
                                                         "arguments": {"kind": "type", "id": "Visit", "ops": BAY}})
    res = json.loads(body)["result"]
    assert not res["isError"] and res["structuredContent"]["status"] == "proposed"
    (ev,) = proposed_events(hub, "type")
    assert ev["data"]["client"] == "test client" and ev["data"]["via"] == "model"


# ================================================================== the version page (phase 4)
NOTE = "Proposed from the Tapas chat: a model wrote this for"


def page(hub, path, who="amara"):
    from nova.web.server import App
    code, _, body = App(hub, dev=True).handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    assert code == 200, path
    return body.decode()


def test_the_version_page_says_a_type_came_from_the_chat_and_not_when_it_came_from_a_page(hub):
    on(hub)
    chat = text_of(propose(hub, "jo", kind="type", id="Visit", ops=BAY))
    assert NOTE in page(hub, chat["link"].split("#")[0])
    assert "Read it as you would anything a model wrote." in page(hub, "/define/types/Visit")
    by_page = hub.propose("type", M(hub, "jo"), visit_with(hub, {"name": "dock", "label": "Dock", "type": "string"}),
                          "by hand", based_on=chat["version"])
    html = page(hub, "/define/types/Visit")
    assert html.count(NOTE) == 1  # the one version, not the page's
    assert by_page["version"] > chat["version"]


def test_the_workflow_page_says_so_too(hub):
    on(hub)
    wf = json.loads(hub._active_row("workflow", "workshop-referral")["source"])
    wf["state"].append({"id": "on-hold", "label": "On hold", "tone": "waiting", "terminal": True})
    got = text_of(propose(hub, "jo", kind="workflow", id="workshop-referral", text=json.dumps(wf)))
    assert got["status"] == "proposed" and NOTE in page(hub, "/workflows/workshop-referral")


def test_a_workflow_proposed_on_a_page_has_no_chat_line(hub):
    wf = json.loads(hub._active_row("workflow", "workshop-referral")["source"])
    wf["state"].append({"id": "on-hold", "label": "On hold", "tone": "waiting", "terminal": True})
    hub.propose_workflow(M(hub, "jo"), json.dumps(wf), "by hand")
    html = page(hub, "/workflows/workshop-referral")
    assert "Before you approve" not in html and "What changes for agents" in html and NOTE not in html


# ================================================================== several proposed as one (issue 448)
def another(n):
    """A record type of its own, which starts no workflow."""
    return {**{k: v for k, v in LOAN.items() if k != "workflow"}, "id": f"Loan{n}", "label": f"Loan {n}", "plural": f"Loans {n}"}


def one(kind, doc, **more):
    return {"kind": kind, "id": doc["id"], "text": json.dumps(doc), **more}


def as_one(first, *more, **how):
    """The arguments of one call: the first is the change, the rest its ``together_with``."""
    return {**first, "together_with": list(more), **how}


def lending(loan=LOAN, flow=FLOW, **how):
    return as_one(one("type", loan), one("workflow", flow), **how)


def test_a_new_type_and_its_workflow_are_checked_as_if_both_were_in_force(hub):
    on(hub)
    before = stored(hub)[0]
    alone = text_of(check(hub, **one("workflow", FLOW)))
    assert any("'EquipmentLoan' is not a record type" in p for p in alone["problems"])
    out = text_of(check(hub, **lending()))
    assert out["ok"] is True and set(out) == {"ok", "definitions"}
    loan, flow = out["definitions"]
    assert (loan["kind"], loan["id"], flow["kind"], flow["id"]) == ("type", "EquipmentLoan", "workflow", "equipment-loan")
    for got in (loan, flow):
        assert got["problems"] == got["refused_at_approval"] == [] and f'+  "id": "{got["id"]}"' in got["diff"]
    assert loan["impact"][0].startswith("A new record type, Equipment loan")
    assert not [n for n in flow["impact"] if "Nobody may take" in n or "names no workflow" in n], flow["impact"]
    assert stored(hub)[0] == before
    # today's answer to one definition is not a list of one
    assert "definitions" not in text_of(check(hub, **one("type", LOAN), together_with=[]))


def test_a_new_type_and_its_workflow_are_one_proposal_with_one_link(hub):
    on(hub)
    out = text_of(propose(hub, "jo", **lending(note="to lend tools")))
    tid = out["together"]
    assert out["status"] == "proposed" and out["link"] == f"/define/together/{tid}"
    assert [(d["kind"], d["id"], d["version"]) for d in out["definitions"]] == [
        ("type", "EquipmentLoan", 1), ("workflow", "equipment-loan", 1)]
    assert all(d["diff"] and d["impact"] and "link" not in d for d in out["definitions"])
    assert [(k, r["status"], r["author"], r["note"]) for k, r in hub.rows_together(tid)] == [
        ("type", "proposed", "jo", "to lend tools"), ("workflow", "proposed", "jo", "to lend tools")]
    assert hub.record_type("EquipmentLoan") is None  # nothing in force
    told = notices_told(hub, {"kind": "notice", "output.waits": f"together:{tid}"})
    assert sorted(i["assignee"] for i in told) == ["amara", "rana"] and {i["output"]["where"] for i in told} == {out["link"]}


@pytest.mark.parametrize("args, said", [
    (lending({**LOAN, "title": "{nothing_here}"}), "record type EquipmentLoan: "),
    (lending(flow=with_field(FLOW, "item", "thing")), "workflow equipment-loan: "),
    (lending(flow={**FLOW, "id": "another-id"}) | {"together_with": [{**one("workflow", FLOW), "text": "{not json"}]},
     "workflow equipment-loan: the text is not a JSON definition"),
    (as_one(one("type", LOAN), {"kind": "type", "id": "Visit", "ops": [{"op": "remove_field", "name": "nothing_here"}]}),
     "record type Visit: op 1 (remove_field)"),
    (as_one(one("type", LOAN), {"kind": "type", "id": "Visit", "ops": [{"op": "remove_field", "name": "cancelled_late"}]}),
     "record type Visit: Appointment request: "),  # a workflow in force it would break
])
def test_a_problem_in_one_of_them_is_said_of_it_and_stores_none(hub, args, said):
    on(hub)
    before = counts(hub)
    out = propose(hub, "jo", **args)
    assert out["isError"] and "nothing was proposed" in text_of(out)["reason"]
    assert text_of(out)["problems"] and all(p.startswith(said) for p in text_of(out)["problems"]), text_of(out)["problems"]
    assert counts(hub) == before and not [e for e in hub.track.list(limit=5000) if e["action"].endswith(".proposed")]
    seen = check(hub, **args)
    assert text_of(seen)["ok"] is False and said.split(":")[0] in seen["content"][0]["text"]


def test_a_member_that_names_nothing_to_change_is_refused_by_name(hub):
    on(hub)
    out = check(hub, **as_one(one("type", LOAN), {"kind": "workflow", "id": "equipment-loan", "ops": BAY}))
    assert out["isError"] and text_of(out)["error"] == "not_found"
    assert text_of(out)["reason"].startswith("workflow equipment-loan: there is no workflow 'equipment-loan' in force")


@pytest.mark.parametrize("kind", ["script"])
def test_a_script_is_refused_among_them_and_none_is_stored(hub, kind):
    on(hub)
    before = counts(hub)
    for args in (as_one(one("type", LOAN), {"kind": kind, "id": "x", "text": "{}"}),
                 as_one({"kind": kind, "id": "x", "text": "{}"}, one("type", LOAN))):
        for out in (check(hub, **args), propose(hub, "jo", **args)):
            assert out["isError"] and text_of(out)["error"] == "denied" and "changed in Nova" in text_of(out)["reason"]
    assert counts(hub) == before


def test_one_change_holds_six_definitions_and_no_more(hub):
    on(hub)
    more = [one("type", another(n)) for n in range(5)]
    before = counts(hub)
    for out in (check(hub, **lending() | {"together_with": [one("workflow", FLOW), *more]}),
                propose(hub, "jo", **lending() | {"together_with": [one("workflow", FLOW), *more]})):
        assert out["isError"] and text_of(out)["reason"].startswith("one change holds at most 6 definitions")
    assert counts(hub) == before
    out = text_of(propose(hub, "jo", **lending() | {"together_with": [one("workflow", FLOW), *more[:4]]}))
    assert len(out["definitions"]) == 6


def test_a_view_among_them_is_refused_and_none_is_stored(hub):
    on(hub)
    before = counts(hub)
    for out in (check(hub, **as_one(one("type", LOAN), one("view", OPEN_VISITS))),
                propose(hub, "jo", **as_one(one("type", LOAN), one("view", OPEN_VISITS)))):
        assert out["isError"] and "a view is not proposed with others" in text_of(out)["reason"]
    assert counts(hub) == before and hub.view("open-visits") is None


def test_each_members_event_says_a_model_wrote_it_through_which_client_and_for_whom(hub):
    on(hub)
    loans(hub)
    ops = [{"op": "set_key", "set": {"summary": "What is lent"}}]
    with acting.acting_for(hub, M(hub, "jo"), "desk-model") as me:
        out = mcp.call_tool(hub, SETUP, me, "propose_change", as_one(
            {"kind": "type", "id": "EquipmentLoan", "ops": ops}, one("workflow", {**FLOW, "summary": "Lend it"})))
    tid = text_of(out)["together"]
    evs = {e["subject"]: e for e in hub.track.list(limit=5000) if e["data"].get("together") == tid}
    assert set(evs) == {"type:EquipmentLoan", "workflow:equipment-loan"}
    for ev in evs.values():
        assert ev["action"].endswith(".proposed") and ev["actor"] == "jo"
        assert ev["data"]["via"] == "model" and ev["data"]["client"] == "desk-model"
    assert evs["type:EquipmentLoan"]["data"]["ops"] == ops and "ops" not in evs["workflow:equipment-loan"]["data"]


def test_a_set_through_the_http_endpoint_carries_the_credentials_client_on_each(hub, server):
    on(hub)
    _, _, body = rpc(server, SETUP, token(hub, "jo", [SETUP], on=False), "tools/call",
                     {"name": "propose_change", "arguments": lending()})
    assert json.loads(body)["result"]["structuredContent"]["link"].startswith("/define/together/")
    evs = [*proposed_events(hub, "type"), *proposed_events(hub, "workflow")]
    assert [(e["data"]["via"], e["data"]["client"]) for e in evs] == [("model", "test client")] * 2


def test_the_models_token_cannot_approve_a_set_and_neither_may_its_proposer(hub, server):
    on(hub)
    tid = text_of(propose(hub, "rana", **lending()))["together"]
    tok = token(hub, "amara", [SETUP], on=False)  # Amara may approve it on its page; the chat's credential may not
    _, _, body = rpc(server, SETUP, tok, "tools/list")
    offered = {t["name"] for t in json.loads(body)["result"]["tools"]}
    assert offered == {"list_definitions", "read_definition", "check_change", "propose_change", "list_my_proposals"}
    req = urllib.request.Request(f"{server}/api/workflows/equipment-loan/1/approve", data=b"{}", method="POST",
                                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req, timeout=60)
    assert exc.value.code == 401  # it opens the chat's tools and nothing else of Nova
    with pytest.raises(Denied, match="whoever proposed a change does not approve it"):
        hub.approve_together(M(hub, "rana"), tid)
    assert {r["status"] for _, r in hub.rows_together(tid)} == {"proposed"}
    hub.approve_together(M(hub, "amara"), tid)
    assert hub.record_type("EquipmentLoan") and hub.workflow("equipment-loan")


def test_a_set_of_remarks_only_still_waits_for_a_second_policy_owner(hub):
    on(hub)
    loans(hub)
    tid = text_of(propose(hub, "rana", **lending({**LOAN, "remark": "words"}, {**FLOW, "remark": "words"})))["together"]
    assert [r["status"] for _, r in hub.rows_together(tid)] == ["proposed", "proposed"]
    assert hub._active_row("type", "EquipmentLoan")["version"] == 1  # as it was
    assert not [e for e in hub.track.list(limit=5000) if e["action"].endswith(".remarked")]


def test_a_change_built_on_one_of_a_set_is_told_to_build_on_each_of_them(hub):
    on(hub)
    propose(hub, "jo", **lending())
    loan, flow = one("type", LOAN, based_on=1), one("workflow", FLOW, based_on=1)
    said = "version 1 was proposed together with workflow equipment-loan (version 1): a change built on it"
    got = text_of(check(hub, **loan))
    assert got["ok"] is False and got["problems"][0].startswith(said) and got["diff"]
    got = text_of(check(hub, **as_one(loan, one("type", another(1)))))
    assert got["ok"] is False and [len(d["problems"]) for d in got["definitions"]] == [1, 0]
    assert got["definitions"][0]["problems"][0].startswith(said)
    before = counts(hub)
    out = propose(hub, "jo", **loan)
    assert out["isError"] and text_of(out)["problems"][0].startswith(said) and counts(hub) == before
    assert text_of(check(hub, **as_one(loan, flow)))["ok"] is True
    again = text_of(propose(hub, "jo", **as_one(loan, flow)))
    assert [d["version"] for d in again["definitions"]] == [2, 2]
    assert [r["based_on"] for _, r in hub.rows_together(again["together"])] == [1, 1]


def test_list_my_proposals_gives_a_set_as_one_entry(hub):
    on(hub)
    tid = text_of(propose(hub, "jo", **lending(note="to lend tools")))["together"]
    apart = text_of(propose(hub, "jo", kind="type", id="Visit", ops=BAY))

    def mine(**a):
        return text_of(call(hub, SETUP, "jo", "list_my_proposals", a))["proposals"]
    entry = next(p for p in mine() if "together" in p)
    waiting = "waiting for approval"
    assert entry.pop("created_at") and entry == {
        "together": tid, "status": waiting, "note": "to lend tools", "link": f"/define/together/{tid}", "definitions": [
            {"kind": "type", "id": "EquipmentLoan", "version": 1, "status": waiting},
            {"kind": "workflow", "id": "equipment-loan", "version": 1, "status": waiting}]}
    assert [p["link"] for p in mine() if "together" not in p] == [apart["link"]] and len(mine()) == 2
    (only,) = mine(kind="workflow")  # the whole of it, asked for by one of its kinds
    assert only["together"] == tid and len(only["definitions"]) == 2
    hub.approve_together(M(hub, "amara"), tid)
    assert mine(kind="workflow")[0]["status"] == "approved, in force"
    in_force(hub, ("workflow", {**FLOW, "summary": "Lend it"}))
    (only,) = mine(kind="workflow")
    assert only["status"] == "approved, some replaced since"
    assert [d["status"] for d in only["definitions"]] == ["approved, in force", "approved, replaced since"]


def test_a_declined_set_is_said_so_once(hub):
    on(hub)
    propose(hub, "jo", **lending())
    hub.withdraw(M(hub, "amara"), "type", "EquipmentLoan", 1, "not now")
    (entry,) = text_of(call(hub, SETUP, "jo", "list_my_proposals", {}))["proposals"]
    assert entry["status"] == "declined or withdrawn"


def test_the_tools_ask_for_a_new_type_and_its_workflow_in_one_call(hub):
    on(hub)
    ts = {t["name"]: t for t in mcp.tools(hub, SETUP, M(hub, "jo"))}
    assert "Propose a new record type and its workflow together, in one call" in ts["propose_change"]["description"]
    assert "a new record type and its workflow" in ts["check_change"]["description"]
    for name in ("check_change", "propose_change"):
        s = ts[name]["inputSchema"]
        assert s["required"] == ["kind", "id"]  # a call without it is as it was
        assert set(s["properties"]["together_with"]["items"]["properties"]) == {"kind", "id", "ops", "edits", "text", "based_on"}


# ------------------------------------------------------------------ screens
VISIT_SCREEN = json.dumps({"id": "visit-front", "title": "Front desk", "for": "Visit", "tab": [{"label": "Main", "fields": ["subject"]}]}, indent=2)


def screen_change(**more):
    return {"kind": "screen", "id": "visit-front", **more}


def test_a_screen_is_proposed_read_and_changed_by_replacing_a_passage_of_it(hub):
    on(hub)
    out = text_of(call(hub, SETUP, "rana", "propose_change", screen_change(text=VISIT_SCREEN)))
    assert out.get("status") == "proposed", out
    assert out["link"] == f"/define/screens/visit-front#v{out['version']}"
    hub.approve(M(hub, "amara"), "screen", "visit-front", out["version"])
    assert "visit-front" in {d["id"] for d in text_of(call(hub, SETUP, "jo", "list_definitions", {"kind": "screen"}))["definitions"]}
    assert '"Front desk"' in text_of(call(hub, SETUP, "jo", "read_definition", {"kind": "screen", "id": "visit-front"}))["text"]
    changed = text_of(call(hub, SETUP, "jo", "check_change", screen_change(edits=[{"old": "Front desk", "new": "Counter"}])))
    assert changed["problems"] == [] and '+  "title": "Counter",' in changed["diff"]


@pytest.mark.parametrize("edits, said", [
    ([{"old": "nowhere in it", "new": "x"}], "edit 1: its old passage is in the text 0 times"),
    ([{"old": '"', "new": "x"}], "not once"),
])
def test_a_passage_that_is_not_in_the_text_once_is_said(hub, edits, said):
    on(hub)
    out = text_of(call(hub, SETUP, "rana", "propose_change", screen_change(text=VISIT_SCREEN)))
    hub.approve(M(hub, "amara"), "screen", "visit-front", out["version"])
    got = text_of(call(hub, SETUP, "jo", "check_change", screen_change(edits=edits)))
    assert said in got["problems"][0] and got["diff"] == ""


def test_an_edit_says_both_texts(hub):
    on(hub)
    got = call(hub, SETUP, "jo", "check_change", screen_change(edits=[{"old": "Front desk"}]))
    assert got["isError"] and "edits: item 1: new: is required" in text_of(got)["problems"]


def test_a_screen_has_no_ops(hub):
    on(hub)
    out = text_of(call(hub, SETUP, "rana", "propose_change", screen_change(text=VISIT_SCREEN)))
    hub.approve(M(hub, "amara"), "screen", "visit-front", out["version"])
    got = text_of(call(hub, SETUP, "jo", "check_change", screen_change(ops=[{"op": "set_key", "key": "title", "value": "x"}])))
    assert got["problems"] == ["a screen has no ops: give edits or text"]


def test_read_definition_without_an_id_gives_the_keys_of_the_kind(hub):
    on(hub)
    out = text_of(call(hub, SETUP, "jo", "read_definition", {"kind": "screen"}))
    assert out["has_ops"] is False and {"id", "title", "tab", "for"} <= set(out["shape"]["properties"])


# ------------------------------------------------------------------ skills
def test_a_skill_is_proposed_from_the_chat_and_read_once_approved(hub):
    on(hub)
    skill = {"id": "greeting", "title": "Greeting", "instructions": "Say hello by name."}
    out = text_of(call(hub, SETUP, "rana", "propose_change", {"kind": "skill", "id": "greeting", "text": json.dumps(skill)}))
    assert out.get("status") == "proposed", out
    assert out["link"] == f"/define/skills/greeting#v{out['version']}"
    hub.approve(M(hub, "amara"), "skill", "greeting", out["version"])
    assert "greeting" in {d["id"] for d in text_of(call(hub, SETUP, "jo", "list_definitions", {"kind": "skill"}))["definitions"]}
    assert "Say hello by name." in text_of(call(hub, SETUP, "jo", "read_definition", {"kind": "skill", "id": "greeting"}))["text"]


# ------------------------------------------------------------------ gates
def test_a_gate_is_proposed_from_the_chat_and_novas_own_are_read(hub):
    on(hub)
    gate = {"id": "subject-said", "title": "The subject is said", "about": "record", "types": ["Visit"], "must": "record.subject != null", "message": "Say the subject."}
    out = text_of(call(hub, SETUP, "rana", "propose_change", {"kind": "gate", "id": "subject-said", "text": json.dumps(gate)}))
    assert out.get("status") == "proposed", out
    assert out["link"] == f"/define/gates/subject-said#v{out['version']}"
    hub.approve(M(hub, "amara"), "gate", "subject-said", out["version"])
    listed = {d["id"]: d for d in text_of(call(hub, SETUP, "jo", "list_definitions", {"kind": "gate"}))["definitions"]}
    assert listed["subject-said"]["version"] == out["version"] and listed["a-person"]["novas"]
    own = text_of(call(hub, SETUP, "jo", "read_definition", {"kind": "gate", "id": "a-person"}))
    assert own["version"] is None and json.loads(own["text"])["id"] == "a-person"
    changed = text_of(call(hub, SETUP, "jo", "check_change", {"kind": "gate", "id": "a-person", "text": json.dumps({**gate, "id": "a-person"})}))
    assert any("one of Nova's own gates" in p for p in changed["problems"])


# ------------------------------------------------------------------ settings pages
PURCHASING = {"id": "purchasing", "title": "Purchasing", "summary": "How we buy.", "field": [{"name": "limit", "label": "Order limit", "kind": "amount"}]}


def test_a_settings_page_is_proposed_from_the_chat(hub):
    on(hub)
    out = text_of(call(hub, SETUP, "rana", "propose_change", {"kind": "settings", "id": "purchasing", "text": json.dumps(PURCHASING)}))
    assert out.get("status") == "proposed", out
    assert out["link"] == f"/define/settings/purchasing#v{out['version']}"
    assert "purchasing" not in hub.declared_groups()
    hub.approve(M(hub, "amara"), "settings", "purchasing", out["version"])
    assert "Order limit" in text_of(call(hub, SETUP, "jo", "read_definition", {"kind": "settings", "id": "purchasing"}))["text"]


def test_who_is_no_policy_owner_makes_no_settings_page_from_the_chat(hub):
    on(hub)
    got = call(hub, SETUP, "jo", "propose_change", {"kind": "settings", "id": "purchasing", "text": json.dumps(PURCHASING)})
    assert got["isError"] and text_of(got)["reason"] == "a settings page is made by a policy owner"
    assert not hub.definition_versions("settings", "purchasing")


def test_a_settings_page_that_asks_for_a_key_is_refused_as_on_its_page(hub):
    on(hub)
    asks = {**PURCHASING, "field": [{"name": "api_key", "label": "API key", "kind": "text"}]}
    got = text_of(call(hub, SETUP, "rana", "check_change", {"kind": "settings", "id": "purchasing", "text": json.dumps(asks)}))
    assert any("isn't kept in settings" in p for p in got["problems"])


# ------------------------------------------------------------------ agents
def agent_change(**profile):
    return {"kind": "agent", "id": "scribe-agent", "text": json.dumps({"id": "scribe-agent", **profile})}


def test_what_an_agent_may_do_is_proposed_from_the_chat_and_waits_even_when_it_only_takes_away(hub):
    on(hub)
    before = hub.member("scribe-agent")["profile"]
    assert before["skills"]
    read = text_of(call(hub, SETUP, "jo", "read_definition", {"kind": "agent", "id": "scribe-agent"}))
    assert json.loads(read["text"])["skills"] == before["skills"]
    assert "scribe-agent" in {d["id"] for d in text_of(call(hub, SETUP, "jo", "list_definitions", {"kind": "agent"}))["definitions"]}
    out = text_of(call(hub, SETUP, "rana", "propose_change", agent_change(skills=[])))
    assert out.get("status") == "proposed", out
    assert out["link"] == "/team/scribe-agent#proposed-profile"
    assert hub.member("scribe-agent")["profile"] == before
    ev = hub.db.events.find_one({"action": "agent.profile_proposed", "data.version": out["version"]})
    assert ev["data"]["via"] == "model" and ev["data"]["client"]
    hub.approve_agent_profile(M(hub, "amara"), "scribe-agent", out["version"])
    assert hub.member("scribe-agent")["profile"]["skills"] == []


def test_who_is_neither_member_admin_nor_sponsor_changes_no_agent_from_the_chat(hub):
    on(hub)
    got = call(hub, SETUP, "jo", "propose_change", agent_change(max_risk="high"))
    assert got["isError"] and text_of(got)["error"] == "denied"
    assert not hub.agent_profile_proposal("scribe-agent")


def test_what_the_chat_does_not_change_of_an_agent_is_said(hub):
    on(hub)
    got = text_of(call(hub, SETUP, "rana", "check_change", agent_change(answer_sources=[])))
    assert "not answer_sources: that is changed on the agent's page" in got["problems"][0]


def new_agent(**more):
    said = {"id": "greeter", "name": "Greeter agent", "title": "Greets visitors", "sponsor": "rana", "skills": ["workshop-referral-letter"], **more}
    return {"kind": "agent", "id": "greeter", "text": json.dumps(said)}


def test_a_new_agent_is_a_filled_in_form_that_a_person_sends(hub):
    on(hub)
    out = text_of(call(hub, SETUP, "rana", "propose_change", new_agent(skills=[], sponsor="Rana")))
    assert out.get("status") == "prepared", out
    assert out["link"].startswith("/team/new?from=chat&kind=agent&id=greeter&name=Greeter+agent") and "sponsor=rana" in out["link"]
    assert not hub.db.members.get("greeter")


@pytest.mark.parametrize("more, said", [
    ({"sponsor": ""}, "needs a sponsor"),
    ({"sponsor": "nobody"}, "no one person 'nobody'"),
    ({"skills": [], "groups": ["nowhere"]}, "there is no group 'nowhere'"),
    ({"skills": [], "model": "ollama/nothing-here"}, "not among those Nova can reach now"),
])
def test_what_the_add_form_would_refuse_is_said_before(hub, more, said):
    on(hub)
    out = text_of(call(hub, SETUP, "rana", "check_change", new_agent(**{"skills": [], **more})))
    assert said in " ".join(out["problems"]), out


def test_who_adds_no_members_prepares_no_agent(hub):
    on(hub)
    got = call(hub, SETUP, "jo", "propose_change", new_agent(skills=[]))
    assert got["isError"] and text_of(got)["error"] == "denied"


def test_the_add_form_shows_what_the_chat_filled_in_and_adds_it_once_sent(hub):
    from nova.web.server import App
    on(hub)
    assert "workshop-referral-letter" in hub.skill_choices()
    out = text_of(call(hub, SETUP, "rana", "propose_change", new_agent()))
    html = page(hub, out["link"], who="rana")
    assert "Filled in from the Tapas chat" in html and 'value="Greeter agent"' in html and 'value="workshop-referral-letter" checked' in html
    body = urllib.parse.urlencode({"kind": "agent", "id": "greeter", "name": "Greeter agent", "sponsor": "rana", "skills": "workshop-referral-letter"}).encode()
    headers = {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}
    code, *_ = App(hub, dev=True).handle("POST", "/team", headers, body)
    assert code == 303 and hub.member("greeter")["profile"]["skills"] == []
    assert hub.agent_profile_proposal("greeter")["profile"]["skills"] == ["workshop-referral-letter"]


# ------------------------------------------------------------------ blocks and own actions: code is proposed and never run
def a_block(**more):
    return {"id": "double", "title": "Double", "summary": "Twice a number.", "runtime": "python", "input": [{"name": "n", "type": "number", "required": True}], "output": [{"name": "n", "type": "number"}],
            "code": "def run(input):\n    return {'n': input['n'] * 2}\n", **more}


def test_a_block_is_proposed_from_the_chat_without_running_it_and_its_page_says_a_model_wrote_it(hub, monkeypatch):
    on(hub)

    def never(*a, **k):
        raise AssertionError("code a chat wrote was run")
    monkeypatch.setattr(sandbox, "run_code", never)
    out = text_of(call(hub, SETUP, "rana", "propose_change", {"kind": "block", "id": "double", "text": json.dumps(a_block())}))
    assert out.get("status") == "proposed", out
    assert out["link"] == f"/blocks/double#v{out['version']}"
    assert NOTE in page(hub, "/blocks/double")
    assert hub.db.block_versions.find_one({"block_id": "double"})["status"] == "proposed"


def test_an_action_is_proposed_from_the_chat_and_its_page_says_so(hub, monkeypatch):
    on(hub)
    monkeypatch.setattr(sandbox, "run_code", lambda *a, **k: (_ for _ in ()).throw(AssertionError("run")))
    action = {"id": "say-hello", "title": "Say hello", "record": "Visit", "writes": {"comment": True}, "params": [{"name": "by", "type": "member"}],
              "code": "def run(input):\n    return {'comment': 'Hello.'}\n"}
    out = text_of(call(hub, SETUP, "rana", "propose_change", {"kind": "action", "id": "say-hello", "text": json.dumps(action)}))
    assert out.get("status") == "proposed", out
    assert out["link"] == f"/actions/say-hello#v{out['version']}"
    assert NOTE in page(hub, "/actions/say-hello")


def test_code_that_is_wrong_is_said_and_nothing_is_stored(hub):
    on(hub)
    got = text_of(call(hub, SETUP, "rana", "check_change", {"kind": "block", "id": "double", "text": json.dumps(a_block(code="def run(input:\n"))}))
    assert got["problems"] and not hub.db.block_versions.find_one({"block_id": "double"})


# ------------------------------------------------------------------ specifications: records, sent for review and approved on their page
RSPEC = "record-specification"


def a_spec(did="new", **says):
    return {"kind": RSPEC, "id": did, "text": json.dumps({"id": did, **says})}


@pytest.fixture
def yard(hub):
    made = specs.lending(hub)
    on(made)
    return made


def records_of(hub):
    return hub.count_records(M(hub, "amara"), "RecordSpecification")


def test_a_specification_is_checked_without_being_kept_then_sent_for_review_and_never_approved(yard):
    args = a_spec(name="Yard", offers="listed", types=specs.offers("Sketch"))
    before = records_of(yard)
    seen = text_of(call(yard, SETUP, "liam", "check_change", args))
    assert seen["ok"] is True and records_of(yard) == before
    out = text_of(call(yard, SETUP, "liam", "propose_change", args))
    assert out.get("status") == "proposed", out
    ref = f"RecordSpecification/{out['id']}"
    assert out["link"] == f"/records/{ref}" and yard.records.read(*ref.split("/"))["status"] == "review"
    assert specifications.says(yard, ref) is None
    assert NOTE in page(yard, out["link"])
    read = text_of(call(yard, SETUP, "liam", "read_definition", {"kind": RSPEC, "id": out["id"]}))
    assert json.loads(read["text"])["name"] == "Yard" and read["status"] == "review"
    listed = {d["id"] for d in text_of(call(yard, SETUP, "liam", "list_definitions", {"kind": RSPEC}))["definitions"]}
    assert {"standard", out["id"]} <= listed
    assert out["id"] in {p["id"] for p in text_of(call(yard, SETUP, "liam", "list_my_proposals", {"kind": RSPEC}))["proposals"]}


def test_a_change_of_a_specification_in_force_waits_and_the_one_in_force_counts(yard):
    ref = specs.approve(yard, specs.draft(yard, specs.RECORDS, types=specs.offers("Sketch")))
    did = ref.partition("/")[2]
    out = text_of(call(yard, SETUP, "liam", "propose_change", {"kind": RSPEC, "id": did, "edits": [{"old": "Sketch", "new": "EquipmentLoan"}]}))
    assert out.get("status") == "proposed", out
    assert specifications.says(yard, ref)["types"] == specs.offers("Sketch")
    again = text_of(call(yard, SETUP, "liam", "propose_change", a_spec(did, name="Other")))
    assert "approved or sent back on its page" in again["problems"][0]


@pytest.mark.parametrize("args, said", [
    (a_spec(name="Yard", offers="listed", types=[{"type": "Space"}]), "'Space' is not one of"),
    (a_spec(name="Yard", offers="listed", types=[]), "say which types a space offers"),
    (a_spec(name="Yard", nothing="here"), "not nothing"),
    ({"kind": "permission-specification", "id": "new", "text": '{"id": "new", "name": "Open"}'}, "policy owner"),
])
def test_what_a_specification_page_refuses_the_chat_refuses_and_keeps_nothing(yard, args, said):
    before = records_of(yard)
    out = text_of(call(yard, SETUP, "liam", "propose_change", args))
    assert said in json.dumps(out), out
    assert records_of(yard) == before


def test_two_specifications_are_not_proposed_as_one(yard):
    two = {**a_spec(name="Yard"), "together_with": [a_spec(name="Dock")]}
    out = text_of(call(yard, SETUP, "liam", "propose_change", two))
    assert "one at a time" in out["reason"]


def test_who_may_do_what_is_written_in_person_so_a_chat_drafts_no_permission_specification(yard):
    before = yard.count_records(M(yard, "amara"), "PermissionSpecification")
    said = {"kind": "permission-specification", "id": "new",
            "text": json.dumps({"id": "new", "name": "Closed", "record_specification": {"reference": "RecordSpecification/standard"}})}
    out = call(yard, SETUP, "rana", "propose_change", said)
    assert "only a policy owner" in json.dumps(text_of(out)) and "in person" in json.dumps(text_of(out)), out
    assert yard.count_records(M(yard, "amara"), "PermissionSpecification") == before


def a_set(records: str = "new:records"):
    """A space specification and its four, naming each other by their local names."""
    of = {"record_specification": {"reference": records}}
    part = lambda kind, did, **says: {"kind": kind, "id": did, "text": json.dumps({"id": did, "name": f"Sales {kind}", **says})}   # noqa: E731
    names = {"record_specification": {"reference": records}, "permission_specification": {"reference": "new:who"},
             "workflow_specification": {"reference": "new:flows"}, "screen_specification": {"reference": "new:screens"}}
    return {**part("space-specification", "new:space", **names), "note": "So that sales has its own",
            "together_with": [part("record-specification", "new:records", offers="listed", types=specs.offers("Sketch")),
                              part("permission-specification", "new:who", lines=[{"types": [t], "view": ["everyone"]} for t in ("Space", "Sketch")], **of),
                              part("workflow-specification", "new:flows", **of), part("screen-specification", "new:screens", **of)]}


SPECS_OF_A_SET = ("RecordSpecification", "PermissionSpecification", "SpaceSpecification")


def counts(hub):
    return [hub.count_records(M(hub, "amara"), t) for t in SPECS_OF_A_SET]


def test_a_space_specification_and_its_parts_are_one_ask_and_a_yes_writes_and_sends_them(yard):
    before = counts(yard)
    args = a_set()
    assert text_of(call(yard, SETUP, "rana", "check_change", {k: v for k, v in args.items() if k != "note"}))["ok"] is True
    out = text_of(call(yard, SETUP, "rana", "propose_change", args))
    assert out.get("status") == "asked" and out["link"].startswith("/asks/ask-"), out
    assert counts(yard) == before   # nothing is written before the yes
    shown = page(yard, out["link"], "rana")
    for said in ("Sales space-specification", "Sales permission-specification", "Who may do what", "Workflows and screens",
                 "The chat’s words, not Nova’s", "So that sales has its own", "new"):
        assert said in shown, said
    assert "/records/SpaceSpecification/" not in shown and counts(yard) == before   # no link to what is not there
    with acting.at_a_page(M(yard, "rana")):
        aid, = [r["_id"] for r in chat_asks.waiting(yard, M(yard, "rana"), out["link"])]
        where = chat_asks.answer(yard, M(yard, "rana"), aid, True)
    assert where.startswith("/specification-sets/") and counts(yard) == [n + 1 for n in before]
    ref = f"SpaceSpecification/{where.rpartition('/')[2]}"
    assert specifications.says(yard, ref) is None and specification_set.sent(yard, ref)["by"] == "rana"   # the yes is no approval
    assert NOTE in page(yard, where, "amara")
    with pytest.raises(Denied):
        approve_set(yard, ref, "rana")
    approve_set(yard, ref, "amara")
    assert specifications.says(yard, ref)


@pytest.mark.parametrize("who, args, said", [
    ("liam", a_set(), "only a policy owner"),
    ("rana", a_set("new:nothing"), "not one of the parts"),
    ("rana", {**a_set(), "together_with": a_set()["together_with"][:1]}, "not one of the parts"),
])
def test_a_set_that_the_page_would_refuse_is_refused_in_words_and_nothing_is_kept_or_asked(yard, who, args, said):
    if who == "liam":
        yard.db.chat_asks.delete({})
    before = counts(yard)
    out = call(yard, SETUP, who, "propose_change", args)
    assert said in json.dumps(text_of(out)), out
    assert counts(yard) == before and not list(yard.db.chat_asks.find({}))


def test_the_approval_of_a_set_says_which_part_a_chat_wrote(yard):
    out = text_of(call(yard, SETUP, "liam", "propose_change", a_spec(name="Yard", offers="listed", types=specs.offers("Sketch"))))
    records = f"RecordSpecification/{out['id']}"
    of = {"record_specification": {"reference": records}}
    parts = {"record_specification": records,
             "permission_specification": specs.draft(yard, specifications.PERMISSIONS, "rana", name="Yard permissions",
                                                     lines=[{"types": [t], "view": ["everyone"]} for t in ("Space", "Sketch")], **of),
             "workflow_specification": specs.draft(yard, specs.WORKFLOWS, "rana", name="Yard workflows", **of),
             "screen_specification": specs.draft(yard, specs.SCREENS, "rana", name="Yard screens", **of)}
    made = yard.create_record(M(yard, "rana"), specifications.SPACE, {"name": "Yard", **{k: {"reference": v} for k, v in parts.items()}})
    assert NOTE in page(yard, f"/specification-sets/{made['id']}", "rana")



# ------------------------------------------------------------------ a work step made with ops is taken (#249)
def _ops(hub, *ops, tool="check_change"):
    return text_of(call(hub, SETUP, "liam", tool, {"kind": "workflow", "id": "equipment-loan", "ops": list(ops)}))


def _step(**work):
    return [{"op": "add_state", "id": "looked-at", "label": "Looked at", "work": {"title": "Look at it", **work}},
            {"op": "add_edge", "id": "to-look", "label": "Look", "from": "asked", "to": "looked-at"},
            {"op": "add_edge", "id": "looked", "label": "Looked", "from": "looked-at", "to": "asked"}]


@pytest.mark.parametrize("work", [{}, {"role": "warden"}, {"group": "warden"}])
def test_a_new_work_step_is_taken_and_the_answer_says_where_who_does_it_is_set(yard, work):
    out = _ops(yard, *_step(**work), tool="propose_change")
    assert out.get("status") == "proposed", out
    said = " ".join(out["notes"])
    assert "/workflows/equipment-loan/access" in said and ("warden" in said) == bool(work)
    text = text_of(call(yard, SETUP, "liam", "read_definition", {"kind": "workflow", "id": "equipment-loan", "version": out["version"]}))["text"]
    assert '"Look at it"' in text and '"role"' not in text and '"group"' not in text


def test_due_and_assign_to_are_in_the_work_and_a_made_up_key_is_refused(yard):
    bad = _ops(yard, *_step(due="soon-ish"))
    assert any("due" in p for p in bad["problems"]), bad
    bad = _ops(yard, *_step(owner="liam"))
    assert "work takes title, instructions, assign_to, due, not owner" in json.dumps(bad), bad
    ok = _ops(yard, *_step(due="3d"))
    assert not ok["problems"] and '"due": "3d"' in ok["diff"]


def test_every_operation_with_the_arguments_said_of_it_passes_the_check_of_its_kind(yard):
    """The tools and what a definition takes do not drift apart."""
    field = {"name": "colour", "type": "string", "label": "Colour", "required": False, "help": "Of the case", "choices": ["red", "blue"]}
    asked = {
        ("type", "EquipmentLoan"): [
            {"op": "add_field", **field}, {"op": "set_field", "name": "colour", "label": "Color"},
            {"op": "add_choice", "name": "colour", "value": "green"}, {"op": "remove_choice", "name": "colour", "value": "green"},
            {"op": "remove_field", "name": "colour"}, {"op": "add_state", "id": "parked", "label": "Parked", "tone": "waiting"},
            {"op": "add_move", "from": ["*"], "to": "parked", "label": "Park"}, {"op": "add_move", "from": ["parked"], "to": "asked", "label": "Unpark"}, {"op": "set_key", "set": {"label": "Loan"}}],
        ("workflow", "equipment-loan"): [
            *_step(instructions="Look it over", assign_to="liam", due="3d"),
            {"op": "set_state", "id": "looked-at", "label": "Seen", "tone": "waiting"},
            {"op": "set_edge", "id": "looked", "label": "Back"}, {"op": "add_state", "id": "kept", "label": "Kept", "terminal": True},
            {"op": "add_edge", "id": "keep", "label": "Keep", "from": "asked", "to": "kept"}, {"op": "remove_edge", "id": "keep"},
            {"op": "remove_state", "id": "kept"}, {"op": "add_state", "id": "bare", "label": "Bare"},
            {"op": "add_work", "id": "bare", "title": "Check"}, {"op": "add_edge", "id": "to-bare", "label": "Bare", "from": "asked", "to": "bare"},
            {"op": "add_edge", "id": "from-bare", "label": "Done", "from": "bare", "to": "asked"},
            {"op": "set_key", "set": {"title": "Lend"}}],
    }
    assert {o["op"] for ops in asked.values() for o in ops} == set(config_ops.OP_NAMES)
    for (kind, did), ops in asked.items():
        out = text_of(call(yard, SETUP, "liam", "check_change", {"kind": kind, "id": did, "ops": ops}))
        assert out.get("problems") == [], (kind, out)


def test_a_new_work_step_that_nobody_may_take_is_said_before_it_is_proposed(yard, monkeypatch):
    said = "Nobody may take the work of Looked at yet: say who on the Access tab (/workflows/equipment-loan/access), or by move in the permission specification of the space"
    assert said not in _ops(yard, *_step())["notes"]   # who may move the records takes it
    monkeypatch.setattr(yard, "move_groups", lambda *a, **k: [])
    assert said in _ops(yard, *_step())["notes"]
    assert said in _ops(yard, *_step(), tool="propose_change")["notes"]


def approve_set(hub, ref, who):
    seen = {p: hub._record_digest(hub.records.read(*p.split("/"))) for p in specification_set.waiting(hub, ref)}
    return specification_set.approve(hub, M(hub, who), ref, seen)


def test_a_set_that_names_a_specification_the_chat_cannot_open_is_not_asked(yard, monkeypatch):
    real = yard.read_record

    def read(member, ref, *a, **k):
        if ref == "RecordSpecification/standard" and acting.is_model(member):
            raise Denied("you may not open it")
        return real(member, ref, *a, **k)
    monkeypatch.setattr(yard, "read_record", read)
    args = a_set()
    args["together_with"] = args["together_with"][1:]   # it names the standard record specification instead of a new one
    args = json.loads(json.dumps(args).replace("new:records", "RecordSpecification/standard"))
    with acting.acting_for(yard, M(yard, "rana"), "desk-model"):   # as a model holds them
        assert "you may not open it" in json.dumps(text_of(call(yard, SETUP, "rana", "propose_change", args)))
    assert not list(yard.db.chat_asks.find({}))


# ------------------------------------------------------------------ what a chat is told before it writes (#790)
def test_a_chat_is_told_how_the_parts_hang_together_before_it_writes(hub):
    on(hub)

    def told(kind: str) -> dict:
        return text_of(call(hub, SETUP, "jo", "read_definition", {"kind": kind}))

    def writing(kind: str) -> str:
        return " ".join(told(kind)["writing"])

    flow = writing("workflow")
    for said in ('"in_spaces": true', "at least two ways out", "on each of its ways out", "{{<work id>.<field>}}", "record.<field>",
                 "workflow specification names it"):
        assert said in flow, said
    assert "do not write it on a new one" in writing("type") and "workflow" not in told("type")["example"]
    assert "do not go in one call" in writing("workflow-specification")
    assert "agents' group beside the people's" in writing("permission-specification")
    assert "a few calls at a time" in mcp._instructions(hub, SETUP, M(hub, "jo"))
    assert "a few calls at a time" not in mcp._instructions(hub, "organization", M(hub, "jo"))
