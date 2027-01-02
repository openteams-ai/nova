"""A move's checks are decided before the work is consumed: a person's work in a state with several ways out makes
the move of the edge its outcome chose, and if that move's checks (a rule, or code), its required fields or its fields'
rules would refuse it, finishing the work is refused where it is made: the call raises with the check's words, the item
stays open, nothing is written, no run is left stuck and nobody on the escalation role is told. ``record.advance``
finishing the same work says the same, and fails its calling step. What the edge's own automations write is not known
before it runs, so a rule that reads such a field, and a required field it fills, are left to the edge (the answer is
not refused for what the edge would make hold).

The made-up type is a parcel: its work (pack it) leaves by two edges, ship and drop, each a move the type checks with
code (``parcels.not-held``, a pack's code, standing in here) and ship asks for a tag the form gives.
"""


import pytest

from conftest import M, item_for, give_workflow_to, set_access, notices_told
from nova import acting, mcp
from nova.hub import Denied, Invalid

PARCEL = '''id = "Parcel"
scheme = "workshop-visits"
title = "{title}"
{top}
[[field]]
name = "title"
required = true
[[field]]
name = "tag"
[[field]]
name = "reason"
[[field]]
name = "hold"
[[field]]
name = "status"
type = "choice"
choices = ["open", "shipped", "dropped"]
[lifecycle]
field = "status"
initial = "open"
abandoned = { "open" = "open" }
[[lifecycle.transition]]
from = ["open"]
to = "shipped"
by = "workflow"
asks = ["tag"]
requires = ["tag"]
[[lifecycle.transition.check]]
code = "parcels.not-held"
[[lifecycle.transition]]
from = ["open"]
to = "dropped"
by = "workflow"
[[lifecycle.transition.check]]
code = "parcels.not-held"
[[lifecycle.transition.check]]
must = "record.reason != null"
message = "say why it is dropped"
'''

PARCEL_FLOW = '''id = "parcel-flow"
title = "Parcel"
record = "Parcel"
[start]
to = "open"
[[state]]
id = "open"
label = "Open"
[[state.work]]
id = "pack"
title = "Pack it"
kind = "task"
[[state.work.fields]]
name = "tag"
type = "text"
outcomes = ["ship"]
[[state.work.fields]]
name = "reason"
type = "text"
required = true
outcomes = ["drop"]
[[edge]]
id = "ship"
label = "Ship it"
from = "open"
to = "shipped"
[[edge.do]]
id = "keep-tag"
title = "Keep the tag"
action = "record.update"
[edge.do.params]
ref = "{{run.record}}"
[edge.do.params.set]
tag = "{{pack.tag}}"
[[edge]]
id = "drop"
label = "Drop it"
from = "open"
to = "dropped"
[[edge.do]]
id = "keep-reason"
title = "Keep why"
action = "record.update"
[edge.do.params]
ref = "{{run.record}}"
[edge.do.params.set]
reason = "{{pack.reason}}"
[[state]]
id = "shipped"
label = "Shipped"
terminal = true
[[state]]
id = "dropped"
label = "Dropped"
terminal = true
'''

CLOSER = '''id = "{wid}"
title = "Close parcels"
[[input]]
name = "target"
type = "string"
required = true
[start]
label = "Go"
[[start.do]]
id = "close"
title = "Advance it"
action = "record.advance"
[start.do.params]
ref = "{{input.target}}"
to = "{to}"
[start.do.params.answer]
tag = "T-1"
'''

HELD = "it is held: release it first"


@pytest.fixture
def parcels(hub, monkeypatch, checks_from_before):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve(amara, "type", "Parcel", hub.propose("type", rana, PARCEL.replace("{top}", ""), "parcels")["version"])
    hub.approve_workflow(amara, "parcel-flow", hub.propose_workflow(rana, PARCEL_FLOW, "parcels")["version"])
    give_workflow_to(hub, "parcel-flow", "workshop-technician")
    flow = 'workflow = { id = "parcel-flow", when = "record.status == \'open\'" }'
    hub.approve(amara, "type", "Parcel", hub.propose("type", rana, PARCEL.replace("{top}", flow), "walked")["version"])

    def not_held(record, hub, record_type):  # a pack's code: reads the record as it would be once moved
        return [HELD] if record.get("hold") == "yes" else []

    monkeypatch.setitem(hub.pack.checks, "parcels.not-held", not_held)
    hub._closers = 0
    return hub


def _parcel(hub, **more):
    ref = f"Parcel/{hub.create_record(M(hub, 'amara'), 'Parcel', {'title': 'Crate', **more})['id']}"
    run = hub.db.runs.find_one({"workflow_id": "parcel-flow", "record": ref, "status": "running"})
    return ref, run, item_for(hub, run, "pack")


def _row(hub, ref):
    return hub.records.read(*ref.split("/", 1))


def _stuck(hub, run):
    """Whatever a refused move left behind on the walked run: failed steps, their events, urgent notices."""
    now = hub.engine.run(run["id"])
    return {"status": now["status"], "pack": now["steps"]["pack"]["state"],
            "failed": [s for s, v in now["steps"].items() if v["state"] == "failed" or v.get("moved") == "failed"],
            "events": hub.db.events.count({"run_id": run["id"], "action": {"$in": ["step.failed", "item.completed"]}}),
            "notices": hub.db.items.count({"kind": "notice", "run_id": run["id"]})}


def test_finishing_work_whose_edge_move_is_refused_is_refused_at_the_call_and_nothing_is_consumed(parcels):
    hub = parcels
    amara = M(hub, "amara")
    ref, run, item = _parcel(hub, hold="yes")
    before = _stuck(hub, run)
    assert before == {"status": "running", "pack": "active", "failed": [], "events": 0, "notices": 0}
    for answer in ({"outcome": "ship", "tag": "T-9"}, {"outcome": "drop", "reason": "Lost"}):  # either way out
        with pytest.raises(Invalid) as e:
            hub.engine.complete(amara, item, answer)
        assert e.value.args[0] == f"Can't pack it: {HELD}."
        assert hub.db.items.get(item)["status"] == "open"  # still there to try again
        assert _stuck(hub, run) == before  # no step failed, no event, nobody told
        assert _row(hub, ref)["status"] == "open" and not _row(hub, ref).get("tag")  # nothing written
    hub.update_record(amara, ref, {"hold": ""})  # the person put it right and tries again
    hub.engine.complete(amara, item, {"outcome": "ship", "tag": "T-9"})
    assert _row(hub, ref)["status"] == "shipped" and _row(hub, ref)["tag"] == "T-9"
    assert _stuck(hub, run)["failed"] == [] and hub.engine.run(run["id"])["status"] == "completed"


def test_what_the_edge_writes_is_left_to_the_edge_not_asked_of_the_record_before_it(parcels):
    """Ship requires a tag and Drop's rule wants a reason: the record has neither yet, the edge's own automations
    write them from the answer, so neither refuses the answer before the edge runs."""
    hub = parcels
    amara = M(hub, "amara")
    ref, run, item = _parcel(hub)
    hub.engine.complete(amara, item, {"outcome": "drop", "reason": "Lost in the post"})
    assert _row(hub, ref)["status"] == "dropped" and _row(hub, ref)["reason"] == "Lost in the post"
    ref, run, item = _parcel(hub)
    hub.engine.complete(amara, item, {"outcome": "ship", "tag": "T-2"})
    assert _row(hub, ref)["status"] == "shipped" and _row(hub, ref)["tag"] == "T-2"


def _go(hub, ref, to):
    hub._closers += 1
    wid = f"close-{hub._closers}"
    src = CLOSER.replace("{wid}", wid).replace("{to}", to)
    hub.approve_workflow(M(hub, "amara"), wid, hub.propose_workflow(M(hub, "rana"), src, "closer")["version"])
    set_access(hub, wid, start=["workshop-technician"])
    return hub.engine.run(hub.engine.start(M(hub, "amara"), wid, record=ref, inputs={"target": ref})["id"])


def test_record_advance_finishing_the_same_work_is_refused_the_same_way(parcels):
    hub = parcels
    ref, run, item = _parcel(hub, hold="yes")
    before = _stuck(hub, run)
    closer = _go(hub, ref, "shipped")
    st = closer["steps"]["close"]
    assert st["state"] == "failed" and f"Can't pack it: {HELD}." in st["error"]  # said as the dialog says it
    assert hub.db.items.get(item)["status"] == "open" and _stuck(hub, run) == before
    assert _row(hub, ref)["status"] == "open"
    hub.update_record(M(hub, "amara"), ref, {"hold": ""})
    assert _go(hub, ref, "shipped")["steps"]["close"]["state"] == "done"
    assert _row(hub, ref)["status"] == "shipped"


PARCEL_GATE = PARCEL_FLOW.split("[[state.work.fields]]")[0].replace('title = "Pack it"\nkind = "task"', 'title = "Approve it"\nkind = "gate"\nmeaning = "I approve this parcel"') + \
    """[[edge]]
id = "ship"
label = "Ship it"
from = "open"
to = "shipped"
[[edge]]
id = "drop"
label = "Drop it"
from = "open"
to = "dropped"
[[state]]
id = "shipped"
label = "Shipped"
terminal = true
[[state]]
id = "dropped"
label = "Dropped"
terminal = true
"""


def test_deciding_a_gate_whose_edge_move_is_refused_is_refused_before_anything_is_signed(hub, monkeypatch, checks_from_before):
    """A decision is a person's signature: one whose move would be refused after it is refused at the call, as finishing work
    is, so no signature is recorded for a move that is not made, no step fails and nobody is told."""
    rana, amara = M(hub, "rana"), M(hub, "amara")
    assert 'kind = "gate"' in PARCEL_GATE and "fields" not in PARCEL_GATE
    hub.approve(amara, "type", "Parcel", hub.propose("type", rana, PARCEL.replace("{top}", ""), "parcels")["version"])
    hub.approve_workflow(amara, "parcel-flow", hub.propose_workflow(rana, PARCEL_GATE, "parcels")["version"])
    give_workflow_to(hub, "parcel-flow", "workshop-technician")
    flow = 'workflow = { id = "parcel-flow", when = "record.status == \'open\'" }'
    hub.approve(amara, "type", "Parcel", hub.propose("type", rana, PARCEL.replace("{top}", flow), "walked")["version"])
    monkeypatch.setitem(hub.pack.checks, "parcels.not-held", lambda record: [HELD] if record.get("hold") == "yes" else [])
    ref, run, item = _parcel(hub, hold="yes", tag="T-1", reason="Lost")
    hub.engine.claim(amara, item)
    for outcome in ("ship", "drop"):
        with pytest.raises(Invalid) as e:
            hub.engine.decide(amara, item, outcome, "ok")
        assert e.value.args[0] == f"Can't approve it: {HELD}."
        assert hub.db.events.count({"run_id": run["id"], "action": {"$in": ["gate.decided", "step.failed"]}}) == 0
        assert hub.db.items.get(item)["status"] == "claimed" and _row(hub, ref)["status"] == "open"
        assert hub.db.items.count({"kind": "notice", "run_id": run["id"]}) == 0
    hub.update_record(amara, ref, {"hold": ""})
    hub.engine.decide(amara, item, "ship", "ok")
    assert _row(hub, ref)["status"] == "shipped" and hub.engine.run(run["id"])["status"] == "completed"
def test_a_move_whose_required_value_the_edge_would_write_blank_is_refused_before_the_edge_runs(parcels):
    """Ship requires a tag, and the edge writes it from the answer. A tag left out, or of only spaces, is known now:
    the dialog refuses it in words, before the edge's automation runs and before anything is written."""
    hub = parcels
    amara = M(hub, "amara")
    ref, run, item = _parcel(hub)
    before = _stuck(hub, run)
    for answer in ({"outcome": "ship"}, {"outcome": "ship", "tag": "   "}):
        with pytest.raises(Invalid) as e:
            hub.engine.complete(amara, item, answer)
        assert e.value.args[0] == "Can't pack it: fill in Tag."
        assert hub.db.items.get(item)["status"] == "open"
        assert _stuck(hub, run) == before  # no step failed, nothing ran, nobody was told
        assert hub.engine.run(run["id"])["steps"]["keep-tag"]["state"] == "pending"
        assert _row(hub, ref)["status"] == "open" and not _row(hub, ref).get("tag")
    hub.engine.complete(amara, item, {"outcome": "ship", "tag": "T-5"})
    assert _row(hub, ref)["status"] == "shipped" and _row(hub, ref)["tag"] == "T-5"


def test_a_stuck_move_asks_the_policy_owner_for_the_missing_value_and_goes_on_with_it(parcels, monkeypatch):
    """The pre-check let it through (as a value it could not know would): the move fails at the arrival. The Stuck box
    asks for what the move required, a retry carrying it writes it first, and the move is made. The notice to the
    person who made the move names no run page."""
    from nova.states import ARRIVE
    hub = parcels
    amara = M(hub, "amara")
    ref, run, item = _parcel(hub)
    monkeypatch.setattr(hub.engine, "_refused_move", lambda *a, **k: None)
    hub.engine.complete(amara, item, {"outcome": "ship"})
    arrive = ARRIVE.format(edge="ship")
    now = hub.engine.run(run["id"])
    assert now["steps"]["keep-tag"]["state"] == "done" and now["steps"][arrive]["state"] == "failed"
    assert _row(hub, ref)["status"] == "open"
    assert [f["label"] for f in hub.engine.missing_for_move(now, arrive)] == ["Tag"]
    notices = [i["title"] for i in notices_told(hub, {"kind": "notice", "run_id": run["id"]})]
    assert notices and not any("run's page" in t for t in notices) and all("did not move" in t for t in notices)
    with pytest.raises(Invalid, match="fill in Tag"):
        hub.engine.retry(amara, run["id"], arrive, "filled in", {"tag": "  "})
    with pytest.raises(Invalid, match="not missing"):
        hub.engine.retry(amara, run["id"], arrive, "filled in", {"reason": "x"})
    hub.engine.retry(amara, run["id"], arrive, "filled in", {"tag": "T-7"})
    assert _row(hub, ref)["status"] == "shipped" and _row(hub, ref)["tag"] == "T-7"
    assert hub.engine.run(run["id"])["status"] == "completed"


def test_a_retrys_values_are_written_only_in_the_move_so_a_locked_record_is_never_changed_by_the_retry_alone(parcels, monkeypatch):
    """The Stuck box's value goes into the move's own write. Where the retried move fails again, nothing was written (the
    record is locked: a plain write of it would have been a new version nobody could undo); where it goes through, the
    move is the only version it made."""
    from nova.states import ARRIVE
    hub = parcels
    rana, amara = M(hub, "rana"), M(hub, "amara")
    flow = 'workflow = { id = "parcel-flow", when = "record.status == \'open\'" }'
    locked = PARCEL.replace("{top}", flow).replace('initial = "open"\n', 'initial = "open"\nlocked = ["open"]\n')
    hub.approve(amara, "type", "Parcel", hub.propose("type", rana, locked, "locked")["version"])
    held = {"on": True}
    monkeypatch.setitem(hub.pack.checks, "parcels.not-held", lambda record, hub, record_type: [HELD] if held["on"] else [])
    monkeypatch.setattr(hub.engine, "_refused_move", lambda *a, **k: None)
    ref, run, item = _parcel(hub)
    hub.engine.complete(amara, item, {"outcome": "ship"})
    arrive = ARRIVE.format(edge="ship")
    assert hub.engine.run(run["id"])["steps"][arrive]["state"] == "failed"
    rid = ref.split("/", 1)[1]
    versions = lambda: hub.db.record_versions.count({"type": "Parcel", "id": rid})  # noqa: E731
    before = versions()
    hub.engine.retry(amara, run["id"], arrive, "filled in", {"tag": "T-7"})   # the move is still held: it fails again
    assert hub.engine.run(run["id"])["steps"][arrive]["state"] == "failed"
    assert not _row(hub, ref).get("tag") and _row(hub, ref)["status"] == "open" and versions() == before
    held["on"] = False
    hub.engine.retry(amara, run["id"], arrive, "released", {"tag": "T-7"})
    assert _row(hub, ref)["status"] == "shipped" and _row(hub, ref)["tag"] == "T-7" and versions() == before + 1


def test_the_stuck_box_reads_what_it_was_given_as_the_records_own_form_does(parcels, monkeypatch):
    from nova.states import ARRIVE
    from nova.web.server import App
    hub = parcels
    amara = M(hub, "amara")
    ref, run, item = _parcel(hub)
    monkeypatch.setattr(hub.engine, "_refused_move", lambda *a, **k: None)
    hub.engine.complete(amara, item, {"outcome": "ship"})
    arrive = ARRIVE.format(edge="ship")
    app = App(hub, dev=False)
    monkeypatch.setattr(app, "_run_verb", lambda req, rid, f, act: act())
    with pytest.raises(Invalid, match="fill in Tag"):   # spaces say nothing
        app.post_retry({"me": amara, "body": b"_fields=tag&tag=++&reason=x"}, run["id"], arrive)
    app.post_retry({"me": amara, "body": b"_fields=tag&tag=+T-9+&reason=filled"}, run["id"], arrive)
    assert _row(hub, ref)["status"] == "shipped" and _row(hub, ref)["tag"] == "T-9"


SECOND = '''[[edge.do]]
id = "then"
title = "Copy the tag into the reason"
action = "record.update"
[edge.do.params]
ref = "{{run.record}}"
[edge.do.params.set]
reason = "{{record.tag}}"
'''


def test_a_value_read_from_the_record_after_an_earlier_automation_of_the_edge_is_not_taken_as_known(parcels):
    """``reason = {{record.tag}}`` reads the record as the first automation leaves it, not as it is now: the answer is not
    refused for what the record holds before the edge runs."""
    hub = parcels
    rana, amara = M(hub, "rana"), M(hub, "amara")
    two = PARCEL_FLOW.replace('tag = "{{pack.tag}}"\n', 'tag = "{{pack.tag}}"\n' + SECOND, 1)
    hub.approve_workflow(amara, "parcel-flow", hub.propose_workflow(rana, two, "reads")["version"])
    ref, run, item = _parcel(hub)
    wf = hub.workflow(run["workflow_id"], run["version"])[0]
    assert "then" in [x.id for x in wf.steps]
    step = wf.step("pack")
    asked = hub.engine._edge_move(run, step, {"outcome": "ship", "tag": "T-3"}, amara)
    assert asked is not None
    _, written, known = asked
    assert known.get("tag") == "T-3"          # the first automation's value is known
    assert "reason" not in known              # but what reads the record after it is not


BOOM = '''[[edge.do]]
id = "boom"
title = "Fail on purpose"
action = "record.update"
[edge.do.params]
ref = "Parcel/none"
[edge.do.params.set]
tag = "x"
[[edge.do]]
id = "after-boom"
title = "Say it was shipped"
action = "context.set"
{anyway}[edge.do.params]
said = "shipped"
'''


def _flow_with_boom(hub, anyway: str):
    src = PARCEL_FLOW.replace('[[edge]]\nid = "drop"', BOOM.replace("{anyway}", anyway) + '[[edge]]\nid = "drop"')
    hub.approve_workflow(M(hub, "amara"), "parcel-flow", hub.propose_workflow(M(hub, "rana"), src, "boom")["version"])


def test_a_failed_automation_stops_the_edge_and_the_record_does_not_move(parcels):
    hub = parcels
    _flow_with_boom(hub, "")
    ref, run, item = _parcel(hub)
    hub.engine.complete(M(hub, "amara"), item, {"outcome": "ship", "tag": "T-3"})
    steps = hub.engine.run(run["id"])["steps"]
    assert steps["keep-tag"]["state"] == "done" and steps["boom"]["state"] == "failed"
    assert steps["after-boom"]["state"] == "pending"  # it waits for the one before it: it did not run
    assert steps["ship--to"]["state"] == "pending" and _row(hub, ref)["status"] == "open"
    said = hub.record_activity(M(hub, "amara"), ref)[-1]
    assert [(r["step"], r["state"]) for r in said["ran"]] == [("keep-tag", "done"), ("boom", "failed"),
                                                                ("after-boom", "held")]
    told = [i["title"] for i in notices_told(hub, {"kind": "notice", "run_id": run["id"]})]
    assert told and all("The record did not move." in t for t in told)


def test_an_automation_marked_run_anyway_runs_though_an_earlier_one_failed(parcels):
    hub = parcels
    _flow_with_boom(hub, "run_anyway = true\n")
    ref, run, item = _parcel(hub)
    hub.engine.complete(M(hub, "amara"), item, {"outcome": "ship", "tag": "T-4"})
    steps = hub.engine.run(run["id"])["steps"]
    assert steps["boom"]["state"] == "failed" and steps["after-boom"]["state"] == "done"
    assert steps["ship--to"]["state"] == "pending" and _row(hub, ref)["status"] == "open"  # the record still did not move


def test_an_action_names_its_record_as_text_or_as_a_reference_value(parcels):
    """``record.update`` took a reference field's value (``{"reference": ...}``) for text and crashed; both ways name the
    record, and one that names none, or a thing that is no record's name, fails in words."""
    from types import SimpleNamespace
    from nova.engine import act_record_update
    hub = parcels
    amara = M(hub, "amara")
    ref, run, item = _parcel(hub)
    other = f"Parcel/{hub.create_record(amara, 'Parcel', {'title': 'Second'})['id']}"
    step = SimpleNamespace(params={"ref": "x"}, id="s")
    for named in (other, {"reference": other}):
        act_record_update(hub.engine, run, step, {"ref": named, "set": {"hold": "no"}}, amara)
        assert _row(hub, other)["hold"] == "no"
        hub.update_record(amara, other, {"hold": ""})
    for bad, words in (("", "no record is named"), ({"reference": ""}, "no record is named"),
                       ("nobody", "does not name a record"), ({"reference": "nobody"}, "does not name a record")):
        with pytest.raises(ValueError, match=words):
            act_record_update(hub.engine, run, step, {"ref": bad, "set": {"hold": "x"}}, amara)


def _stuck_for_a_tag(hub, monkeypatch, parcel=PARCEL):
    from nova.states import ARRIVE
    if parcel != PARCEL:
        flow = 'workflow = { id = "parcel-flow", when = "record.status == \'open\'" }'
        hub.approve(M(hub, "amara"), "type", "Parcel", hub.propose("type", M(hub, "rana"), parcel.replace("{top}", flow), "narrowed")["version"])
    monkeypatch.setattr(hub.engine, "_refused_move", lambda *a, **k: None)
    ref, run, item = _parcel(hub)
    hub.engine.complete(M(hub, "amara"), item, {"outcome": "ship"})
    arrive = ARRIVE.format(edge="ship")
    assert hub.engine.run(run["id"])["steps"][arrive]["state"] == "failed"
    return ref, run, arrive


def _chat(hub, mid, tool, args):
    with acting.acting_for(hub, M(hub, mid), "desk-model") as me:
        return mcp.call_tool(hub, "core", me, tool, args)


def _retry_from_a_chat(hub, run, arrive):
    return _chat(hub, "amara", "do_it", {"action": "work.retry", "of": run["id"], "with": {"step": arrive, "reason": "filled in", "values": {"tag": "T-7"}}})


def test_a_value_a_chat_gives_at_a_retry_is_marked_as_the_chats_own_writing(parcels, monkeypatch):
    hub = parcels
    ref, run, arrive = _stuck_for_a_tag(hub, monkeypatch)
    res = _retry_from_a_chat(hub, run, arrive)
    assert not res["isError"], res["content"][0]["text"]
    assert _row(hub, ref)["status"] == "shipped" and _row(hub, ref)["tag"] == "T-7"
    mark = _row(hub, ref)["meta"]["kept"]
    assert {k: v for k, v in mark.items() if k != "at"} == {"by": f"{M(hub, 'amara')['name']} (desk-model)", "outside": True, "model": True}
    assert hub.records.changed_by_model(ref) == "desk-model"


def test_a_value_given_at_a_retry_is_refused_where_its_giver_may_not_change_the_field(parcels, monkeypatch):
    hub = parcels
    narrowed = PARCEL.replace('name = "tag"\n', 'name = "tag"\nchange_by = { roles = ["workshop-billing"] }\n')
    ref, run, arrive = _stuck_for_a_tag(hub, monkeypatch, narrowed)
    res = _retry_from_a_chat(hub, run, arrive)
    assert res["isError"] and "may change it" in res["content"][0]["text"], res["content"][0]["text"]
    with pytest.raises(Denied, match="may change it"):  # the same words as the page
        hub.engine.retry(M(hub, "amara"), run["id"], arrive, "filled in", {"tag": "T-7"})
    assert not _row(hub, ref).get("tag") and _row(hub, ref)["status"] == "open"
    assert hub.engine.run(run["id"])["steps"][arrive]["state"] == "failed"
