"""Work sent back round a loop, on the workshop with a kind of its own: a write-up is drafted, polished and reviewed, and a
review may send it back to be polished. "Being polished" is a stop the record's status has no word for: the record is a
draft there, so sending it back makes it a draft again, and each time round is told on its own."""


from conftest import M, give_workflow_to, item_for, run_on
from nova.activity import laps_of
from nova.web.server import App

WRITEUP = '''id = "Writeup"
scheme = "workshop-visits"
title = "{title}"
workflow = { id = "writeup-flow", when = "record.status == 'draft'" }
[[field]]
name = "title"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["draft", "review", "done"]
[lifecycle]
field = "status"
initial = "draft"
abandoned = { "draft" = "draft", "review" = "review" }
[[lifecycle.transition]]
from = ["draft"]
to = "review"
by = "workflow"
[[lifecycle.transition]]
from = ["review"]
to = "draft"
by = "workflow"
'''

FLOW = '''id = "writeup-flow"
title = "Write it up"
record = "Writeup"
[start]
to = "draft"
[[state]]
id = "draft"
label = "Being drafted"
[[state.work]]
id = "write"
title = "Write it"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "written"
from = "draft"
to = "polishing"
[[state]]
id = "polishing"
label = "Being polished"
[[state.work]]
id = "polish"
title = "Polish it"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "polished"
from = "polishing"
to = "filing"
[[state]]
id = "filing"
label = "Being filed"
[[state.work]]
id = "stamp"
title = "Stamp it"
kind = "automation"
action = "record.update"
[state.work.params]
set = { title = "{{record.title}}" }
[[edge]]
id = "filed"
from = "filing"
to = "review"
when = "record.title != ''"
[[edge]]
id = "unfiled"
from = "filing"
to = "polishing"
[[state]]
id = "review"
label = "In review"
[[state.work]]
id = "judge"
title = "Judge it"
kind = "gate"
meaning = "I judged it"
unsigned = ["again", "shelve"]
[[edge]]
id = "pass"
label = "Pass it"
from = "review"
to = "done"
[[edge]]
id = "again"
label = "Polish it again"
from = "review"
to = "polishing"
[[edge]]
id = "shelve"
label = "Shelve it"
from = "review"
to = "shelved"
[[state]]
id = "shelved"
label = "Shelved"
tone = "done"
terminal = true
[[state]]
id = "done"
label = "Done"
tone = "done"
terminal = true
'''


def _sent_back(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve(amara, "type", "Writeup", hub.propose("type", rana, WRITEUP, "a loop")["version"])
    hub.approve_workflow(amara, "writeup-flow", hub.propose_workflow(rana, FLOW, "a loop")["version"])
    give_workflow_to(hub, "writeup-flow", "workshop-technician")
    ref = f"Writeup/{hub.create_record(amara, 'Writeup', {'title': 'Hoist report'})['id']}"
    run = run_on(hub, ref, "writeup-flow")   # making the record started its work
    for step in ("write", "polish"):
        hub.engine.complete(amara, item_for(hub, run, step), {"note": f"{step} once"})
    assert hub.records.read(*ref.split("/"))["status"] == "review"
    gate = item_for(hub, run, "judge")
    hub.engine.claim(amara, gate)
    hub.engine.decide(amara, gate, "again")
    return ref, hub.engine.run(run["id"])


def test_sent_back_to_a_stop_inside_an_earlier_status_the_record_takes_that_status_again(hub):
    ref, run = _sent_back(hub)
    assert hub.records.read(*ref.split("/"))["status"] == "draft" and run["at"] == "polishing"
    assert run["steps"]["polish"]["state"] == "active" and run["steps"]["write"]["state"] == "done"   # only the loop again


def test_each_time_round_is_told_on_its_own(hub):
    ref, run = _sent_back(hub)
    amara = M(hub, "amara")
    first, second = laps_of(run)
    assert first["status"] == "completed" and first["steps"]["judge"]["state"] == "done"
    assert first["ctx"]["polish"]["note"] == "polish once" and second["steps"]["judge"]["state"] == "pending"
    hub.engine.complete(amara, item_for(hub, run, "polish"), {"note": "polish twice"})
    gate = item_for(hub, run, "judge")
    hub.engine.claim(amara, gate)
    hub.engine.decide(amara, gate, "pass")
    assert hub.records.read(*ref.split("/"))["status"] == "done"
    first, second = laps_of(hub.engine.run(run["id"]))
    assert (first["ctx"]["polish"]["note"], second["ctx"]["polish"]["note"]) == ("polish once", "polish twice")
    assert first["ctx"]["judge"]["outcome"] == "again" and second["ctx"]["judge"]["outcome"] == "pass"
    told = hub.record_journey(amara, ref)
    titles = [ln.get("title") for st in told["stages"] for ln in st["lines"] if ln["kind"] == "work"]
    assert titles.count("Polish it") == 2 and titles.count("Judge it") == 2 and titles.count("Write it") == 1
    said = [row["text"] for row in hub.record_timeline(amara, ref)]
    assert "'Judge it' decided: again by Amara Okafor" in said, said                    # nobody signed the send-back
    assert "'Judge it' decided: pass (signed) by Amara Okafor" in said, said
    assert hub.stops_of(amara, [hub.records.read(*ref.split("/"))]) == {}


def test_an_outcome_that_ends_the_work_where_the_record_is_is_offered_beside_the_moves(hub):
    ref, run = _sent_back(hub)
    amara = M(hub, "amara")
    hub.engine.complete(amara, item_for(hub, run, "polish"), {"note": "polish twice"})
    rec = hub.records.read(*ref.split("/"))
    offered = App(hub, dev=False)._edge_moves(hub.record_type("Writeup"), rec, amara)
    assert offered["shelved"]["how"] == "screen" and offered["shelved"]["label"] == "Shelve it…"
    assert offered["shelved"]["href"].endswith("outcome=shelve")
    gate = item_for(hub, run, "judge")
    hub.engine.claim(amara, gate)
    hub.engine.decide(amara, gate, "shelve")
    assert hub.records.read(*ref.split("/"))["status"] == "review"
    stop = hub.stops_of(amara, [hub.records.read(*ref.split("/"))])[ref]
    assert stop["ended"] and stop["at"] == "shelved" and stop["status"] == "review"


def test_a_record_stands_where_its_newest_work_is(hub):
    ref, run = _sent_back(hub)
    amara = M(hub, "amara")
    hub.engine.stop(M(hub, "rana"), run["id"], "started over", None)
    hub.engine.start(amara, "writeup-flow", record=ref)
    assert hub.stops_of(amara, [hub.records.read(*ref.split("/"))]).get(ref) is None   # the old stop is not where it is
