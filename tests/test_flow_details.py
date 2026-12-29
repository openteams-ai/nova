"""What a click on a workflow's graph says (nova/web/flow_details.py): the details of a state, of a way out and of where a
record enters, built on the server from the compiled workflow, for the workflows of a test-only organization (tests/packs/flows, a trail outfitter) and of the dms module: one with an
agent's work (the Drafting legs state of flows-trip), one whose automations go through a table's rows, one whose way out is
taken with no one's click and one with a signed decision (dms-document), and one that sends an agent's words unread
(flows-enquiry-answer).

The page puts these in the workflow's page and its proposed versions, and puts nothing there the page does not
already carry (the workflow's text) or the Team pages do not say of an agent to every member."""

import json
import re
from pathlib import Path

import pytest

from conftest import snapshot_hub
from nova.hub import Invalid
from nova.states import ways
from nova.web.server import App

PACK = str(Path(__file__).parent / "packs" / "flows")


@pytest.fixture
def firm(monkeypatch):
    """The trail outfitter (tests/packs/flows) with the documents module: Lee, the trip lead, and a planning agent (an
    agent that holds Planning assistant and has the skill that drafts a trip's legs)."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("flow-details:outfitter", PACK, lambda h: h.install(PACK))


def details(hub, wid):
    wf = hub.workflow(wid)[0]
    return App(hub, dev=False).flow_details(wf)


def texts(panel):
    """Every word a panel says, as one text, to look a phrase up in."""
    out = [panel["title"], panel["sub"], *panel["chips"]]
    for sec in panel["sections"]:
        out.append(sec["h"])
        for it in sec["items"]:
            out += [it.get("k", ""), it.get("t", ""), it.get("s", ""), it.get("more", ""), it.get("tag", "")]
    return "\n".join(out)


def section(panel, heading):
    return next(s for s in panel["sections"] if s["h"] == heading)


def test_a_state_where_an_agent_works_says_who_it_is_and_what_it_is_given(firm):
    d = details(firm, "flows-trip")
    drafting = d["states"]["drafting-legs"]
    said = texts(drafting)
    assert drafting["title"] == "Drafting legs" and drafting["sub"] == "drafting-legs"
    # the work, who does it, and the agent by name with its skill, model, thinking and highest risk
    work = section(drafting, "Draft the legs of the trip")
    assert work["id"] == "draft"
    assert {"k": "Done by", "t": "A person or an agent that holds Planning assistant"} in work["items"]
    agent = next(i for i in work["items"] if i.get("k") == "Agent" and i.get("t") == "Planning agent")
    assert agent["tag"] == "AI"
    for want in ("Skill: ", "Model: standin", "Thinking: medium", "Highest risk it may take: low"):
        assert want in agent["s"]
    assert drafting["agents"] == {"draft": ["Planning agent"]}
    # what it gets, its time and who is told when it is late
    assert "which the organization computes" in said
    assert {"k": "Due", "t": "in 1 day"} in work["items"] and {"k": "If it is late", "t": "Trip lead is told"} in work["items"]
    # the ways out: one, to the state where the lead reviews the legs
    ways = section(drafting, "Ways out")["items"]
    assert [w["pick"] for w in ways] == ["edge:drafted"] and "Reviewing legs" in ways[0]["s"]


def test_a_way_to_pull_a_record_back_is_said_of_the_state_and_of_the_way_itself(firm):
    d = details(firm, "dms-template")
    ways = section(d["states"]["withdrawn"], "Ways out")["items"]
    assert [(w["pick"], w["t"], w["s"]) for w in ways] == [("edge:pull-back", "Pull back", "pulls it back to Draft")]
    back = d["edges"]["pull-back"]
    assert "pulls it back" in back["chips"] and "says why" in texts(back) and "On the way" not in [s["h"] for s in back["sections"]]


def test_an_agent_that_reads_outside_words_is_said_to_write_only_a_draft(firm):
    wf = firm.workflow("flows-trip")[0]
    app = App(firm, dev=False)
    from nova.web.flow_details import _Ctx
    ctx = _Ctx(app, wf)
    got = ctx.agents(wf.step("draft"))
    assert [a["name"] for a in got] == ["Planning agent"] and got[0]["draft"] is False
    firm.is_web_agent = lambda m: m["id"] == "assist"  # as a pack that lists it under [internet] would
    ctx = _Ctx(app, wf)
    items = app._agent_items(ctx, wf.step("draft"), ctx.agents(wf.step("draft"))[0])
    assert any(i.get("tag") == "draft only" and "only a draft" in i["t"] and "A person decides" in i["t"] for i in items)


def test_automations_that_go_through_a_table_are_said_in_order_with_their_action_ids(firm):
    d = details(firm, "flows-trip")
    approved = d["edges"]["approved"]
    assert approved["title"] == "Make the legs and start" and approved["chips"] == ["a person's move", "5 automations"]
    items = section(approved, "On the way")["items"]
    make, clear = items[0], items[1]
    assert make["k"] == "1. Make a leg for each row" and make["id"] == "make" and make["s"] == "action: record.create"
    assert make["t"] == "Makes one Leg for each row of Draft legs." and make["tag"] == "for each"
    assert clear["k"] == "2. Clear the draft" and clear["s"] == "action: record.update"
    assert clear["t"] == "Changes this record: clears Draft legs and clears Asked of the draft."
    assert items[2]["id"] == "assign" and items[2]["s"] == "action: record.update"
    assert [i.get("id") for i in items[3:5]] == ["settle", "close"]  # then it is looked at, and closed if complete already
    # the record then moves, and the way out is a person's choice among three
    assert "Then the record moves to In progress" in items[-1]["t"]
    who = section(approved, "Who takes it")["items"][0]
    assert who["k"] == "A person's move" and "Whoever does the work in Reviewing legs" in who["t"]


def test_an_action_a_pack_adds_is_said_by_its_own_first_line_and_named_small(firm):
    d = details(firm, "flows-trip")
    first = section(d["edges"]["drafted"], "On the way")["items"][0]
    assert first["t"].startswith("The agent's lines") or first["t"].startswith("Runs the organization's own")
    assert first["s"] == "action: flows.draft-legs"


def test_a_way_out_of_an_automated_state_is_taken_with_no_click_and_says_what_decides_it(firm):
    d = details(firm, "dms-document")
    wf = firm.workflow("dms-document")[0]
    autos = [s["id"] for s in wf.shape["states"] if s["automated"]]
    assert autos
    state = d["states"][autos[0]]
    assert "automated" in state["chips"]
    outs = [e for e in wf.shape["edges"] if e["from"] == autos[0]]
    panel = d["edges"][outs[0]["id"]]
    assert panel["auto"] is True and panel["chips"][0] == "automatic"
    taken = section(panel, "Who takes it")["items"]
    assert taken[0]["k"] == "Automatic" and "No one clicks it" in taken[0]["t"]
    assert taken[1]["k"] == "Its place" and f"of {len(outs)} ways out" in taken[1]["t"]
    # a way out of a person's state is not automatic
    person = next(e for e in wf.shape["edges"] if e["from"] not in autos)
    assert d["edges"][person["id"]]["auto"] is False


def test_a_signed_decision_says_who_signs_what_signing_says_and_what_it_decides_between(firm):
    d = details(firm, "dms-document")
    wf = firm.workflow("dms-document")[0]
    gate = next(s for s in wf.steps if s.kind == "gate")
    state = next(s for s in wf.shape["states"] if gate.id in s["work"])
    panel = d["states"][state["id"]]
    work = section(panel, gate.title)
    keys = {i.get("k"): i for i in work["items"]}
    assert keys["Kind"]["t"] == "A decision that is signed"
    assert "Signed by" in keys and "Decides between" in keys
    assert gate.meaning in keys["Signing says"]["t"] if gate.meaning else True
    assert len(state["out"]) > 1
    labels = ", ".join(next(e for e in wf.shape["edges"] if e["id"] == x)["label"] for x in state["out"][:1])
    assert labels in keys["Decides between"]["t"]


def test_an_automation_that_sends_an_agents_words_unread_says_so(firm):
    d = details(firm, "flows-enquiry-answer")
    wf = firm.workflow("flows-enquiry-answer")[0]
    post = next(a for e in wf.shape["edges"] for a in e["do"] if a.get("unread"))
    edge = next(e for e in wf.shape["edges"] if post in e["do"])
    item = next(i for i in section(d["edges"][edge["id"]], "On the way")["items"] if i.get("id") == post["id"])
    assert item["tag"] == "unread" and "with no person reading them first" in item["more"]
    assert "If it fails, the record goes to" in item["more"] or not post.get("on_fail")


def test_where_a_record_enters_says_how_the_workflow_starts_and_its_automations(firm):
    d = details(firm, "flows-trip-briefing")
    how = section(d["start"], "How it starts")["items"]
    assert how[0] == {"k": "By hand", "t": "A person in Trip lead may start it"}
    assert any(i["k"] == "One at a time" and "each record" in i["t"] for i in how)
    assert any(i["k"] == "Offered, and started, only when" for i in how)
    # a workflow no one starts by hand: a record enters it in its first state, and what an entry does first is said
    start = details(firm, "flows-trip")["start"]
    assert section(start, "How it starts")["items"][0] == {"k": "By hand", "t": "No one starts it by hand"}
    assert section(start, "Where it goes")["items"][0]["t"] == "Drafting legs"
    entry = section(start, "On the way in")["items"]
    assert [i["id"] for i in entry[:2]] == ["from-reviewing", "from-in-progress"]
    assert "Only when the trip is Reviewing legs" in entry[0]["more"]
    # an acts-only workflow: no states or ways out; its automations are the whole of it
    close = details(firm, "flows-trip-close")
    assert close["states"] == {} and close["edges"] == {}
    items = section(close["start"], "On the way in")["items"]
    assert [i["id"] for i in items][:2] == ["settle", "close"] and items[1]["t"]
    assert "Waits for “Find out whether it is complete already”" in items[1]["more"]


def test_a_schedule_is_said_as_a_person_says_it(firm):
    d = details(firm, "flows-leg-overdue")
    how = section(d["start"], "How it starts")["items"]
    assert any(i["k"] == "On a schedule" and i["t"] and i["s"] for i in how)


def test_every_shipped_workflow_reads_without_a_gap(firm):
    """Each workflow in force gives a panel for each of its states and edges, all text, none of it markup."""
    for row in firm.workflows():
        wf = row["workflow"]
        d = App(firm, dev=False).flow_details(wf)
        json.dumps(d)
        assert set(d["states"]) == {s["id"] for s in (wf.shape or {}).get("states", [])}
        assert set(d["edges"]) == {e["id"] for e in ways(wf.shape or {})}
        for panel in [d["start"], *d["states"].values(), *d["edges"].values()]:
            if panel:
                assert panel["title"] and panel["sections"]
                assert "{{" not in texts(panel), (wf.id, texts(panel))


def test_the_workflows_page_carries_the_details_and_the_proposed_version_is_drawn_the_same(firm):
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    from nova.web.server import make_handler
    app = App(firm, dev=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{httpd.server_port}"
        req = urllib.request.Request(base + "/workflows/flows-trip", headers={"Cookie": "nova_as=lee"})
        page = urllib.request.urlopen(req, timeout=60).read().decode()
        boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S).group(1).replace("<\\/", "</"))
        assert boot["readonly"] and set(boot["details"]) == {"start", "states", "edges"}
        assert "data-wf-view=\"wf-boot\"" in page and "wf-detail" in page
        # a version proposed and not yet approved is drawn by the same graph, with its own details
        source = firm.workflow("flows-trip")[1]["source"].replace("Put the drafted legs on the trip",
                                                                  "Put the drafted rows on the trip")
        firm.propose_workflow(firm.member("lee"), source, "Say it differently")
        page = urllib.request.urlopen(urllib.request.Request(base + "/workflows/flows-trip",
                                                             headers={"Cookie": "nova_as=lee"}),
                                        timeout=60).read().decode()
        assert 'data-wf-view="v2-boot"' in page and 'id="v2-boot"' in page
        proposed = json.loads(re.search(r'id="v2-boot">(.*?)</script>', page, re.S).group(1).replace("<\\/", "</"))
        edge = proposed["details"]["edges"]["drafted"]
        assert "Put the drafted rows on the trip" in texts(edge)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_an_automation_that_starts_another_workflow_names_it_by_its_title(firm):
    d = details(firm, "flows-trip")
    said = [i["t"] for p in d["edges"].values() for sec in p["sections"] for i in sec["items"] if i.get("s") == "action: workflow.start"]
    assert said == ["Starts the Close a trip that is complete already workflow on this record."]


CHECK_LEG = '''id = "check-leg"
title = "Check a new leg"
record = "Leg"
[trigger]
event = "record.created:Leg"
where = "record.days != null"
ends_when_not = true
[start]
to = "writing"
[[state]]
id = "writing"
[[state.work]]
id = "write"
title = "Write the sheet"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "written"
from = "writing"
to = "checking"
[[edge.do]]
id = "pad"
title = "Add two days"
action = "record.update"
[edge.do.params]
ref = "{{run.record}}"
[edge.do.params.increment]
days = 2
[[edge.do]]
id = "number"
title = "Start the count"
action = "record.update"
after = ["pad"]
[edge.do.params]
ref = "{{run.record}}"
[edge.do.params.increment]
days = 0
[[state]]
id = "checking"
[[state.work]]
id = "check"
title = "Check the sheet"
kind = "gate"
meaning = "I approve this leg"
not_by = ["write", "record.reporter", "run"]
[[edge]]
id = "ok"
from = "checking"
to = "checked"
[[edge]]
id = "send-back"
from = "checking"
to = "writing"
[[state]]
id = "checked"
terminal = true
'''


def _read(firm, source):
    from nova.workflows import parse
    return App(firm, dev=False).flow_details(parse(source))


def test_a_workflow_started_by_an_event_says_which_in_words_and_that_an_unbegun_run_is_withdrawn(firm):
    d = _read(firm, CHECK_LEG)
    how = section(d["start"], "How it starts")["items"]
    assert {"k": "On an event", "t": "A leg is made", "s": "record.created:Leg"} in how
    assert any(i["k"] == "Offered, and started, only when" for i in how)
    assert {"k": "Withdrawn", "t": "A run no one has begun is withdrawn if its record stops meeting the start condition"} in how
    plain = _read(firm, CHECK_LEG.replace("ends_when_not = true\n", ""))
    assert not any(i["k"] == "Withdrawn" for i in section(plain["start"], "How it starts")["items"])


def test_an_event_is_said_by_what_happens_to_a_kind_of_record_and_a_kind_that_is_not_one_is_said_as_a_record(firm):
    from nova.web.flow_details import _Ctx
    ctx = _Ctx(App(firm, dev=False), firm.workflow("flows-trip")[0])
    assert ctx.event_words("record.created:Leg") == "A leg is made"
    assert ctx.event_words("record.transitioned:Trip") == "A trip moves to another state"
    assert ctx.event_words("record.updated:Trip") == "A trip is changed"
    assert ctx.event_words("record.created") == "A record is made"
    assert ctx.event_words("record.updated:Nothing") == "A record is changed (Nothing)"


def test_who_a_step_is_kept_from_is_said_as_the_people_the_step_or_the_run_names(firm):
    """``not_by`` names whoever started the run, the people a member field of the record names, or the one who did an
    earlier step: each is said in words, not as written."""
    d = _read(firm, CHECK_LEG)
    gate = section(d["states"]["checking"], "Check the sheet")["items"]
    (kept,) = [i for i in gate if i.get("k") == "Not by"]
    assert kept["t"] == "whoever did “Write the sheet”, the people named in the raised by field and whoever started the run"
    from nova.web.flow_details import _Ctx
    ctx = _Ctx(App(firm, dev=False), firm.workflow("flows-trip")[0])
    assert App(firm, dev=False)._not_by(ctx, "nobody-did-this") == "nobody-did-this"  # a step this workflow lacks


def test_an_automation_that_adds_to_a_number_says_how_much_and_what_numbers_a_field_says_so(firm):
    d = _read(firm, CHECK_LEG)
    edge = texts(d["edges"]["written"])
    assert "adds 2 to Days" in edge
    assert "numbers Days (0 when it has none yet)" in edge
